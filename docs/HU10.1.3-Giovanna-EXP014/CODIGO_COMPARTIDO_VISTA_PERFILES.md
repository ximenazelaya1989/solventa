# Código compartido: PerfilActualizado + vista local de perfiles (EXP-014 / EXP-015 / EXP-016)

> **Para la IA que ayude con EXP-016 (Daniela) o EXP-015 (Génesis).** Lee esto antes de tocar
> `services/perfilamiento` o `services/cotizacion` en la rama `eda`. Este código ya está hecho y probado:
> lo usan **tres** experimentos. No lo reescribas; **configúralo** con variables de entorno y, si
> necesitas algo nuevo, **agrégalo** sin cambiar el comportamiento existente.

Autoría: Giovanna Valle (EXP-014, HU10.1.3). Rama: `eda`.

## 1. Qué hace (patrón: outbox + consumidor idempotente + vista local CQRS)

```
Perfilamiento ── (perfil + fila outbox_eventos, MISMA transacción)
      │ relay (FOR UPDATE SKIP LOCKED, productor idempotente, acks=all)
      ▼
Kafka · perfilamiento.perfiles (12 particiones, clave = clienteId)
      │ grupo cotizacion-perfiles (las particiones se reparten entre réplicas)
      ▼
Cotización ── hilo consumidor ── script Lua atómico en Redis ── commit del offset DESPUÉS
      │
      └─ POST /cotizaciones lee SOLO Redis (perfil:<clienteId>)
```

## 2. Archivos y su dueño

| Archivo | Estado | Regla |
|---|---|---|
| `services/perfilamiento/app/perfiles_eventos.py` | **Compartido, NO reescribir** | Outbox, evento `PerfilActualizado`, relay |
| `services/cotizacion/app/vista_perfiles.py` | **Compartido, NO reescribir** | Consumidor idempotente, vista Redis, lag, perfil por defecto |
| `services/perfilamiento/app/main.py` | Compartido | Solo **agregar** endpoints/funciones al final. No cambiar `crear_perfil`, `recalcular_perfil`, `/admin/perfiles/*`, la columna `version` ni el arranque |
| `services/cotizacion/app/main.py` | Compartido | No cambiar `cotizar`, `_perfil_desde_vista`, `_perfil_desde_rest` ni `/admin/vista/*`. Agregar al final si hace falta |
| `services/perfilamiento/app/open_finance.py` | EXP-009 + EXP-014 | No tocar (`senales_para_calculo` lo usa EXP-014) |
| `services/mock-open-finance/` | Existía desde el sprint de microservicios (EXP-009/EXP-007) | **No tocar** |
| `docker-compose.yml` (bloques `perfilamiento` y `cotizacion`) | Compartido | Solo agregar variables nuevas; no cambiar los valores por defecto |
| `docs/HU10.1.3-Giovanna-EXP014/` | Solo Giovanna | No tocar |

Cada experimento deja sus scripts, infraestructura y resultados **en su propia carpeta de `docs/`**, no en `services/`.

## 3. Contrato del evento (no cambiar campos existentes; se pueden agregar campos nuevos)

```json
{
  "eventoId": "uuid", "tipo": "PerfilActualizado", "version": 3,
  "ocurridoEn": "ISO-8601 UTC", "clienteId": "uuid", "perfilId": "uuid",
  "motivo": "CALCULO | ACTUALIZACION | RECALCULO_MASIVO | SEMILLA",
  "riesgo": { "score": 65.0 }
}
```

- `version` = versión del **perfil** (sube en cada cambio). El consumidor ignora versiones ≤ a la guardada.
- Clave Kafka = `clienteId` (orden por cliente). Sin datos personales en claro.
- `motivo`: EXP-014 usa `CALCULO`, EXP-016 `ACTUALIZACION`, EXP-015 `RECALCULO_MASIVO`, la precarga `SEMILLA`.
  Para publicar con otro motivo: `perfiles_eventos.registrar_evento(db, perfil, "ACTUALIZACION")` dentro de la
  misma transacción que cambia el perfil, y subir `perfil.version` antes.

