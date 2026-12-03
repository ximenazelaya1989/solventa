# H4.3.1 · Reprocesamiento masivo de 20 M de perfiles con workers por eventos (Sprint 3 · EDA)

**Responsable:** Génesis Parada · **Atributo:** escalabilidad · **Experimento:** EXP-015 · **Escenario:** QS-033

Las órdenes de reproceso se publican en `perfilamiento.reproceso` (12 particiones, clave `clienteId`); workers de
Perfilamiento que autoescalan por lag (métrica SumOffsetLag en CloudWatch, de 2 a 12 tareas) publican `PerfilActualizado`
(motivo = `RECALCULO_MASIVO`) en `perfilamiento.perfiles`, y Cotización actualiza su vista local.
Meta: 20 M de perfiles en < 60 min, 0 eventos perdidos y la cotización en línea en p95 ≤ 250 ms y p99 ≤ 500 ms.

ADR: ADR-01 (Kafka), ADR-03 (convención de eventos), ADR-04 (vista local CQRS).

## Contenido de la carpeta

| Carpeta / archivo | Qué va |
|---|---|
| `Experimento.txt` | Planeación registrada en Hélix (hipótesis, tácticas y diseño) |
| `experimento/` | CloudFormation (`infra/exp015.yaml`), scripts `00`–`05` para CloudShell y `carga/` (precarga de 20 M, órdenes de reproceso, k6, monitor, métrica de lag, verificación y análisis). Paso a paso en `experimento/README.md` |
| `resultados/` | Evidencia final: corrida piloto (1 M) y corrida r1 (20 M) con resúmenes y series, `graficas/` y `capturas/` de la ejecución |
| `Resultados_y_analisis_EXP-015_Genesis_Parada.pdf` | Informe de resultados, análisis y conclusión (obligatorio) |
| `Resultados_y_analisis_EXP-015_Genesis_Parada.docx` | Versión editable del informe |

## Resultado

| Criterio (QS-033) | Resultado | ¿Cumple? |
|---|---|---|
| 20 M de perfiles en < 60 min | 60,2 min | No (por 10 s) |
| Cotización en línea p95 ≤ 250 ms durante el reproceso | 36,8 ms | Sí |
| Cotización en línea p99 ≤ 500 ms durante el reproceso | 89,4 ms | Sí |
| 0 eventos perdidos | 20.000.000 publicados = aplicados | Sí |
| Autoescalado sin intervención manual | 2 → 12 workers, reacción 88 s | Sí |

**Hipótesis: refutada** (el único criterio incumplido lo fue por 10 s, porque el perfil de carga del escenario dura justo 60 min; ver el análisis en el informe).
