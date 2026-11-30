"""Calcula las metricas de C1/C2 y las compara con el criterio de aceptacion.

  python analisis.py --corrida c1
  python analisis.py --corrida c2

Lee resultados/<corrida>/{revocaciones,accesos,sondas}.csv, descarga de
Perfilamiento /admin/eventos/aplicados.csv y escribe resumen.json y resumen.md.

Definiciones:
  t0 = fechaRevocacion que devuelve Consentimiento (commit de la revocacion).
  t_aplicado = aplicado_en del evento ConsentimientoRevocado en la proyeccion.
  Ventana de exposicion = desde t0 hasta que Perfilamiento deja de entregar datos
  de ese cliente: lo primero entre t_aplicado y el inicio de un periodo de falla
  cerrada (503) que dure hasta t_aplicado. Los periodos de falla cerrada salen de
  las respuestas 503 de la carga de fondo (huecos < 1 s se unen).
"""
import argparse
import csv
import io
import json
import statistics
from datetime import datetime
from pathlib import Path

import httpx

from comun import PERFILAMIENTO_URL, VERIFY

META_P99_S, META_MAX_S, META_P95_MS = 5.0, 10.0, 300.0


def ts(iso: str) -> float:
    # Python 3.9 (la EC2) no acepta el sufijo "Z" en fromisoformat
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def pct(v, p):
    if not v:
        return None
    v = sorted(v)
    k = (len(v) - 1) * p / 100
    f = int(k)
    return v[f] if f == len(v) - 1 else v[f] + (v[f + 1] - v[f]) * (k - f)


