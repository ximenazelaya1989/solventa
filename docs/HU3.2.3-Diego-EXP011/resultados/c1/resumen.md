# Resumen corrida c1

| Métrica | Valor |
|---|---|
| Revocaciones confirmadas / aplicadas / perdidas | 60000 / 60000 / 0 |
| Ventana de exposición (s) p50 / p95 / p99 / máx | 0.137 / 0.243 / 0.299 / 1.090 |
| Ventana de aplicación (s) p50 / p95 / p99 / máx | 0.137 / 0.243 / 0.299 / 1.090 |
| Ventana medida por sondas (s) p50 / p95 / p99 / máx | 0.235 / 1.110 / 3.125 / 5.667 |
| Accesos concedidos después de t0 / después de t0+10 s | 133 / 0 |
| Consultas totales / control | 63001 / 31667 |
| Rechazos a control | 0 |
| Tiempo en falla cerrada (s) | 0 |
| Latencia consulta p95 / p99 (ms) | 333.820 / 3044.680 |

| Criterio | Cumple |
|---|---|
| p99 ventana <= 5 s | ✅ |
| max ventana <= 10 s | ✅ |
| 0 revocaciones perdidas | ✅ |
| 0 accesos indebidos despues de 10 s | ✅ |
| 0 rechazos falsos a control | ✅ |
| p95 consulta <= 300 ms | ❌ |

**Hipótesis: REFUTADA**
