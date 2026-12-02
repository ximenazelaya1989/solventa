"""EXP-014 - Precarga: N clientes con perfil (y su PerfilActualizado), espera lag 0.

    python3 preparar.py            # usa CORRIDA y CLIENTES del entorno (c1, 10000)
Escribe clientes.json (lista de clienteId) para k6.
"""
import json
import sys

from comun import CLIENTES, CORRIDA, COTIZACION_URL, PERFILAMIENTO_URL, cliente, esperar, get_json, http

print(f"Precarga corrida={CORRIDA} clientes={CLIENTES}")
esperar(lambda: http.get(f"{PERFILAMIENTO_URL}/health", timeout=5).ok, msg="Perfilamiento no responde")
esperar(lambda: http.get(f"{COTIZACION_URL}/health", timeout=5).ok, msg="Cotizacion no responde")

# Contadores y registro de aplicados desde cero para esta corrida (la vista y las marcas
# de eventos se conservan: asi los duplicados de corridas previas tambien se detectan).
http.post(f"{COTIZACION_URL}/admin/vista/reset-metricas", timeout=10)

for desde in range(0, CLIENTES, 20000):
    cant = min(20000, CLIENTES - desde)
    r = http.post(f"{PERFILAMIENTO_URL}/admin/perfiles/semilla-eventos",
                  json={"corrida": CORRIDA, "desde": desde, "cantidad": cant}, timeout=300)
    r.raise_for_status()
    print(" ", r.json())

with open("clientes.json", "w") as f:
    json.dump([cliente(i) for i in range(CLIENTES)], f)


def al_dia():
    o = get_json(f"{PERFILAMIENTO_URL}/admin/perfiles/outbox")
    v = get_json(f"{COTIZACION_URL}/admin/vista/estado")
    print(f"  outbox pendientes={o['pendientes']} | vista perfiles={v['perfilesEnVista']} lag={v['lagTotal']} consumidor={v['consumidor']}")
    if v["modo"] != "vista":
        print("  Cotizacion en modo rest (control): no se espera la vista")
        return o["pendientes"] == 0
    return o["pendientes"] == 0 and v["lagTotal"] == 0 and v["perfilesEnVista"] >= CLIENTES


esperar(al_dia, cada=5, msg="la vista no se puso al dia")
print("Precarga lista: lag 0. clientes.json escrito.")
sys.exit(0)
