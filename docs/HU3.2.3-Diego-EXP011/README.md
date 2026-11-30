# HU3.2.3 · Revocación masiva de consentimiento propagada por eventos (Sprint 3 · EDA)

**Responsable:** Diego Morales · **Atributo:** seguridad · **Experimento:** EXP-011 · **Escenario:** QS-044

ADR: ADR-01 (Kafka), ADR-02 (outbox), ADR-03 (convención de eventos).

## Contenido de la carpeta

| Carpeta / archivo | Qué va |
|---|---|
| `Experimento.txt` | Planeación registrada en Hélix (hipótesis, tácticas y diseño) |
| `scripts/` | Semilla, corridas C1/C2 (`experimento.py`), C3 (`duplicados_orden.py`) y `analisis.py` |
| `infra/` | CloudFormation (`exp011.yaml`), scripts `01`–`05` y `GUIA.md` con el paso a paso en AWS y qué mostrar en el video |
| `resultados/` | Evidencia final de C1, C2 y C3 copiada desde `scripts/resultados/` (CSV, `resumen.md`, `c3.json`, capturas) |
| `Resultados_y_analisis_EXP-011_Diego_Morales.pdf` | Informe de resultados, análisis y conclusión (obligatorio) |

## ASR

Un banco aliado termina su convenio de Open Finance y se revocan **60.000 consentimientos en 10 min**
(100/s) mientras Perfilamiento atiende **100 consultas/s** y su consumidor de eventos se cae 60 s.
Perfilamiento debe dejar de entregar los datos de cada cliente revocado con una **ventana de exposición
p99 ≤ 5 s y máximo ≤ 10 s** (el enunciado pide ≤ 5 min: 30× más exigente), sin revocaciones perdidas,
sin accesos indebidos después de 10 s, sin rechazos falsos y con la consulta en p95 ≤ 300 ms.

## Qué cambia frente al Sprint 2 (EXP-007)

| Sprint 2 (REST) | Sprint 3 (eventos) |
|---|---|
| Perfilamiento le pregunta a Consentimiento por REST y guarda 60 s en caché | Consentimiento publica `ConsentimientoRevocado`; Perfilamiento mantiene una **proyección local** y ya no llama a Consentimiento |
| Nada garantiza que el aviso llegue | **Outbox transaccional**: estado + auditoría + evento en la misma transacción; un relay publica en Kafka |
| Falla cerrada si Consentimiento no responde | **Falla cerrada por frescura**: si el worker no reporta latido en 2 s o tiene lag > 500, `GET /perfiles` responde 503 |
| — | **Consumidor idempotente con orden por cliente**: clave de partición = `clienteId`, `eventoId` único, versión = `efectivoDesde`, commit manual del offset después de aplicar |

## Dónde está cada táctica en el código

| Táctica | Archivo |
|---|---|
| Outbox (tabla `outbox_eventos`, `registrar_evento` dentro de otorgar/revocar) | `services/consentimiento/app/main.py` |
| Relay outbox → Kafka (`FOR UPDATE SKIP LOCKED`, `acks=all`, idempotencia del productor) | `services/consentimiento/app/eventos.py` |
| Worker consumidor (idempotencia, guardia de versión, commit manual, latido y lag) | `services/perfilamiento/app/consumidor.py` |
| Proyección local y guardia de frescura | `services/perfilamiento/app/eventos.py` |
| Autorización con la proyección + 503 por falla cerrada | `services/perfilamiento/app/consentimiento.py` (`_verificar_con_eventos`) |

### Flags

| Servicio | Variable | Valor para el experimento |
|---|---|---|
| Consentimiento | `EVENTOS_ENABLED` | `true` |
| Consentimiento | `KAFKA_BOOTSTRAP`, `KAFKA_TOPICO`, `KAFKA_PARTICIONES` | bróker, `consentimiento.eventos`, `6` |
| Perfilamiento (API) | `CONSENT_CHECK_ENABLED`, `CONSENT_MODE` | `true`, `eventos` |
| Perfilamiento (API) | `FRESCURA_LATIDO_MAX_S`, `FRESCURA_LAG_MAX` | `2`, `500` |
| Perfilamiento (worker) | comando | `python -m app.consumidor` |
| Ambos | `EXPERIMENTO_ADMIN_ENABLED` | `true` (solo en el ambiente del experimento) |

