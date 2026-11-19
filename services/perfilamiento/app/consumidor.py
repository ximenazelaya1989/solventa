"""Worker consumidor de eventos de consentimiento (Sprint 3 - EDA, HU3.2.3).

Corre como proceso aparte de la API:   python -m app.consumidor

Por cada lote leido de Kafka:
  1. En UNA transaccion: registra cada eventoId en eventos_aplicados (si ya estaba,
     es un duplicado y se salta) y actualiza consentimientos_proyeccion solo si el
     evento es mas nuevo que lo que hay (version = efectivoDesde).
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

from sqlalchemy import update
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
    """Aplica un lote de mensajes en la transaccion abierta. No hace commit."""
    cuenta = {"aplicados": 0, "duplicados": 0, "obsoletos": 0, "invalidos": 0}
    momento = ahora()
    for m in mensajes:
        try:
            ev = json.loads(m.value())
            evento_id = uuid.UUID(ev["eventoId"])
            cliente_id = uuid.UUID(ev["clienteId"])
            tipo = ev["tipo"]
            efectivo = datetime.fromisoformat(ev["efectivoDesde"])
            if tipo not in (TIPO_OTORGADO, TIPO_REVOCADO):
                raise ValueError(f"tipo desconocido {tipo}")
        except (ValueError, KeyError, TypeError) as e:
            cuenta["invalidos"] += 1
            log.error("evento invalido particion=%s offset=%s: %s", m.partition(), m.offset(), e)
            continue  # en un sistema real iria a una DLQ
        nuevo = db.execute(
            pg_insert(EventoAplicado)
            .values(
                evento_id=evento_id, tipo=tipo, cliente_id=cliente_id, efectivo_desde=efectivo,
                aplicado_en=momento, particion=m.partition(), offset=m.offset(), obsoleto=False,
            )
            .on_conflict_do_nothing(index_elements=["evento_id"])
            .returning(EventoAplicado.evento_id)
        ).first()
        if nuevo is None:
            cuenta["duplicados"] += 1
            continue
        P = ConsentimientoProyeccion
        cambio = db.execute(
            pg_insert(P)
            .values(cliente_id=cliente_id, vigente=(tipo == TIPO_OTORGADO), version=efectivo,
                    evento_id=evento_id, actualizado_en=momento)
            .on_conflict_do_update(
                index_elements=["cliente_id"],
                set_={"vigente": (tipo == TIPO_OTORGADO), "version": efectivo,
                      "evento_id": evento_id, "actualizado_en": momento},
                where=P.version < efectivo,  # solo si el evento es mas nuevo
            )
            .returning(P.cliente_id)
        ).first()
        if cambio is None:
            cuenta["obsoletos"] += 1
            db.execute(update(EventoAplicado).where(EventoAplicado.evento_id == evento_id).values(obsoleto=True))
        else:
            cuenta["aplicados"] += 1
    return cuenta


def calcular_lag(consumer) -> int:
    asignadas = consumer.assignment()
    if not asignadas:
        return 0
    lag = 0
    posiciones = consumer.position(asignadas)
    for tp in posiciones:
        bajo, alto = consumer.get_watermark_offsets(tp, timeout=2)
        pos = tp.offset if tp.offset >= 0 else bajo
        lag += max(0, alto - pos)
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
    consumer.subscribe([KAFKA_TOPICO])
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
                for k in acumulado:
                    acumulado[k] += cuenta[k]
                log.info("lote=%d aplicados=%d duplicados=%d obsoletos=%d invalidos=%d",
                         len(mensajes), cuenta["aplicados"], cuenta["duplicados"], cuenta["obsoletos"], cuenta["invalidos"])
            if time.monotonic() - ultimo_latido >= LATIDO_S:
                try:
                    reportar_latido(calcular_lag(consumer), acumulado)
                    acumulado = {k: 0 for k in acumulado}
                    ultimo_latido = time.monotonic()
                except Exception as e:  # sin latido, la API falla cerrada sola: eso es lo seguro
                    log.warning("no se pudo reportar latido: %s", e)
    finally:
        consumer.close()
        log.info("consumidor detenido")


if __name__ == "__main__":
    main()
