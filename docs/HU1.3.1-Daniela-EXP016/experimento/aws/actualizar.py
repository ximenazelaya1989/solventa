"""Durante el pico, Perfilamiento actualiza 1.000 perfiles (motivo ACTUALIZACION, ~10/s).
Guarda por cliente la hora de la solicitud, la version y el score nuevos."""
import csv
import sys
import time
from datetime import datetime, timezone

from comun import PERFILAMIENTO, clientes, http

N = int(sys.argv[2]) if len(sys.argv) > 2 else 1000
with open(sys.argv[1], "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["cliente_id", "solicitado_en", "respondido_en", "score", "estado"])
    for c in clientes(N):
        inicio = time.monotonic()
        t = datetime.now(timezone.utc).isoformat()
        try:
            r = http("POST", f"{PERFILAMIENTO}/admin/perfiles/{c}/actualizar", {"ajuste": 1}, timeout=10)
            w.writerow([c, t, datetime.now(timezone.utc).isoformat(), r["score"], "ok"])
        except Exception as e:
            w.writerow([c, t, datetime.now(timezone.utc).isoformat(), "", type(e).__name__])
        time.sleep(max(0, 0.1 - (time.monotonic() - inicio)))
print("ACTUALIZACIONES_OK")
