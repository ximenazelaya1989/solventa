"""Utilidades de EXP-016 en la EC2 de carga (variables de ~/exp016.env)."""
import json
import os
import uuid
import urllib.request

NAMESPACE = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")
CORRIDA_PERFILES = "exp016"  # los 100.000 perfiles se precargan una vez y se reusan en todas las corridas
COTIZACION = os.environ.get("COTIZACION_URL", "")
PERFILAMIENTO = os.environ.get("PERFILAMIENTO_URL", "")


def clientes(cantidad=100_000, corrida=CORRIDA_PERFILES):
    return [str(uuid.uuid5(NAMESPACE, f"{corrida}:cliente:{i}")) for i in range(cantidad)]


def http(metodo, url, datos=None, timeout=30):
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    req = urllib.request.Request(url, cuerpo, {"Content-Type": "application/json"}, method=metodo)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        texto = r.read().decode()
        return json.loads(texto) if texto.startswith(("{", "[")) else texto


def redis():
    import redis as r
    return r.Redis(host=os.environ["REDIS_HOST"], port=6379, db=0, decode_responses=True)