## 4. Configuración (todo apagado por defecto)

**Perfilamiento**

| Variable | Valor | Nota |
|---|---|---|
| `PERFILES_EVENTOS_ENABLED` | `true` | Activa outbox + relay |
| `KAFKA_BOOTSTRAP` | `host:9092,...` | |
| `KAFKA_TOPICO_PERFILES` | `perfilamiento.perfiles` | Mismo nombre en los 3 experimentos |
| `KAFKA_PERFILES_PARTICIONES` | `12` | |
| `KAFKA_PERFILES_REPLICAS` / `KAFKA_PERFILES_MIN_ISR` | `3` / `2` en AWS (`1`/`1` local) | |
| `EXPERIMENTO_ADMIN_ENABLED` | `true` | Habilita `/admin/*` |

**Cotización**

| Variable | Valor | Nota |
|---|---|---|
| `COTIZACION_MODO` | `vista` | `rest` = llamada síncrona a Perfilamiento (corrida de control/comparación) |
| `REDIS_URL` | `redis://<elasticache>:6379/0` | |
| `KAFKA_BOOTSTRAP`, `KAFKA_TOPICO_PERFILES`, `KAFKA_GRUPO` | `…`, `perfilamiento.perfiles`, `cotizacion-perfiles` | |
| `SCORE_POR_DEFECTO` | `30` | Perfil conservador si el cliente no está en la vista |
| `VISTA_REGISTRAR_APLICADOS` | `true` | Con cargas muy grandes (p. ej. 20 M en EXP-015) poner `false` para no llenar Redis con la lista `vista:aplicados` |
| `EXPERIMENTO_ADMIN_ENABLED` | `true` | |

## 5. Endpoints disponibles para los experimentos

Perfilamiento (con `EXPERIMENTO_ADMIN_ENABLED=true`):
- `POST /admin/perfiles/semilla-eventos` `{"corrida":"x","desde":0,"cantidad":100000}` → perfiles + eventos. Cliente *i* = `uuid5(5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11, "<corrida>:cliente:<i>")`.
- `GET /admin/perfiles/outbox` (total, pendientes, errores del relay) · `GET /admin/perfiles/outbox.csv`
- `POST /admin/perfiles/reinyectar` `{"cantidad":500}` → duplicados con el mismo `eventoId`.
- `POST /perfiles/{clienteId}/recalcular` `{"ajuste":-5}` → consulta Open Finance (con circuit breaker) y publica evento; 503 si Open Finance falla.

Cotización:
- `POST /cotizaciones` → respuesta incluye `origenPerfil` (`vista-local` | `perfil-por-defecto` | `perfilamiento-rest`).
- `GET /admin/vista/estado` (contadores, lag por réplica, perfiles en vista) · `GET /admin/vista/aplicados.csv` · `POST /admin/vista/reset-metricas`.

## 6. Reglas para no pisarse

1. Trabajar en la rama `eda`; hacer `git pull` antes de empezar y antes de cada commit.
2. No renombrar tópico, grupo, claves de Redis (`perfil:*`, `vista:*`) ni campos del evento.
3. Nueva funcionalidad = nuevo flag apagado por defecto. Con todos los flags apagados el servicio debe comportarse igual que antes.
4. El autoescalado (EXP-016) y los workers de reproceso (EXP-015, tópico `perfilamiento.reproceso`) van en la **infra de su carpeta** o en **archivos nuevos**, no modificando los dos módulos compartidos.
5. Si de verdad hay que cambiar algo compartido: avisar a Giovanna antes, y que el cambio sea compatible hacia atrás.
6. Probar local antes de subir:
   ```bash
   COTIZACION_MODO=vista PERFILES_EVENTOS_ENABLED=true EXPERIMENTO_ADMIN_ENABLED=true \
     docker compose up -d --build postgres redis kafka mock-open-finance perfilamiento cotizacion
   curl -X POST localhost:18002/admin/perfiles/semilla-eventos -H 'content-type: application/json' -d '{"corrida":"prueba","cantidad":1000}'
   curl localhost:18001/admin/vista/estado   # aplicados=1000, lagTotal=0
   ```
