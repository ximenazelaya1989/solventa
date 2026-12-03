# EXP-016 · r2 (vista-local)

Inicio 2026-12-03T05:01:29Z · objetivo 100,000 cot/min · base 5 min · pico 15 min

| Fase | Solicitudes | p95 ms | p99 ms | Error HTTP | Inválidas |
|---|---:|---:|---:|---:|---:|
| base | 2,499 | 17.3 | 51.4 | 0.000% | 0.000% |
| rampa | 50,084 | 88.9 | 1386.4 | 0.000% | 0.000% |
| pico | 1,495,920 | 1768.6 | 5454.3 | 0.000% | 0.000% |
| bajada | 50,299 | 20.6 | 276.3 | 0.000% | 0.000% |

Pico: 99,728 cot/min · creadas (201) 1,598,802 · filas en BD 1598802 · descartadas k6 4197

Escalado: {"alarma_en_s": 588.9, "inicio_rampa_s": 300, "sanos_antes": 12, "deseadas_suben_en_s": 593.3, "primer_destino_nuevo_sano_s": 633.3, "reaccion_s": 44.4, "alarmas_ALARM": [588.9], "max_tareas_sanas": 15, "llega_a_8_sanas_s": -3.0, "llega_a_12_sanas_s": -3.0, "llega_a_16_sanas_s": null}

Propagación: {"actualizados_ok": 1000, "aplicados_en_vista": 1000, "mediana_s": 0.624, "p95_s": 1.066, "max_s": 1.667}

| Criterio | |
|---|---|
| p95<=250ms | ❌ |
| p99<=500ms | ❌ |
| error<=0.1% | ✅ |
| carga>=100000/min | ✅ |
| 0 perdidas | ✅ |
| autoescalado<=60s | ✅ |
