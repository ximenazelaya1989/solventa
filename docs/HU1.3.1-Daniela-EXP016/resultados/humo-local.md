# EXP-016 · Verificación funcional local

Docker Desktop 29.7.2, proyecto Compose `exp016`. Cada prueba sembró un cliente, emitió una cotización, recalculó el perfil con el simulador Open Finance y consultó hasta observar el nuevo score. Ambas terminaron con código 0.

| Origen confirmado en la respuesta | Score inicial → actualizado | Prima inicial → actualizada | ID de la cotización actualizada |
|---|---:|---:|---|
| vista-local | 40 → 51,5 | 195 → 186,38 | 97badbc5-be65-4fed-b000-ff32f77e3eb2 |
| perfilamiento-rest | 40 → 50,67 | 195 → 187 | d5ae1719-bd9a-41d5-997a-24ad2dc35d9a |

El primer intento de recálculo devolvió HTTP 503 mientras el simulador estaba apagado. Para reproducir desde la raíz:

```sh
export EXPERIMENTO_ADMIN_ENABLED=true PERFILES_EVENTOS_ENABLED=true
COTIZACION_MODO=vista docker compose -p exp016 up -d --build kafka redis mock-open-finance cotizacion
python3 docs/HU1.3.1-Daniela-EXP016/experimento/humo.py vista-local
COTIZACION_MODO=rest docker compose -p exp016 up -d --no-deps cotizacion
python3 docs/HU1.3.1-Daniela-EXP016/experimento/humo.py perfilamiento-rest
```

Esperar a que Cotización responda en `localhost:18001/health` antes de cada prueba. El generador produjo 100.000 UUID distintos. Los objetivos de latencia, errores, pérdidas y tiempo de escalado siguen pendientes de medición en AWS.