Con los flags apagados todo funciona como en EXP-007.

## Correr en local

```bash
EVENTOS_ENABLED=true CONSENT_CHECK_ENABLED=true CONSENT_MODE=eventos EXPERIMENTO_ADMIN_ENABLED=true \
  docker compose --profile eda up -d --build postgres kafka consentimiento perfilamiento perfilamiento-consumidor

cd docs/HU3.2.3-Diego-EXP011/scripts
pip install -r requirements.txt
export JWT_SECRET=solventa-local

# C1 – Ráfaga
python semilla.py --corrida c1 --revocar 60000 --control 5000
python experimento.py --corrida c1 --revocar 60000 --control 5000
python analisis.py --corrida c1

# C2 – Ráfaga + caos (worker caído 60 s desde el minuto 3)
python semilla.py --corrida c2 --revocar 60000 --control 5000
python experimento.py --corrida c2 --revocar 60000 --control 5000 --caos-en 180 --caos-dur 60 \
  --caos-detener "docker stop solventa-perfilamiento-consumidor" \
  --caos-reanudar "docker start solventa-perfilamiento-consumidor"
python analisis.py --corrida c2

# C3 – Duplicados y orden
python semilla.py --corrida c3 --revocar 200 --control 0
KAFKA_BOOTSTRAP=localhost:19094 python duplicados_orden.py --corrida c3
```

Cada corrida usa ids nuevos (por el nombre de la corrida), así que se pueden repetir sin limpiar la BD.
Los resultados quedan en `scripts/resultados/<corrida>/` (`resumen.md` trae la tabla contra el criterio de aceptación).
Esa carpeta está en `.gitignore` para no subir corridas de prueba: al terminar, copia las corridas definitivas a `../resultados/`.

En AWS es lo mismo cambiando `CONSENTIMIENTO_URL` y `PERFILAMIENTO_URL` (ALB), `KAFKA_BOOTSTRAP` (EC2 de Kafka)
y los comandos de caos (`aws ecs update-service ... --desired-count 0` / `1` sobre el servicio del worker).

## Cómo se mide

- **t0** = `fechaRevocacion` que devuelve Consentimiento (commit de la revocación; viaja en el evento como `efectivoDesde`).
- **t_aplicado** = `aplicado_en` en `eventos_aplicados` de Perfilamiento (`GET /admin/eventos/aplicados.csv`).
- **Ventana de exposición** = desde t0 hasta que Perfilamiento deja de entregar datos de ese cliente: lo primero
  entre t_aplicado y el inicio de un periodo de falla cerrada (503) que se mantenga hasta t_aplicado.
- **Validación externa:** 300 sondas consultan cada 200 ms desde la confirmación hasta el primer 403/503.
- **Accesos indebidos:** respuestas 200 de la carga de fondo a clientes revocados enviadas después de t0 + 10 s.

## Prueba de humo (antes de AWS)

Se corrió todo el flujo a escala reducida (3.000 revocaciones a 100/s, 100 consultas/s) con un bróker
simulado, para validar código y scripts. **No son los resultados del experimento**; esos se toman en AWS
con Kafka real y la escala completa.

| Corrida | Ventana de exposición p99 / máx | Perdidas | Indebidos > 10 s | Observación |
|---|---|---|---|---|
| C1 | 0,08 s / 0,10 s | 0 | 0 | — |
| C2 (worker caído 10 s) | 1,84 s / 2,14 s | 0 | 0 | Sin la falla cerrada, la ventana habría llegado a 11,5 s (aplicación máx.). Costo: 10,5 s de 503 a clientes vigentes |
| C3 | — | — | — | 1.000/1.000 duplicados y 100/100 obsoletos detectados; estado final correcto |
