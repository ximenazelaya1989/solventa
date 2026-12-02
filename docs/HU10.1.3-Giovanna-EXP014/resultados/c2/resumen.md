# EXP-014 · corrida c2

## Disponibilidad y latencia por fase

| Fase | Solicitudes | 201 | Fallos | Disponibilidad | p50 | p95 | p99 | máx |
|---|---|---|---|---|---|---|---|---|
| normal | 30000 | 30000 | 0 | 100.0 % | 10.3 | 26.9 | 138.9 | 736.7 |
| falla | 90100 | 90100 | 0 | 100.0 % | 9.9 | 24.8 | 139.1 | 1357.0 |
| recuperacion | 29881 | 29881 | 0 | 100.0 % | 9.5 | 21.0 | 121.7 | 1683.8 |

## Integridad de eventos

- eventosEnOutbox: **11016**
- sinPublicar: **0**
- perdidos: **0**
- aplicadosDosVeces: **0**
- obsoletosDescartados: **0**
- reinyectados: **500**
- reinyectadosDescartados: **500**
- duplicadosPorReentregaKafka: **0**

## Frescura tras la recuperación (1000 eventos)

p50 = 0.667 s · p95 = 1.543 s · máx = 1.923 s

## Detección

Circuit breaker abierto a más tardar 4.33 s después de que Open Finance dejó de responder (fuente: monitor (cota superior, muestreo ~10 s)).

## Lag de cotizacion-perfiles

Pico = 1 · vuelve a 0 en 9.0 s

Cotizaciones con perfil por defecto: 2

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
