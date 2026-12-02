# EXP-014 · corrida c1

## Disponibilidad y latencia por fase

| Fase | Solicitudes | 201 | Fallos | Disponibilidad | p50 | p95 | p99 | máx |
|---|---|---|---|---|---|---|---|---|
| normal | 30000 | 30000 | 0 | 100.0 % | 8.6 | 12.7 | 32.9 | 197.7 |
| falla | 90099 | 90099 | 0 | 100.0 % | 9.0 | 16.1 | 54.5 | 581.0 |
| recuperacion | 29893 | 29893 | 0 | 100.0 % | 10.2 | 23.6 | 103.8 | 554.8 |

## Integridad de eventos

- eventosEnOutbox: **11012**
- sinPublicar: **0**
- perdidos: **0**
- aplicadosDosVeces: **0**
- obsoletosDescartados: **0**
- reinyectados: **500**
- reinyectadosDescartados: **500**
- duplicadosPorReentregaKafka: **0**

## Frescura tras la recuperación (1000 eventos)

p50 = 0.651 s · p95 = 1.363 s · máx = 1.765 s

## Detección

Circuit breaker abierto a más tardar 1.66 s después de que Open Finance dejó de responder (fuente: monitor (cota superior, muestreo ~10 s)).

## Lag de cotizacion-perfiles

Pico = 51 · vuelve a 0 en 9.0 s

Cotizaciones con perfil por defecto: 1

## Criterios (QS-047)

- ✅ Disponibilidad en la falla >= 99.95 %
- ✅ p95 <= 250 ms en todas las fases
- ✅ p99 <= 500 ms en todas las fases
- ✅ 0 eventos perdidos
- ✅ 0 eventos aplicados dos veces
- ✅ Todos los duplicados reinyectados descartados
- ✅ Frescura tras recuperacion <= 60 s
- ✅ Deteccion <= 60 s

**Hipótesis: CONFIRMADA**
