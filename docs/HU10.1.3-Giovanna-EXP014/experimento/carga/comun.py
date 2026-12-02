"""EXP-014 - utilidades compartidas por los scripts de la EC2 de carga."""
import os
import time
import uuid
from datetime import datetime, timezone

import requests

NAMESPACE = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")  # = Perfilamiento
PRODUCTO = "22222222-2222-2222-2222-222222222222"
COTIZACION_URL = os.environ.get("COTIZACION_URL", "http://localhost:18001")
PERFILAMIENTO_URL = os.environ.get("PERFILAMIENTO_URL", "http://localhost:18002")
OPEN_FINANCE_URL = os.environ.get("OPEN_FINANCE_URL", "http://localhost:18009")
CORRIDA = os.environ.get("CORRIDA", "c1")
CLIENTES = int(os.environ.get("CLIENTES", "10000"))

http = requests.Session()


def cliente(i: int, corrida: str = CORRIDA) -> str:
    return str(uuid.uuid5(NAMESPACE, f"{corrida}:cliente:{i}"))


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def get_json(url: str, timeout: float = 10.0):
    r = http.get(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


def esperar(cond, cada: float = 2.0, max_s: float = 900, msg: str = ""):
    t0 = time.time()
    while time.time() - t0 < max_s:
        try:
            if cond():
                return True
        except Exception as e:  # servicio arrancando, ALB sin targets...
            print("  (esperando)", e.__class__.__name__)
        time.sleep(cada)
    raise TimeoutError(msg or "tiempo de espera agotado")
