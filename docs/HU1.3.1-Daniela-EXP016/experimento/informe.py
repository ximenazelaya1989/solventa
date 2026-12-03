import csv
import json
import sys
from pathlib import Path
from statistics import mean


serie = Path(sys.argv[1])
filas = list(csv.DictReader((serie / "metricas.csv").open()))
eventos = [json.loads(linea) for linea in (serie / "eventos.jsonl").read_text().splitlines()]
grupo = {modo: [fila for fila in filas if fila["corrida"].endswith(modo)] for modo in ("rest", "vista")}
assert len(filas) >= 5 and all(len(muestras) == 2 for muestras in grupo.values())


def promedio(modo, campo):
    return mean(float(fila[campo]) for fila in grupo[modo])


tabla = "".join(
    f"<tr><td>{fila['corrida']}</td><td>{fila['objetivo_min']}</td><td>{fila['alcanzada_min']}</td>"
    f"<td>{fila['completadas']}</td><td>{float(fila['p95_ms']):.1f}</td><td>{float(fila['p99_ms']):.1f}</td>"
    f"<td>{float(fila['error_http']):.1%}</td><td>{float(fila['invalidas']):.1%}</td><td>{fila['descartadas']}</td></tr>"
    for fila in filas
)
pagina = f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>EXP-016 · Daniela Pineda</title>
<style>@page{{size:A4;margin:17mm}}*{{box-sizing:border-box}}body{{font:11pt/1.45 Helvetica,Arial;color:#182e3a}}
h1{{font-size:25pt;line-height:1.08}}h2{{font-size:15pt;color:#095b69;margin:16pt 0 5pt}}p{{margin:6pt 0}}
small{{color:#506570}}table{{border-collapse:collapse;width:100%;font-size:8pt}}th,td{{padding:5pt 2pt;text-align:right;border-bottom:1px solid #bacbd0}}
td:first-child,th:first-child{{text-align:left}}th{{background:#e1eeef}}section{{break-before:page}}
pre{{white-space:pre-wrap;background:#eff4f4;padding:10pt;font:9pt/1.6 monospace}}code{{font-size:9pt}}</style>
<small>SOLVENTA · HU1.3.1 / QS-012 · Daniela Pineda</small><h1>Cotización con vista local de perfiles</h1>
<h2>Resultado en Docker</h2><p>A {grupo['rest'][0]['objetivo_min']} cotizaciones/min, el promedio de los p95 de las dos corridas fue
{promedio('rest','p95_ms'):.1f} ms en REST y {promedio('vista','p95_ms'):.1f} ms en CQRS.
Para p99 fue {promedio('rest','p99_ms'):.1f} y {promedio('vista','p99_ms'):.1f} ms, respectivamente.</p>
<h2>Calibración y comparación</h2><p>Pilotos REST de 15 s. Se eligió la mayor tasa ensayada con cero descartes y respuestas válidas.
Cada comparación duró 30 s con 40 usuarios virtuales disponibles, una réplica por servicio, el mismo producto y la misma secuencia de 1.000 clientes.
El orden REST, CQRS, CQRS, REST reduce el sesgo por calentamiento. Cada corrida recalculó los mismos cinco perfiles.</p>
<table><tr><th>Corrida</th><th>Objetivo/min</th><th>Real/min</th><th>Total</th><th>p95 ms</th><th>p99 ms</th><th>HTTP err.</th><th>Inválidas</th><th>Desc.</th></tr>{tabla}</table>
<p><small>Tasa real = iteraciones completadas × 60 / segundos programados. Una iteración envía una cotización. La validez exige HTTP 201, ID, cliente y origen esperados. Los percentiles miden duración HTTP desde k6.</small></p>
<h2>Actualizaciones bajo carga</h2><p>Redis mostró {len(eventos)} cambios de evento durante las dos corridas CQRS. Se verificó por cliente que el ID del evento cambió y que el score proyectado coincidía con el recálculo. Los IDs y versiones están en eventos.jsonl. El endpoint de recálculo emite el motivo CALCULO; el motivo ACTUALIZACION del diseño queda pendiente.</p>
<h2>Alcance de la evidencia</h2><p>Las muestras describen esta Mac y ventanas cortas con datos compartidos. Los cinco perfiles actualizados acumulan versiones entre corridas.
QS-012 exige 100.000/min durante 15 min, p95 ≤ 250 ms, p99 ≤ 500 ms, error ≤ 0,1 %, cero pérdidas y escalado en ≤ 60 s.
Faltan la conciliación de persistencia y la campaña completa en AWS.</p>
<section><small>EXP-016 · Arquitectura y reproducción</small><h1>Cómo se obtuvo la evidencia</h1>
<h2>1 · Vista lógica</h2><pre>k6 → Cotización → PostgreSQL (cotizaciones)
       ├ REST → Perfilamiento → PostgreSQL (perfiles)
       └ CQRS → Redis (proyección por cliente)</pre>
<h2>2 · Vista de proceso</h2><pre>Recálculo → Open Finance simulado → Perfilamiento
  → transacción [perfil + outbox] → relay → Kafka
  → consumidor cotizacion-perfiles → Redis → commit del offset
  → próxima cotización lee el perfil actualizado</pre>
<h2>3 · Vista de despliegue</h2><pre>Mac / Docker Desktop / red exp016_default
  k6 → cotizacion ×1 → perfilamiento ×1 → mock-open-finance
  Almacenamiento: Redis · PostgreSQL (dos bases lógicas)
  Mensajería: Kafka, un broker · perfilamiento.perfiles
AWS propuesto: ECS Cotización (4–16 tareas) ← step scaling
                  ↑ alarma de CPU (CloudWatch, un periodo)</pre>
<h2>Reproducción</h2><p>Desde la raíz, con Docker Desktop activo y el puerto 18001 libre para Cotización:</p>
<pre>export EXPERIMENTO_ADMIN_ENABLED=true PERFILES_EVENTOS_ENABLED=true
docker compose -p exp016 up -d --build kafka redis mock-open-finance cotizacion
docker pull grafana/k6:0.57.0
python3 docs/HU1.3.1-Daniela-EXP016/experimento/comparar.py</pre>
<p>Cada serie crea su propio conjunto de UUID y conserva los resúmenes k6, logs, métricas CSV y evidencia Redis en resultados/mac-*. La serie de este informe es <code>{serie.name}</code>.</p>
<h2>Limitación del laboratorio AWS</h2><p>STS autenticó. ECS ListClusters y Application Auto Scaling DescribeScalableTargets devolvieron AccessDeniedException, y CloudWatch GetMetricStatistics devolvió AccessDenied. La política voc-cancel-cred contenía una denegación explícita. Solicitar al docente una sesión habilitada para ECS, Application Auto Scaling y métricas CloudWatch en us-east-1. Las operaciones de escritura quedan por comprobar.</p></section></html>"""
(serie / "informe.html").write_text(pagina)
