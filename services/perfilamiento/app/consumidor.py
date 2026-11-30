"""Worker consumidor de eventos de consentimiento (Sprint 3 - EDA, HU3.2.3).

Corre como proceso aparte de la API:   python -m app.consumidor

Por cada lote leido de Kafka:
  1. En UNA transaccion y en bloque: registra los eventoId en eventos_aplicados (los que
     ya estaban son duplicados y se saltan) y actualiza consentimientos_proyeccion solo si
     el evento es mas nuevo que lo que hay (version = efectivoDesde).
  2. Despues del commit en la BD, confirma el offset en Kafka (commit manual,
     sincrono). Si el worker muere entre 1 y 2, al volver relee esos eventos y la
     idempotencia evita aplicarlos dos veces (at-least-once + idempotente).
Cada LATIDO_S deja latido y lag en estado_consumidor; la API los usa para fallar
cerrado si la proyeccion puede estar desactualizada.
"""
import json
import logging
import os
import signal
import socket
import time
import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .eventos import (
    GRUPO_CONSUMIDOR,
    TIPO_OTORGADO,
    TIPO_REVOCADO,
    ConsentimientoProyeccion,
    EstadoConsumidor,
    EventoAplicado,
    SesionEventos,
    ahora,
    crear_tablas,
)

log = logging.getLogger("perfilamiento.consumidor")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19094")
KAFKA_TOPICO = os.getenv("KAFKA_TOPICO", "consentimiento.eventos")
LOTE = int(os.getenv("CONSUMIDOR_LOTE", "500"))
ESPERA_S = float(os.getenv("CONSUMIDOR_ESPERA_S", "0.2"))
LATIDO_S = float(os.getenv("LATIDO_S", "0.5"))
INSTANCIA = os.getenv("HOSTNAME", socket.gethostname())

_detener = False


def _al_terminar(*_):
    global _detener
    _detener = True


def aplicar_lote(db, mensajes) -> dict:
    """Aplica un lote de mensajes en la transaccion abierta con 2-4 sentencias SQL. No hace commit.

    1. Registra todos los eventoId en eventos_aplicados (ON CONFLICT DO NOTHING): los que ya
       estaban son duplicados y no se vuelven a aplicar (idempotencia).
    2. Por cliente se queda con el evento mas nuevo del lote y hace un upsert en la proyeccion
       que solo gana si es mas nuevo que lo guardado (version = efectivoDesde).
    3. Un evento mas viejo que lo que la proyeccion ya tenia antes del lote queda marcado como
       obsoleto (llego tarde y no cambia nada).
    Aplicar el lote en bloque mantiene cada vuelta del worker en milisegundos, asi el latido
    no se atrasa aunque llegue una rafaga.
    """
    cuenta = {"aplicados": 0, "duplicados": 0, "obsoletos": 0, "invalidos": 0}
    momento = ahora()
    eventos: dict[uuid.UUID, dict] = {}
    for m in mensajes:
        try:
            ev = json.loads(m.value())
            evento_id = uuid.UUID(ev["eventoId"])
            tipo = ev["tipo"]
            if tipo not in (TIPO_OTORGADO, TIPO_REVOCADO):
                raise ValueError(f"tipo desconocido {tipo}")
            fila = {
                "evento_id": evento_id, "tipo": tipo, "cliente_id": uuid.UUID(ev["clienteId"]),
                "efectivo_desde": datetime.fromisoformat(ev["efectivoDesde"].replace("Z", "+00:00")),
                "aplicado_en": momento, "particion": m.partition(), "offset": m.offset(), "obsoleto": False,
            }
        except (ValueError, KeyError, TypeError) as e:
            cuenta["invalidos"] += 1
            log.error("evento invalido particion=%s offset=%s: %s", m.partition(), m.offset(), e)
            continue  # en un sistema real iria a una DLQ
        if evento_id in eventos:  # repetido dentro del mismo lote
            cuenta["duplicados"] += 1
            continue
        eventos[evento_id] = fila
    if not eventos:
        return cuenta

    nuevos_ids = set(
        db.scalars(
            pg_insert(EventoAplicado)
            .values(list(eventos.values()))
            .on_conflict_do_nothing(index_elements=["evento_id"])
            .returning(EventoAplicado.evento_id)
        )
    )
    cuenta["duplicados"] += len(eventos) - len(nuevos_ids)
    nuevos = [e for e in eventos.values() if e["evento_id"] in nuevos_ids]
    if not nuevos:
        return cuenta

    P = ConsentimientoProyeccion
    clientes = {e["cliente_id"] for e in nuevos}
    previas = dict(db.execute(select(P.cliente_id, P.version).where(P.cliente_id.in_(clientes))).all())
    ganador: dict[uuid.UUID, dict] = {}
    for e in nuevos:
        g = ganador.get(e["cliente_id"])
        if g is None or e["efectivo_desde"] > g["efectivo_desde"]:
            ganador[e["cliente_id"]] = e
    stmt = pg_insert(P).values([
        {"cliente_id": c, "vigente": e["tipo"] == TIPO_OTORGADO, "version": e["efectivo_desde"],
         "evento_id": e["evento_id"], "actualizado_en": momento}
        for c, e in ganador.items()
    ])
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=["cliente_id"],
            set_={"vigente": stmt.excluded.vigente, "version": stmt.excluded.version,
                  "evento_id": stmt.excluded.evento_id, "actualizado_en": stmt.excluded.actualizado_en},
            where=P.version < stmt.excluded.version,  # solo si el evento es mas nuevo
        )
    )
    obsoletos = [
        e["evento_id"] for e in nuevos
        if e["cliente_id"] in previas and e["efectivo_desde"] <= previas[e["cliente_id"]]
    ]
    if obsoletos:
        db.execute(update(EventoAplicado).where(EventoAplicado.evento_id.in_(obsoletos)).values(obsoleto=True))
    cuenta["obsoletos"] = len(obsoletos)
    cuenta["aplicados"] = len(nuevos) - len(obsoletos)
    return cuenta


