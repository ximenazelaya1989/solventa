# EXP-015 · Resultados (3 de diciembre de 2026, cuenta AWS propia, us-east-2)

Informe: `../Resultados_y_analisis_EXP-015_Genesis_Parada.pdf`.

| Corrida | Qué es | Resultado |
|---|---|---|
| `piloto/` | 1 M de órdenes (pico 6.061/s, rampas de 60 s) | 3,9 min · p95 23,6 ms · p99 45,5 ms · 0 perdidos · workers 2 → 8 |
| `r1/` | 20 M de órdenes con el perfil de QS-033 (60 min) | 60,2 min · p95 36,8 ms · p99 89,4 ms · 0 perdidos · workers 2 → 12 · hipótesis **refutada por 10 s** (ver análisis) |

- `r1/monitor.csv`: estado cada ~33 s (lag de los dos grupos, eventos aplicados en Redis, outbox pendiente, workers).
- `r1/latencia_30s.csv`: p50/p95/p99/máx de la cotización en línea por ventanas de 30 s (calculado de `k6.csv.gz`).
- `graficas/`: figuras del informe. `capturas/`: terminal de CloudShell durante la ejecución.
- Datos crudos completos (k6.csv.gz de 8,5 MB, monitor.csv cada 5 s, ordenes.csv, logs) en el bucket S3
  `solventa-exp015-resultados-96x9yxshfbtf/resultados/` de la cuenta de Génesis.
