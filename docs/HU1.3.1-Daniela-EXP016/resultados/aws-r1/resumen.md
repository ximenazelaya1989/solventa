# EXP-016 · r1 (vista-local)

Inicio 2026-12-03T04:31:16Z · objetivo 100,000 cot/min · base 5 min · pico 15 min

| Fase | Solicitudes | p95 ms | p99 ms | Error HTTP | Inválidas |
|---|---:|---:|---:|---:|---:|
| base | 2,499 | 19.8 | 68.5 | 0.000% | 0.000% |
| rampa | 49,597 | 1400.5 | 2441.8 | 0.000% | 0.000% |
| pico | 1,495,915 | 1816.5 | 4130.0 | 0.000% | 0.000% |
| bajada | 50,297 | 25.5 | 85.2 | 0.000% | 0.000% |

Pico: 99,728 cot/min · creadas (201) 1,598,308 · filas en BD 1598308 · descartadas k6 4691

Escalado: {"alarma_en_s": 601.9, "inicio_rampa_s": 300, "sanos_antes": 12, "deseadas_suben_en_s": 608.5, "primer_destino_nuevo_sano_s": 649.0, "reaccion_s": 47.1, "alarmas_ALARM": [601.9], "max_tareas_sanas": 15, "llega_a_8_sanas_s": -3.2, "llega_a_12_sanas_s": -3.2, "llega_a_16_sanas_s": null}

Propagación: {"actualizados_ok": 1000, "aplicados_en_vista": 1000, "mediana_s": 0.627, "p95_s": 1.06, "max_s": 1.567}

| Criterio | |
|---|---|
| p95<=250ms | ❌ |
| p99<=500ms | ❌ |
| error<=0.1% | ✅ |
| carga>=100000/min | ✅ |
| 0 perdidas | ✅ |
| autoescalado<=60s | ✅ |
