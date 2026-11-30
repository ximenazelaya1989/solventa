"""EXP-012: tabla comparativa de todas las corridas (tacticas vs control).

    python3 comparar.py ~/resultados
Escribe comparacion.md en la carpeta de resultados."""
import json
import os
import sys

raiz = sys.argv[1]
filas = []
for n in sorted(os.listdir(raiz)):
    p = os.path.join(raiz, n, "resumen.json")
    if os.path.exists(p):
        filas.append(json.load(open(p)))

f = lambda v, u="": "n/a" if v is None else (f"{v:.1f}{u}" if isinstance(v, float) else f"{v}{u}")
with open(os.path.join(raiz, "comparacion.md"), "w") as out:
    out.write("| Corrida | Modo | Disponibilidad | Perdidos | Duplicados | Backlog | Drenaje | DLQ | H1 |\n")
    out.write("|---|---|---|---|---|---|---|---|---|\n")
    for r in filas:
        out.write(f"| {r['corrida']} | {r['modo']} | {r['disponibilidad']*100:.4f} % | {r['perdidos']} | "
                  f"{r['duplicados']} | {r['backlog_eventos']} | {f(r['drenaje_s'], ' s')} | {r['dlq_nuevos']} | "
                  f"{'aceptada' if r['h1_aceptada'] else 'rechazada'} |\n")
print(open(os.path.join(raiz, "comparacion.md")).read())
