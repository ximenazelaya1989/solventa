"""EXP-015 - Integridad al terminar: ordenes -> perfiles recalculados -> eventos -> vista de Cotizacion.

    python3 verificar.py resultados/r1      # escribe verificacion.json
"""
import csv
import json
import os
import random
import sys

import psycopg
import redis

from comun import CORRIDA_MASIVA, PG_DSN, REDIS_URL, cliente

DIR = sys.argv[1]
MUESTRA = int(os.environ.get("MUESTRA", "20000"))
eventos = {e["evento"]: e["ts"] for e in csv.DictReader(open(os.path.join(DIR, "eventos.csv")))}
ordenes = json.load(open(os.path.join(DIR, "ordenes.json")))


def stats(nombre):
    lineas = open(os.path.join(DIR, nombre)).read().split()
    return {k: int(v) for k, v in zip(lineas[::2], lineas[1::2])}


antes, despues = stats("vista_stats_antes.txt"), stats("vista_stats_despues.txt")
delta = {k: despues.get(k, 0) - antes.get(k, 0) for k in ("aplicados", "duplicados", "obsoletos")}

with psycopg.connect(PG_DSN) as pg:
    recalculados, sin_publicar = pg.execute(
        """SELECT count(*), count(*) FILTER (WHERE publicado_en IS NULL) FROM outbox_eventos
            WHERE creado_en >= %s AND payload->>'motivo' = 'RECALCULO_MASIVO'""",
        (eventos["reproceso_inicio"],)).fetchone()
    # Muestra: la version de la vista de Cotizacion debe ser la misma que la de Perfilamiento.
    desde, total = int(ordenes.get("desde", os.environ.get("DESDE", 0))), int(ordenes["total"])
    idx = random.sample(range(desde, desde + total), min(MUESTRA, total))
    ids = [cliente(i, CORRIDA_MASIVA) for i in idx]
    versiones_bd = dict(pg.execute(
        "SELECT cliente_id::text, version FROM perfiles_riesgo WHERE cliente_id = ANY(%s::uuid[])", (ids,)).fetchall())

r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
pipe = r.pipeline(transaction=False)
for cid in ids:
    pipe.hget(f"perfil:{cid}", "version")
vista = dict(zip(ids, pipe.execute()))
falta_en_vista = sum(1 for c in ids if vista[c] is None)
desactualizados = sum(1 for c in ids if vista[c] is not None and int(vista[c]) != versiones_bd.get(c))

res = {
    "ordenesConfirmadas": ordenes.get("confirmadas"),
    "perfilesRecalculados": recalculados,
    "eventosSinPublicar": sin_publicar,
    "vistaDelta": delta,
    "perdidos": max(0, recalculados - delta["aplicados"] - delta["obsoletos"]),
    "muestra": len(ids),
    "muestraFaltaEnVista": falta_en_vista,
    "muestraVersionDistinta": desactualizados,
}
json.dump(res, open(os.path.join(DIR, "verificacion.json"), "w"), indent=2)
print(json.dumps(res, indent=2))
