"""Prepara los datos de una corrida: consentimientos vigentes + perfiles.

  python semilla.py --corrida c1 --revocar 60000 --control 5000

Clientes 0 .. revocar-1                   -> se revocaran en la rafaga
Clientes revocar .. revocar+control-1     -> grupo de control (siguen vigentes)
Despues espera a que la proyeccion de Perfilamiento tenga a todos al dia.
"""
import argparse
import sys
import time

import httpx

from comun import CONSENTIMIENTO_URL, PERFILAMIENTO_URL, VERIFY


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corrida", required=True)
    ap.add_argument("--revocar", type=int, default=60000)
    ap.add_argument("--control", type=int, default=5000)
    a = ap.parse_args()
    total = a.revocar + a.control

    with httpx.Client(timeout=300, verify=VERIFY) as http:
        antes = http.get(f"{PERFILAMIENTO_URL}/admin/eventos/estado").json()["clientesEnProyeccion"]
        creados = 0
        for desde in range(0, total, 5000):
            n = min(5000, total - desde)
            r = http.post(f"{CONSENTIMIENTO_URL}/admin/semilla", json={"corrida": a.corrida, "desde": desde, "cantidad": n})
            r.raise_for_status()
            p = http.post(f"{PERFILAMIENTO_URL}/admin/semilla-perfiles", json={"corrida": a.corrida, "desde": desde, "cantidad": n})
            p.raise_for_status()
            creados += r.json()["creados"]
            print(f"  {desde + n}/{total}: consentimientos {r.json()['creados']}, perfiles {p.json()['creados']}")

        print("Esperando a que el relay publique y Perfilamiento aplique los Otorgado...")
        # No basta con lag == 0: el latido puede ser de antes de que llegaran los ultimos
        # eventos. Se espera a que TODOS los clientes nuevos esten en la proyeccion.
        esperado = antes + creados
        inicio = time.time()
        while time.time() - inicio < 900:
            o = http.get(f"{CONSENTIMIENTO_URL}/admin/outbox").json()
            e = http.get(f"{PERFILAMIENTO_URL}/admin/eventos/estado").json()
            print(f"  outbox pendientes={o['pendientes']}  proyeccion={e['clientesEnProyeccion']}/{esperado}  lag={e['lag']}  alDia={e['alDia']}")
            if o["pendientes"] == 0 and e["clientesEnProyeccion"] >= esperado and e["alDia"] and e["lag"] == 0:
                time.sleep(3)  # margen antes de arrancar la corrida
                print("Listo.")
                return
            time.sleep(3)
    sys.exit("La proyeccion no quedo al dia en 15 min")


if __name__ == "__main__":
    main()
