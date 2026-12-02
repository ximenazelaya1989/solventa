"""EXP-014 - Cada 5 s guarda el estado del sistema en un CSV (lag, vista, outbox, circuito, tareas).

    python3 monitor.py resultados/c1/monitor.csv &
"""
import csv
import os
import subprocess
import sys
import time

from comun import COTIZACION_URL, PERFILAMIENTO_URL, ahora_iso, get_json

SALIDA = sys.argv[1]
CLUSTER = os.environ.get("ECS_CLUSTER", "")


def tareas(servicio):
    try:
        out = subprocess.run(
            ["aws", "ecs", "describe-services", "--cluster", CLUSTER, "--services", servicio,
             "--query", "services[0].runningCount", "--output", "text"],
            capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except Exception:
        return ""


campos = ["ts", "lagTotal", "perfilesEnVista", "aplicados", "duplicados", "obsoletos", "porDefecto",
          "outboxPendientes", "outboxTotal", "erroresRelay", "circuito", "cotizacionTareas", "openFinanceTareas"]
with open(SALIDA, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=campos)
    w.writeheader()
    while True:
        fila = {"ts": ahora_iso()}
        try:
            v = get_json(f"{COTIZACION_URL}/admin/vista/estado", timeout=4)
            s = v.get("stats", {})
            fila.update(lagTotal=v.get("lagTotal"), perfilesEnVista=v.get("perfilesEnVista"),
                        aplicados=s.get("aplicados", 0), duplicados=s.get("duplicados", 0),
                        obsoletos=s.get("obsoletos", 0), porDefecto=s.get("cotizacionesPorDefecto", 0))
        except Exception as e:
            fila["lagTotal"] = f"error:{e.__class__.__name__}"
        try:
            o = get_json(f"{PERFILAMIENTO_URL}/admin/perfiles/outbox", timeout=4)
            fila.update(outboxPendientes=o["pendientes"], outboxTotal=o["total"], erroresRelay=o["erroresRelay"])
            fila["circuito"] = get_json(f"{PERFILAMIENTO_URL}/admin/open-finance/estado", timeout=4)["circuito"]
        except Exception as e:
            fila["outboxPendientes"] = f"error:{e.__class__.__name__}"
        if CLUSTER:
            fila["cotizacionTareas"] = tareas("cotizacion")
            fila["openFinanceTareas"] = tareas("open-finance")
        w.writerow(fila)
        f.flush()
        time.sleep(5)
