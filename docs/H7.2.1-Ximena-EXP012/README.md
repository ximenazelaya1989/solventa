# H7.2.1 · Desembolso garantizado ante caída de Pagos (Sprint 3 · EDA)

**Responsable:** Ximena Zelaya · **Atributo:** disponibilidad · **Experimento:** EXP-012 · **Escenario:** QS-048 (H7.2.1 · Disponibilidad (2))

ADR: ADR-01 (Kafka), ADR-02 (outbox), ADR-03 (convención de eventos).

## ASR

Pagos se cae por completo durante **1 minuto** mientras se aprueban indemnizaciones a **50 TPS**
(unos 3.000 eventos acumulados). Siniestros debe seguir aceptando aprobaciones con disponibilidad
**≥ 99,999 %**, con **0 pagos perdidos**, **0 duplicados**, el backlog **drenado en ≤ 60 s** después
de que Pagos vuelve y el mensaje malformado en **`pagos.dlq`**.

El enunciado pide 99,99 % en operación normal. Frente al EXP-006 (Sprint 2: caída de 1 de 2 réplicas
y failover de 2-4 s a 10 TPS) la falla es total, 15-30× más larga, con 5× la carga y un nueve más.

## Qué cambia frente al Sprint 2 (EXP-006)

| Sprint 2 (síncrono) | Sprint 3 (eventos) |
|---|---|
| Siniestros llama a Pagos por HTTP y espera la confirmación | Siniestros guarda la aprobación y el evento `SiniestroAprobado` en **una transacción** (outbox) y responde **202** sin esperar a Pagos |
| Reintentos con backoff dentro de 30 s: una caída más larga pierde la orden | Los eventos quedan **retenidos en Kafka** (factor 3, `min.insync.replicas=2`) y Pagos retoma desde su último offset confirmado |
| Redundancia activa de Pagos (2 réplicas) | Pagos consume **12 particiones** (10 en paralelo, 5 mensajes por bloque) para drenar el backlog a ≥ 100 msg/s |
| — | Mensajes que fallan 3 veces van a **`pagos.dlq`** sin bloquear la partición |
| Idempotencia por llave (táctica) | Se conserva como **mecanismo heredado**: `UNIQUE` por llave y por `eventoId` (Kafka entrega al menos una vez) |

## Dónde está cada táctica en el código

| Táctica | Archivo |
|---|---|
| Outbox: aprobación + evento en la misma transacción (`outbox_eventos`) | `services/siniestros/src/indemnizaciones/indemnizaciones.service.ts` (`aprobarConEvento`), `services/siniestros/src/entities/outbox-evento.entity.ts` |
| Relay outbox → Kafka (`FOR UPDATE SKIP LOCKED`, `acks=all`, productor idempotente, clave `siniestroId`) | `services/siniestros/src/eventos/relay.service.ts` |
| Retención de eventos y consumo desde el último offset (grupo `pagos`, commit después de procesar) | `services/pagos/src/eventos/consumidor-siniestros.service.ts` |
| Consumo concurrente por particiones y por bloques | mismo archivo (`partitionsConsumedConcurrently`, `CONSUMO_CONCURRENCIA_LOTE`) |
| DLQ `pagos.dlq` tras 3 intentos (solo errores permanentes; los transitorios reintentan el lote) | mismo archivo (`procesarMensaje`, `enviarADlq`) |
| Idempotencia heredada (`UNIQUE` en `claveIdempotencia` y `eventoId`) | `services/pagos/src/entities/pago.entity.ts`, `services/pagos/src/pagos/pagos.service.ts` |
| Siniestros marca el siniestro como pagado al recibir `PagoRealizado` (grupo `siniestros`) | `services/siniestros/src/eventos/consumidor-pagos.service.ts` |
| Kafka de 3 brokers, factor 3, `min.insync.replicas=2` | `experimento/infra/exp012.yaml` (recurso `Kafka`) |

### Flags

| Servicio | Variable | Tácticas | Control |
|---|---|---|---|
| Siniestros y Pagos | `EVENT_DRIVEN_ENABLED` | `true` | `false` (flujo síncrono con reintentos del EXP-006) |
| Siniestros y Pagos | `KAFKA_BOOTSTRAP`, `KAFKA_REPLICAS`, `KAFKA_MIN_ISR` | brokers, `3`, `2` | — |
| Pagos | `CONSUMO_PARTICIONES_PARALELAS`, `CONSUMO_CONCURRENCIA_LOTE`, `DLQ_MAX_INTENTOS` | `10`, `5`, `3` | — |
| Ambos | `EXPERIMENTO_ADMIN_ENABLED` | `true` (`GET /admin/eventos/estado`) | `true` |

Con `EVENT_DRIVEN_ENABLED=false` (valor por defecto) ambos servicios se comportan como en el EXP-006.

Eventos (ADR-03): `SiniestroAprobado` en `siniestros.eventos` (12 particiones, clave `siniestroId`) y
`PagoRealizado` en `pagos.eventos`; campos `eventoId`, `tipo`, `version`, `ocurridoEn` e ids, sin datos personales.

## Contenido

