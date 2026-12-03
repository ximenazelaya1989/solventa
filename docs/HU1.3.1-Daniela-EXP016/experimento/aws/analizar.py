"""Analiza una corrida de EXP-016: resumen k6 por fase y por minuto, monitor (tareas, ALB, alarma, lag),
metricas de CloudWatch (CPU de Cotizacion, ALB) y propagacion de los 1.000 perfiles actualizados.
Uso: python3 analizar.py <carpeta de la corrida>   -> resumen.json, resumen.md y graficas PNG."""
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

d = Path(sys.argv[1])
meta = json.loads((d / "meta.json").read_text())
k6 = json.loads((d / "k6_resumen.json").read_text())["metrics"]
from datetime import timezone as _tz
ts = lambda s: datetime.fromtimestamp(s, _tz.utc) if isinstance(s, (int, float)) else datetime.fromisoformat(s.replace("Z", "+00:00"))
t0 = ts(meta["inicio"])


def m(nombre, campo):
    v = k6.get(nombre)
    return None if v is None else v.get(campo)


fases = {}
for f in ("base", "rampa", "pico", "bajada"):
    n = m(f"http_reqs{{fase:{f}}}", "count") or 0
    fases[f] = {
        "solicitudes": n,
        "p95_ms": m(f"http_req_duration{{fase:{f}}}", "p(95)"),
        "p99_ms": m(f"http_req_duration{{fase:{f}}}", "p(99)"),
        "error_http": m(f"http_req_failed{{fase:{f}}}", "value"),
        "invalidas": m(f"cotizacion_invalida{{fase:{f}}}", "value"),
    }
pico_min = meta["pico_min"]
fases["pico"]["cot_min"] = round(fases["pico"]["solicitudes"] / pico_min) if pico_min else None
minutos = []
mm = 0
while f"http_reqs{{minuto:{mm}}}" in k6:
    minutos.append({"minuto": mm, "solicitudes": m(f"http_reqs{{minuto:{mm}}}", "count"),
                    "p95_ms": m(f"http_req_duration{{minuto:{mm}}}", "p(95)"),
                    "p99_ms": m(f"http_req_duration{{minuto:{mm}}}", "p(99)"),
                    "error": m(f"http_req_failed{{minuto:{mm}}}", "value")})
    mm += 1
creadas = m("cotizaciones_creadas", "count") or 0
filas_bd = meta.get("filas_bd")
mon = list(csv.DictReader((d / "monitor.csv").open()))
for r in mon:
    r["s"] = (ts(r["t"]) - t0).total_seconds()

# Reaccion del autoescalado: alarma -> ALARM (historial de CloudWatch) y primer destino nuevo sano en el ALB
escalado = {}
hist = d / "alarma_historial.json"
if hist.exists():
    items = json.loads(hist.read_text()).get("AlarmHistoryItems", [])
    cambios = sorted(((ts(i["Timestamp"]), json.loads(i["HistoryData"])) for i in items if i["HistoryItemType"] == "StateUpdate"), key=lambda x: x[0])
    alarm = [t for t, h in cambios if h["newState"]["stateValue"] == "ALARM" and t >= t0]
    if alarm:
        ta = alarm[0]
        antes = [r for r in mon if ts(r["t"]) <= ta]
        previas = set()
        for r in antes:
            previas |= set(r.get("ips_sanas", "").split())
        base_sanos = int(antes[-1]["sanos_alb"]) if antes else int(mon[0]["sanos_alb"])
        if mon[0].get("ips_sanas") is not None:
            nuevo = next((r for r in mon if ts(r["t"]) > ta and set(r["ips_sanas"].split()) - previas), None)
        else:
            nuevo = next((r for r in mon if ts(r["t"]) > ta and int(r["sanos_alb"]) > base_sanos), None)
        deseadas = next((r for r in mon if ts(r["t"]) > ta - __import__("datetime").timedelta(seconds=5) and int(r["deseadas"]) > int(antes[-1]["deseadas"] if antes else 0)), None)
        escalado = {
            "alarma_en_s": round((ta - t0).total_seconds(), 1),
            "inicio_rampa_s": meta["base_min"] * 60,
            "sanos_antes": base_sanos,
            "deseadas_suben_en_s": round(deseadas["s"], 1) if deseadas else None,
            "primer_destino_nuevo_sano_s": round(nuevo["s"], 1) if nuevo else None,
            "reaccion_s": round(nuevo["s"] - (ta - t0).total_seconds(), 1) if nuevo else None,
            "alarmas_ALARM": [round((t - t0).total_seconds(), 1) for t in alarm],
            "max_tareas_sanas": max(int(r["sanos_alb"]) for r in mon),
        }
        for n in (8, 12, 16):
            r = next((r for r in mon if int(r["sanos_alb"]) >= n), None)
            escalado[f"llega_a_{n}_sanas_s"] = round(r["s"], 1) if r else None

