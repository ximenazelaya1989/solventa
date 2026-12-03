"""EXP-015 - Analiza una corrida y la compara con QS-033.

    python3 analizar.py resultados/r1

Entradas: eventos.csv, k6.csv(.gz), monitor.csv, ordenes.csv, ordenes.json, verificacion.json
Salidas:  resumen.md, resumen.json, latencia_tiempo.png, ritmo_tiempo.png, lag_workers_tiempo.png
"""
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

DIR = sys.argv[1]
ruta = lambda n: os.path.join(DIR, n)  # noqa: E731

ev = pd.read_csv(ruta("eventos.csv"))
ev["ts"] = pd.to_datetime(ev["ts"], utc=True)
m = dict(zip(ev["evento"], ev["ts"]))
t_rep, t_fin_rep = m["reproceso_inicio"], m["reproceso_fin"]

k6_path = ruta("k6.csv.gz") if os.path.exists(ruta("k6.csv.gz")) else ruta("k6.csv")
k = pd.read_csv(k6_path, usecols=["metric_name", "timestamp", "metric_value", "status", "name"], low_memory=False)
dur = k[(k.metric_name == "http_req_duration") & (k.name == "cotizacion")].copy()
dur["ts"] = pd.to_datetime(dur["timestamp"], unit="s", utc=True)
dur["status"] = pd.to_numeric(dur["status"], errors="coerce")


def fase(ts):
    if ts < t_rep:
        return "base"
    if ts <= t_fin_rep:
        return "reproceso"
    return "cola"


dur["fase"] = dur["ts"].map(fase)
filas = []
for f in ["base", "reproceso", "cola"]:
    d = dur[dur.fase == f]
    if d.empty:
        continue
    ok = int((d.status == 201).sum())
    v = d.metric_value
    filas.append({"fase": f, "solicitudes": len(d), "201": ok, "errores": len(d) - ok,
                  "error %": round(100 * (len(d) - ok) / len(d), 3),
                  "p50": round(v.quantile(.5), 1), "p95": round(v.quantile(.95), 1),
                  "p99": round(v.quantile(.99), 1), "max": round(v.max(), 1)})
tabla = pd.DataFrame(filas)

ordenes = json.load(open(ruta("ordenes.json")))
verif = json.load(open(ruta("verificacion.json")))
dur_rep_min = (t_fin_rep - t_rep).total_seconds() / 60
mon = pd.read_csv(ruta("monitor.csv"))
mon["ts"] = pd.to_datetime(mon["ts"], utc=True)
for c in ["lagReproceso", "lagCotizacion", "aplicados", "outboxPendientes", "workersCorriendo", "workersDeseados"]:
    mon[c] = pd.to_numeric(mon[c], errors="coerce")
mon["min"] = (mon["ts"] - t_rep).dt.total_seconds() / 60
mon["aplicados_s"] = mon["aplicados"].diff() / mon["ts"].diff().dt.total_seconds()
w_max = int(mon["workersCorriendo"].max()) if mon["workersCorriendo"].notna().any() else None
w_min = int(mon["workersCorriendo"].min()) if mon["workersCorriendo"].notna().any() else None
sube = mon[(mon.ts >= t_rep) & (mon.workersDeseados > (w_min or 0))]
reaccion_s = round((sube["ts"].iloc[0] - t_rep).total_seconds()) if not sube.empty else None
ritmo_max = float(mon["aplicados_s"].rolling(6, min_periods=1).mean().max())

rep = tabla[tabla.fase == "reproceso"]
p95_rep = float(rep["p95"].iloc[0]) if not rep.empty else None
p99_rep = float(rep["p99"].iloc[0]) if not rep.empty else None
err_rep = float(rep["error %"].iloc[0]) if not rep.empty else None
total = int(ordenes["total"])
criterios = [
    (f"{total:,} perfiles recalculados y aplicados en < 60 min", verif["perfilesRecalculados"] >= total and dur_rep_min < 60,
     f"{verif['perfilesRecalculados']:,} en {dur_rep_min:.1f} min"),
    ("Cotizacion en linea p95 <= 250 ms durante el reproceso", p95_rep is not None and p95_rep <= 250, f"{p95_rep} ms"),
    ("Cotizacion en linea p99 <= 500 ms durante el reproceso", p99_rep is not None and p99_rep <= 500, f"{p99_rep} ms"),
    ("0 eventos perdidos", verif["perdidos"] == 0 and verif["eventosSinPublicar"] == 0
     and verif["muestraFaltaEnVista"] == 0, f"perdidos={verif['perdidos']}, sin publicar={verif['eventosSinPublicar']}, "
     f"muestra sin vista={verif['muestraFaltaEnVista']}/{verif['muestra']}"),
    ("Autoescalado de workers por lag sin intervencion manual", w_max is not None and w_max > (w_min or 0),
     f"de {w_min} a {w_max} tareas; reaccion {reaccion_s} s"),
]

