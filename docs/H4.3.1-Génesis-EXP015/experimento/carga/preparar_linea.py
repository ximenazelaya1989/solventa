"""EXP-015 - Clientes de la cotizacion EN LINEA: N perfiles con su PerfilActualizado (SEMILLA),
usando el endpoint compartido de Perfilamiento, y espera a que Cotizacion los tenga en su vista.

    python3 preparar_linea.py          # CLIENTES_LINEA=10000
Escribe clientes.json para k6. Estos clientes NO se reprocesan (otra corrida de ids).
"""
import json
import os

import requests

from comun import COTIZACION_URL, CORRIDA_LINEA, PERFILAMIENTO_URL, cliente, esperar

N = int(os.environ.get("CLIENTES_LINEA", "10000"))
http = requests.Session()
esperar(lambda: http.get(f"{PERFILAMIENTO_URL}/health", timeout=5).ok, msg="Perfilamiento no responde")
esperar(lambda: http.get(f"{COTIZACION_URL}/health", timeout=5).ok, msg="Cotizacion no responde")
for desde in range(0, N, 20000):
    r = http.post(f"{PERFILAMIENTO_URL}/admin/perfiles/semilla-eventos",
                  json={"corrida": CORRIDA_LINEA, "desde": desde, "cantidad": min(20000, N - desde)}, timeout=300)
    r.raise_for_status()
    print(" ", r.json())
ids = [cliente(i, CORRIDA_LINEA) for i in range(N)]
with open("clientes.json", "w") as f:
    json.dump(ids, f)


def en_vista():
    # Revisa una muestra (la vista completa puede tener millones de claves).
    muestra = ids[:: max(1, N // 200)]
    faltan = 0
    for cid in muestra:
        r = http.post(f"{COTIZACION_URL}/cotizaciones", json={"clienteId": cid,
                      "productoId": "22222222-2222-2222-2222-222222222222"}, timeout=10)
        if r.json().get("origenPerfil") != "vista-local":
            faltan += 1
    print(f"  muestra {len(muestra)}: faltan en la vista {faltan}")
    return faltan == 0


esperar(en_vista, cada=5, msg="la vista no tiene los clientes en linea")
print(f"Listo: {N} clientes en linea en la vista. clientes.json escrito.")
