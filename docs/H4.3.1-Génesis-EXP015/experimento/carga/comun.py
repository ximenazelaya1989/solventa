"""EXP-015 - utilidades compartidas por los scripts de la EC2 de carga."""
import os
import time
import uuid
from datetime import datetime, timezone

NAMESPACE = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")  # = Perfilamiento (main.py)
PRODUCTO = "22222222-2222-2222-2222-222222222222"
COTIZACION_URL = os.environ.get("COTIZACION_URL", "http://localhost:18001")
PERFILAMIENTO_URL = os.environ.get("PERFILAMIENTO_URL", "http://localhost:18002")
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:19094")
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:16379/0")
PG_DSN = os.environ.get("PG_DSN", "postgresql://postgres:postgres@localhost:15432/perfilamiento_db")

TOPICO_REPROCESO = os.environ.get("KAFKA_TOPICO_REPROCESO", "perfilamiento.reproceso")
TOPICO_PERFILES = os.environ.get("KAFKA_TOPICO_PERFILES", "perfilamiento.perfiles")
GRUPO_REPROCESO = os.environ.get("REPROCESO_GRUPO", "perfilamiento-reproceso")
GRUPO_COTIZACION = os.environ.get("KAFKA_GRUPO", "cotizacion-perfiles")
REPLICAS = int(os.environ.get("KAFKA_REPLICAS", "1"))  # 3 en AWS
MIN_ISR = os.environ.get("KAFKA_MIN_ISR", "1")  # 2 en AWS
PARTICIONES = 12

CORRIDA_MASIVA = os.environ.get("CORRIDA_MASIVA", "masivo")  # los 20 M de perfiles
CORRIDA_LINEA = os.environ.get("CORRIDA_LINEA", "linea")  # clientes de la cotizacion en linea


def cliente(i: int, corrida: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"{corrida}:cliente:{i}"))


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def esperar(cond, cada: float = 2.0, max_s: float = 900, msg: str = ""):
    t0 = time.time()
    while time.time() - t0 < max_s:
        try:
            if cond():
                return True
        except Exception as e:
            print("  (esperando)", e.__class__.__name__, e)
        time.sleep(cada)
    raise TimeoutError(msg or "tiempo de espera agotado")


def crear_topico(nombre: str) -> None:
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": KAFKA_BOOTSTRAP})
    t = NewTopic(nombre, num_partitions=PARTICIONES, replication_factor=REPLICAS,
                 config={"min.insync.replicas": MIN_ISR})
    for n, f in admin.create_topics([t]).items():
        try:
            f.result(timeout=20)
            print(f"topico creado {n} ({PARTICIONES} particiones, RF {REPLICAS})")
        except Exception as e:
            if "TOPIC_ALREADY_EXISTS" not in str(e):
                raise


def lag_grupo(grupo: str, topico: str, consumidor=None) -> int:
    """Lag total del grupo (mensajes en el topico que el grupo aun no confirma)."""
    from confluent_kafka import Consumer, TopicPartition

    c = consumidor or Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": grupo,
                                "enable.auto.commit": False})
    meta = c.list_topics(topico, timeout=5).topics.get(topico)
    if meta is None or not meta.partitions:
        return 0
    parts = [TopicPartition(topico, p) for p in meta.partitions]
    lag = 0
    for tp in c.committed(parts, timeout=5):
        bajo, alto = c.get_watermark_offsets(tp, timeout=5, cached=False)
        confirmado = tp.offset if tp.offset >= 0 else bajo
        lag += max(0, alto - confirmado)
    if consumidor is None:
        c.close()
    return lag
