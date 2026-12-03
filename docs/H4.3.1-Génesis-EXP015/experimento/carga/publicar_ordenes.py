"""EXP-015 - Publica las ordenes de reproceso en perfilamiento.reproceso con el perfil del escenario.

Perfil de carga (QS-033): sube de 0 al PICO en RAMPA_S, se mantiene y baja a 0 en RAMPA_S.
El tiempo en el pico se calcula para que el area sea TOTAL ordenes:
    TOTAL = PICO * (RAMPA_S + pico_s)   ->   20 M con PICO 6.061/s y rampas de 5 min = 60 min

    python3 publicar_ordenes.py resultados/r1          # TOTAL, PICO, RAMPA_S del entorno
    TOTAL=1000000 PICO=6061 RAMPA_S=60 python3 publicar_ordenes.py resultados/piloto

Escribe <dir>/ordenes.csv (cada 5 s: enviadas, confirmadas, ritmo) y <dir>/ordenes.json (marcas).
"""
import csv
import json
import os
import sys
import time
import uuid

from confluent_kafka import Producer

from comun import CORRIDA_MASIVA, KAFKA_BOOTSTRAP, TOPICO_REPROCESO, ahora_iso, cliente, crear_topico

SALIDA = sys.argv[1]
TOTAL = int(os.environ.get("TOTAL", "20000000"))
PICO = float(os.environ.get("PICO", "6061"))
RAMPA_S = float(os.environ.get("RAMPA_S", "300"))
DESDE = int(os.environ.get("DESDE", "0"))
FUENTE = os.environ.get("FUENTE", "open-data-v2")
CORRIDA = os.environ.get("CORRIDA", "r1")

os.makedirs(SALIDA, exist_ok=True)
PICO_S = max(0.0, TOTAL / PICO - RAMPA_S)
DURACION = 2 * RAMPA_S + PICO_S


def objetivo(t: float) -> float:
    """Ordenes que deberian haberse enviado a los t segundos (integral del perfil)."""
    if t <= 0:
        return 0
    if RAMPA_S > 0 and t <= RAMPA_S:
        return PICO * t * t / (2 * RAMPA_S)
    base = PICO * RAMPA_S / 2
    if t <= RAMPA_S + PICO_S:
        return base + PICO * (t - RAMPA_S)
    base += PICO * PICO_S
    if t >= DURACION:
        return TOTAL
    r = t - RAMPA_S - PICO_S
    return base + PICO * r - PICO * r * r / (2 * RAMPA_S)


crear_topico(TOPICO_REPROCESO)
confirmadas = 0
fallidas = 0


def acuse(err, _msg):
    global confirmadas, fallidas
    if err is None:
        confirmadas += 1
    else:
        fallidas += 1


p = Producer({
    "bootstrap.servers": KAFKA_BOOTSTRAP,
    "acks": "all",
    "enable.idempotence": True,
    "linger.ms": 20,
    "batch.num.messages": 10000,
    "queue.buffering.max.messages": 2000000,
    "compression.type": "lz4",
})

print(f"Ordenes: {TOTAL:,} | pico {PICO:,.0f}/s | rampas {RAMPA_S:.0f} s | pico {PICO_S:.0f} s | "
      f"duracion {DURACION / 60:.1f} min | topico {TOPICO_REPROCESO}")
marcas = {"corrida": CORRIDA, "desde": DESDE, "total": TOTAL, "pico": PICO, "rampaS": RAMPA_S, "picoS": PICO_S,
          "inicio": ahora_iso()}
t0 = time.monotonic()
enviadas = 0
ultimo_log = 0.0
ultimo_env = 0
with open(os.path.join(SALIDA, "ordenes.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["ts", "segundo", "enviadas", "confirmadas", "ritmo"])
    while enviadas < TOTAL:
        t = time.monotonic() - t0
        meta = min(TOTAL, int(objetivo(t)))
        while enviadas < meta:
            i = DESDE + enviadas
            cid = cliente(i, CORRIDA_MASIVA)
            valor = json.dumps({"ordenId": str(uuid.uuid4()), "corrida": CORRIDA, "clienteId": cid,
                                "fuente": FUENTE}).encode()
            try:
                p.produce(TOPICO_REPROCESO, key=cid.encode(), value=valor, on_delivery=acuse)
            except BufferError:
                p.poll(0.05)
                continue
            enviadas += 1
            if enviadas % 5000 == 0:
                p.poll(0)
        p.poll(0.01)
        if t - ultimo_log >= 5:
            ritmo = (enviadas - ultimo_env) / max(t - ultimo_log, 0.001)
            w.writerow([ahora_iso(), round(t, 1), enviadas, confirmadas, round(ritmo)])
            f.flush()
            print(f"  t={t:6.0f}s enviadas={enviadas:,} confirmadas={confirmadas:,} ritmo={ritmo:,.0f}/s")
            ultimo_log, ultimo_env = t, enviadas
    p.flush(120)
    w.writerow([ahora_iso(), round(time.monotonic() - t0, 1), enviadas, confirmadas, 0])

marcas.update(fin=ahora_iso(), enviadas=enviadas, confirmadas=confirmadas, fallidas=fallidas)
with open(os.path.join(SALIDA, "ordenes.json"), "w") as f:
    json.dump(marcas, f, indent=2)
print("Listo:", marcas)
sys.exit(0 if fallidas == 0 else 1)
