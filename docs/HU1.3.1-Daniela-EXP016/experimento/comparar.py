import csv
import json
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

from clientes import clientes
from humo import post


base = Path(__file__).resolve().parent
raiz = base.parents[2]
serie = "mac-" + uuid.uuid4().hex
salida = base.parent / "resultados" / serie
salida.mkdir()
ids = clientes(serie, 1000)
env = dict(os.environ, EXPERIMENTO_ADMIN_ENABLED="true", PERFILES_EVENTOS_ENABLED="true")
perfil = "http://localhost:18002"


def docker(*args):
    return subprocess.check_output(["docker", *args], cwd=raiz, env=env, text=True).strip()


def modo(valor):
    env["COTIZACION_MODO"] = valor
    docker("compose", "-p", "exp016", "up", "-d", "--no-deps", "cotizacion")
    for intento in range(60):
        try:
            with urlopen("http://localhost:18001/health", timeout=2):
                return
        except OSError:
            time.sleep(1)
    raise RuntimeError("Cotización no respondió")


def redis(cliente, campo):
    return docker("exec", "solventa-redis", "redis-cli", "-n", "2", "HGET", "perfil:" + cliente, campo)


def correr(nombre, origen, tasa, segundos, actualizar=False):
    archivo = trabajo / (nombre + ".json")
    comando = ["docker", "run", "--rm", "--network", "exp016_default", "-v", f"{trabajo}:/datos",
               "-v", f"{base}:/scripts:ro", "grafana/k6:0.57.0", "run", "--quiet",
               "--summary-export=/datos/" + archivo.name, "/scripts/carga.js"]
    for clave, valor in dict(CLIENTES="/datos/clientes.json", COTIZACION_URL="http://cotizacion:8000",
                             ORIGEN=origen, TASA=tasa, SEGUNDOS=segundos, ID_CORRIDA=uuid.uuid4()).items():
        comando[2:2] = ["-e", f"{clave}={valor}"]
    with (salida / (nombre + ".log")).open("w") as log:
        proceso = subprocess.Popen(comando, stdout=log, stderr=log)
        if actualizar:
            time.sleep(5)
            for cliente in ids[:5]:
                previo = redis(cliente, "eventoId") if origen == "vista-local" else ""
                dato = post(f"{perfil}/perfiles/{cliente}/recalcular", {"ajuste": 5})
                if origen == "vista-local":
                    for intento in range(40):
                        evento = redis(cliente, "eventoId")
                        if evento and evento != previo and float(redis(cliente, "score")) == dato["score"]:
                            break
                        time.sleep(0.2)
                    else:
                        raise RuntimeError("Actualización pendiente: " + cliente)
                    assert proceso.poll() is None
                    with (salida / "eventos.jsonl").open("a") as evidencia:
                        print(json.dumps(dict(corrida=nombre, cliente=cliente, antes=previo, despues=evento,
                                              score=dato["score"], version=redis(cliente, "version"))), file=evidencia)
        codigo = proceso.wait()
    if codigo not in (0, 99):
        raise RuntimeError((salida / (nombre + ".log")).read_text()[-1500:])
    (salida / archivo.name).write_bytes(archivo.read_bytes())
    metricas = json.loads(archivo.read_text())["metrics"]
    duracion = metricas["http_req_duration"]
    total = metricas["iterations"]["count"]
    fila = [nombre, tasa, segundos, total, round(total * 60 / segundos, 2), duracion["p(95)"],
            duracion["p(99)"], metricas["http_req_failed"]["value"], metricas["cotizacion_invalida"]["value"],
            metricas.get("dropped_iterations", {}).get("count", 0)]
    with (salida / "metricas.csv").open("a") as resumen:
        csv.writer(resumen).writerow(fila)
    print(fila, flush=True)
    return fila[-1] == 0 and fila[-2] == 0


with tempfile.TemporaryDirectory(dir="/private/tmp") as carpeta:
    trabajo = Path(carpeta)
    (trabajo / "clientes.json").write_text(json.dumps(ids))
    (salida / "metricas.csv").write_text("corrida,objetivo_min,segundos,completadas,alcanzada_min,p95_ms,p99_ms,error_http,invalidas,descartadas\n")
    post(perfil + "/admin/perfiles/semilla-eventos", {"corrida": serie, "cantidad": len(ids)})
    modo("rest")
    elegida = 0
    for tasa in (600, 1800, 3600):
        if not correr(f"piloto-{tasa}", "perfilamiento-rest", tasa, 15):
            break
        elegida = tasa
    assert elegida
    for ronda, valor in enumerate(("rest", "vista", "vista", "rest"), 1):
        modo(valor)
        if valor == "vista":
            for intento in range(120):
                presentes = docker("exec", "solventa-redis", "redis-cli", "-n", "2", "EXISTS",
                                   *["perfil:" + cliente for cliente in ids])
                if int(presentes) == len(ids):
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Precarga pendiente")
        correr(f"{ronda}-{valor}", "vista-local" if valor == "vista" else "perfilamiento-rest", elegida, 30, True)