# Propagacion de las actualizaciones (ocurridoEn -> aplicado en Redis)
prop = {}
act = d / "actualizaciones.csv"
if act.exists() and (d / "aplicados.csv").exists():
    pedidos = {r["cliente_id"]: r for r in csv.DictReader(act.open()) if r["estado"] == "ok"}
    lat = []
    for r in csv.DictReader((d / "aplicados.csv").open()):
        if r["cliente_id"] in pedidos and r["resultado"] == "APLICADO" and ts(r["ocurrido_en"]) >= t0:
            lat.append((ts(r["aplicado_en"]) - ts(r["ocurrido_en"])).total_seconds())
    lat.sort()
    prop = {"actualizados_ok": len(pedidos), "aplicados_en_vista": len(lat),
            "mediana_s": round(median(lat), 3) if lat else None,
            "p95_s": round(lat[int(0.95 * (len(lat) - 1))], 3) if lat else None,
            "max_s": round(lat[-1], 3) if lat else None}

pico = fases["pico"]
criterios = {
    "p95<=250ms": pico["p95_ms"] is not None and pico["p95_ms"] <= 250,
    "p99<=500ms": pico["p99_ms"] is not None and pico["p99_ms"] <= 500,
    "error<=0.1%": (pico["error_http"] or 0) <= 0.001 and (pico["invalidas"] or 0) <= 0.001,
    "carga>=100000/min": (pico.get("cot_min") or 0) >= 0.99 * meta["tasa"] and meta["tasa"] >= 100000,
    "0 perdidas": filas_bd is not None and filas_bd >= creadas,
}
if meta["origen"] == "vista-local":
    criterios["autoescalado<=60s"] = escalado.get("reaccion_s") is not None and escalado["reaccion_s"] <= 60
resumen = {"meta": meta, "fases": fases, "minutos": minutos, "creadas_201": creadas, "filas_bd": filas_bd,
           "perdidas": (creadas - filas_bd) if filas_bd is not None else None,
           "descartadas_k6": m("dropped_iterations", "count") or 0, "vus_max": m("vus_max", "max"),
           "por_defecto": m("cotizacion_perfil_por_defecto", "count") or 0,
           "escalado": escalado, "propagacion": prop, "criterios": criterios,
           "confirmada": all(criterios.values())}
(d / "resumen.json").write_text(json.dumps(resumen, indent=2, ensure_ascii=False))

# Graficas
fig, ax = plt.subplots(3, 1, figsize=(10, 9), sharex=True)
x = [r["minuto"] + 0.5 for r in minutos]
ax[0].plot(x, [r["p95_ms"] for r in minutos], "o-", label="p95")
ax[0].plot(x, [r["p99_ms"] for r in minutos], "s-", label="p99")
ax[0].axhline(250, ls="--", c="C0", lw=.8); ax[0].axhline(500, ls="--", c="C1", lw=.8)
ax[0].set_yscale("log"); ax[0].set_ylabel("ms (k6)"); ax[0].legend(); ax[0].set_title(f"EXP-016 · {meta['corrida']} · {meta['origen']}")
ax[1].plot(x, [r["solicitudes"] for r in minutos], "o-", c="C2"); ax[1].set_ylabel("cotizaciones/min")
ax[2].step([r["s"] / 60 for r in mon], [int(r["deseadas"]) for r in mon], where="post", label="deseadas")
ax[2].step([r["s"] / 60 for r in mon], [int(r["sanos_alb"]) for r in mon], where="post", label="sanas en ALB")
for s in escalado.get("alarmas_ALARM", []):
    ax[2].axvline(s / 60, c="r", lw=.8)
ax[2].set_ylabel("tareas"); ax[2].set_xlabel("minuto de la corrida"); ax[2].legend()
cpu = d / "cpu.json"
if cpu.exists():
    pts = sorted(json.loads(cpu.read_text()).get("Datapoints", []), key=lambda p: p["Timestamp"])
    a2 = ax[2].twinx()
    a2.plot([(ts(p["Timestamp"]) - t0).total_seconds() / 60 + .5 for p in pts], [p["Average"] for p in pts], "k:", label="CPU %")
    a2.set_ylabel("CPU promedio %"); a2.set_ylim(0, 100)
for a in ax:
    for s in (meta["base_min"], meta["base_min"] + 1, meta["base_min"] + 1 + meta["pico_min"]):
        a.axvline(s, c="gray", lw=.6, ls=":")
fig.tight_layout(); fig.savefig(d / "corrida.png", dpi=110)

ok = lambda b: "✅" if b else "❌"
md = [f"# EXP-016 · {meta['corrida']} ({meta['origen']})", "",
      f"Inicio {meta['inicio']} · objetivo {meta['tasa']:,} cot/min · base {meta['base_min']} min · pico {meta['pico_min']} min", "",
      "| Fase | Solicitudes | p95 ms | p99 ms | Error HTTP | Inválidas |", "|---|---:|---:|---:|---:|---:|"]
for f, v in fases.items():
    md.append(f"| {f} | {v['solicitudes']:,} | {v['p95_ms'] or 0:.1f} | {v['p99_ms'] or 0:.1f} | {(v['error_http'] or 0):.3%} | {(v['invalidas'] or 0):.3%} |")
md += ["", f"Pico: {pico.get('cot_min') or 0:,} cot/min · creadas (201) {creadas:,} · filas en BD {filas_bd} · descartadas k6 {resumen['descartadas_k6']}", "",
       f"Escalado: {json.dumps(escalado, ensure_ascii=False)}", "", f"Propagación: {json.dumps(prop, ensure_ascii=False)}", "",
       "| Criterio | |", "|---|---|"] + [f"| {k} | {ok(v)} |" for k, v in criterios.items()]
(d / "resumen.md").write_text("\n".join(md) + "\n")
print("\n".join(md))
