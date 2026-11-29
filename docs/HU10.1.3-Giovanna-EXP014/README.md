# HU10.1.3 · Disponibilidad de la cotización ante caída prolongada de Open Finance (Sprint 3 · EDA)

**Responsable:** Giovanna Valle · **Atributo:** disponibilidad · **Experimento:** EXP-014 · **Escenario:** QS-047 (Disponibilidad (2))

Perfilamiento publica `PerfilActualizado` (motivo = `CALCULO`) con outbox en `perfilamiento.perfiles`
(12 particiones, clave `clienteId`); Cotización mantiene una vista local de perfiles en Redis (grupo `cotizacion-perfiles`)
y cotiza sin llamar a Perfilamiento ni a Open Finance. Con Open Finance caído 30 min a 50 cotizaciones/s:
disponibilidad ≥ 99,95 % (≤ 45 fallos de 90.000), p95 ≤ 250 ms, p99 ≤ 500 ms, 0 eventos perdidos o duplicados
y perfiles reflejados en ≤ 60 s tras la recuperación.

ADR: ADR-01 (Kafka), ADR-02 (outbox), ADR-03 (convención de eventos), ADR-04 (vista local CQRS).

## Contenido

| Carpeta / archivo | Qué va |
|---|---|
| `experimento/` | Scripts de carga, inyección de fallas (Open Finance, RebootBroker) y verificación de integridad |
| `resultados/` | Salidas por fase (normal, falla, recuperación, duplicados), capturas de CloudWatch |
| `Resultados_y_analisis_EXP-014_Giovanna_Valle.pdf` | Informe de resultados, análisis y conclusión (obligatorio) |
