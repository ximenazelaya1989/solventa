"""EXP-014 - Analisis de una corrida contra la medida de respuesta del QS-047.

    python3 analizar.py resultados/c1

Lee eventos.csv, k6.csv, monitor.csv, outbox.csv, aplicados.csv, reinyectados.json,
open_finance_estado.json y vista_estado.json. Escribe resumen.md, resumen.json y
graficas (latencia_tiempo.png, lag_tiempo.png).
"""
import csv
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime

D = sys.argv[1]
META_DISP = 99.95
META_P95, META_P99 = 250.0, 500.0
META_FRESCURA_S = 60.0
META_DETECCION_S = 60.0


def ruta(n):
    return os.path.join(D, n)


def ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def pct(valores, p):
    if not valores:
        return None
    v = sorted(valores)
    k = max(0, min(len(v) - 1, int(round(p / 100 * len(v) + 0.5)) - 1))
    return v[k]


def leer_csv(n):
    if os.path.exists(ruta(n)):
        with open(ruta(n), newline="") as f:
            return list(csv.DictReader(f))
    if os.path.exists(ruta(n) + ".gz"):  # en el repo k6.csv va comprimido (pesa >100 MB)
        import gzip
        with gzip.open(ruta(n) + ".gz", "rt", newline="") as f:
            return list(csv.DictReader(f))
    return []


# ---------- marcas de la corrida ----------
marcas = {r["evento"]: int(r["ts_ms"]) / 1000 for r in leer_csv("eventos.csv")}
fases = [
    ("normal", marcas.get("carga_inicio"), marcas.get("falla_inicio")),
    ("falla", marcas.get("falla_inicio"), marcas.get("falla_fin")),
    ("recuperacion", marcas.get("falla_fin"), marcas.get("carga_fin")),
]


def fase_de(t):
    for nombre, a, b in fases:
        if a and b and a <= t < b:
            return nombre
    return None


