# EXP-015 · Cómo correr el experimento (AWS, cuenta propia, desde CloudShell)

Escenario QS-033 (H4.3.1, escalabilidad). Hipótesis y diseño: Hélix → EXP-015.

## Qué hay aquí

| Carpeta | Contenido | Elemento del modelo |
|---|---|---|
| `infra/exp015.yaml` | CloudFormation: workers de reproceso (2..12, autoescalado por lag), API de Perfilamiento tras ALB interno, Cotización ×4 tras ALB público, Kafka 3 brokers (EC2), RDS, ElastiCache Redis, EC2 de carga | Despliegue · Microservicios |
| `scripts/` | Bash para CloudShell: desplegar, activar, entrar a la EC2 de carga, pausar, eliminar | herramientas |
| `carga/` | En la EC2 de carga: precarga de 20 M, órdenes de reproceso, k6, monitor, métrica de lag, verificación y análisis | herramientas |

Código del experimento: **solo archivos nuevos**. El código compartido de EXP-014 (`perfiles_eventos.py`,
`vista_perfiles.py`, `main.py`) se usa sin cambios, configurado por variables de entorno.

## Tácticas → código

| Táctica | Dónde |
|---|---|
| Consumidores competidores con particionamiento (12 particiones, clave `clienteId`) | `services/perfilamiento/app/reproceso.py` (`crear_consumidor`, grupo `perfilamiento-reproceso`) |
| Autoescalado de workers según el lag | `infra/exp015.yaml` (`WorkersEscalable`, `WorkersSubir`, `AlarmaLagAlto`) + `carga/lag_cloudwatch.py` (publica `SumOffsetLag`) |
| Aislamiento de recursos (workers aparte de la API en línea) | `infra/exp015.yaml` (`WorkersServicio`, sin ALB) |
| Publicar-suscribir + vista local CQRS (`PerfilActualizado`, motivo `RECALCULO_MASIVO`) | `reproceso.py` (`procesar_lote` → outbox) + relay compartido `perfiles_eventos.py` + `vista_perfiles.py` |
| Consumidor idempotente (offset después de la BD / de Redis) | `reproceso.py` (`consumidor.commit` tras `procesar_lote`) y `vista_perfiles.py` (Lua) |

ADR-01: Kafka en EC2 (la métrica de lag que MSK publicaría sola la publica `lag_cloudwatch.py`).

## Paso a paso (AWS CloudShell, región us-east-2)

```bash
git clone -b exp015-genesis https://github.com/ximenazelaya1989/solventa.git
cd "solventa/docs/H4.3.1-Génesis-EXP015/experimento/scripts"
./01-desplegar.sh <ClaveBD>     # ~15 min (RDS y Redis); la EC2 de carga construye las imágenes
./02-activar.sh                 # espera las imágenes y enciende los servicios
./03-entrar-carga.sh            # terminal en la EC2 de carga
```

En la EC2 de carga (`~/solventa/docs/H4.3.1-Génesis-EXP015/experimento/carga`), dentro de `tmux`:

```bash
TOTAL=20000000 ./sembrar_masivo.sh     # 20 M de perfiles en Perfilamiento (~20 min)
python3 preparar_linea.py              # 10.000 clientes de la cotización en línea, en la vista
CORRIDA=piloto TOTAL=1000000 RAMPA_S=60 BASE_S=120 ./ejecutar_corrida.sh   # ~6 min
CORRIDA=r1 ./ejecutar_corrida.sh       # ~75 min: 10 min base + 60 min de reproceso + cola
```

Cada corrida deja en `resultados/<corrida>/`: `resumen.md` (criterios ✅/❌ contra QS-033), `resumen.json`,
`latencia_tiempo.png`, `ritmo_tiempo.png`, `lag_workers_tiempo.png`, `k6.csv.gz`, `monitor.csv`, `ordenes.csv`,
`verificacion.json`, y los sube al bucket `ResultadosBucket` de la pila.

Al terminar: `./04-pausar.sh` (apaga ECS) o `./05-eliminar.sh` (borra todo).
