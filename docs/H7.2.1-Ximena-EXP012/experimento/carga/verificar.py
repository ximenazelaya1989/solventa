"""EXP-012: verifica perdidas, duplicados, outbox y DLQ al terminar una corrida.

Espera a que el sistema converja (outbox vacio y sin siniestros pendientes de
pago durante 30 s, maximo --espera s) y cruza siniestros_db con pagos_db:
  - perdidos:   siniestros aprobados sin pago procesado en Pagos
  - duplicados: siniestros con mas de un pago
  - huerfanos:  pagos cuyo siniestro no existe
Exporta siniestros.csv y pagos.csv para el analisis de tiempos.

    python3 verificar.py --dir ~/resultados/tacticas-1
"""
import argparse
import csv
import json
import os
import time

import psycopg
from kafka import KafkaConsumer, TopicPartition

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True)
ap.add_argument("--espera", type=int, default=180)
args = ap.parse_args()

def conectar(bd):
    return psycopg.connect(host=os.environ["DB_HOST"], user=os.environ["DB_USER"],
                           password=os.environ["DB_PASSWORD"], dbname=bd, sslmode="require",
                           autocommit=True)

sin = conectar("siniestros_db")
pag = conectar("pagos_db")

def pendientes():
    outbox = sin.execute("SELECT count(*) FROM outbox_eventos WHERE publicado_en IS NULL").fetchone()[0] \
        if sin.execute("SELECT to_regclass('outbox_eventos')").fetchone()[0] else 0
    ids = {r[0] for r in sin.execute("SELECT id::text FROM siniestros")}
    pagados = {r[0] for r in pag.execute(
        "SELECT DISTINCT \"siniestroId\"::text FROM pagos WHERE estado = 'procesado'")}
    return outbox, len(ids - pagados)

# Convergencia: el consumidor termina el backlog despues de que k6 para.
inicio = time.time()
estable_desde, previo = None, None
while time.time() - inicio < args.espera:
    estado = pendientes()
    if estado == previo:
        estable_desde = estable_desde or time.time()
        if time.time() - estable_desde >= 30 or estado == (0, 0):
            break
    else:
        estable_desde, previo = None, estado
    time.sleep(5)

def exportar(conn, sql, archivo):
    filas = conn.execute(sql)
    cols = [d.name for d in filas.description]
    with open(os.path.join(args.dir, archivo), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        n = 0
        for fila in filas:
            w.writerow(fila)
            n += 1
    return n

exportar(sin, 'SELECT id, estado, "fechaReporte", "fechaPago", "pagoId" FROM siniestros', "siniestros.csv")
exportar(pag, 'SELECT id, "siniestroId", estado, "eventoId", "fechaCreacion", "fechaProcesado" FROM pagos',
         "pagos.csv")

total = sin.execute("SELECT count(*) FROM siniestros").fetchone()[0]
pagados_sin = sin.execute("SELECT count(*) FROM siniestros WHERE estado = 'pagado'").fetchone()[0]
pagos = pag.execute("SELECT count(*) FROM pagos").fetchone()[0]
procesados = pag.execute("SELECT count(*) FROM pagos WHERE estado = 'procesado'").fetchone()[0]
duplicados = pag.execute(
    'SELECT count(*) FROM (SELECT "siniestroId" FROM pagos GROUP BY 1 HAVING count(*) > 1) d').fetchone()[0]
ids_sin = {r[0] for r in sin.execute("SELECT id::text FROM siniestros")}
ids_pag = {r[0] for r in pag.execute("SELECT DISTINCT \"siniestroId\"::text FROM pagos WHERE estado = 'procesado'")}
outbox, perdidos = pendientes()

cons = KafkaConsumer(bootstrap_servers=os.environ["KAFKA_BOOTSTRAP"].split(","))
dlq_ps = cons.partitions_for_topic("pagos.dlq") or set()
dlq = sum(cons.end_offsets([TopicPartition("pagos.dlq", p) for p in dlq_ps]).values()) if dlq_ps else 0

res = {
    "siniestros_aprobados": total,
    "siniestros_marcados_pagados": pagados_sin,
    "pagos_registrados": pagos,
    "pagos_procesados": procesados,
    "perdidos_sin_pago": perdidos,
    "duplicados": duplicados,
    "pagos_huerfanos": len(ids_pag - ids_sin),
    "outbox_pendientes": outbox,
    "mensajes_en_dlq": dlq,
    "segundos_esperando_convergencia": round(time.time() - inicio, 1),
}
json.dump(res, open(os.path.join(args.dir, "verificacion.json"), "w"), indent=2)
print(json.dumps(res, indent=2))
