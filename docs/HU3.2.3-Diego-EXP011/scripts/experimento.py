"""Corridas C1 (rafaga) y C2 (rafaga + caos) del experimento HU3.2.3.

Lanza dos procesos que arrancan sincronizados (un solo proceso de Python no alcanza a
generar ~250 peticiones HTTPS/s y retrasa sus propias mediciones):
  - Proceso "rafaga": POST /consentimientos/{id}/revocacion a --tasa por segundo, y las
    sondas: una de cada (revocar / sondas) revocaciones se consulta cada 200 ms desde que
    se confirma hasta el primer 403/503 (validacion externa de la ventana).
  - Proceso "carga": GET /perfiles/{clienteId} a --tps por segundo (la mitad a clientes ya
    revocados o por revocar, la mitad al grupo de control).
El proceso principal ejecuta el caos de C2 (--caos-detener / --caos-reanudar): comandos que
apagan y prenden el worker consumidor de Perfilamiento (docker local o ECS en AWS).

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
import multiprocessing as mp
import random
import subprocess
import time
from pathlib import Path

import httpx

from comun import CONSENTIMIENTO_URL, PERFILAMIENTO_URL, VERIFY, cliente_id, consentimiento_id, token_cliente, token_lector


def guardar(directorio: Path, nombre: str, filas: list) -> None:
    directorio.mkdir(parents=True, exist_ok=True)
    with open(directorio / f"{nombre}.csv", "w", newline="") as f:
        if filas:
            w = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
            w.writeheader()
            w.writerows(filas)


def cliente_http(a) -> httpx.AsyncClient:
    limites = httpx.Limits(max_connections=a.concurrencia * 2, max_keepalive_connections=a.concurrencia * 2)
    return httpx.AsyncClient(timeout=10, limits=limites, verify=VERIFY)


async def esperar_hasta(epoch: float) -> None:
    espera = epoch - time.time()
    if espera > 0:
        await asyncio.sleep(espera)


# ---------------------------------------------------------------- proceso "rafaga"
class Rafaga:
    def __init__(self, a, inicio: float):
        self.a, self.inicio = a, inicio
        self.revocaciones = []
        self.sondas = []
        self.lector = {"Authorization": f"Bearer {token_lector()}"}
        self.paso_sonda = max(1, a.revocar // max(1, a.sondas))
        self.tareas_sonda = []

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
            self.tareas_sonda.append(asyncio.create_task(self.sondear(http, i, cid, fecha)))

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

    async def progreso(self, fin: float):
        while time.time() < fin:
            await asyncio.sleep(10)
            ok = sum(1 for r in self.revocaciones if r["status"] == 200)
            print(f"[rafaga] revocaciones confirmadas {ok}/{self.a.revocar}  sondas {len(self.sondas)}", flush=True)

    async def correr(self):
        sem = asyncio.Semaphore(self.a.concurrencia)
        async with cliente_http(self.a) as http:
            await esperar_hasta(self.inicio)
            vigilante = asyncio.create_task(self.progreso(self.inicio + self.a.revocar / self.a.tasa + 60))
            tareas = []
            for i in range(self.a.revocar):
                await esperar_hasta(self.inicio + i / self.a.tasa)
                tareas.append(asyncio.create_task(self.revocar(http, sem, i)))
            await asyncio.gather(*tareas)
            await asyncio.gather(*self.tareas_sonda)
            vigilante.cancel()


def proceso_rafaga(a, inicio: float):
    r = Rafaga(a, inicio)
    try:
        asyncio.run(r.correr())
    finally:
        d = Path(a.salida) / a.corrida
        guardar(d, "revocaciones", r.revocaciones)
        guardar(d, "sondas", r.sondas)
        ok = [x for x in r.revocaciones if x["status"] == 200]
        dur = max((x["t_envio"] for x in r.revocaciones), default=inicio) - inicio
        print(f"[rafaga] fin: {len(ok)}/{a.revocar} confirmadas; envio en {dur:.0f} s "
              f"({len(r.revocaciones) / max(dur, 1):.1f}/s, meta {a.tasa:.0f}/s)", flush=True)


# ---------------------------------------------------------------- proceso "carga"
class Carga:
    def __init__(self, a, inicio: float):
        self.a, self.inicio = a, inicio
        self.accesos = []
        self.lector = {"Authorization": f"Bearer {token_lector()}"}
        self.fin = inicio + a.revocar / a.tasa + a.cola_s

    def revocadas_hasta_ahora(self) -> int:
        """Cuantas revocaciones ya se lanzaron segun el plan (el otro proceso va al mismo ritmo)."""
        return max(1, min(self.a.revocar, int((time.time() - self.inicio) * self.a.tasa)))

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

    async def progreso(self):
        while time.time() < self.fin:
            await asyncio.sleep(10)
            neg = sum(1 for r in self.accesos if r["status"] in (403, 503))
            print(f"[carga]  consultas {len(self.accesos)} (negadas {neg})", flush=True)

    async def correr(self):
        sem = asyncio.Semaphore(self.a.concurrencia)
        async with cliente_http(self.a) as http:
            await esperar_hasta(self.inicio)
            vigilante = asyncio.create_task(self.progreso())
            tareas, k = [], 0
            while time.time() < self.fin:
                await esperar_hasta(self.inicio + k / self.a.tps)
                if random.random() < 0.5:
                    # cliente del grupo a revocar: sesgado a los ya revocados (los recientes son los interesantes)
                    tope = self.revocadas_hasta_ahora()
                    i = random.randrange(max(0, tope - 3000), tope) if random.random() < 0.7 else random.randrange(tope)
                    grupo = "revocado"
                else:
                    i = self.a.revocar + random.randrange(max(1, self.a.control))
                    grupo = "control"
                tareas.append(asyncio.create_task(self.consultar(http, sem, cliente_id(self.a.corrida, i), grupo)))
                k += 1
            await asyncio.gather(*tareas)
            vigilante.cancel()


def proceso_carga(a, inicio: float):
    c = Carga(a, inicio)
    try:
        asyncio.run(c.correr())
    finally:
        guardar(Path(a.salida) / a.corrida, "accesos", c.accesos)
        dur = c.fin - inicio
        print(f"[carga]  fin: {len(c.accesos)} consultas en {dur:.0f} s "
              f"({len(c.accesos) / max(dur, 1):.1f}/s, meta {a.tps:.0f}/s)", flush=True)


# ---------------------------------------------------------------- proceso principal (caos)
def caos(a, inicio: float) -> list:
    eventos = []
    if not a.caos_detener:
        return eventos
    time.sleep(max(0.0, inicio + a.caos_en - time.time()))
    for accion, cmd in (("detener", a.caos_detener), ("reanudar", a.caos_reanudar)):
        t = time.time()
        codigo = subprocess.run(cmd, shell=True).returncode
        eventos.append({"accion": accion, "t": t, "t_fin_comando": time.time(), "comando": cmd, "codigo": codigo})
        print(f"[caos]   {accion}: '{cmd}' -> {codigo}", flush=True)
        if accion == "detener":
            time.sleep(a.caos_dur)
    return eventos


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

    inicio = time.time() + 3  # los dos procesos arrancan en el mismo instante
    procesos = [mp.Process(target=proceso_rafaga, args=(a, inicio)),
                mp.Process(target=proceso_carga, args=(a, inicio))]
    for p in procesos:
        p.start()
    eventos_caos = []
    try:
        eventos_caos = caos(a, inicio)
        for p in procesos:
            p.join()
    finally:
        guardar(Path(a.salida) / a.corrida, "caos", eventos_caos)
    print(f"Resultados en {Path(a.salida) / a.corrida}")


if __name__ == "__main__":
    main()