```
experimento/
  local/docker-compose.yml   ensayo en tu PC con Docker (Postgres, Kafka, Siniestros, Pagos, pasarela)
  infra/exp012.yaml          CloudFormation: RDS, Kafka (3 brokers en EC2), ECS, ALBs, EC2 de carga
  scripts/                   PowerShell, se corren en tu PC
    01-publicar-imagenes.ps1   build y push a ECR (etiqueta exp012)
    02-desplegar.ps1           crea/actualiza la pila (-Modo eventos | control)
    03-copiar-a-ec2.ps1        sube carga/ a la EC2 / baja los resultados (-Traer)
    04-eliminar.ps1            borra todo
  carga/                     se corren en la EC2 de carga
    ejecutar_corrida.sh        una corrida completa
    carga.js                   k6: 50 aprobaciones/s durante 10 min (30.000)
    inyectar_caida.sh          minuto 5: Pagos a 0 tareas, mensaje malformado, restauración a ~60 s
    publicar_malformado.py     mensaje inválido en siniestros.eventos
    monitor_lag.py             lag del grupo pagos y mensajes en pagos.dlq cada 2 s
    verificar.py               pérdidas, duplicados, outbox y DLQ (cruza siniestros_db con pagos_db)
    analizar.py                resumen.md, resumen.json y grafica.png de la corrida
    comparar.py                tabla de todas las corridas
resultados/                  corridas definitivas y el PDF de resultados y análisis
```

## Paso 0 · Ensayo local (Docker Desktop abierto)

```powershell
cd docs\H7.2.1-Ximena-EXP012\experimento\local
docker compose up -d --build
curl.exe -X POST localhost:19104/siniestros/indemnizaciones -H "content-type: application/json" -d "{\"monto\":1000}"
docker compose stop pagos        # caída total: Siniestros sigue respondiendo 202
curl.exe -X POST localhost:19104/siniestros/indemnizaciones -H "content-type: application/json" -d "{\"monto\":1000}"
docker compose start pagos       # Pagos retoma y paga lo acumulado
curl.exe localhost:19104/admin/eventos/estado
curl.exe localhost:19103/admin/eventos/estado
docker compose down -v
```

## Paso 1 · Credenciales

Learner Lab → **Start Lab** → **AWS Details → AWS CLI → Show**: copiar el bloque en
`C:\Users\ximen\.aws\credentials`. **Download PEM** → guardar `labsuser.pem`.

## Paso 2 · Imágenes y despliegue

```powershell
cd docs\H7.2.1-Ximena-EXP012\experimento\scripts
.\01-publicar-imagenes.ps1
.\02-desplegar.ps1 -DbPassword "ClaveExp012Segura"          # ≈ 10-15 min
.\03-copiar-a-ec2.ps1 -Llave C:\Users\ximen\Downloads\labsuser.pem
ssh -i C:\Users\ximen\Downloads\labsuser.pem ec2-user@<IP que imprime el script>
```

## Paso 3 · Corridas (en la EC2)

```bash
cd ~/carga
# Smoke test: 1 TPS, sin caída real (T_CAIDA mayor que la duración)
TPS=1 DURACION=60s T_CAIDA=999 ./ejecutar_corrida.sh smoke
# Piloto: mide cuánto tarda Pagos en volver (S_ARRANQUE) y calibra el consumidor
TPS=10 DURACION=240s T_CAIDA=60 ./ejecutar_corrida.sh piloto
grep -E "orden_restaurar|pagos_saludable" ~/resultados/piloto/caida.log   # S_ARRANQUE = diferencia
# Tres corridas con tácticas
S_ARRANQUE=<medido> ./ejecutar_corrida.sh tacticas-1   # y -2, -3
```

Prueba de control (en tu PC): `.\02-desplegar.ps1 -DbPassword "ClaveExp012Segura" -Modo control`,
esperar a que las tareas se reemplacen y en la EC2 `S_ARRANQUE=<medido> ./ejecutar_corrida.sh control-1` (y -2, -3).

Al terminar: `python3 comparar.py ~/resultados`, en tu PC `.\03-copiar-a-ec2.ps1 -Llave ... -Traer`
y **`.\04-eliminar.ps1`** para no gastar créditos.

## Cómo se mide

- **Disponibilidad:** respuestas 202 (tácticas) o 201 (control) / aprobaciones enviadas, según k6.
- **Pérdidas:** siniestros aprobados sin pago procesado en `pagos_db` después de que el sistema converge.
- **Duplicados:** siniestros con más de un pago (agrupando por `siniestroId`).
- **Indisponibilidad de Pagos:** desde que ECS reporta 0 tareas hasta que el target de Pagos queda *healthy* en el ALB (`caida.csv`).
- **Drenaje:** desde que Pagos queda saludable hasta que se procesa el último pago de un siniestro aprobado
  antes de ese instante (tiempos de la BD). Como la carga sigue entrando a 50/s el lag no llega a 0 exacto
  durante la prueba, así que como apoyo se reporta cuándo el lag baja de 2 s de tráfico (100 mensajes).
- **DLQ:** mensajes nuevos en `pagos.dlq` durante la corrida (debe aparecer el malformado).

## Prueba de humo (antes de AWS)

Se validó el código con Postgres real y un **bróker simulado** en memoria (en el entorno de prueba no había
forma de bajar Kafka). **No son los resultados del experimento**: esos se toman en AWS con Kafka real.

| Corrida | Disponibilidad | Perdidos | Duplicados | Backlog | Drenaje | DLQ | Observación |
|---|---|---|---|---|---|---|---|
| Eventos, 50 TPS, Pagos caído 31 s | 100 % (4.438/4.438) | 0 | 0 | 1.546 | 8,4 s | 1 | 2 eventos re-entregados tras el SIGKILL, absorbidos por la idempotencia |
| Control síncrono, 50 TPS, Pagos caído 20 s | 55,2 % (1.088/1.971) | — | — | — | — | — | Las aprobaciones durante la caída agotan el presupuesto de reintentos |
