"""EXP-015 - Publica en CloudWatch el lag del grupo de workers (perfilamiento-reproceso).

Kafka corre en EC2 (ADR-01: alternativa a MSK), asi que la metrica de lag que MSK
publicaria sola (SumOffsetLag) se publica aqui a mano, con la misma idea:
    Namespace Solventa/EXP015 · Metrica SumOffsetLag · Dimension ConsumerGroup
Resolucion alta (cada 10 s) para que la alarma del autoescalado reaccione rapido.
Corre como servicio systemd en la EC2 de carga (exp015-lag.service).
"""
import os
import time

import boto3
from confluent_kafka import Consumer

from comun import GRUPO_REPROCESO, KAFKA_BOOTSTRAP, TOPICO_REPROCESO, lag_grupo

NAMESPACE = os.environ.get("METRICA_NAMESPACE", "Solventa/EXP015")
cw = boto3.client("cloudwatch")
consumidor = None
while True:
    try:
        if consumidor is None:
            consumidor = Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": GRUPO_REPROCESO,
                                   "enable.auto.commit": False})
        lag = lag_grupo(GRUPO_REPROCESO, TOPICO_REPROCESO, consumidor)
        cw.put_metric_data(Namespace=NAMESPACE, MetricData=[{
            "MetricName": "SumOffsetLag",
            "Dimensions": [{"Name": "ConsumerGroup", "Value": GRUPO_REPROCESO}],
            "Value": float(lag), "Unit": "Count", "StorageResolution": 1,
        }])
    except Exception as e:
        print("lag_cloudwatch:", e.__class__.__name__, e, flush=True)
        consumidor = None
        time.sleep(5)
        continue
    time.sleep(10)
