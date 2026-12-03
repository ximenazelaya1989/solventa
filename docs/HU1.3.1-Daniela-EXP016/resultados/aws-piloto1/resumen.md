# EXP-016 · piloto1 (vista-local)

Inicio 2026-12-03T04:19:23Z · objetivo 100,000 cot/min · base 1 min · pico 4 min

| Fase | Solicitudes | p95 ms | p99 ms | Error HTTP | Inválidas |
|---|---:|---:|---:|---:|---:|
| base | 499 | 20.2 | 34.8 | 0.000% | 0.000% |
| rampa | 31,330 | 10000.4 | 10000.9 | 12.100% | 12.100% |
| pico | 168,983 | 10000.6 | 10001.1 | 32.532% | 32.532% |
| bajada | 49,882 | 4029.8 | 5419.5 | 0.000% | 0.000% |

Pico: 42,246 cot/min · creadas (201) 191,930 · filas en BD 250694 · descartadas k6 250305

Escalado: {"alarma_en_s": 294.9, "inicio_rampa_s": 60, "sanos_antes": 1, "deseadas_suben_en_s": 298.9, "primer_destino_nuevo_sano_s": 298.9, "reaccion_s": 4.0, "alarmas_ALARM": [294.9], "max_tareas_sanas": 10, "llega_a_8_sanas_s": 335.0, "llega_a_12_sanas_s": null, "llega_a_16_sanas_s": null}

Propagación: {"actualizados_ok": 100, "aplicados_en_vista": 100, "mediana_s": 0.785, "p95_s": 1.369, "max_s": 1.635}

| Criterio | |
|---|---|
| p95<=250ms | ❌ |
| p99<=500ms | ❌ |
| error<=0.1% | ❌ |
| carga>=100000/min | ❌ |
| 0 perdidas | ✅ |
| autoescalado<=60s | ✅ |
