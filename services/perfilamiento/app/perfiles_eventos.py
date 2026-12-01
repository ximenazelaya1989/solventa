"""Publicacion de PerfilActualizado (Sprint 3 - EDA: EXP-014, EXP-015, EXP-016).

Perfilamiento es el UNICO dueño de los perfiles. Cada cambio de perfil se propaga
a Cotizacion por eventos, para que Cotizacion no tenga que llamar a Perfilamiento
(ni, por tanto, a Open Finance) en el camino de la venta.

Tactica: Outbox transaccional + relay (mismo patron que Consentimiento, HU3.2.3).

  1. Quien cambia un perfil (crear, recalcular, semilla) agrega en la MISMA
     transaccion una fila en outbox_eventos con el evento PerfilActualizado
     (registrar_evento). Si el commit falla, no queda ni perfil ni evento.
  2. Un relay (hilo de fondo) lee filas pendientes en lotes con
     FOR UPDATE SKIP LOCKED (varias replicas no publican la misma fila),
     publica en Kafka con clave = clienteId (orden por cliente) y productor
     idempotente con acks=all, y SOLO tras el acuse llena publicado_en.
  3. Si Kafka no confirma, la transaccion del lote se revierte y se reintenta:
     entrega at-least-once. El consumidor de Cotizacion es idempotente
     (eventoId) y descarta versiones viejas (version).

Solo corre con PERFILES_EVENTOS_ENABLED=true. Apagado, nada de esto se ejecuta.
"""
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Index, String, Uuid, func, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

log = logging.getLogger("perfilamiento.perfiles_eventos")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

PERFILES_EVENTOS_ENABLED = os.getenv("PERFILES_EVENTOS_ENABLED", "false").lower() == "true"
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19094")
TOPICO_PERFILES = os.getenv("KAFKA_TOPICO_PERFILES", "perfilamiento.perfiles")
PARTICIONES = int(os.getenv("KAFKA_PERFILES_PARTICIONES", "12"))
REPLICAS = int(os.getenv("KAFKA_PERFILES_REPLICAS", "1"))  # 3 en AWS
MIN_ISR = os.getenv("KAFKA_PERFILES_MIN_ISR", "1")  # 2 en AWS
RELAY_LOTE = int(os.getenv("RELAY_LOTE", "500"))
RELAY_ESPERA_S = float(os.getenv("RELAY_ESPERA_S", "0.05"))

TIPO = "PerfilActualizado"
MOTIVOS = {"CALCULO", "ACTUALIZACION", "RECALCULO_MASIVO", "SEMILLA"}


class BaseEventos(DeclarativeBase):
    pass


