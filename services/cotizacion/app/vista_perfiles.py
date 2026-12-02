"""Vista local de perfiles en Redis (Sprint 3 - EDA: EXP-014, EXP-015, EXP-016).

Tactica: replicacion de estado por eventos / CQRS + consumidor idempotente.

Cotizacion consume PerfilActualizado del topico perfilamiento.perfiles (grupo
cotizacion-perfiles) y guarda el ultimo perfil de cada cliente en Redis. Al cotizar
lee SOLO esa vista: no llama a Perfilamiento ni a Open Finance.

Consumidor (hilo de fondo en cada replica; las particiones se reparten entre replicas):
  1. Lee un lote de Kafka (auto-commit apagado).
  2. Aplica cada evento con un script Lua ATOMICO en Redis (hace de mutex):
       - si eventoId ya se aplico          -> DUPLICADO (no hace nada)
       - si version <= version guardada    -> OBSOLETO (se registra el id, no cambia la vista)
       - si no                             -> guarda el perfil y marca el eventoId
  3. Solo despues de escribir en Redis confirma el offset (commit sincrono).
     Si la replica muere entre 2 y 3, otra replica relee el lote y el paso 2 evita
     aplicarlo dos veces (at-least-once + idempotente = efecto exactamente una vez).

Claves en Redis:
  perfil:<clienteId>      hash {score, version, perfilId, eventoId, ocurridoEn, aplicadoEn}
  vista:evento:<eventoId> marca de evento aplicado (TTL VISTA_TTL_EVENTO_S)
  vista:stats             hash de contadores (aplicados, duplicados, obsoletos, errores)
  vista:aplicados         lista "eventoId,clienteId,version,ocurridoEn,aplicadoEn,resultado"
  vista:lag:<instancia>   lag de las particiones de esa replica (TTL 10 s)
"""
import json
import logging
import os
import socket
import threading
import time
from datetime import datetime, timezone

log = logging.getLogger("cotizacion.vista")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

# rest  = como antes: llamada sincrona a Perfilamiento (corrida de CONTROL)
# vista = lee solo la vista local en Redis, alimentada por eventos
COTIZACION_MODO = os.getenv("COTIZACION_MODO", "rest").lower()
VISTA_CONSUMIDOR_ENABLED = os.getenv("VISTA_CONSUMIDOR_ENABLED", "true" if COTIZACION_MODO == "vista" else "false").lower() == "true"
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19094")
TOPICO_PERFILES = os.getenv("KAFKA_TOPICO_PERFILES", "perfilamiento.perfiles")
GRUPO = os.getenv("KAFKA_GRUPO", "cotizacion-perfiles")
LOTE = int(os.getenv("CONSUMIDOR_LOTE", "500"))
TTL_EVENTO_S = int(os.getenv("VISTA_TTL_EVENTO_S", str(7 * 24 * 3600)))
REGISTRAR_APLICADOS = os.getenv("VISTA_REGISTRAR_APLICADOS", "true").lower() == "true"
INSTANCIA = os.getenv("INSTANCIA", socket.gethostname())

# Degradacion controlada: cliente que aun no esta en la vista -> perfil conservador.
SCORE_POR_DEFECTO = float(os.getenv("SCORE_POR_DEFECTO", "30"))

_LUA_APLICAR = """
local perfil = KEYS[1]
local marca = KEYS[2]
if redis.call('EXISTS', marca) == 1 then
  redis.call('HINCRBY', 'vista:stats', 'duplicados', 1)
  return 'DUPLICADO'
end
local actual = tonumber(redis.call('HGET', perfil, 'version') or '0')
local nueva = tonumber(ARGV[1])
redis.call('SET', marca, '1', 'EX', tonumber(ARGV[7]))
if nueva <= actual then
  redis.call('HINCRBY', 'vista:stats', 'obsoletos', 1)
  return 'OBSOLETO'
end
redis.call('HSET', perfil, 'version', ARGV[1], 'score', ARGV[2], 'perfilId', ARGV[3],
           'eventoId', ARGV[4], 'ocurridoEn', ARGV[5], 'aplicadoEn', ARGV[6])
redis.call('HINCRBY', 'vista:stats', 'aplicados', 1)
return 'APLICADO'
"""

_redis = None


def redis_cliente():
    global _redis
    if _redis is None:
        import redis

        _redis = redis.Redis.from_url(
            REDIS_URL, socket_connect_timeout=0.2, socket_timeout=0.2, decode_responses=True
        )
    return _redis


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


# ---------- lectura (camino de la venta) ----------


def leer_perfil(cliente_id) -> dict | None:
    """Perfil desde la vista local. None si el cliente aun no esta (o Redis no responde)."""
    try:
        h = redis_cliente().hgetall(f"perfil:{cliente_id}")
    except Exception as e:
        log.warning("vista: Redis no responde (%s)", e.__class__.__name__)
        _contar("erroresLectura")
        return None
    if not h:
        return None
    return {"score": float(h["score"]), "perfilId": h.get("perfilId"), "version": int(h["version"])}


def _contar(nombre: str) -> None:
    try:
        redis_cliente().hincrby("vista:stats", nombre, 1)
    except Exception:
        pass


def contar_por_defecto() -> None:
    _contar("cotizacionesPorDefecto")


# ---------- consumidor ----------


