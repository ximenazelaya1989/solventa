# EXP-016 · r3 (vista-local)

Inicio 2026-12-03T05:25:44Z · objetivo 100,000 cot/min · base 5 min · pico 15 min

| Fase | Solicitudes | p95 ms | p99 ms | Error HTTP | Inválidas |
|---|---:|---:|---:|---:|---:|
| base | 2,499 | 15.6 | 36.7 | 0.000% | 0.000% |
| rampa | 50,231 | 25.7 | 85.6 | 0.000% | 0.000% |
| pico | 1,496,602 | 763.2 | 9812.9 | 0.979% | 0.979% |
| bajada | 50,270 | 102.8 | 1554.0 | 0.000% | 0.000% |

Pico: 99,773 cot/min · creadas (201) 1,584,954 · filas en BD 1599602 · descartadas k6 3397

Escalado: {"alarma_en_s": 573.9, "inicio_rampa_s": 300, "sanos_antes": 12, "deseadas_suben_en_s": 578.3, "primer_destino_nuevo_sano_s": 617.3, "reaccion_s": 43.4, "alarmas_ALARM": [573.9], "max_tareas_sanas": 15, "llega_a_8_sanas_s": -3.7, "llega_a_12_sanas_s": -3.7, "llega_a_16_sanas_s": null}

Propagación: {"actualizados_ok": 1000, "aplicados_en_vista": 1000, "mediana_s": 0.589, "p95_s": 1.055, "max_s": 1.855}

| Criterio | |
|---|---|
| p95<=250ms | ❌ |
| p99<=500ms | ❌ |
| error<=0.1% | ❌ |
| carga>=100000/min | ✅ |
| 0 perdidas | ✅ |
| autoescalado<=60s | ✅ |
