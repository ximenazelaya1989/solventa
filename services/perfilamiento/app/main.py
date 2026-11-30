"""Microservicio de Perfilamiento (FastAPI).

Base compartida: devuelve el perfil de riesgo de un cliente desde su propia BD
(perfilamiento_db). La llamada a Open Finance y sus tacticas (timeout, circuit
breaker, bulkhead, cache) son de EXP-009 y viven en open_finance.py.

EXP-007: la validacion de consentimiento vive en consentimiento.py y se conecta
como dependencia de GET /perfiles (corre antes del cuerpo del endpoint).

Sprint 3 (HU3.2.3): con CONSENT_MODE=eventos esa validacion lee la proyeccion local
de consentimientos (eventos.py), que mantiene el worker `python -m app.consumidor`.
Los endpoints /admin/eventos/* y /admin/semilla-perfiles son solo para el experimento.
"""
import os
import time
import uuid
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Float, Uuid, create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from . import eventos
from .consentimiento import CONSENT_MODE, verificar_acceso
from .open_finance import router as open_finance_router
from .open_finance import senales_open_finance

SERVICE_NAME = os.getenv("SERVICE_NAME", "perfilamiento")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/perfilamiento_db"
)

CLIENTE_DEMO = uuid.UUID("11111111-1111-1111-1111-111111111111")
NAMESPACE_EXPERIMENTO = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")  # igual que en Consentimiento

_opciones_engine = {"pool_pre_ping": True}
if not DATABASE_URL.startswith("sqlite"):
    _opciones_engine["pool_size"] = int(os.getenv("DB_POOL_MAX", "10"))
engine = create_engine(DATABASE_URL, **_opciones_engine)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class PerfilRiesgo(Base):
    __tablename__ = "perfiles_riesgo"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    cliente_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True)
    score: Mapped[float] = mapped_column(Float)
    senales_open_finance: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PerfilIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    cliente_id: uuid.UUID = Field(alias="clienteId")
    score: float = Field(ge=0, le=100)
    senales_open_finance: dict | None = Field(default=None, alias="senalesOpenFinance")


class PerfilOut(BaseModel):
    id: uuid.UUID
    clienteId: uuid.UUID
    score: float
    senalesOpenFinance: dict | None = None


def a_salida(p: PerfilRiesgo) -> PerfilOut:
    return PerfilOut(
        id=p.id, clienteId=p.cliente_id, score=p.score, senalesOpenFinance=p.senales_open_finance
    )


def get_db():
    with SessionLocal() as db:
        yield db


app = FastAPI(title="Solventa - Perfilamiento")
app.include_router(open_finance_router)  # EXP-009: /ready y /admin/open-finance/*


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
    if CONSENT_MODE == "eventos":
        # El worker tambien crea estas tablas al arrancar: si chocan, se reintenta.
        for intento in range(10):
            try:
                eventos.crear_tablas()
                break
            except Exception:
                if intento == 9:
                    raise
                time.sleep(2)
    with SessionLocal() as db:  # un cliente demo para probar la cadena completa
        if db.scalar(select(PerfilRiesgo).where(PerfilRiesgo.cliente_id == CLIENTE_DEMO)) is None:
            db.add(PerfilRiesgo(cliente_id=CLIENTE_DEMO, score=70, senales_open_finance={"origen": "seed"}))
            db.commit()


@app.get("/health")
def health():
    # Liveness: no toca BD ni dependencias externas.
    return {"status": "ok", "servicio": SERVICE_NAME}


# EXP-007: verificar_acceso no hace nada si CONSENT_CHECK_ENABLED=false.
@app.get("/perfiles/{cliente_id}", response_model=PerfilOut, dependencies=[Depends(verificar_acceso)])
def obtener_perfil(cliente_id: uuid.UUID, db: Session = Depends(get_db)):
    perfil = db.scalar(select(PerfilRiesgo).where(PerfilRiesgo.cliente_id == cliente_id))
    if perfil is None:
        raise HTTPException(status_code=404, detail="Perfil no encontrado")
    # EXP-009: la llamada a Open Finance (y sus tacticas) vive en open_finance.py.
    # Con OPEN_FINANCE_ENABLED=false devuelve lo guardado en la BD.
    perfil.senales_open_finance = senales_open_finance(cliente_id, perfil.senales_open_finance)
    return a_salida(perfil)