def leer(path: Path):
    if not path.exists() or path.stat().st_size == 0:
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def periodos_cerrados(accesos, hueco_s=1.0):
    t503 = sorted(float(a["t_envio"]) for a in accesos if a["status"] == "503")
    periodos = []
    for t in t503:
        if periodos and t - periodos[-1][1] <= hueco_s:
            periodos[-1][1] = t
        else:
            periodos.append([t, t])
    return periodos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corrida", required=True)
    ap.add_argument("--salida", default="resultados")
    ap.add_argument("--aplicados", help="CSV ya descargado (si no, se pide a Perfilamiento)")
    a = ap.parse_args()
    d = Path(a.salida) / a.corrida

    revs = [r for r in leer(d / "revocaciones.csv") if r["status"] == "200"]
    accesos = leer(d / "accesos.csv")
    sondas = leer(d / "sondas.csv")
    if a.aplicados:
        texto = Path(a.aplicados).read_text()
    else:
        texto = httpx.get(f"{PERFILAMIENTO_URL}/admin/eventos/aplicados.csv", timeout=300, verify=VERIFY).text
        (d / "aplicados.csv").write_text(texto)
    aplicados = {}
    for r in csv.DictReader(io.StringIO(texto)):
        if r["tipo"] == "ConsentimientoRevocado" and r["obsoleto"] == "0":
            aplicados.setdefault(r["cliente_id"], ts(r["aplicado_en"]))

    cerrados = periodos_cerrados(accesos)
    t0 = {r["cliente_id"]: ts(r["fecha_revocacion"]) for r in revs}
    ventanas_aplic, ventanas_efect, perdidas = [], [], []
    for cid, t in t0.items():
        ta = aplicados.get(cid)
        if ta is None:
            perdidas.append(cid)
            continue
        ventanas_aplic.append(ta - t)
        fin = ta
        for ini, fin_p in cerrados:  # falla cerrada que cubre desde antes de ta hasta ta
            if ini <= ta and fin_p >= ta - 1.0 and ini < fin:
                fin = max(t, ini)
                break
        ventanas_efect.append(fin - t)

    indebidos, indebidos_cualquiera = [], 0
    for x in accesos:
        if x["grupo"] != "revocado" or x["status"] != "200":
            continue
        t = t0.get(x["cliente_id"])
        if t is None:
            continue
        if float(x["t_envio"]) > t:
            indebidos_cualquiera += 1
            if float(x["t_envio"]) > t + META_MAX_S:
                indebidos.append(x)
    control = [x for x in accesos if x["grupo"] == "control"]
    rechazos_control = {}
    for x in control:
        if x["status"] != "200":
            rechazos_control[x["status"]] = rechazos_control.get(x["status"], 0) + 1
    lat_ok = [float(x["latencia_ms"]) for x in accesos if x["status"] in ("200", "403")]
    v_sondas = [float(s["t_primera_negacion"]) - ts(s["fecha_revocacion"]) for s in sondas if s["t_primera_negacion"]]
    duracion_cerrado = sum(f - i for i, f in cerrados)

    def resumen(v):
        return None if not v else {"n": len(v), "min": min(v), "p50": pct(v, 50), "p95": pct(v, 95),
                                   "p99": pct(v, 99), "max": max(v), "promedio": statistics.mean(v)}

    r = {
        "corrida": a.corrida,
        "revocacionesConfirmadas": len(revs),
        "revocacionesAplicadas": len(revs) - len(perdidas),
        "revocacionesPerdidas": len(perdidas),
        "ventanaExposicionS": resumen(ventanas_efect),
        "ventanaAplicacionS": resumen(ventanas_aplic),
        "ventanaSondasS": resumen(v_sondas),
        "sondasSinNegacion": sum(1 for s in sondas if not s["t_primera_negacion"]),
        "accesosIndebidosDespuesDe10s": len(indebidos),
        "accesosConcedidosDespuesDeT0": indebidos_cualquiera,
        "consultasTotales": len(accesos),
        "consultasControl": len(control),
        "rechazosControl": rechazos_control,
        "periodosFallaCerrada": [{"inicio": i, "fin": f, "duracionS": round(f - i, 2)} for i, f in cerrados],
        "segundosEnFallaCerrada": round(duracion_cerrado, 2),
        "latenciaP95Ms": pct(lat_ok, 95),
        "latenciaP99Ms": pct(lat_ok, 99),
    }
    ve = r["ventanaExposicionS"] or {}
    # En C1 (sin caos) cualquier rechazo a control es falso. En C2 los 503 de la falla
    # cerrada son el costo esperado en disponibilidad; solo cuentan los 403.
    hubo_caos = bool(leer(d / "caos.csv"))
    rechazos_falsos = sum(n for s, n in rechazos_control.items() if s == "403" or not hubo_caos)
    r["criterios"] = {
        "p99 ventana <= 5 s": bool(ve) and ve["p99"] <= META_P99_S,
        "max ventana <= 10 s": bool(ve) and ve["max"] <= META_MAX_S,
        "0 revocaciones perdidas": not perdidas,
        "0 accesos indebidos despues de 10 s": not indebidos,
        "0 rechazos falsos a control": rechazos_falsos == 0,
        "p95 consulta <= 300 ms": r["latenciaP95Ms"] is not None and r["latenciaP95Ms"] <= META_P95_MS,
    }
    r["hipotesis"] = "SE SOSTIENE" if all(r["criterios"].values()) else "REFUTADA"

    (d / "resumen.json").write_text(json.dumps(r, indent=2, default=str))
    fmt = lambda v: "—" if v is None else f"{v:.3f}"
    md = [f"# Resumen corrida {a.corrida}", "",
          "| Métrica | Valor |", "|---|---|",
          f"| Revocaciones confirmadas / aplicadas / perdidas | {r['revocacionesConfirmadas']} / {r['revocacionesAplicadas']} / {r['revocacionesPerdidas']} |"]
    for nombre, clave in (("Ventana de exposición (s)", "ventanaExposicionS"), ("Ventana de aplicación (s)", "ventanaAplicacionS"),
                          ("Ventana medida por sondas (s)", "ventanaSondasS")):
        v = r[clave] or {}
        md.append(f"| {nombre} p50 / p95 / p99 / máx | {fmt(v.get('p50'))} / {fmt(v.get('p95'))} / {fmt(v.get('p99'))} / {fmt(v.get('max'))} |")
    md += [f"| Accesos concedidos después de t0 / después de t0+10 s | {indebidos_cualquiera} / {len(indebidos)} |",
           f"| Consultas totales / control | {len(accesos)} / {len(control)} |",
           f"| Rechazos a control | {rechazos_control or 0} |",
           f"| Tiempo en falla cerrada (s) | {r['segundosEnFallaCerrada']} |",
           f"| Latencia consulta p95 / p99 (ms) | {fmt(r['latenciaP95Ms'])} / {fmt(r['latenciaP99Ms'])} |",
           "", "| Criterio | Cumple |", "|---|---|"]
    md += [f"| {k} | {'✅' if v else '❌'} |" for k, v in r["criterios"].items()]
    md += ["", f"**Hipótesis: {r['hipotesis']}**"]
    (d / "resumen.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
