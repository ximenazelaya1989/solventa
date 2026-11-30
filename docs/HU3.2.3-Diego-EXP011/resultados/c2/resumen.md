# Resumen corrida c2

| Métrica | Valor |
|---|---|
| Revocaciones confirmadas / aplicadas / perdidas | 60000 / 60000 / 0 |
| Ventana de exposición (s) p50 / p95 / p99 / máx | 0.119 / 0.238 / 0.286 / 1.625 |
| Ventana de aplicación (s) p50 / p95 / p99 / máx | 0.153 / 49.757 / 74.510 / 82.951 |
| Ventana medida por sondas (s) p50 / p95 / p99 / máx | 0.234 / 2.545 / 5.017 / 11.893 |
| Accesos concedidos después de t0 / después de t0+10 s | 122 / 0 |
| Consultas totales / control | 63001 / 31237 |
| Rechazos a control | {'503': 4120} |
| Tiempo en falla cerrada (s) | 83.09 |
| Latencia consulta p95 / p99 (ms) | 1531.336 / 4653.121 |

| Criterio | Cumple |
|---|---|
| p99 ventana <= 5 s | ✅ |
| max ventana <= 10 s | ✅ |
| 0 revocaciones perdidas | ✅ |
| 0 accesos indebidos despues de 10 s | ✅ |
| 0 rechazos falsos a control | ✅ |
| p95 consulta <= 300 ms | ❌ |

**Hipótesis: REFUTADA**