@app.post("/perfiles", response_model=PerfilOut, status_code=201)
def crear_perfil(datos: PerfilIn, db: Session = Depends(get_db)):
    if db.scalar(select(PerfilRiesgo).where(PerfilRiesgo.cliente_id == datos.cliente_id)):
        raise HTTPException(status_code=409, detail="El cliente ya tiene perfil")
    perfil = PerfilRiesgo(
        cliente_id=datos.cliente_id, score=datos.score, senales_open_finance=datos.senales_open_finance
    )
    db.add(perfil)
    db.commit()
    return a_salida(perfil)


# ---------- Sprint 3: datos y mediciones del experimento (HU3.2.3) ----------

EXPERIMENTO_ADMIN_ENABLED = os.getenv("EXPERIMENTO_ADMIN_ENABLED", "false").lower() == "true"


def _solo_experimento() -> None:
    if not EXPERIMENTO_ADMIN_ENABLED:
        raise HTTPException(404, "No disponible")


class SemillaIn(BaseModel):
    corrida: str = Field(min_length=1, max_length=40)
    desde: int = Field(default=0, ge=0)
    cantidad: int = Field(ge=1, le=200_000)


@app.post("/admin/semilla-perfiles", status_code=201, dependencies=[Depends(_solo_experimento)])
def sembrar_perfiles(datos: SemillaIn, db: Session = Depends(get_db)):
    """Perfiles para los clientes del experimento (mismos ids deterministas que Consentimiento)."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    creados = 0
    for inicio in range(datos.desde, datos.desde + datos.cantidad, 2000):
        fin = min(inicio + 2000, datos.desde + datos.cantidad)
        filas = [
            {"id": uuid.uuid4(), "cliente_id": uuid.uuid5(NAMESPACE_EXPERIMENTO, f"{datos.corrida}:cliente:{i}"),
             "score": 40 + (i % 50), "senales_open_finance": {"origen": "semilla", "corrida": datos.corrida}}
            for i in range(inicio, fin)
        ]
        nuevos = db.scalars(
            pg_insert(PerfilRiesgo).values(filas).on_conflict_do_nothing(index_elements=["cliente_id"])
            .returning(PerfilRiesgo.id)
        ).all()
        db.commit()
        creados += len(nuevos)
    return {"corrida": datos.corrida, "creados": creados}


@app.get("/admin/eventos/estado", dependencies=[Depends(_solo_experimento)])
def estado_eventos():
    from sqlalchemy import func

    f = eventos.frescura()
    with eventos.SesionEventos() as db:
        e = db.get(eventos.EstadoConsumidor, eventos.GRUPO_CONSUMIDOR)
        proyeccion = db.scalar(select(func.count()).select_from(eventos.ConsentimientoProyeccion))
        revocados = db.scalar(
            select(func.count()).select_from(eventos.ConsentimientoProyeccion)
            .where(eventos.ConsentimientoProyeccion.vigente.is_(False))
        )
    return {
        "modo": CONSENT_MODE,
        "alDia": f.al_dia,
        "motivo": f.motivo,
        "latidoEdadS": f.latido_edad_s,
        "lag": f.lag,
        "aplicados": e.aplicados if e else 0,
        "duplicados": e.duplicados if e else 0,
        "obsoletos": e.obsoletos if e else 0,
        "instancia": e.instancia if e else None,
        "clientesEnProyeccion": proyeccion,
        "revocadosEnProyeccion": revocados,
    }


@app.get("/admin/eventos/aplicados.csv", dependencies=[Depends(_solo_experimento)])
def exportar_aplicados(desde: datetime | None = None):
    """t0 (efectivo_desde) y t1 (aplicado_en) de cada evento, para analisis.py."""
    from fastapi.responses import StreamingResponse

    E = eventos.EventoAplicado

    def filas():
        yield "evento_id,tipo,cliente_id,efectivo_desde,aplicado_en,particion,offset,obsoleto\n"
        with eventos.SesionEventos() as db:
            q = select(E).order_by(E.aplicado_en).execution_options(yield_per=5000)
            if desde is not None:
                q = q.where(E.aplicado_en >= desde)
            for r in db.scalars(q):
                yield (f"{r.evento_id},{r.tipo},{r.cliente_id},{r.efectivo_desde.isoformat()},"
                       f"{r.aplicado_en.isoformat()},{r.particion},{r.offset},{int(r.obsoleto)}\n")

    return StreamingResponse(filas(), media_type="text/csv")
