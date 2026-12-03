# HU1.3.1 · Pico de cotización con vista local de perfiles (CQRS) y autoescalado (Sprint 3 · EDA)

**Responsable:** Daniela Pineda · **Atributo:** escalabilidad · **Experimento:** EXP-016 · **Escenario:** QS-012

Perfilamiento publica `PerfilActualizado` (motivo = `ACTUALIZACION`) con outbox en `perfilamiento.perfiles`;
Cotización consume el tópico (grupo `cotizacion-perfiles`), guarda los perfiles en Redis y escala con step scaling
(alarma de CPU de un periodo, de 4 a 16 tareas). Campaña de 500 → 100.000 cotizaciones/min en 1 min, sostenida 15 min:
p95 ≤ 250 ms, p99 ≤ 500 ms, error ≤ 0,1 %, 0 cotizaciones perdidas y autoescalado en ≤ 60 s.

ADR: ADR-01 (Kafka), ADR-03 (convención de eventos), ADR-04 (vista local CQRS).

## Resultado (AWS Academy, 3 de diciembre de 2026)

**Hipótesis refutada.** En las 3 repeticiones Cotización sostuvo ~99.750 cot/min durante 15 min con 0 cotizaciones
perdidas, y la vista local reflejó los 1.000 perfiles actualizados en ~0,6 s (mediana). Además, la primera tarea nueva
quedó sana 43–47 s después de la alarma. Pero el p95 del pico fue de 0,76–1,8 s y el p99 de 4,1–9,8 s, y la alarma de
CPU tardó 4,6–5 min en dispararse. La comparación síncrona (REST) colapsó, con 99 % de errores.
ADR-04 se confirma; el escalado reactivo por CPU, tal como está, no cumple el escenario. Detalle en el PDF.

| Corrida | cot/min (pico) | p95 ms | p99 ms | Error | Perdidas | ALARM → tarea nueva sana |
|---|---:|---:|---:|---:|---:|---:|
| r1 | 99.728 | 1.817 | 4.130 | 0,00 % | 0 | 47 s |
| r2 | 99.728 | 1.769 | 5.454 | 0,00 % | 0 | 44 s |
| r3 | 99.773 | 763 | 9.813 | 0,98 % | 0 | 43 s |
| ctl (REST, 2 tareas) | 24.095 intentadas | 10.001 | 10.009 | 99,2 % | 0 | — |

## Contenido

| Carpeta / archivo | Qué va |
|---|---|
| `experimento/aws/` | Scripts de AWS: k6 (`campana.js`), precarga, actualizaciones, monitor, orquestador y análisis. Paso a paso en su `README.md` |
| `experimento/infra/exp016.yaml` | CloudFormation (ECS Fargate + step scaling, Kafka en EC2, RDS, Redis, ALB, EC2 de carga) |
| `experimento/*.py`, `carga.js` | Verificación funcional local con Docker (humo y comparación corta) |
| `resultados/aws-piloto1`, `aws-r1..r3`, `aws-ctl` | Datos crudos y `resumen.md` de cada corrida en AWS, con gráfica `corrida.png` |
| `resultados/humo-local.md`, `mac-*` | Pruebas locales previas |
| `Resultados_y_analisis_EXP-016_Daniela_Pineda.pdf` | Informe de resultados, análisis y conclusión |
