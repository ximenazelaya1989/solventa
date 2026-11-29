# HU1.3.1 · Pico de cotización con vista local de perfiles (CQRS) y autoescalado (Sprint 3 · EDA)

**Responsable:** Daniela Pineda · **Atributo:** escalabilidad · **Experimento:** EXP-016 · **Escenario:** QS-012

Perfilamiento publica `PerfilActualizado` (motivo = `ACTUALIZACION`) con outbox en `perfilamiento.perfiles`;
Cotización consume el tópico (grupo `cotizacion-perfiles`), guarda los perfiles en Redis y escala con step scaling
(alarma de CPU de un periodo, de 4 a 16 tareas). Campaña de 500 → 100.000 cotizaciones/min en 1 min, sostenida 15 min:
p95 ≤ 250 ms, p99 ≤ 500 ms, error ≤ 0,1 %, 0 cotizaciones perdidas y autoescalado en ≤ 60 s.

ADR: ADR-01 (Kafka), ADR-03 (convención de eventos), ADR-04 (vista local CQRS).

## Contenido

| Carpeta / archivo | Qué va |
|---|---|
| `experimento/` | Script de k6 (rampa 500 → 100.000 cot/min), precarga de 100.000 perfiles, actualización de 1.000 perfiles |
| `resultados/` | Corrida de comparación (síncrona) y las 3 repeticiones: p95/p99, error, tareas y CPU en el tiempo |
| `Resultados_y_analisis_EXP-016_Daniela_Pineda.pdf` | Informe de resultados, análisis y conclusión (obligatorio) |
