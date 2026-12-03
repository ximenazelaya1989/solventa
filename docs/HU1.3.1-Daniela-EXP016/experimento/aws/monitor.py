"""Muestrea cada 2 s: tareas de Cotizacion (deseadas/corriendo/pendientes), destinos sanos en el ALB,
estado de la alarma de CPU y, cada 4 s, lag del grupo cotizacion-perfiles y contadores de la vista (Redis).
Uso: python3 monitor.py salida.csv  (se detiene con SIGTERM)."""
import csv
import os
import signal
import sys
import time
from datetime import datetime, timezone

import boto3

from comun import redis

ecs = boto3.client("ecs")
elb = boto3.client("elbv2")
cw = boto3.client("cloudwatch")
rd = redis()
seguir = True
signal.signal(signal.SIGTERM, lambda *_: globals().update(seguir=False))
f = open(sys.argv[1], "w", newline="")
w = csv.writer(f)
w.writerow(["t", "deseadas", "corriendo", "pendientes", "sanos_alb", "alarma", "lag", "aplicados", "por_defecto", "ips_sanas"])
lag = aplicados = por_defecto = ""
i = 0
while seguir:
    t = datetime.now(timezone.utc).isoformat()
    try:
        s = ecs.describe_services(cluster=os.environ["ECS_CLUSTER"], services=["cotizacion"])["services"][0]
        salud = elb.describe_target_health(TargetGroupArn=os.environ["COTIZACION_TG"])["TargetHealthDescriptions"]
        ips = sorted(d["Target"]["Id"] for d in salud if d["TargetHealth"]["State"] == "healthy")
        sanos = len(ips)
        try:
            alarma = cw.describe_alarms(AlarmNames=[os.environ["ALARMA_ALTA"]])["MetricAlarms"][0]["StateValue"]
        except Exception:
            alarma = ""
        if i % 2 == 0:
            lag = sum(int(rd.get(k) or 0) for k in rd.scan_iter("vista:lag:*"))
            st = rd.hgetall("vista:stats")
            aplicados, por_defecto = st.get("aplicados", 0), st.get("cotizacionesPorDefecto", 0)
        w.writerow([t, s["desiredCount"], s["runningCount"], s["pendingCount"], sanos, alarma, lag, aplicados, por_defecto, " ".join(ips)])
        f.flush()
    except Exception as e:
        print(t, "monitor:", e, file=sys.stderr, flush=True)
    i += 1
    time.sleep(2)
f.close()
