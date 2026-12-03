"""EXP-015 - Cada 5 s guarda el estado del reproceso en un CSV.

    python3 monitor.py resultados/r1/monitor.csv &

Columnas: lag de los workers (perfilamiento-reproceso), lag de Cotizacion (cotizacion-perfiles),
eventos aplicados en la vista (contador de Redis), outbox pendiente, tareas de workers en ECS.
"""
import csv
import os
import subprocess
import sys
import time

import psycopg
import redis
from confluent_kafka import Consumer

from comun import (GRUPO_COTIZACION, GRUPO_REPROCESO, KAFKA_BOOTSTRAP, PG_DSN, REDIS_URL,
                   TOPICO_PERFILES, TOPICO_REPROCESO, ahora_iso, lag_grupo)

SALIDA = sys.argv[1]
CLUSTER = os.environ.get("ECS_CLUSTER", "")
SERVICIO_WORKERS = os.environ.get("SERVICIO_WORKERS", "reproceso-workers")
r = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=3)
c_rep = Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": GRUPO_REPROCESO, "enable.auto.commit": False})
c_cot = Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": GRUPO_COTIZACION, "enable.auto.commit": False})


def tareas():
    if not CLUSTER:
        return "", ""
    try:
        out = subprocess.run(
            ["aws", "ecs", "describe-services", "--cluster", CLUSTER, "--services", SERVICIO_WORKERS,
             "--query", "services[0].[runningCount,desiredCount]", "--output", "text"],
            capture_output=True, text=True, timeout=10).stdout.split()
        return (out + ["", ""])[:2]
    except Exception:
        return "", ""


campos = ["ts", "lagReproceso", "lagCotizacion", "aplicados", "duplicados", "obsoletos",
          "outboxPendientes", "workersCorriendo", "workersDeseados"]
pg = None
with open(SALIDA, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=campos)
    w.writeheader()
    while True:
        fila = {"ts": ahora_iso()}
        try:
            fila["lagReproceso"] = lag_grupo(GRUPO_REPROCESO, TOPICO_REPROCESO, c_rep)
            fila["lagCotizacion"] = lag_grupo(GRUPO_COTIZACION, TOPICO_PERFILES, c_cot)
        except Exception as e:
            fila["lagReproceso"] = f"error:{e.__class__.__name__}"
        try:
            s = r.hgetall("vista:stats")
            fila.update(aplicados=s.get("aplicados", 0), duplicados=s.get("duplicados", 0),
                        obsoletos=s.get("obsoletos", 0))
        except Exception as e:
            fila["aplicados"] = f"error:{e.__class__.__name__}"
        try:
            if pg is None:
                pg = psycopg.connect(PG_DSN, autocommit=True)
            fila["outboxPendientes"] = pg.execute(
                "SELECT count(*) FROM outbox_eventos WHERE publicado_en IS NULL").fetchone()[0]
        except Exception as e:
            fila["outboxPendientes"] = f"error:{e.__class__.__name__}"
            pg = None
        fila["workersCorriendo"], fila["workersDeseados"] = tareas()
        w.writerow(fila)
        f.flush()
        time.sleep(5)