class Consumidor:
    def __init__(self) -> None:
        self._detener = threading.Event()
        self.estado = "iniciando"
        self.ultimo_error: str | None = None
        self.particiones: list[int] = []

    def iniciar(self) -> None:
        threading.Thread(target=self._correr, name="consumidor-perfiles", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _crear(self):
        from confluent_kafka import Consumer

        def asignadas(_c, parts):
            self.particiones = sorted(p.partition for p in parts)
            log.info("evento=REBALANCEO asignadas=%s", self.particiones)

        def revocadas(_c, parts):
            log.info("evento=REBALANCEO revocadas=%s", sorted(p.partition for p in parts))
            self.particiones = []

        c = Consumer({
            "bootstrap.servers": KAFKA_BOOTSTRAP,
            "group.id": GRUPO,
            "client.id": INSTANCIA,
            "enable.auto.commit": False,  # el offset se confirma DESPUES de escribir en Redis
            "auto.offset.reset": "earliest",
            "session.timeout.ms": 10000,
            "heartbeat.interval.ms": 3000,
            # si Cotizacion arranca antes de que Perfilamiento cree el topico, lo ve en <= 5 s
            "topic.metadata.refresh.interval.ms": 5000,
        })
        c.subscribe([TOPICO_PERFILES], on_assign=asignadas, on_revoke=revocadas)
        return c

    def _correr(self) -> None:
        aplicar = None
        consumidor = None
        ultimo_lag = 0.0
        while not self._detener.is_set():
            try:
                if consumidor is None:
                    consumidor = self._crear()
                    aplicar = redis_cliente().register_script(_LUA_APLICAR)
                    self.estado = "consumiendo"
                    log.info("consumidor %s en grupo %s, topico %s", INSTANCIA, GRUPO, TOPICO_PERFILES)
                mensajes = consumidor.consume(num_messages=LOTE, timeout=1.0)
                validos = [m for m in mensajes if m.error() is None]
                for m in mensajes:
                    if m.error() is not None:
                        log.warning("kafka: %s", m.error())
                if validos:
                    self._aplicar_lote(aplicar, validos)
                    consumidor.commit(asynchronous=False)  # solo despues de escribir en Redis
                if time.monotonic() - ultimo_lag > 2:
                    self._publicar_lag(consumidor)
                    ultimo_lag = time.monotonic()
            except Exception as e:
                self.estado = "error"
                self.ultimo_error = f"{e.__class__.__name__}: {e}"
                log.warning("consumidor: %s (se reintenta en 1 s)", self.ultimo_error)
                try:
                    _contar("erroresConsumidor")
                except Exception:
                    pass
                if consumidor is not None:  # sin commit: el lote se relee (idempotente)
                    try:
                        consumidor.close()
                    except Exception:
                        pass
                    consumidor = None
                time.sleep(1)
        if consumidor is not None:
            consumidor.close()

    def _aplicar_lote(self, aplicar, mensajes) -> None:
        r = redis_cliente()
        pipe = r.pipeline(transaction=False)
        eventos = []
        for m in mensajes:
            ev = json.loads(m.value())
            eventos.append(ev)
            aplicar(
                keys=[f"perfil:{ev['clienteId']}", f"vista:evento:{ev['eventoId']}"],
                args=[ev["version"], ev["riesgo"]["score"], ev.get("perfilId", ""), ev["eventoId"],
                      ev["ocurridoEn"], ahora_iso(), TTL_EVENTO_S],
                client=pipe,
            )
        resultados = pipe.execute()  # lanza si Redis falla -> no hay commit del offset
        if REGISTRAR_APLICADOS:
            momento = ahora_iso()
            filas = [
                f"{ev['eventoId']},{ev['clienteId']},{ev['version']},{ev['ocurridoEn']},{momento},{res}"
                for ev, res in zip(eventos, resultados)
            ]
            r.rpush("vista:aplicados", *filas)

    def _publicar_lag(self, consumidor) -> None:
        from confluent_kafka import TopicPartition

        if not self.particiones:
            redis_cliente().set(f"vista:lag:{INSTANCIA}", 0, ex=10)
            return
        parts = [TopicPartition(TOPICO_PERFILES, p) for p in self.particiones]
        lag = 0
        for tp in consumidor.committed(parts, timeout=2):
            _bajo, alto = consumidor.get_watermark_offsets(tp, timeout=2, cached=False)
            confirmado = tp.offset if tp.offset >= 0 else _bajo
            lag += max(0, alto - confirmado)
        redis_cliente().set(f"vista:lag:{INSTANCIA}", lag, ex=10)


consumidor: Consumidor | None = None


def iniciar_consumidor() -> None:
    global consumidor
    if not VISTA_CONSUMIDOR_ENABLED or consumidor is not None:
        return
    consumidor = Consumidor()
    consumidor.iniciar()


def estado() -> dict:
    r = redis_cliente()
    lags = {}
    for k in r.scan_iter("vista:lag:*"):
        lags[k.split(":", 2)[2]] = int(r.get(k) or 0)
    perfiles = sum(1 for _ in r.scan_iter("perfil:*", count=5000))
    return {
        "modo": COTIZACION_MODO,
        "instancia": INSTANCIA,
        "consumidor": consumidor.estado if consumidor else "apagado",
        "particionesAsignadas": consumidor.particiones if consumidor else [],
        "ultimoError": consumidor.ultimo_error if consumidor else None,
        "stats": {k: int(v) for k, v in r.hgetall("vista:stats").items()},
        "lagPorInstancia": lags,
        "lagTotal": sum(lags.values()),
        "perfilesEnVista": perfiles,
        "registrosAplicados": r.llen("vista:aplicados"),
    }
