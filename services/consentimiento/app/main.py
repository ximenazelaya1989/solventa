"""Microservicio de Consentimiento Open Finance (FastAPI).

Es el unico dueño del estado del consentimiento (database per service).

EXP-007 (revocacion efectiva, HU3.2.1) agrega:
  - otorgar, revocar y consultar el consentimiento vigente;
  - audit_log de otorgamientos, revocaciones y accesos negados. El cambio de
    estado y su registro de auditoria se guardan en la MISMA transaccion, asi
    que no puede quedar una revocacion sin registro;
  - JWT + RBAC en todos los endpoints de negocio (ver seguridad.py).

Sprint 3 - EDA (HU3.2.3, revocacion masiva propagada por eventos) agrega:
  - outbox_eventos: otorgar y revocar escriben su evento (ConsentimientoOtorgado /
    ConsentimientoRevocado) en la MISMA transaccion que el cambio de estado;
  - un relay que publica el outbox en Kafka (ver eventos.py);
  - endpoints /admin/* para sembrar datos del experimento (EXPERIMENTO_ADMIN_ENABLED).
  Solo con EVENTOS_ENABLED=true; apagado, todo funciona como en EXP-007.
"""
import logging
import os
import time
import uuid
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, DateTime, Index, String, Uuid, create_engine, func, insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.sql import text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from . import eventos
from .seguridad import ROL_AUDITOR, ROL_CLIENTE, ROL_SERVICIO, Actor, requiere

SERVICE_NAME = os.getenv("SERVICE_NAME", "consentimiento")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/consentimiento_db"
)

ESTADO_ACTIVO = "activo"
ESTADO_REVOCADO = "revocado"
FUENTE_OPEN_FINANCE = "open_finance"

EVENTO_OTORGADO = "OTORGADO"
EVENTO_REVOCADO = "REVOCADO"
EVENTO_ACCESO_NEGADO = "ACCESO_NEGADO"

log = logging.getLogger("consentimiento")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

_opciones_engine = {"pool_pre_ping": True}
if not DATABASE_URL.startswith("sqlite"):
    _opciones_engine["pool_size"] = int(os.getenv("DB_POOL_MAX", "10"))
