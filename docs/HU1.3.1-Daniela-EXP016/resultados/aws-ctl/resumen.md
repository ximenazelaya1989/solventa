# EXP-016 · ctl (perfilamiento-rest)

Inicio 2026-12-03T05:54:00Z · objetivo 100,000 cot/min · base 2 min · pico 5 min

| Fase | Solicitudes | p95 ms | p99 ms | Error HTTP | Inválidas |
|---|---:|---:|---:|---:|---:|
| base | 999 | 91.5 | 129.5 | 0.000% | 0.000% |
| rampa | 20,506 | 10000.7 | 10011.3 | 79.460% | 79.460% |
| pico | 120,473 | 10000.6 | 10009.1 | 99.226% | 99.226% |
| bajada | 21,155 | 10000.6 | 10005.3 | 0.000% | 0.000% |

Pico: 24,095 cot/min · creadas (201) 6,227 · filas en BD 89238 · descartadas k6 438366

Escalado: {}

Propagación: {}

| Criterio | |
|---|---|
| p95<=250ms | ❌ |
| p99<=500ms | ❌ |
| error<=0.1% | ❌ |
| carga>=100000/min | ❌ |
| 0 perdidas | ✅ |
