"""Corrida C3 del experimento HU3.2.3: duplicados y eventos fuera de orden.

Antes:  python semilla.py --corrida c3 --revocar 200 --control 0
Luego:  KAFKA_BOOTSTRAP=localhost:19094 python duplicados_orden.py --corrida c3

  a) 100 clientes (0..99): revocar -> otorgar de nuevo -> revocar, seguidos.
     Estado final esperado: revocado.
  b) 100 clientes (100..199): revocar por la API y luego inyectar directo en Kafka
     un ConsentimientoOtorgado VIEJO (efectivoDesde = revocacion - 1 s).
     Debe quedar marcado como obsoleto; estado final esperado: revocado.
  c) Releer 1.000 eventos ya publicados y volver a publicarlos identicos.
     Deben contarse como duplicados y no cambiar nada.
Al final todos los 200 clientes deben responder 403 en GET /perfiles.
"""
import argparse
import json
import os
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from confluent_kafka import Consumer, Producer

from comun import CONSENTIMIENTO_URL, PERFILAMIENTO_URL, VERIFY, cliente_id, consentimiento_id, token_cliente, token_lector

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19094")
TOPICO = os.getenv("KAFKA_TOPICO", "consentimiento.eventos")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corrida", default="c3")
    ap.add_argument("--duplicados", type=int, default=1000)
    ap.add_argument("--salida", default="resultados")
    a = ap.parse_args()
    http = httpx.Client(timeout=10, verify=VERIFY)
    antes = http.get(f"{PERFILAMIENTO_URL}/admin/eventos/estado").json()
    producer = Producer({"bootstrap.servers": KAFKA_BOOTSTRAP, "acks": "all"})

    def revocar(cid, kid):
        r = http.post(f"{CONSENTIMIENTO_URL}/consentimientos/{kid}/revocacion",
                      headers={"Authorization": f"Bearer {token_cliente(cid)}"})
        r.raise_for_status()
        return r.json()

    # a) revocar -> otorgar -> revocar
    for i in range(100):
        cid = cliente_id(a.corrida, i)
        revocar(cid, consentimiento_id(a.corrida, i))
        nuevo = http.post(f"{CONSENTIMIENTO_URL}/consentimientos", json={"clienteId": str(cid)},
                          headers={"Authorization": f"Bearer {token_cliente(cid)}"})
        nuevo.raise_for_status()
        revocar(cid, uuid.UUID(nuevo.json()["id"]))
    print("a) 100 secuencias revocar -> otorgar -> revocar enviadas")

    # b) evento viejo que llega tarde: primero se revoca y se espera a que la revocacion
    #    este aplicada en la proyeccion; despues se inyecta el Otorgado con fecha anterior.
    revocaciones = {}
    for i in range(100, 200):
        cid, kid = cliente_id(a.corrida, i), consentimiento_id(a.corrida, i)
        revocaciones[i] = (cid, kid, revocar(cid, kid))
    lector = {"Authorization": f"Bearer {token_lector()}"}
    limite = time.time() + 30
    while time.time() < limite:
        if all(http.get(f"{PERFILAMIENTO_URL}/perfiles/{cid}", headers=lector).status_code == 403
               for cid, _, _ in revocaciones.values()):
            break
        time.sleep(1)
    for i, (cid, kid, rev) in revocaciones.items():
        viejo = datetime.fromisoformat(rev["fechaRevocacion"].replace("Z", "+00:00")) - timedelta(seconds=1)
        ev = {"eventoId": str(uuid.uuid4()), "tipo": "ConsentimientoOtorgado", "version": 1, "clienteId": str(cid),
              "consentimientoId": str(kid), "fuente": "open_finance", "alcance": "senales_financieras",
              "efectivoDesde": viejo.isoformat(), "ocurridoEn": viejo.isoformat()}
        producer.produce(TOPICO, key=str(cid).encode(), value=json.dumps(ev).encode())
    producer.flush(15)
    print("b) 100 Otorgado obsoletos inyectados")

    # c) duplicados: releer eventos ya publicados y publicarlos otra vez
    c = Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": f"c3-lector-{uuid.uuid4()}",
                  "auto.offset.reset": "earliest", "enable.auto.commit": False})
    c.subscribe([TOPICO])
    leidos = []
    limite = time.time() + 60
    while len(leidos) < a.duplicados and time.time() < limite:
        leidos += [m for m in c.consume(num_messages=a.duplicados - len(leidos), timeout=1) if not m.error()]
    c.close()
    for m in leidos:
        producer.produce(TOPICO, key=m.key(), value=m.value())
    producer.flush(15)
    print(f"c) {len(leidos)} eventos republicados")

    time.sleep(8)
    despues = http.get(f"{PERFILAMIENTO_URL}/admin/eventos/estado").json()
    no_revocados = []
    for i in range(200):
        cid = cliente_id(a.corrida, i)
        s = http.get(f"{PERFILAMIENTO_URL}/perfiles/{cid}", headers=lector).status_code
        if s != 403:
            no_revocados.append({"i": i, "status": s})
    res = {
        "duplicadosDetectados": despues["duplicados"] - antes["duplicados"],
        "duplicadosEnviados": len(leidos),
        "obsoletosDetectados": despues["obsoletos"] - antes["obsoletos"],
        "obsoletosEnviados": 100,
        "clientesConEstadoFinalIncorrecto": no_revocados,
        "cumple": (despues["duplicados"] - antes["duplicados"] >= len(leidos)
                   and despues["obsoletos"] - antes["obsoletos"] >= 100 and not no_revocados),
    }
    d = Path(a.salida) / a.corrida
    d.mkdir(parents=True, exist_ok=True)
    (d / "c3.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