# ---------- disponibilidad y latencia (k6) ----------
por_fase = defaultdict(lambda: {"total": 0, "ok": 0, "lat": [], "codigos": Counter(), "descartadas": 0})
serie = defaultdict(lambda: {"lat": [], "err": 0})  # por ventana de 10 s
for r in leer_csv("k6.csv"):
    t = float(r["timestamp"])
    f = fase_de(t)
    if r["metric_name"] == "dropped_iterations" and f:
        por_fase[f]["descartadas"] += int(float(r["metric_value"]))  # k6 no alcanzo a enviarlas = fallo
    if r["metric_name"] != "http_req_duration" or not f:
        continue
    lat = float(r["metric_value"])
    codigo = r.get("status") or "0"
    pf = por_fase[f]
    pf["total"] += 1
    pf["codigos"][codigo] += 1
    pf["lat"].append(lat)
    if codigo == "201":
        pf["ok"] += 1
    v = int(t // 10) * 10
    serie[v]["lat"].append(lat)
    if codigo != "201":
        serie[v]["err"] += 1

resultado = {"corrida": os.path.basename(D.rstrip("/")), "fases": {}}
for nombre, _a, _b in fases:
    pf = por_fase[nombre]
    enviadas = pf["total"] + pf["descartadas"]
    fallos = enviadas - pf["ok"]
    resultado["fases"][nombre] = {
        "solicitudes": enviadas,
        "exitosas201": pf["ok"],
        "fallos": fallos,
        "disponibilidadPct": round(100 * pf["ok"] / enviadas, 4) if enviadas else None,
        "p50ms": round(pct(pf["lat"], 50), 1) if pf["lat"] else None,
        "p95ms": round(pct(pf["lat"], 95), 1) if pf["lat"] else None,
        "p99ms": round(pct(pf["lat"], 99), 1) if pf["lat"] else None,
        "maxms": round(max(pf["lat"]), 1) if pf["lat"] else None,
        "codigos": dict(pf["codigos"]),
        "descartadasK6": pf["descartadas"],
    }

# ---------- integridad de eventos ----------
outbox = leer_csv("outbox.csv")
aplicados = leer_csv("aplicados.csv")
res_por_evento = defaultdict(list)
for a in aplicados:
    res_por_evento[a["evento_id"]].append(a)
ids_outbox = {o["evento_id"] for o in outbox}
sin_publicar = [o["evento_id"] for o in outbox if not o["publicado_en"]]
perdidos = [i for i in ids_outbox if i not in res_por_evento]
aplicados_dos_veces = [i for i, rs in res_por_evento.items() if sum(r["resultado"] == "APLICADO" for r in rs) > 1]
reinyectados = []
if os.path.exists(ruta("reinyectados.json")):
    with open(ruta("reinyectados.json")) as f:
        reinyectados = json.load(f).get("eventoIds", [])
reiny_detectados = sum(
    1 for i in reinyectados if any(r["resultado"] == "DUPLICADO" for r in res_por_evento.get(i, []))
)
total_duplicados = sum(1 for a in aplicados if a["resultado"] == "DUPLICADO")
resultado["integridad"] = {
    "eventosEnOutbox": len(ids_outbox),
    "sinPublicar": len(sin_publicar),
    "perdidos": len(perdidos),
    "aplicadosDosVeces": len(aplicados_dos_veces),
    "obsoletosDescartados": sum(1 for a in aplicados if a["resultado"] == "OBSOLETO"),
    "reinyectados": len(reinyectados),
    "reinyectadosDescartados": reiny_detectados,
    "duplicadosPorReentregaKafka": total_duplicados - reiny_detectados,
    "ejemplosPerdidos": perdidos[:5],
}

# ---------- frescura tras la recuperacion ----------
t_restaurado = marcas.get("open_finance_restaurado")
frescuras = []
if t_restaurado:
    motivo = {o["evento_id"]: o["motivo"] for o in outbox}
    for a in aplicados:
        if a["resultado"] == "APLICADO" and motivo.get(a["evento_id"]) == "CALCULO" and ts(a["ocurrido_en"]) >= t_restaurado:
            frescuras.append(ts(a["aplicado_en"]) - ts(a["ocurrido_en"]))
resultado["frescura"] = {
    "eventos": len(frescuras),
    "p50s": round(pct(frescuras, 50), 3) if frescuras else None,
    "p95s": round(pct(frescuras, 95), 3) if frescuras else None,
    "maxs": round(max(frescuras), 3) if frescuras else None,
}

# ---------- deteccion (circuit breaker de Perfilamiento) ----------
deteccion = None
# Desde que Open Finance deja de responder de verdad (ECS tarda en detener la tarea).
t_caida = marcas.get("open_finance_caido") or marcas.get("open_finance_apagado")
if os.path.exists(ruta("open_finance_estado.json")) and t_caida:
    with open(ruta("open_finance_estado.json")) as f:
        est = json.load(f)
    trs = [tr for tr in est.get("transiciones", []) if ts(tr["desde"]) >= t_caida]
    # Solo vale si la primera transicion tras la caida es la apertura desde CERRADO:
    # Perfilamiento guarda un historial acotado y en corridas largas la apertura inicial se pierde.
    if trs and trs[0]["estado"] == "ABIERTO" and "pasaron" not in trs[0].get("motivo", "")             and "prueba" not in trs[0].get("motivo", ""):
        deteccion = round(ts(trs[0]["desde"]) - t_caida, 2)
        resultado["deteccionFuente"] = "transiciones del circuit breaker"
if deteccion is None and t_caida and os.path.exists(ruta("monitor.csv")):
    # Respaldo: primera muestra del monitor con el circuito ABIERTO (cota superior, muestreo ~10 s).
    with open(ruta("monitor.csv")) as f:
        for fila in csv.DictReader(f):
            if fila.get("circuito") == "ABIERTO" and ts(fila["ts"]) >= t_caida:
                deteccion = round(ts(fila["ts"]) - t_caida, 2)
                resultado["deteccionFuente"] = "monitor (cota superior, muestreo ~10 s)"
                break
resultado["deteccionS"] = deteccion

# ---------- lag y perfil por defecto ----------
monitor = leer_csv("monitor.csv")
lags = [(ts(m["ts"]), int(m["lagTotal"])) for m in monitor if str(m.get("lagTotal", "")).lstrip("-").isdigit()]
pico = max(lags, key=lambda x: x[1]) if lags else None
vuelta_cero = None
if pico and pico[1] > 0:
    for t, l in lags:
        if t > pico[0] and l == 0:
            vuelta_cero = round(t - pico[0], 1)
            break
resultado["lag"] = {"pico": pico[1] if pico else None, "segundosHastaCero": vuelta_cero}
if os.path.exists(ruta("vista_estado.json")):
    with open(ruta("vista_estado.json")) as f:
        resultado["cotizacionesPorDefecto"] = json.load(f).get("stats", {}).get("cotizacionesPorDefecto", 0)

# ---------- veredicto contra QS-047 ----------
fa = resultado["fases"]["falla"]
ig = resultado["integridad"]
criterios = {
    f"Disponibilidad en la falla >= {META_DISP} %": fa["disponibilidadPct"] is not None and fa["disponibilidadPct"] >= META_DISP,
    f"p95 <= {META_P95:g} ms en todas las fases": all((v["p95ms"] or 0) <= META_P95 for v in resultado["fases"].values()),
    f"p99 <= {META_P99:g} ms en todas las fases": all((v["p99ms"] or 0) <= META_P99 for v in resultado["fases"].values()),
    "0 eventos perdidos": ig["perdidos"] == 0 and ig["sinPublicar"] == 0,
    "0 eventos aplicados dos veces": ig["aplicadosDosVeces"] == 0,
    "Todos los duplicados reinyectados descartados": ig["reinyectados"] == ig["reinyectadosDescartados"],
    f"Frescura tras recuperacion <= {META_FRESCURA_S:g} s": resultado["frescura"]["maxs"] is not None and resultado["frescura"]["maxs"] <= META_FRESCURA_S,
    f"Deteccion <= {META_DETECCION_S:g} s": deteccion is not None and deteccion <= META_DETECCION_S,
}
resultado["criterios"] = criterios
resultado["hipotesis"] = "CONFIRMADA" if all(criterios.values()) else "REFUTADA (ver criterios en falso)"

with open(ruta("resumen.json"), "w") as f:
    json.dump(resultado, f, indent=2, ensure_ascii=False)

# ---------- resumen legible ----------
L = [f"# EXP-014 · corrida {resultado['corrida']}", "", "## Disponibilidad y latencia por fase", "",
     "| Fase | Solicitudes | 201 | Fallos | Disponibilidad | p50 | p95 | p99 | máx |", "|---|---|---|---|---|---|---|---|---|"]
for n, v in resultado["fases"].items():
    L.append(f"| {n} | {v['solicitudes']} | {v['exitosas201']} | {v['fallos']} | {v['disponibilidadPct']} % | "
             f"{v['p50ms']} | {v['p95ms']} | {v['p99ms']} | {v['maxms']} |")
L += ["", "## Integridad de eventos", ""] + [f"- {k}: **{v}**" for k, v in ig.items() if k != "ejemplosPerdidos"]
fr = resultado["frescura"]
L += ["", f"## Frescura tras la recuperación ({fr['eventos']} eventos)", "",
      f"p50 = {fr['p50s']} s · p95 = {fr['p95s']} s · máx = {fr['maxs']} s", "",
      f"## Detección\n\nCircuit breaker abierto a más tardar {deteccion} s después de que Open Finance dejó de responder (fuente: {resultado.get('deteccionFuente')}).", "",
      f"## Lag de cotizacion-perfiles\n\nPico = {resultado['lag']['pico']} · vuelve a 0 en {resultado['lag']['segundosHastaCero']} s", "",
      f"Cotizaciones con perfil por defecto: {resultado.get('cotizacionesPorDefecto')}", "",
      "## Criterios (QS-047)", ""]
L += [f"- {'✅' if ok else '❌'} {k}" for k, ok in criterios.items()]
L += ["", f"**Hipótesis: {resultado['hipotesis']}**"]
with open(ruta("resumen.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("\n".join(L))

# ---------- graficas ----------
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t0 = marcas.get("carga_inicio", 0)
    etiquetas = {"open_finance_apagado": "Open Finance caído", "broker_reinicio": "reinicio broker",
                 "replica_detenida": "réplica detenida", "open_finance_restaurado": "Open Finance vuelve",
                 "duplicados_reinyectados": "duplicados"}

    def marcar(ax):
        for k, txt in etiquetas.items():
            if k in marcas:
                x = (marcas[k] - t0) / 60
                ax.axvline(x, color="gray", ls="--", lw=0.8)
                ax.text(x, ax.get_ylim()[1] * 0.95, txt, rotation=90, va="top", ha="right", fontsize=7)

    xs = sorted(serie)
    fig, ax = plt.subplots(figsize=(11, 4.5))
    ax.plot([(x - t0) / 60 for x in xs], [pct(serie[x]["lat"], 95) for x in xs], label="p95")
    ax.plot([(x - t0) / 60 for x in xs], [pct(serie[x]["lat"], 99) for x in xs], label="p99", alpha=0.7)
    ax.axhline(META_P95, color="tab:blue", ls=":", lw=1)
    ax.axhline(META_P99, color="tab:orange", ls=":", lw=1)
    ax.set_xlabel("minuto de la carga"); ax.set_ylabel("latencia (ms), ventanas de 10 s")
    ax.set_title("EXP-014 · latencia de cotización"); ax.legend(loc="upper left")
    marcar(ax)
    err = [(x, serie[x]["err"]) for x in xs if serie[x]["err"]]
    if err:
        ax2 = ax.twinx()
        ax2.bar([(x - t0) / 60 for x, _ in err], [e for _, e in err], width=0.15, color="red", alpha=0.5)
        ax2.set_ylabel("fallos (no 201)")
    fig.tight_layout(); fig.savefig(ruta("latencia_tiempo.png"), dpi=130)

    if lags:
        fig, ax = plt.subplots(figsize=(11, 3.5))
        ax.plot([(t - t0) / 60 for t, _ in lags], [l for _, l in lags])
        ax.set_xlabel("minuto de la carga"); ax.set_ylabel("lag (mensajes)")
        ax.set_title("EXP-014 · lag del grupo cotizacion-perfiles")
        marcar(ax)
        fig.tight_layout(); fig.savefig(ruta("lag_tiempo.png"), dpi=130)
except ImportError:
    print("(matplotlib no instalado: sin graficas)")
