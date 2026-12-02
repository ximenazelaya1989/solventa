# EXP-014 · corrida ctl

## Disponibilidad y latencia por fase

| Fase | Solicitudes | 201 | Fallos | Disponibilidad | p50 | p95 | p99 | máx |
|---|---|---|---|---|---|---|---|---|
| normal | 5999 | 5999 | 0 | 100.0 % | 75.6 | 98.8 | 310.7 | 711.0 |
| falla | 23988 | 23983 | 5 | 99.9792 % | 20.6 | 79.5 | 791.6 | 2899.8 |
| recuperacion | 0 | 0 | 0 | None % | None | None | None | None |

## Integridad de eventos

- eventosEnOutbox: **10016**
- sinPublicar: **0**
- perdidos: **10016**
- aplicadosDosVeces: **0**
- obsoletosDescartados: **0**
- reinyectados: **500**
- reinyectadosDescartados: **0**
- duplicadosPorReentregaKafka: **0**

## Frescura tras la recuperación (0 eventos)

p50 = None s · p95 = None s · máx = None s

## Detección

Circuit breaker abierto a más tardar 0.64 s después de que Open Finance dejó de responder (fuente: monitor (cota superior, muestreo ~10 s)).

## Lag de cotizacion-perfiles

Pico = 0 · vuelve a 0 en None s

Cotizaciones con perfil por defecto: 0

## Criterios (QS-047)

- ✅ Disponibilidad en la falla >= 99.95 %
- ✅ p95 <= 250 ms en todas las fases
- ❌ p99 <= 500 ms en todas las fases
- ❌ 0 eventos perdidos
- ✅ 0 eventos aplicados dos veces
- ❌ Todos los duplicados reinyectados descartados
- ❌ Frescura tras recuperacion <= 60 s
- ✅ Deteccion <= 60 s

**Hipótesis: REFUTADA (ver criterios en falso)**