class OutboxEvento(BaseEventos):
    __tablename__ = "outbox_eventos"
    __table_args__ = (
        Index("ix_outbox_pendientes", "creado_en", postgresql_where=text("publicado_en IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)  # = eventoId
    tipo: Mapped[str] = mapped_column(String(60))
    clave: Mapped[str] = mapped_column(String(60))  # clienteId (clave de particion)
    payload: Mapped[dict] = mapped_column(JSON)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    publicado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def ahora() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def payload_evento(evento_id: uuid.UUID, perfil, motivo: str, ocurrido: datetime) -> dict:
    """Evento delgado: sin datos personales en claro, solo ids y datos de riesgo."""
    return {
        "eventoId": str(evento_id),
        "tipo": TIPO,
        "version": int(perfil.version),  # version del PERFIL: el consumidor descarta las viejas
        "ocurridoEn": iso(ocurrido),
        "clienteId": str(perfil.cliente_id),
        "perfilId": str(perfil.id),
        "motivo": motivo,
        "riesgo": {"score": float(perfil.score)},
    }


def fila_outbox(perfil, motivo: str) -> dict:
    """Fila lista para insertar (sirve para add() o para insert masivo)."""
    evento_id = uuid.uuid4()
    momento = ahora()
    return {
        "id": evento_id,
        "tipo": TIPO,
        "clave": str(perfil.cliente_id),
        "payload": payload_evento(evento_id, perfil, motivo, momento),
        "creado_en": momento,
    }


def registrar_evento(db: Session, perfil, motivo: str) -> None:
    """Agrega PerfilActualizado al outbox dentro de la transaccion abierta (no hace commit)."""
    if not PERFILES_EVENTOS_ENABLED:
        return
    db.flush()  # asegura perfil.id y version
    db.add(OutboxEvento(**fila_outbox(perfil, motivo)))


def crear_tablas(engine) -> None:
    BaseEventos.metadata.create_all(engine)


# ---------- Relay outbox -> Kafka ----------


class Relay:
    def __init__(self, session_factory):
        self._sesiones = session_factory
        self._detener = threading.Event()
        self.publicados = 0
        self.errores = 0
        self.ultimo_error: str | None = None
        self._producer = None

    def _crear_topico(self) -> None:
        from confluent_kafka.admin import AdminClient, NewTopic

        admin = AdminClient({"bootstrap.servers": KAFKA_BOOTSTRAP})
        topico = NewTopic(
            TOPICO_PERFILES,
            num_partitions=PARTICIONES,
            replication_factor=REPLICAS,
            config={"min.insync.replicas": MIN_ISR},
        )
        for nombre, f in admin.create_topics([topico]).items():
            try:
                f.result(timeout=15)
                log.info("topico creado %s (%d particiones, RF %d)", nombre, PARTICIONES, REPLICAS)
            except Exception as e:
                if "TOPIC_ALREADY_EXISTS" not in str(e):
                    raise

    def _crear_producer(self):
        from confluent_kafka import Producer

        return Producer({
            "bootstrap.servers": KAFKA_BOOTSTRAP,
            "acks": "all",
            "enable.idempotence": True,
            "linger.ms": 5,
            "message.timeout.ms": 15000,
        })

    def iniciar(self) -> None:
        threading.Thread(target=self._correr, name="relay-perfiles", daemon=True).start()

    def _correr(self) -> None:
        while not self._detener.is_set():
            try:
                if self._producer is None:
                    self._crear_topico()
                    self._producer = self._crear_producer()
                    log.info("relay conectado a %s, topico %s", KAFKA_BOOTSTRAP, TOPICO_PERFILES)
                if self.publicar_lote() == 0:
                    time.sleep(RELAY_ESPERA_S)
            except Exception as e:
                self.errores += 1
                self.ultimo_error = f"{e.__class__.__name__}: {e}"
                log.warning("relay: %s (se reintenta en 1 s)", self.ultimo_error)
                time.sleep(1)

    def publicar_lote(self) -> int:
        O = OutboxEvento
        with self._sesiones() as db, db.begin():
            filas = list(db.scalars(
                select(O).where(O.publicado_en.is_(None)).order_by(O.creado_en)
                .limit(RELAY_LOTE).with_for_update(skip_locked=True)
            ))
            if not filas:
                return 0
            fallos: list[str] = []

            def _acuse(err, _msg):
                if err is not None:
                    fallos.append(str(err))

            for f in filas:
                self._producer.produce(
                    TOPICO_PERFILES,
                    key=f.clave.encode(),
                    value=json.dumps(f.payload).encode(),
                    headers={"tipo": f.tipo, "eventoId": str(f.id)},
                    on_delivery=_acuse,
                )
            pendientes = self._producer.flush(20)
            if pendientes or fallos:
                # db.begin() revierte: las filas quedan pendientes y se reintentan.
                raise RuntimeError(f"Kafka no confirmo el lote ({pendientes} pendientes, {len(fallos)} fallos)")
            momento = ahora()
            for f in filas:
                f.publicado_en = momento
        self.publicados += len(filas)
        return len(filas)


relay: Relay | None = None


def iniciar_relay(session_factory) -> None:
    global relay
    if not PERFILES_EVENTOS_ENABLED or relay is not None:
        return
    relay = Relay(session_factory)
    relay.iniciar()