def calcular_lag(consumer, posiciones: dict) -> int | None:
    """Lag = eventos que ya estan en Kafka y el worker todavia no aplica.

    Usa los offsets que el cliente ya tiene en memoria (cached=True: el limite alto se
    actualiza con cada respuesta de lectura, al menos cada fetch.wait.max.ms = 500 ms), en
    vez de preguntarle a Kafka por la red: esa pregunta queda en cola detras de la lectura
    en espera y, con 6 particiones, retrasaba el latido ~3 s aunque no hubiera trabajo.
    Devuelve None si todavia no se puede saber (recien arrancado o sin lecturas): en ese
    caso no se reporta latido y la API sigue en falla cerrada, que es lo seguro.
    """
    asignadas = consumer.assignment()
    if not asignadas:
        return None
    faltan = [tp for tp in asignadas if tp.partition not in posiciones]
    if faltan:  # una sola vez por asignacion: donde quedo el grupo (offset confirmado)
        for tp in consumer.committed(faltan, timeout=10):
            if tp.offset >= 0:
                posiciones[tp.partition] = tp.offset
            else:  # el grupo nunca confirmo esta particion: empieza desde el inicio del log
                bajo, _ = consumer.get_watermark_offsets(tp, cached=True)
                if bajo < 0:
                    return None
                posiciones[tp.partition] = bajo
    lag = 0
    for tp in asignadas:
        _, alto = consumer.get_watermark_offsets(tp, cached=True)
        if alto < 0:
            return None
        lag += max(0, alto - posiciones[tp.partition])
    return lag


def reportar_latido(lag: int, cuenta: dict) -> None:
    E = EstadoConsumidor
    with SesionEventos() as db:
        db.execute(
            pg_insert(E)
            .values(grupo=GRUPO_CONSUMIDOR, latido=ahora(), lag=lag, aplicados=cuenta["aplicados"],
                    duplicados=cuenta["duplicados"], obsoletos=cuenta["obsoletos"], instancia=INSTANCIA)
            .on_conflict_do_update(
                index_elements=["grupo"],
                set_={"latido": ahora(), "lag": lag, "instancia": INSTANCIA,
                      "aplicados": E.aplicados + cuenta["aplicados"],
                      "duplicados": E.duplicados + cuenta["duplicados"],
                      "obsoletos": E.obsoletos + cuenta["obsoletos"]},
            )
        )
        db.commit()


def main() -> None:
    from confluent_kafka import Consumer

    signal.signal(signal.SIGTERM, _al_terminar)
    signal.signal(signal.SIGINT, _al_terminar)
    for intento in range(30):
        try:
            crear_tablas()
            break
        except Exception:
            if intento == 29:
                raise
            time.sleep(2)

    consumer = Consumer(
        {
            "bootstrap.servers": KAFKA_BOOTSTRAP,
            "group.id": GRUPO_CONSUMIDOR,
            "enable.auto.commit": False,  # el offset se confirma solo despues de aplicar en la BD
            "auto.offset.reset": "earliest",
            "client.id": f"perfilamiento-{INSTANCIA}",
        }
    )
    posiciones: dict[int, int] = {}  # particion -> siguiente offset que falta aplicar
    consumer.subscribe([KAFKA_TOPICO], on_revoke=lambda _c, _p: posiciones.clear())
    log.info("consumidor %s escuchando %s en %s", GRUPO_CONSUMIDOR, KAFKA_TOPICO, KAFKA_BOOTSTRAP)

    acumulado = {"aplicados": 0, "duplicados": 0, "obsoletos": 0}
    ultimo_latido = 0.0
    try:
        while not _detener:
            mensajes = [m for m in consumer.consume(num_messages=LOTE, timeout=ESPERA_S) if not m.error()]
            if mensajes:
                with SesionEventos() as db, db.begin():
                    cuenta = aplicar_lote(db, mensajes)
                consumer.commit(asynchronous=False)
                for m in mensajes:
                    posiciones[m.partition()] = max(posiciones.get(m.partition(), 0), m.offset() + 1)
                for k in acumulado:
                    acumulado[k] += cuenta[k]
                log.info("lote=%d aplicados=%d duplicados=%d obsoletos=%d invalidos=%d",
                         len(mensajes), cuenta["aplicados"], cuenta["duplicados"], cuenta["obsoletos"], cuenta["invalidos"])
            if time.monotonic() - ultimo_latido >= LATIDO_S:
                try:
                    lag = calcular_lag(consumer, posiciones)
                    if lag is not None:  # lag desconocido: sin latido (la API sigue cerrada)
                        reportar_latido(lag, acumulado)
                        acumulado = {k: 0 for k in acumulado}
                    ultimo_latido = time.monotonic()
                except Exception as e:  # sin latido, la API falla cerrada sola: eso es lo seguro
                    log.warning("no se pudo reportar latido: %s", e)
    finally:
        consumer.close()
        log.info("consumidor detenido")


if __name__ == "__main__":
    main()
