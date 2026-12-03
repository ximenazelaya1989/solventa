"""Precarga 100.000 perfiles (perfil + PerfilActualizado en el outbox, motivo SEMILLA) y espera
a que la vista local de Cotizacion los tenga todos (lag 0 y 100.000 claves perfil:*)."""
import json
import time
from pathlib import Path

from comun import CORRIDA_PERFILES, PERFILAMIENTO, clientes, http, redis

N = 100_000
Path.home().joinpath("clientes.json").write_text(json.dumps(clientes(N)))
t0 = time.time()
creados = 0
for desde in range(0, N, 10_000):
    r = http("POST", f"{PERFILAMIENTO}/admin/perfiles/semilla-eventos",
             {"corrida": CORRIDA_PERFILES, "desde": desde, "cantidad": 10_000}, timeout=120)
    creados += r["creados"]
    print("semilla", desde, r["creados"], flush=True)
print("creados", creados, "en", round(time.time() - t0, 1), "s")
rd = redis()
ids = clientes(N)
while True:
    outbox = http("GET", f"{PERFILAMIENTO}/admin/perfiles/outbox")
    lag = sum(int(rd.get(k) or 0) for k in rd.scan_iter("vista:lag:*"))
    presentes = 0
    pipe = rd.pipeline(transaction=False)
    for i in range(0, N, 5000):
        pipe.exists(*["perfil:" + c for c in ids[i:i + 5000]])
    presentes = sum(pipe.execute())
    print(f"pendientes outbox={outbox.get('pendientes')} lag={lag} en vista={presentes}", flush=True)
    if outbox.get("pendientes") == 0 and lag == 0 and presentes == N:
        break
    time.sleep(10)
print("VISTA_LISTA", round(time.time() - t0, 1), "s")
