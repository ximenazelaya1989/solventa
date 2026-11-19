"""Proyeccion local de consentimientos alimentada por eventos (Sprint 3 - EDA, HU3.2.3).

Tacticas:
  - Notificacion por evento + proyeccion local: el worker (consumidor.py) aplica
    ConsentimientoOtorgado / ConsentimientoRevocado en consentimientos_proyeccion.
    GET /perfiles ya no llama a Consentimiento: consulta esta tabla.
  - Consumidor idempotente y con orden por cliente: cada eventoId se registra una
    sola vez en eventos_aplicados (los duplicados se ignoran) y la proyeccion solo
    acepta un evento si su efectivoDesde es mas nuevo que lo que ya tiene (un evento
    viejo que llegue tarde no puede "revivir" un consentimiento revocado).
  - Falla cerrada por frescura: el worker deja un latido y su lag en
    estado_consumidor. Si el latido tiene mas de FRESCURA_LATIDO_MAX_S o el lag
    supera FRESCURA_LAG_MAX eventos, GET /perfiles niega los datos (503) porque la
    proyeccion puede estar desactualizada.

Se activa con CONSENT_CHECK_ENABLED=true y CONSENT_MODE=eventos.
"""
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Uuid, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/perfilamiento_db"
)
FRESCURA_LATIDO_MAX_S = float(os.getenv("FRESCURA_LATIDO_MAX_S", "2"))
FRESCURA_LAG_MAX = int(os.getenv("FRESCURA_LAG_MAX", "500"))
FRESCURA_CACHE_S = float(os.getenv("FRESCURA_CACHE_S", "0.25"))  # cuanto se reutiliza la lectura del estado
GRUPO_CONSUMIDOR = os.getenv("KAFKA_GRUPO", "perfilamiento")

TIPO_OTORGADO = "ConsentimientoOtorgado"
TIPO_REVOCADO = "ConsentimientoRevocado"

_opciones = {"pool_pre_ping": True}
if not DATABASE_URL.startswith("sqlite"):
    _opciones["pool_size"] = int(os.getenv("DB_POOL_MAX", "10"))
engine = create_engine(DATABASE_URL, **_opciones)
SesionEventos = sessionmaker(bind=engine, expire_on_commit=False)


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class BaseEventos(DeclarativeBase):
    pass


class ConsentimientoProyeccion(BaseEventos):
    """Copia local (read model) del estado del consentimiento por cliente."""

    __tablename__ = "consentimientos_proyeccion"

    cliente_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    vigente: Mapped[bool] = mapped_column(Boolean)
    version: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # efectivoDesde del ultimo evento aplicado
    evento_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EventoAplicado(BaseEventos):
    """Registro de idempotencia y de medicion: un eventoId se aplica una sola vez."""

    __tablename__ = "eventos_aplicados"

    evento_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tipo: Mapped[str] = mapped_column(String)
    cliente_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    efectivo_desde: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # t0
    aplicado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)  # t1
    particion: Mapped[int] = mapped_column(Integer)
    offset: Mapped[int] = mapped_column(BigInteger)
    obsoleto: Mapped[bool] = mapped_column(Boolean, default=False)  # llego despues de uno mas nuevo


class EstadoConsumidor(BaseEventos):
    __tablename__ = "estado_consumidor"

    grupo: Mapped[str] = mapped_column(String, primary_key=True)
    latido: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lag: Mapped[int] = mapped_column(BigInteger)
    aplicados: Mapped[int] = mapped_column(BigInteger, default=0)
    duplicados: Mapped[int] = mapped_column(BigInteger, default=0)
    obsoletos: Mapped[int] = mapped_column(BigInteger, default=0)
    instancia: Mapped[str] = mapped_column(String)


def crear_tablas() -> None:
    BaseEventos.metadata.create_all(engine)


# ---------- Guardia de frescura (lado API) ----------


@dataclass
class Frescura:
    al_dia: bool
    motivo: str
    latido_edad_s: float | None
    lag: int | None


_cache_frescura: tuple[float, Frescura] | None = None
_lock = threading.Lock()


def frescura() -> Frescura:
    """Lee estado_consumidor (con una cache de FRESCURA_CACHE_S para no ir a la BD en cada request)."""
    global _cache_frescura
    with _lock:
        if _cache_frescura and time.monotonic() - _cache_frescura[0] < FRESCURA_CACHE_S:
            return _cache_frescura[1]
    with SesionEventos() as db:
        e = db.get(EstadoConsumidor, GRUPO_CONSUMIDOR)
    if e is None:
        f = Frescura(False, "el consumidor nunca ha reportado", None, None)
    else:
        edad = (ahora() - e.latido).total_seconds()
        if edad > FRESCURA_LATIDO_MAX_S:
            f = Frescura(False, f"sin latido del consumidor hace {edad:.1f} s", edad, e.lag)
        elif e.lag > FRESCURA_LAG_MAX:
            f = Frescura(False, f"lag del consumidor {e.lag} > {FRESCURA_LAG_MAX}", edad, e.lag)
        else:
            f = Frescura(True, "al dia", edad, e.lag)
    with _lock:
        _cache_frescura = (time.monotonic(), f)
    return f


def vigente_en_proyeccion(cliente_id: uuid.UUID) -> bool:
    """Sin fila = no hay consentimiento conocido = no vigente (falla cerrada)."""
    with SesionEventos() as db:
        vigente = db.scalar(
            select(ConsentimientoProyeccion.vigente).where(ConsentimientoProyeccion.cliente_id == cliente_id)
        )
    return bool(vigente)
