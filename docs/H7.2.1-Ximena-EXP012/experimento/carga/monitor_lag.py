"""EXP-012: registra cada 2 s el lag del grupo "pagos" sobre siniestros.eventos
(mensajes producidos que Pagos aun no confirma) y el total de mensajes en pagos.dlq.

    python3 monitor_lag.py --salida lag.csv
Se detiene con SIGTERM/SIGINT."""
import argparse
import csv
import os
import signal
import time
from datetime import datetime, timezone

from kafka import KafkaAdminClient, KafkaConsumer, TopicPartition

ap = argparse.ArgumentParser()
ap.add_argument("--salida", required=True)
ap.add_argument("--intervalo", type=float, default=2.0)
args = ap.parse_args()

boot = os.environ["KAFKA_BOOTSTRAP"].split(",")
admin = KafkaAdminClient(bootstrap_servers=boot)
cons = KafkaConsumer(bootstrap_servers=boot)

seguir = True
def parar(*_):
    global seguir
    seguir = False
signal.signal(signal.SIGTERM, parar)
signal.signal(signal.SIGINT, parar)

def particiones(topico):
    ps = cons.partitions_for_topic(topico) or set()
    return [TopicPartition(topico, p) for p in sorted(ps)]

with open(args.salida, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["ts_iso", "ts_ms", "producidos", "confirmados", "lag", "dlq"])
    while seguir:
        try:
            tps = particiones("siniestros.eventos")
            fin = cons.end_offsets(tps) if tps else {}
            conf = admin.list_consumer_group_offsets("pagos")
            producidos = sum(fin.values())
            confirmados = sum((conf.get(tp).offset if conf.get(tp) and conf.get(tp).offset >= 0 else 0) for tp in tps)
            dlq_tps = particiones("pagos.dlq")
            dlq = sum(cons.end_offsets(dlq_tps).values()) if dlq_tps else 0
            ahora = datetime.now(timezone.utc)
            w.writerow([ahora.isoformat(timespec="milliseconds"), int(ahora.timestamp() * 1000),
                        producidos, confirmados, producidos - confirmados, dlq])
            f.flush()
        except Exception as e:  # el monitor no debe tumbar la corrida
            print("monitor:", e)
        time.sleep(args.intervalo)
