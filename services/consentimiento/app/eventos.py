"""Publicacion de eventos de consentimiento (Sprint 3 - EDA, HU3.2.3).

Tactica: Outbox transaccional + relay.

  1. otorgar / revocar guardan el cambio de estado, el audit_log y una fila en
     outbox_eventos en la MISMA transaccion (ver main.py). Si la transaccion se
     confirma, el evento existe; si falla, no existe nada. No puede quedar una
     revocacion confirmada sin su evento.
  2. Un relay (hilo de fondo) lee el outbox en lotes con FOR UPDATE SKIP LOCKED,
     publica en Kafka con clave = clienteId (todos los eventos de un cliente van a
     la misma particion y llegan en orden) y espera el acuse (acks=all) antes de
     marcar las filas como publicadas.
  3. Si Kafka no confirma, la transaccion del lote se revierte y las filas se
     reintentan en la siguiente vuelta. Eso puede duplicar eventos (entrega
     at-least-once): el consumidor de Perfilamiento es idempotente por eventoId.

Todo esto solo corre con EVENTOS_ENABLED=true. Apagado, Consentimiento se
comporta como en EXP-007 (solo REST).
"""
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone

log = logging.getLogger("consentimiento.eventos")

EVENTOS_ENABLED = os.getenv("EVENTOS_ENABLED", "false").lower() == "true"
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19094")
KAFKA_TOPICO = os.getenv("KAFKA_TOPICO", "consentimiento.eventos")
KAFKA_PARTICIONES = int(os.getenv("KAFKA_PARTICIONES", "6"))
KAFKA_REPLICAS = int(os.getenv("KAFKA_REPLICAS", "1"))
RELAY_LOTE = int(os.getenv("RELAY_LOTE", "500"))
RELAY_ESPERA_S = float(os.getenv("RELAY_ESPERA_S", "0.05"))

TIPO_OTORGADO = "ConsentimientoOtorgado"
TIPO_REVOCADO = "ConsentimientoRevocado"
VERSION_ESQUEMA = 1

# Ids deterministas para el experimento: los scripts calculan los mismos ids
# sin tener que descargarlos (uuid5 de "<corrida>:cliente:<i>").
NAMESPACE_EXPERIMENTO = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def payload_evento(evento_id: uuid.UUID, tipo: str, c, efectivo_desde: datetime) -> dict:
    """Evento delgado: sin PII, solo ids y lo necesario para aplicar el cambio."""
    return {
        "eventoId": str(evento_id),
        "tipo": tipo,
        "version": VERSION_ESQUEMA,
        "clienteId": str(c.cliente_id),
        "consentimientoId": str(c.id),
        "fuente": c.fuente,
        "alcance": c.alcance,
        "efectivoDesde": iso(efectivo_desde),
        "ocurridoEn": iso(datetime.now(timezone.utc)),
    }


# ---------- Relay outbox -> Kafka ----------


class Relay:
    def __init__(self, session_factory, modelo_outbox):
        self._sesiones = session_factory
        self._Outbox = modelo_outbox
        self._detener = threading.Event()
        self._hilo: threading.Thread | None = None
        self.publicados = 0
        self.errores = 0
        self.ultimo_error: str | None = None
        self._producer = None

    # -- Kafka --
    def _crear_topico(self) -> None:
        from confluent_kafka.admin import AdminClient, NewTopic

        admin = AdminClient({"bootstrap.servers": KAFKA_BOOTSTRAP})
        futuros = admin.create_topics(
            [NewTopic(KAFKA_TOPICO, num_partitions=KAFKA_PARTICIONES, replication_factor=KAFKA_REPLICAS)]
        )
        for topico, f in futuros.items():
            try:
                f.result(timeout=15)
                log.info("topico creado %s (%d particiones)", topico, KAFKA_PARTICIONES)
            except Exception as e:  # ya existe -> no pasa nada
                if "TOPIC_ALREADY_EXISTS" not in str(e):
                    raise

    def _crear_producer(self):
        from confluent_kafka import Producer

        return Producer(
            {
                "bootstrap.servers": KAFKA_BOOTSTRAP,
                "acks": "all",
                "enable.idempotence": True,  # sin duplicados por reintentos internos del cliente
                "linger.ms": 5,
                "message.timeout.ms": 10000,
            }
        )

    # -- ciclo --
    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._correr, name="relay-outbox", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._detener.set()

    def _correr(self) -> None:
        while not self._detener.is_set():
            try:
                if self._producer is None:
                    self._crear_topico()
                    self._producer = self._crear_producer()
                    log.info("relay conectado a %s, topico %s", KAFKA_BOOTSTRAP, KAFKA_TOPICO)
                if self.publicar_lote() == 0:
                    time.sleep(RELAY_ESPERA_S)
            except Exception as e:
                self.errores += 1
                self.ultimo_error = f"{e.__class__.__name__}: {e}"
                log.warning("relay: %s (se reintenta en 1 s)", self.ultimo_error)
                time.sleep(1)

    def publicar_lote(self) -> int:
        """Publica un lote del outbox. Devuelve cuantos eventos publico."""
        from sqlalchemy import select

        O = self._Outbox
        with self._sesiones() as db, db.begin():
            filas = list(
                db.scalars(
                    select(O)
                    .where(O.publicado_en.is_(None))
                    .order_by(O.creado_en)
                    .limit(RELAY_LOTE)
                    .with_for_update(skip_locked=True)
                )
            )
            if not filas:
                return 0
            fallos: list[str] = []

            def _acuse(err, _msg):
                if err is not None:
                    fallos.append(str(err))

            for f in filas:
                self._producer.produce(
                    KAFKA_TOPICO,
                    key=f.clave.encode(),
                    value=json.dumps(f.payload).encode(),
                    headers={"tipo": f.tipo, "eventoId": str(f.id)},
                    on_delivery=_acuse,
                )
            pendientes = self._producer.flush(15)
            if pendientes or fallos:
                # Al lanzar, db.begin() revierte: las filas siguen sin publicar y se reintentan.
                raise RuntimeError(f"Kafka no confirmo el lote ({pendientes} pendientes, {len(fallos)} fallos)")
            momento = datetime.now(timezone.utc)
            for f in filas:
                f.publicado_en = momento
        self.publicados += len(filas)
        return len(filas)


relay: Relay | None = None


def iniciar_relay(session_factory, modelo_outbox) -> None:
    global relay
    if not EVENTOS_ENABLED or relay is not None:
        return
    relay = Relay(session_factory, modelo_outbox)
    relay.iniciar()
