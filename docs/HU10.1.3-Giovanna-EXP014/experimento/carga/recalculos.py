"""EXP-014 - Solicitudes de recalculo de perfiles a Perfilamiento.

  python3 recalculos.py falla  <segundos> <salida.csv>   # 1 recalculo/s (Open Finance caido -> 503)
  python3 recalculos.py recuperacion <n> <salida.csv>    # n recalculos con datos modificados (ajuste)
"""
import csv
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from comun import CLIENTES, PERFILAMIENTO_URL, ahora_iso, cliente, http

modo, cantidad, salida = sys.argv[1], int(sys.argv[2]), sys.argv[3]


def recalcular(i: int, ajuste: float, reintentar_s: float = 0) -> dict:
    """reintentar_s > 0: reintenta los 503 (p. ej. circuito aun abierto tras la recuperacion)."""
    c = cliente(i)
    t = ahora_iso()
    limite = time.time() + reintentar_s
    intentos = 0
    while True:
        intentos += 1
        try:
            r = http.post(f"{PERFILAMIENTO_URL}/perfiles/{c}/recalcular", json={"ajuste": ajuste}, timeout=10)
            codigo = r.status_code
        except Exception as e:
            codigo = f"error:{e.__class__.__name__}"
        if codigo == 200 or time.time() >= limite:
            break
        time.sleep(2)
    return {"ts": t, "clienteId": c, "ajuste": ajuste, "status": codigo, "intentos": intentos}


with open(salida, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["ts", "clienteId", "ajuste", "status", "intentos"])
    w.writeheader()
    if modo == "falla":
        fin = time.time() + cantidad
        while time.time() < fin:
            t0 = time.time()
            w.writerow(recalcular(random.randrange(CLIENTES), 0.0))
            f.flush()
            time.sleep(max(0.0, 1.0 - (time.time() - t0)))
    else:
        elegidos = random.sample(range(CLIENTES), cantidad)
        with ThreadPoolExecutor(max_workers=10) as ex:
            for fila in ex.map(lambda i: recalcular(i, random.choice([-15, -10, -5, 5, 10, 15]), reintentar_s=120), elegidos):
                w.writerow(fila)
    print(f"recalculos {modo}: listo")
