# H4.3.1 · Reprocesamiento masivo de 20 M de perfiles con workers por eventos (Sprint 3 · EDA)

**Responsable:** Génesis Parada · **Atributo:** escalabilidad · **Experimento:** EXP-015 · **Escenario:** QS-033

Las órdenes de reproceso se publican en `perfilamiento.reproceso` (12 particiones, clave `clienteId`); workers de
Perfilamiento que autoescalan por lag (SumOffsetLag de MSK, de 2 a 12 tareas) publican `PerfilActualizado`
(motivo = `RECALCULO_MASIVO`) en `perfilamiento.perfiles`, y Cotización actualiza su vista local.
Meta: 20 M de perfiles en < 60 min, 0 eventos perdidos y la cotización en línea en p95 ≤ 250 ms y p99 ≤ 500 ms.

ADR: ADR-01 (Kafka), ADR-03 (convención de eventos), ADR-04 (vista local CQRS).

## Contenido

| Carpeta / archivo | Qué va |
|---|---|
| `experimento/` | Generador de los 20 M de perfiles y de órdenes de reproceso, script de carga de cotización |
| `resultados/` | Corrida piloto (1 M) y las 2 repeticiones: tiempo total, lag y workers en el tiempo, p95/p99 |
| `Resultados_y_analisis_EXP-015_Genesis_Parada.pdf` | Informe de resultados, análisis y conclusión (obligatorio) |
