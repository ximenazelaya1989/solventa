"""EXP-012: analiza una corrida y la compara con el criterio de aceptacion de H1.

    python3 analizar.py ~/resultados/tacticas-1

Lee corrida.json, k6-resumen.json, verificacion.json, caida.csv, lag.csv,
siniestros.csv y pagos.csv. Escribe resumen.json, resumen.md y grafica.png.

Tiempo de drenaje (criterio <= 60 s): desde que Pagos vuelve a estar saludable
(t_saludable) hasta que se procesa el ultimo pago de un siniestro aprobado antes
de t_saludable (todo el backlog acumulado). Como la carga sigue entrando a 50/s,
el lag no llega a 0 exacto mientras dura la prueba: como apoyo se reporta
tambien cuando el lag baja de 2 s de trafico (100 mensajes).
"""
import csv
import json
import os
import sys
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

d = sys.argv[1]
leer = lambda n: json.load(open(os.path.join(d, n)))
corrida = leer("corrida.json")
ver = leer("verificacion.json")
k6 = leer("k6-resumen.json")
eventos = corrida.get("modo") == "eventos"
tps = float(corrida.get("tps", 50))

def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None

def filas(nombre):
    p = os.path.join(d, nombre)
    return list(csv.DictReader(open(p))) if os.path.exists(p) else []

# ---- disponibilidad (k6)
chk = k6["metrics"].get("checks", {})
ok, malos = chk.get("passes", 0), chk.get("fails", 0)
enviados = ok + malos
disp = ok / enviados if enviados else 0.0

# ---- caida
caida = {f["evento"]: int(f["ts_ms"]) / 1000 for f in filas("caida.csv")}
t_det, t_sano = caida.get("pagos_detenido"), caida.get("pagos_saludable")
indisp = (t_sano - t_det) if t_det and t_sano else None

# ---- lag
lag = [(int(f["ts_ms"]) / 1000, int(f["lag"]), int(f["dlq"])) for f in filas("lag.csv")]
lag_max = max((l for _, l, _ in lag), default=0)
dlq_nuevos = (lag[-1][2] - lag[0][2]) if lag else ver.get("mensajes_en_dlq", 0)
umbral = int(2 * tps)
drenaje_lag = None
if t_sano:
    for t, l, _ in lag:
        if t >= t_sano and l <= umbral:
            drenaje_lag = t - t_sano
            break

# ---- drenaje y latencia de punta a punta con los tiempos de la BD
sin = {f["id"]: ts(f["fechaReporte"]) for f in filas("siniestros.csv")}
pagos = [(f["siniestroId"], ts(f["fechaProcesado"])) for f in filas("pagos.csv") if f["fechaProcesado"]]
e2e = sorted(tp - sin[s] for s, tp in pagos if s in sin and tp)
pct = lambda xs, q: xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None
drenaje_bd, backlog = None, 0
if eventos and t_det and t_sano:
    del_backlog = [tp for s, tp in pagos if s in sin and sin[s] <= t_sano and tp > t_det]
    backlog = len(del_backlog)
    if del_backlog:
        drenaje_bd = max(0.0, max(del_backlog) - t_sano)

res = {
    "corrida": corrida["nombre"],
    "modo": corrida.get("modo"),
    "aprobaciones_enviadas": enviados,
    "aprobaciones_aceptadas": ok,
    "disponibilidad": disp,
    "perdidos": ver["perdidos_sin_pago"],
    "duplicados": ver["duplicados"],
    "outbox_pendientes": ver["outbox_pendientes"],
    "dlq_nuevos": dlq_nuevos,
    "indisponibilidad_pagos_s": indisp,
    "backlog_eventos": backlog,
    "lag_max": lag_max,
    "drenaje_s": drenaje_bd,
    "drenaje_lag_s": drenaje_lag,
    "e2e_p95_s": pct(e2e, 0.95),
    "e2e_p99_s": pct(e2e, 0.99),
    "e2e_max_s": e2e[-1] if e2e else None,
}
criterios = [
    ("Disponibilidad de Siniestros", f"{disp*100:.4f} %", ">= 99,999 %", disp >= 0.99999),
    ("Pagos perdidos", res["perdidos"], "0", res["perdidos"] == 0),
    ("Pagos duplicados", res["duplicados"], "0", res["duplicados"] == 0),
    ("Drenaje del backlog", f"{drenaje_bd:.1f} s" if drenaje_bd is not None else "n/a", "<= 60 s",
     drenaje_bd is not None and drenaje_bd <= 60),
    ("Mensaje malformado en pagos.dlq", dlq_nuevos, ">= 1", dlq_nuevos >= 1),
]
res["h1_aceptada"] = all(c[3] for c in criterios)
json.dump(res, open(os.path.join(d, "resumen.json"), "w"), indent=2)

fmt = lambda v, u="s": "n/a" if v is None else f"{v:.1f} {u}"
with open(os.path.join(d, "resumen.md"), "w") as f:
    f.write(f"# {corrida['nombre']} ({corrida.get('modo')})\n\n")
    f.write("| Criterio | Medido | Meta | Cumple |\n|---|---|---|---|\n")
    for c in criterios:
        f.write(f"| {c[0]} | {c[1]} | {c[2]} | {'si' if c[3] else 'no'} |\n")
    f.write(f"\n**H1 {'aceptada' if res['h1_aceptada'] else 'rechazada'} en esta corrida.**\n\n")
    f.write(f"- Aprobaciones enviadas / aceptadas: {enviados} / {ok}\n")
    f.write(f"- Indisponibilidad efectiva de Pagos (detenido -> saludable): {fmt(indisp)}\n")
    f.write(f"- Backlog acumulado: {backlog} eventos; lag maximo: {lag_max}\n")
    f.write(f"- Drenaje segun el lag (lag <= {umbral}): {fmt(drenaje_lag)}\n")
    f.write(f"- Aprobacion -> pago de punta a punta: p95 {fmt(res['e2e_p95_s'])}, "
            f"p99 {fmt(res['e2e_p99_s'])}, max {fmt(res['e2e_max_s'])}\n")
    f.write(f"- Outbox pendiente al final: {res['outbox_pendientes']}\n")

# ---- grafica
if lag:
    t0 = lag[0][0]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    a1.plot([t - t0 for t, _, _ in lag], [l for _, l, _ in lag], color="#1f77b4")
    a1.set_ylabel("lag grupo pagos (mensajes)")
    por_seg = {}
    for _, tp in pagos:
        if tp:
            por_seg[int(tp - t0)] = por_seg.get(int(tp - t0), 0) + 1
    fin = max(por_seg, default=0)
    xs = list(range(0, fin + 1))  # los segundos sin pagos (Pagos caido) cuentan como 0
    a2.plot(xs, [por_seg.get(x, 0) for x in xs], color="#2ca02c")
    a2.set_ylabel("pagos procesados / s")
    a2.set_xlabel("segundos desde el inicio")
    for a in (a1, a2):
        for nombre, color in (("pagos_detenido", "red"), ("pagos_saludable", "green")):
            if nombre in caida:
                a.axvline(caida[nombre] - t0, color=color, linestyle="--", linewidth=1)
    a1.set_title(f"{corrida['nombre']}: caida de Pagos y drenaje del backlog")
    fig.tight_layout()
    fig.savefig(os.path.join(d, "grafica.png"), dpi=120)

print(open(os.path.join(d, "resumen.md")).read())