# ---- graficas
plt.figure(figsize=(10, 4))
s = dur.set_index("ts")["metric_value"].resample("30s")
x = (s.quantile(.95).index - t_rep).total_seconds() / 60
plt.plot(x, s.quantile(.95).values, label="p95")
plt.plot(x, s.quantile(.99).values, label="p99", alpha=.7)
plt.axhline(250, color="g", ls="--", lw=1, label="meta p95 250 ms")
plt.axhline(500, color="r", ls="--", lw=1, label="meta p99 500 ms")
plt.axvspan(0, dur_rep_min, color="orange", alpha=.1, label="reproceso")
plt.xlabel("minutos desde el inicio del reproceso"); plt.ylabel("ms"); plt.legend(); plt.grid(alpha=.3)
plt.title("Cotizacion en linea (50/s) durante el reproceso masivo")
plt.tight_layout(); plt.savefig(ruta("latencia_tiempo.png"), dpi=130); plt.close()

orc = pd.read_csv(ruta("ordenes.csv"))
orc["ts"] = pd.to_datetime(orc["ts"], utc=True)
plt.figure(figsize=(10, 4))
plt.plot((orc.ts - t_rep).dt.total_seconds() / 60, orc.ritmo, label="ordenes publicadas/s")
plt.plot(mon["min"], mon["aplicados_s"].rolling(6, min_periods=1).mean(), label="eventos aplicados en Cotizacion/s")
plt.xlabel("minutos desde el inicio del reproceso"); plt.ylabel("por segundo"); plt.legend(); plt.grid(alpha=.3)
plt.title("Ritmo del reproceso")
plt.tight_layout(); plt.savefig(ruta("ritmo_tiempo.png"), dpi=130); plt.close()

fig, ax = plt.subplots(figsize=(10, 4))
ax.plot(mon["min"], mon["lagReproceso"], label="lag workers (perfilamiento-reproceso)")
ax.plot(mon["min"], mon["lagCotizacion"], label="lag Cotizacion (cotizacion-perfiles)")
ax.set_xlabel("minutos desde el inicio del reproceso"); ax.set_ylabel("mensajes"); ax.grid(alpha=.3)
ax2 = ax.twinx()
ax2.step(mon["min"], mon["workersCorriendo"], color="k", where="post", label="workers corriendo")
ax2.set_ylabel("tareas"); ax2.set_ylim(0, 14)
h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
ax.legend(h1 + h2, l1 + l2, loc="upper left"); ax.set_title("Lag y autoescalado de los workers")
fig.tight_layout(); fig.savefig(ruta("lag_workers_tiempo.png"), dpi=130); plt.close(fig)

# ---- resumen
resumen = {"corrida": ordenes["corrida"], "reprocesoMin": round(dur_rep_min, 2), "ritmoMaxAplicados": round(ritmo_max),
           "workersMin": w_min, "workersMax": w_max, "reaccionAutoescaladoS": reaccion_s,
           "fases": filas, "verificacion": verif,
           "criterios": [{"criterio": c, "cumple": bool(ok), "valor": v} for c, ok, v in criterios]}
json.dump(resumen, open(ruta("resumen.json"), "w"), indent=2, default=str)
md = [f"# EXP-015 · corrida {ordenes['corrida']}", "",
      f"- Ordenes publicadas: **{ordenes.get('confirmadas', 0):,}** (pico {ordenes['pico']:,.0f}/s, rampas {ordenes['rampaS']:.0f} s)",
      f"- Duracion del reproceso (primera orden -> lag 0 y outbox vacio): **{dur_rep_min:.1f} min**",
      f"- Ritmo maximo de eventos aplicados en Cotizacion: **{ritmo_max:,.0f}/s**",
      f"- Workers: de **{w_min}** a **{w_max}** tareas; el autoescalado reacciono a los **{reaccion_s} s**", "",
      "## Cotizacion en linea (50/s) por fase", "", tabla.to_markdown(index=False), "",
      "## Integridad", "", "```json", json.dumps(verif, indent=2), "```", "",
      "## Criterios (QS-033)", ""]
md += [f"- {'✅' if ok else '❌'} {c} — {v}" for c, ok, v in criterios]
md += ["", f"**Hipotesis: {'CONFIRMADA' if all(ok for _, ok, _ in criterios) else 'REFUTADA'}**", ""]
open(ruta("resumen.md"), "w").write("\n".join(md))
print("\n".join(md))
