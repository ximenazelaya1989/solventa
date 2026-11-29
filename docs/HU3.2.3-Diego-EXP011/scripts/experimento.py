"""Corridas C1 (rafaga) y C2 (rafaga + caos) del experimento HU3.2.3.

Ejecuta tres cosas al mismo tiempo durante la rafaga:
  - Rafaga de revocaciones: POST /consentimientos/{id}/revocacion a --tasa por segundo.
  - Carga de fondo: GET /perfiles/{clienteId} a --tps por segundo
    (la mitad a clientes ya revocados o por revocar, la mitad al grupo de control).
  - Sondas: una de cada (revocar / sondas) revocaciones se consulta cada 200 ms
    desde que se confirma hasta el primer 403/503 (validacion externa de la ventana).
C2 agrega --caos-detener / --caos-reanudar: comandos que apagan y prenden el
worker consumidor de Perfilamiento (docker local o ECS en AWS).

  python experimento.py --corrida c1 --revocar 60000 --control 5000
  python experimento.py --corrida c2 --revocar 60000 --control 5000 \
      --caos-en 180 --caos-dur 60 \
      --caos-detener "docker stop solventa-perfilamiento-consumidor" \
      --caos-reanudar "docker start solventa-perfilamiento-consumidor"

Deja revocaciones.csv, accesos.csv, sondas.csv y caos.csv en resultados/<corrida>/.
"""
import argparse
import asyncio
import csv
import random
import time
from pathlib import Path

import httpx

from comun import CONSENTIMIENTO_URL, PERFILAMIENTO_URL, cliente_id, consentimiento_id, token_cliente, token_lector


