# EXP-014 · corrida c3

## Disponibilidad y latencia por fase

| Fase | Solicitudes | 201 | Fallos | Disponibilidad | p50 | p95 | p99 | máx |
|---|---|---|---|---|---|---|---|---|
| normal | 30000 | 30000 | 0 | 100.0 % | 10.2 | 21.8 | 107.1 | 703.9 |
| falla | 90050 | 90050 | 0 | 100.0 % | 10.0 | 19.6 | 82.0 | 1006.7 |
| recuperacion | 29928 | 29928 | 0 | 100.0 % | 9.5 | 14.4 | 30.4 | 151.9 |

## Integridad de eventos

- eventosEnOutbox: **11015**
- sinPublicar: **0**
- perdidos: **0**
- aplicadosDosVeces: **0**
- obsoletosDescartados: **0**
- reinyectados: **500**
- reinyectadosDescartados: **500**
- duplicadosPorReentregaKafka: **0**

## Frescura tras la recuperación (1000 eventos)

p50 = 0.655 s · p95 = 1.316 s · máx = 2.07 s

## Detección

Circuit breaker abierto a más tardar 5.8 s después de que Open Finance dejó de responder (fuente: monitor (cota superior, muestreo ~10 s)).

## Lag de cotizacion-perfiles

Pico = 2 · vuelve a 0 en 9.8 s

Cotizaciones con perfil por defecto: 0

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