engine = create_engine(DATABASE_URL, **_opciones_engine)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Consentimiento(Base):
    __tablename__ = "consentimientos"
    __table_args__ = (Index("ix_consentimientos_cliente_fuente", "cliente_id", "fuente"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    fuente: Mapped[str] = mapped_column(String)  # ej. open_finance
    alcance: Mapped[str] = mapped_column(String)  # scope de datos autorizados
    estado: Mapped[str] = mapped_column(String, default=ESTADO_ACTIVO)  # activo | revocado
    cliente_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    fecha_otorgamiento: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fecha_revocacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RegistroAuditoria(Base):
    """Pista de auditoria (solo se inserta, nunca se actualiza ni se borra)."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    evento: Mapped[str] = mapped_column(String)  # OTORGADO | REVOCADO | ACCESO_NEGADO
    cliente_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    consentimiento_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    actor: Mapped[str] = mapped_column(String)  # sub del JWT que hizo la accion
    detalle: Mapped[str | None] = mapped_column(String, nullable=True)


class OutboxEvento(Base):
    """Outbox transaccional (Sprint 3): eventos pendientes de publicar en Kafka."""

    __tablename__ = "outbox_eventos"
    __table_args__ = (
        Index(
            "ix_outbox_pendientes", "creado_en", postgresql_where=text("publicado_en IS NULL")
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)  # = eventoId
    tipo: Mapped[str] = mapped_column(String)
    clave: Mapped[str] = mapped_column(String)  # clave de particion en Kafka (clienteId)
    payload: Mapped[dict] = mapped_column(JSON)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    publicado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def registrar_evento(db: Session, tipo: str, c: Consentimiento, efectivo_desde: datetime) -> None:
    """Agrega el evento al outbox dentro de la transaccion abierta (no hace commit)."""
    if not eventos.EVENTOS_ENABLED:
        return
    evento_id = uuid.uuid4()
    db.add(
        OutboxEvento(
            id=evento_id,
            tipo=tipo,
            clave=str(c.cliente_id),
            payload=eventos.payload_evento(evento_id, tipo, c, efectivo_desde),
        )
    )


# ---------- DTOs ----------


class OtorgarIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    cliente_id: uuid.UUID = Field(alias="clienteId")
    fuente: str = FUENTE_OPEN_FINANCE
    alcance: str = "senales_financieras"


class ConsentimientoOut(BaseModel):
    id: uuid.UUID
    clienteId: uuid.UUID
    fuente: str
    alcance: str
    estado: str
    fechaOtorgamiento: datetime | None
    fechaRevocacion: datetime | None


class VigenteOut(BaseModel):
    clienteId: uuid.UUID
    fuente: str
    vigente: bool
    consentimientoId: uuid.UUID | None = None
    alcance: str | None = None


class AccesoNegadoIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    cliente_id: uuid.UUID = Field(alias="clienteId")
    motivo: str


class AuditoriaOut(BaseModel):
    id: uuid.UUID
    fecha: datetime
    evento: str
    clienteId: uuid.UUID
    consentimientoId: uuid.UUID | None
    actor: str
    detalle: str | None


def a_salida(c: Consentimiento) -> ConsentimientoOut:
    return ConsentimientoOut(
        id=c.id,
        clienteId=c.cliente_id,
        fuente=c.fuente,
        alcance=c.alcance,
        estado=c.estado,
        fechaOtorgamiento=c.fecha_otorgamiento,
        fechaRevocacion=c.fecha_revocacion,
    )


def get_db():
    with SessionLocal() as db:
        yield db


def exigir_dueno(actor: Actor, cliente_id: uuid.UUID) -> None:
    """Un cliente solo puede otorgar o revocar SUS consentimientos."""
    if actor.sub != str(cliente_id):
        raise HTTPException(403, "Solo el titular puede gestionar su consentimiento")


app = FastAPI(title="Solventa - Consentimiento Open Finance")


@app.on_event("startup")
def iniciar() -> None:
    # La BD puede tardar unos segundos en aceptar conexiones: se reintenta.
    for intento in range(20):
        try:
            Base.metadata.create_all(engine)
            break
        except OperationalError:
            if intento == 19:
                raise
            time.sleep(2)
    eventos.iniciar_relay(SessionLocal, OutboxEvento)  # no hace nada si EVENTOS_ENABLED=false


@app.get("/health")
def health():
    # Liveness: no toca BD ni dependencias externas.
    return {"status": "ok", "servicio": SERVICE_NAME}


@app.post("/consentimientos", response_model=ConsentimientoOut, status_code=201)
def otorgar(
    datos: OtorgarIn,
    actor: Actor = Depends(requiere("consentimiento:write", ROL_CLIENTE)),
    db: Session = Depends(get_db),
):
    exigir_dueno(actor, datos.cliente_id)
    activo = db.scalar(
        select(Consentimiento).where(
            Consentimiento.cliente_id == datos.cliente_id,
            Consentimiento.fuente == datos.fuente,
            Consentimiento.estado == ESTADO_ACTIVO,
        )
    )
    if activo is not None:
        raise HTTPException(409, "El cliente ya tiene un consentimiento activo para esa fuente")
    c = Consentimiento(
        cliente_id=datos.cliente_id,
        fuente=datos.fuente,
        alcance=datos.alcance,
        estado=ESTADO_ACTIVO,
        fecha_otorgamiento=ahora(),
    )
    db.add(c)
    db.flush()
    db.add(
        RegistroAuditoria(
            evento=EVENTO_OTORGADO, cliente_id=c.cliente_id, consentimiento_id=c.id, actor=actor.sub,
            detalle=f"fuente={c.fuente} alcance={c.alcance}",
        )
    )
    registrar_evento(db, eventos.TIPO_OTORGADO, c, c.fecha_otorgamiento)
    db.commit()  # consentimiento + auditoria (+ evento en el outbox) en una sola transaccion
    log.info("evento=OTORGADO cliente=%s consentimiento=%s", c.cliente_id, c.id)
    return a_salida(c)


@app.post("/consentimientos/{consentimiento_id}/revocacion", response_model=ConsentimientoOut)
def revocar(
    consentimiento_id: uuid.UUID,
    actor: Actor = Depends(requiere("consentimiento:write", ROL_CLIENTE)),
    db: Session = Depends(get_db),
):
    c = db.get(Consentimiento, consentimiento_id, with_for_update=True)
    if c is None:
        raise HTTPException(404, "Consentimiento no encontrado")
    exigir_dueno(actor, c.cliente_id)
    if c.estado == ESTADO_REVOCADO:
        return a_salida(c)  # idempotente: revocar dos veces no cambia nada ni duplica auditoria
    c.estado = ESTADO_REVOCADO
    c.fecha_revocacion = ahora()
    db.add(
        RegistroAuditoria(
            evento=EVENTO_REVOCADO, cliente_id=c.cliente_id, consentimiento_id=c.id, actor=actor.sub,
            detalle=f"fuente={c.fuente}",
        )
    )
    registrar_evento(db, eventos.TIPO_REVOCADO, c, c.fecha_revocacion)
    # El 200 solo sale cuando estado, auditoria y evento ya estan guardados. fecha_revocacion
    # es el t0 del experimento (viaja en el evento como efectivoDesde).
    db.commit()
    log.info("evento=REVOCADO cliente=%s consentimiento=%s", c.cliente_id, c.id)
    return a_salida(c)


@app.get("/consentimientos/vigente", response_model=VigenteOut)
def consultar_vigente(
    cliente_id: uuid.UUID = Query(alias="clienteId"),
    fuente: str = FUENTE_OPEN_FINANCE,
    _: Actor = Depends(requiere("consentimiento:read", ROL_SERVICIO)),
    db: Session = Depends(get_db),
):
    """Conector "ConsultarConsentimientoVigente" que usa Perfilamiento."""
    c = db.scalar(
        select(Consentimiento).where(
            Consentimiento.cliente_id == cliente_id,
            Consentimiento.fuente == fuente,
            Consentimiento.estado == ESTADO_ACTIVO,
        )
    )
    if c is None:
        return VigenteOut(clienteId=cliente_id, fuente=fuente, vigente=False)
    return VigenteOut(
        clienteId=cliente_id, fuente=fuente, vigente=True, consentimientoId=c.id, alcance=c.alcance
    )


@app.get("/consentimientos", response_model=list[ConsentimientoOut])
def listar_del_cliente(
    cliente_id: uuid.UUID = Query(alias="clienteId"),
    actor: Actor = Depends(requiere("consentimiento:read", ROL_CLIENTE)),
    db: Session = Depends(get_db),
):
    exigir_dueno(actor, cliente_id)
    return [a_salida(c) for c in db.scalars(select(Consentimiento).where(Consentimiento.cliente_id == cliente_id))]


@app.post("/auditoria/accesos-negados", status_code=201)
def registrar_acceso_negado(
    datos: AccesoNegadoIn,
    actor: Actor = Depends(requiere("auditoria:write", ROL_SERVICIO)),
    db: Session = Depends(get_db),
):
    """Perfilamiento reporta aqui cada acceso que nego (fuera del camino de la respuesta)."""
    db.add(
        RegistroAuditoria(
            evento=EVENTO_ACCESO_NEGADO, cliente_id=datos.cliente_id, actor=actor.sub, detalle=datos.motivo
        )
    )
    db.commit()
    return {"registrado": True}


@app.get("/auditoria", response_model=list[AuditoriaOut])
def consultar_auditoria(
    cliente_id: uuid.UUID | None = Query(default=None, alias="clienteId"),
    evento: str | None = None,
    desde: datetime | None = None,
    limite: int = Query(default=500, le=5000),
    _: Actor = Depends(requiere("auditoria:read", ROL_AUDITOR)),
    db: Session = Depends(get_db),
):
    q = select(RegistroAuditoria).order_by(RegistroAuditoria.fecha).limit(limite)
    if cliente_id is not None:
        q = q.where(RegistroAuditoria.cliente_id == cliente_id)
    if evento is not None:
        q = q.where(RegistroAuditoria.evento == evento)
    if desde is not None:
        q = q.where(RegistroAuditoria.fecha >= desde)
    return [
        AuditoriaOut(
            id=r.id, fecha=r.fecha, evento=r.evento, clienteId=r.cliente_id,
            consentimientoId=r.consentimiento_id, actor=r.actor, detalle=r.detalle,
        )
        for r in db.scalars(q)
    ]


# ---------- Sprint 3: estado del relay y datos del experimento ----------

EXPERIMENTO_ADMIN_ENABLED = os.getenv("EXPERIMENTO_ADMIN_ENABLED", "false").lower() == "true"


def _solo_experimento() -> None:
    if not EXPERIMENTO_ADMIN_ENABLED:
        raise HTTPException(404, "No disponible")


def id_experimento(corrida: str, tipo: str, i: int) -> uuid.UUID:
    return uuid.uuid5(eventos.NAMESPACE_EXPERIMENTO, f"{corrida}:{tipo}:{i}")


class SemillaIn(BaseModel):
    corrida: str = Field(min_length=1, max_length=40)
    desde: int = Field(default=0, ge=0)
    cantidad: int = Field(ge=1, le=200_000)


@app.get("/admin/outbox", dependencies=[Depends(_solo_experimento)])
def estado_outbox(db: Session = Depends(get_db)):
    pendientes = db.scalar(select(func.count()).select_from(OutboxEvento).where(OutboxEvento.publicado_en.is_(None)))
    total = db.scalar(select(func.count()).select_from(OutboxEvento))
    r = eventos.relay
    return {
        "eventosHabilitados": eventos.EVENTOS_ENABLED,
        "pendientes": pendientes,
        "total": total,
        "publicadosPorEsteProceso": r.publicados if r else 0,
        "erroresRelay": r.errores if r else 0,
        "ultimoErrorRelay": r.ultimo_error if r else None,
    }


@app.post("/admin/semilla", status_code=201, dependencies=[Depends(_solo_experimento)])
def sembrar(datos: SemillaIn, db: Session = Depends(get_db)):
    """Crea consentimientos activos con ids deterministas (y sus eventos Otorgado).

    cliente i      -> uuid5(NS, "<corrida>:cliente:<i>")
    consentimiento -> uuid5(NS, "<corrida>:consentimiento:<i>")
    Es idempotente: lo que ya existe no se toca.
    """
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    creados = 0
    for inicio in range(datos.desde, datos.desde + datos.cantidad, 1000):
        fin = min(inicio + 1000, datos.desde + datos.cantidad)
        momento = ahora()
        filas, outbox, auditoria = [], [], []
        for i in range(inicio, fin):
            c = Consentimiento(
                id=id_experimento(datos.corrida, "consentimiento", i),
                cliente_id=id_experimento(datos.corrida, "cliente", i),
                fuente=FUENTE_OPEN_FINANCE,
                alcance="senales_financieras",
                estado=ESTADO_ACTIVO,
                fecha_otorgamiento=momento,
            )
            filas.append({k: getattr(c, k) for k in ("id", "cliente_id", "fuente", "alcance", "estado", "fecha_otorgamiento")})
            auditoria.append(
                {"id": uuid.uuid4(), "fecha": momento, "evento": EVENTO_OTORGADO, "cliente_id": c.cliente_id,
                 "consentimiento_id": c.id, "actor": "semilla", "detalle": f"corrida={datos.corrida}"}
            )
            if eventos.EVENTOS_ENABLED:
                eid = uuid.uuid4()
                outbox.append(
                    {"id": eid, "tipo": eventos.TIPO_OTORGADO, "clave": str(c.cliente_id),
                     "payload": eventos.payload_evento(eid, eventos.TIPO_OTORGADO, c, momento), "creado_en": momento}
                )
        ids_nuevos = set(
            db.scalars(
                pg_insert(Consentimiento).values(filas).on_conflict_do_nothing(index_elements=["id"]).returning(Consentimiento.id)
            )
        )
        if ids_nuevos:
            db.execute(insert(RegistroAuditoria), [a for a in auditoria if a["consentimiento_id"] in ids_nuevos])
            nuevos_outbox = [o for o in outbox if uuid.UUID(o["payload"]["consentimientoId"]) in ids_nuevos]
            if nuevos_outbox:
                db.execute(insert(OutboxEvento), nuevos_outbox)
        db.commit()
        creados += len(ids_nuevos)
    return {"corrida": datos.corrida, "desde": datos.desde, "cantidad": datos.cantidad, "creados": creados}
