# H7.2.1 · Desembolso garantizado ante caída de Pagos (Sprint 3 · EDA)

**Responsable:** Ximena Zelaya · **Atributo:** disponibilidad · **Experimento:** EXP-012 · **Escenario:** QS-024

Siniestros publica `SiniestroAprobado` con outbox transaccional en `siniestros.eventos` (clave `siniestroId`);
Pagos lo consume (grupo `pagos`), publica `PagoRealizado` en `pagos.eventos` y envía lo que no puede procesar a `pagos.dlq`.
Ante la caída de Pagos durante 1 min con 50 TPS: disponibilidad de Siniestros ≥ 99,999 %, 0 pagos perdidos,
0 duplicados y backlog drenado en ≤ 60 s.

ADR: ADR-01 (Kafka), ADR-02 (outbox), ADR-03 (convención de eventos).

## Contenido

| Carpeta / archivo | Qué va |
|---|---|
| `experimento/` | Scripts de carga (k6), inyección de fallas y consultas SQL de verificación |
| `resultados/` | Salidas de las corridas (con tácticas y control síncrono), capturas |
| `Resultados_y_analisis_EXP-012_Ximena_Zelaya.pdf` | Informe de resultados, análisis y conclusión (obligatorio) |
