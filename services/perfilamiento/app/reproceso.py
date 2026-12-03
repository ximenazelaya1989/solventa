"""Worker de reprocesamiento masivo de perfiles (EXP-015, H4.3.1 - Genesis).

Archivo NUEVO: no modifica los modulos compartidos (perfiles_eventos.py ni main.py);
solo los reutiliza. Se ejecuta como otro proceso con la misma imagen de Perfilamiento:

    python -m app.reproceso

Tacticas:
  - Consumidores competidores con particionamiento: cada tarea es un consumidor del
    grupo REPROCESO_GRUPO sobre el topico perfilamiento.reproceso (12 particiones,
    clave = clienteId). Kafka reparte las particiones entre las tareas que esten vivas,
    asi que agregar tareas (autoescalado por lag) agrega paralelismo sin coordinacion.
  - Aislamiento de recursos: este proceso NO atiende HTTP; corre en su propio servicio
    de ECS, separado de la API en linea de Perfilamiento y de Cotizacion.
  - Outbox transaccional (codigo compartido, ADR-02/ADR-04): por cada lote de ordenes,
    en UNA transaccion se recalculan los perfiles (version + 1) y se insertan sus
    PerfilActualizado (motivo = RECALCULO_MASIVO) en outbox_eventos. El relay
    compartido (perfiles_eventos.Relay) los publica en perfilamiento.perfiles; cada
    tarea corre su propio relay (FOR UPDATE SKIP LOCKED evita publicar dos veces).
  - El offset de Kafka se confirma DESPUES del commit en la BD: si la tarea muere a
    mitad de lote, otra relee las ordenes (at-least-once). Cotizacion descarta
    versiones viejas y eventos repetidos (consumidor idempotente compartido).

Orden de trabajo (valor JSON en perfilamiento.reproceso):
    {"ordenId": "uuid", "corrida": "r1", "clienteId": "uuid", "fuente": "open-data-v2"}

Variables: DATABASE_URL, KAFKA_BOOTSTRAP, KAFKA_TOPICO_REPROCESO, REPROCESO_GRUPO,
REPROCESO_LOTE, PERFILES_EVENTOS_ENABLED=true (relay), KAFKA_TOPICO_PERFILES.
"""
import json
import logging
import os
import signal
import socket
import threading
import time

from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import sessionmaker

from . import perfiles_eventos

log = logging.getLogger("perfilamiento.reproceso")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/perfilamiento_db"
)
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19094")
TOPICO_REPROCESO = os.getenv("KAFKA_TOPICO_REPROCESO", "perfilamiento.reproceso")
GRUPO = os.getenv("REPROCESO_GRUPO", "perfilamiento-reproceso")
LOTE = int(os.getenv("REPROCESO_LOTE", "1000"))
INSTANCIA = os.getenv("INSTANCIA", socket.gethostname())
MOTIVO = "RECALCULO_MASIVO"