class Experimento:
    def __init__(self, a):
        self.a = a
        self.revocaciones: list[dict] = []
        self.accesos: list[dict] = []
        self.sondas: list[dict] = []
        self.caos: list[dict] = []
        self.enviadas = 0  # cuantas revocaciones ya se lanzaron
        self.lector = {"Authorization": f"Bearer {token_lector()}"}
        self.paso_sonda = max(1, a.revocar // max(1, a.sondas))
        self.fin_carga = 0.0

    # ---------- rafaga de revocaciones ----------
    async def revocar(self, http, sem, i: int):
        cid, kid = cliente_id(self.a.corrida, i), consentimiento_id(self.a.corrida, i)
        async with sem:
            t_envio = time.time()
            try:
                r = await http.post(
                    f"{CONSENTIMIENTO_URL}/consentimientos/{kid}/revocacion",
                    headers={"Authorization": f"Bearer {token_cliente(cid)}"},
                )
                status, fecha = r.status_code, (r.json().get("fechaRevocacion") if r.status_code == 200 else "")
            except httpx.HTTPError as e:
                status, fecha = f"error:{e.__class__.__name__}", ""
            t_resp = time.time()
        self.revocaciones.append({"i": i, "cliente_id": cid, "t_envio": t_envio, "t_respuesta": t_resp,
                                  "status": status, "fecha_revocacion": fecha})
        if status == 200 and i % self.paso_sonda == 0:
            asyncio.create_task(self.sondear(http, i, cid, fecha))

    async def rafaga(self, http):
        sem = asyncio.Semaphore(self.a.concurrencia)
        inicio = time.monotonic()
        tareas = []
        for i in range(self.a.revocar):
            espera = inicio + i / self.a.tasa - time.monotonic()
            if espera > 0:
                await asyncio.sleep(espera)
            self.enviadas = i + 1
            tareas.append(asyncio.create_task(self.revocar(http, sem, i)))
        await asyncio.gather(*tareas)

    # ---------- sondas ----------
    async def sondear(self, http, i, cid, fecha):
        t_inicio = time.time()
        primera, motivo = "", ""
        while time.time() - t_inicio < self.a.sonda_max_s:
            try:
                r = await http.get(f"{PERFILAMIENTO_URL}/perfiles/{cid}", headers=self.lector)
                if r.status_code in (403, 503):
                    primera, motivo = time.time(), r.status_code
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
        self.sondas.append({"i": i, "cliente_id": cid, "fecha_revocacion": fecha, "t_primera_negacion": primera,
                            "status_negacion": motivo})

    # ---------- carga de fondo ----------
    async def consultar(self, http, sem, cid, grupo):
        async with sem:
            t_envio = time.time()
            try:
                r = await http.get(f"{PERFILAMIENTO_URL}/perfiles/{cid}", headers=self.lector)
                status = r.status_code
            except httpx.HTTPError as e:
                status = f"error:{e.__class__.__name__}"
            t_resp = time.time()
        self.accesos.append({"t_envio": t_envio, "t_respuesta": t_resp, "latencia_ms": round((t_resp - t_envio) * 1000, 2),
                             "cliente_id": cid, "grupo": grupo, "status": status})

    async def carga(self, http):
        sem = asyncio.Semaphore(self.a.concurrencia)
        inicio = time.monotonic()
        k = 0
        tareas = []
        while time.monotonic() < self.fin_carga:
            espera = inicio + k / self.a.tps - time.monotonic()
            if espera > 0:
                await asyncio.sleep(espera)
            if random.random() < 0.5:
                # cliente del grupo a revocar: sesgado a los ya revocados (los recientes son los interesantes)
                tope = max(1, self.enviadas)
                i = random.randrange(max(0, tope - 3000), tope) if random.random() < 0.7 else random.randrange(tope)
                grupo = "revocado"
            else:
                i = self.a.revocar + random.randrange(self.a.control)
                grupo = "control"
            tareas.append(asyncio.create_task(self.consultar(http, sem, cliente_id(self.a.corrida, i), grupo)))
            k += 1
        await asyncio.gather(*tareas)

    # ---------- caos (C2) ----------
    async def caos_fn(self):
        if not self.a.caos_detener:
            return
        await asyncio.sleep(self.a.caos_en)
        for accion, cmd in (("detener", self.a.caos_detener), ("reanudar", self.a.caos_reanudar)):
            t = time.time()
            p = await asyncio.create_subprocess_shell(cmd)
            await p.wait()
            self.caos.append({"accion": accion, "t": t, "t_fin_comando": time.time(), "comando": cmd, "codigo": p.returncode})
            print(f"[caos] {accion}: '{cmd}' -> {p.returncode}")
            if accion == "detener":
                await asyncio.sleep(self.a.caos_dur)

    async def correr(self):
        duracion = self.a.revocar / self.a.tasa
        self.fin_carga = time.monotonic() + duracion + self.a.cola_s
        limites = httpx.Limits(max_connections=self.a.concurrencia * 2, max_keepalive_connections=self.a.concurrencia * 2)
        async with httpx.AsyncClient(timeout=10, limits=limites, verify=False) as http:
            await asyncio.gather(self.rafaga(http), self.carga(http), self.caos_fn(), self.progreso())
            await asyncio.sleep(self.a.sonda_max_s)  # deja terminar las sondas pendientes

    async def progreso(self):
        while time.monotonic() < self.fin_carga:
            await asyncio.sleep(10)
            ok = sum(1 for r in self.revocaciones if r["status"] == 200)
            neg = sum(1 for r in self.accesos if r["status"] in (403, 503))
            print(f"revocaciones {ok}/{self.enviadas}  consultas {len(self.accesos)} (negadas {neg})  sondas {len(self.sondas)}")

    def guardar(self):
        d = Path(self.a.salida) / self.a.corrida
        d.mkdir(parents=True, exist_ok=True)
        for nombre, filas in (("revocaciones", self.revocaciones), ("accesos", self.accesos),
                              ("sondas", self.sondas), ("caos", self.caos)):
            with open(d / f"{nombre}.csv", "w", newline="") as f:
                if filas:
                    w = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
                    w.writeheader()
                    w.writerows(filas)
        print(f"Resultados en {d}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corrida", required=True)
    ap.add_argument("--revocar", type=int, default=60000)
    ap.add_argument("--control", type=int, default=5000)
    ap.add_argument("--tasa", type=float, default=100, help="revocaciones por segundo")
    ap.add_argument("--tps", type=float, default=100, help="consultas por segundo a Perfilamiento")
    ap.add_argument("--sondas", type=int, default=300)
    ap.add_argument("--sonda-max-s", type=float, default=90)
    ap.add_argument("--cola-s", type=float, default=30, help="segundos de carga despues de la rafaga")
    ap.add_argument("--concurrencia", type=int, default=200)
    ap.add_argument("--caos-en", type=float, default=180)
    ap.add_argument("--caos-dur", type=float, default=60)
    ap.add_argument("--caos-detener", default="")
    ap.add_argument("--caos-reanudar", default="")
    ap.add_argument("--salida", default="resultados")
    a = ap.parse_args()
    e = Experimento(a)
    try:
        asyncio.run(e.correr())
    finally:
        e.guardar()


if __name__ == "__main__":
    main()