engine = create_engine(
    DATABASE_URL, pool_pre_ping=True, pool_size=int(os.getenv("DB_POOL_MAX", "4"))
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

# Recalculo con la "nueva fuente de Open Data": ajuste deterministico por cliente y
# fuente (sin llamadas externas: el experimento mide la arquitectura, no el modelo).
# Una sola sentencia por lote; version + 1 para que Cotizacion acepte el evento.
_SQL_RECALCULO = text("""
    UPDATE perfiles_riesgo p
       SET score = round(LEAST(100, GREATEST(0,
                     p.score * 0.8 + (abs(hashtext(p.cliente_id::text || :fuente)) % 21)
                   ))::numeric, 2)::float,
           version = p.version + 1
     WHERE p.cliente_id = ANY(CAST(:ids AS uuid[]))
 RETURNING p.id, p.cliente_id, p.score, p.version
""")


class Metricas:
    def __init__(self) -> None:
        self.ordenes = 0
        self.recalculados = 0
        self.sin_perfil = 0
        self.lotes = 0
        self.errores = 0
        self.inicio = time.monotonic()


metricas = Metricas()


def procesar_lote(ordenes: list[dict]) -> int:
    """Recalcula los perfiles del lote y deja sus eventos en el outbox (UNA transaccion)."""
    ids = sorted({o["clienteId"] for o in ordenes})  # orden fijo: evita interbloqueos
    fuente = ordenes[0].get("fuente", "open-data-v2")
    with SessionLocal() as db, db.begin():
        filas = db.execute(_SQL_RECALCULO, {"ids": ids, "fuente": fuente}).all()
        if filas:
            db.execute(
                pg_insert(perfiles_eventos.OutboxEvento),
                [perfiles_eventos.fila_outbox(f, MOTIVO) for f in filas],
            )
    metricas.sin_perfil += len(ids) - len(filas)
    return len(filas)


def esperar_tablas() -> None:
    """La API de Perfilamiento crea perfiles_riesgo y outbox_eventos al arrancar."""
    for intento in range(60):
        try:
            with engine.connect() as con:
                con.execute(text("SELECT 1 FROM perfiles_riesgo LIMIT 1"))
                con.execute(text("SELECT 1 FROM outbox_eventos LIMIT 1"))
            return
        except Exception as e:
            log.info("esperando tablas de Perfilamiento (%s)", e.__class__.__name__)
            time.sleep(5)
    raise RuntimeError("perfiles_riesgo/outbox_eventos no existen")


def crear_consumidor():
    from confluent_kafka import Consumer

    def asignadas(_c, parts):
        log.info("evento=REBALANCEO instancia=%s asignadas=%s", INSTANCIA, sorted(p.partition for p in parts))

    def revocadas(_c, parts):
        log.info("evento=REBALANCEO instancia=%s revocadas=%s", INSTANCIA, sorted(p.partition for p in parts))

    c = Consumer({
        "bootstrap.servers": KAFKA_BOOTSTRAP,
        "group.id": GRUPO,
        "client.id": INSTANCIA,
        "enable.auto.commit": False,  # el offset se confirma DESPUES del commit en la BD
        "auto.offset.reset": "earliest",
        "session.timeout.ms": 15000,
        "heartbeat.interval.ms": 3000,
        "max.poll.interval.ms": 300000,
        "fetch.min.bytes": 65536,
        "fetch.wait.max.ms": 200,
        "topic.metadata.refresh.interval.ms": 5000,
    })
    c.subscribe([TOPICO_REPROCESO], on_assign=asignadas, on_revoke=revocadas)
    return c


def reportar() -> None:
    ultimo = 0
    while True:
        time.sleep(10)
        hechos = metricas.recalculados
        r = perfiles_eventos.relay
        log.info(
            "metricas instancia=%s recalculados=%d ritmo=%.0f/s ordenes=%d sinPerfil=%d lotes=%d "
            "errores=%d relayPublicados=%d relayErrores=%d",
            INSTANCIA, hechos, (hechos - ultimo) / 10, metricas.ordenes, metricas.sin_perfil,
            metricas.lotes, metricas.errores, r.publicados if r else 0, r.errores if r else 0,
        )
        ultimo = hechos


def main() -> None:
    detener = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: detener.set())  # ECS al reducir tareas
    signal.signal(signal.SIGINT, lambda *_: detener.set())

    esperar_tablas()
    # El relay compartido publica lo que este worker deja en el outbox.
    perfiles_eventos.iniciar_relay(SessionLocal)
    threading.Thread(target=reportar, name="metricas", daemon=True).start()
    log.info("worker %s: grupo %s, topico %s, lote %d", INSTANCIA, GRUPO, TOPICO_REPROCESO, LOTE)

    consumidor = None
    while not detener.is_set():
        try:
            if consumidor is None:
                consumidor = crear_consumidor()
            mensajes = consumidor.consume(num_messages=LOTE, timeout=1.0)
            ordenes = []
            for m in mensajes:
                if m.error() is not None:
                    log.warning("kafka: %s", m.error())
                    continue
                ordenes.append(json.loads(m.value()))
            if not ordenes:
                continue
            metricas.recalculados += procesar_lote(ordenes)
            consumidor.commit(asynchronous=False)  # solo despues del commit en la BD
            metricas.ordenes += len(ordenes)
            metricas.lotes += 1
        except Exception as e:
            metricas.errores += 1
            log.warning("worker: %s: %s (se reintenta en 1 s)", e.__class__.__name__, e)
            if consumidor is not None:  # sin commit: las ordenes se releen
                try:
                    consumidor.close()
                except Exception:
                    pass
                consumidor = None
            time.sleep(1)
    if consumidor is not None:
        consumidor.close()  # deja las particiones para las demas tareas
    # da tiempo al relay de publicar lo que quedo en el outbox de este lote
    time.sleep(2)
    log.info("worker %s detenido (recalculados=%d)", INSTANCIA, metricas.recalculados)


if __name__ == "__main__":
    main()
