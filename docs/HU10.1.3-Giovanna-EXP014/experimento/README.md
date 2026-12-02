# EXP-014 · Cómo correr el experimento en AWS Academy

Escenario QS-047 (HU10.1.3, disponibilidad). Hipótesis y diseño: Helix → EXP-014.

## Qué hay aquí

| Carpeta | Contenido | Elemento del modelo |
|---|---|---|
| `infra/exp014.yaml` | CloudFormation: Cotización ×2 + ALB público, Perfilamiento + mock de Open Finance tras un ALB interno, Kafka 3 brokers (EC2), RDS, ElastiCache Redis, EC2 de carga | Despliegue · Microservicios |
| `scripts/` | PowerShell desde tu PC: publicar imágenes, desplegar, copiar a la EC2, eliminar | fuera del modelo (herramientas) |
| `carga/` | En la EC2 de carga: precarga, k6, inyección de fallas, monitor, análisis | fuera del modelo (herramientas) |

Tácticas → código:

| Táctica | Dónde |
|---|---|
| Outbox transaccional + relay `acks=all` | `services/perfilamiento/app/perfiles_eventos.py` (`registrar_evento`, `Relay.publicar_lote`) y `main.py` (`recalcular_perfil`) |
| Consumidor idempotente (eventoId + version, offset después de Redis) | `services/cotizacion/app/vista_perfiles.py` (`_LUA_APLICAR`, `Consumidor._correr`) |
| Replicación de estado / CQRS (vista local) | `services/cotizacion/app/main.py` (`_perfil_desde_vista`) |
| Degradación controlada (perfil por defecto) | `vista_perfiles.SCORE_POR_DEFECTO`, `_perfil_desde_vista` |
| Redundancia del bróker (RF 3, min.insync 2) | `infra/exp014.yaml` (recurso `Kafka`) + `KAFKA_PERFILES_REPLICAS/MIN_ISR` |
| Redundancia de Cotización (2 réplicas, health checks de 5 s) | `infra/exp014.yaml` (`CotizacionServicio`, `CotizacionTG`) |
| Detección (circuit breaker) | `services/perfilamiento/app/open_finance.py` (`senales_para_calculo`) |

## Paso a paso

Requisitos en tu PC: Docker Desktop abierto, AWS CLI, y las credenciales del Learner Lab
(AWS Details → AWS CLI → pegar en `%USERPROFILE%\.aws\credentials`). Descarga `labsuser.pem` (AWS Details → Download PEM).

```powershell
cd docs\HU10.1.3-Giovanna-EXP014\experimento\scripts
.\01-publicar-imagenes.ps1                         # ~5 min
.\02-desplegar.ps1 -DbPassword "Solventa2026exp"   # ~15-20 min (RDS y Redis son lo lento)
.\03-copiar-a-ec2.ps1 -Llave $HOME\Downloads\labsuser.pem
```

Espera ~5 min más a que la EC2 de carga termine de instalar k6 (`ls /usr/local/bin/k6 || which k6`). Luego:

```bash
ssh -i labsuser.pem ec2-user@<CargaIpPublica>
cd ~/carga
# piloto corto (10 min) para verificar que todo funciona:
CORRIDA=piloto T_NORMAL=60 T_FALLA=300 T_BROKER=120 T_REPLICA=200 T_RECUP=120 RECALCULOS=200 ./ejecutar_corrida.sh
# corrida real (~55 min). Usa tmux para que no se corte si se cae el SSH:
tmux new -s exp
CORRIDA=c1 ./ejecutar_corrida.sh
```

Corrida de control (modo síncrono, para comparar):

```powershell
.\02-desplegar.ps1 -DbPassword "Solventa2026exp" -Modo control    # solo cambia Cotización
```
```bash
CORRIDA=ctl T_NORMAL=120 T_FALLA=480 T_BROKER=-1 T_REPLICA=-1 T_RECUP=0 ./ejecutar_corrida.sh
```

Traer resultados y borrar todo:

```powershell
.\03-copiar-a-ec2.ps1 -Llave $HOME\Downloads\labsuser.pem -Traer
.\04-eliminar.ps1
```

## Qué produce cada corrida (`resultados/<corrida>/`)

`resumen.md` (tabla por fase + criterios ✅/❌ contra QS-047), `resumen.json`, `latencia_tiempo.png`, `lag_tiempo.png`,
`k6.csv` (cada solicitud), `monitor.csv` (cada 5 s), `eventos.csv` (marcas de las fallas), `outbox.csv`, `aplicados.csv`.

## Para el video (≤ 8 min)

1. Contexto (30 s). 2. Consola de AWS: ECS (3 servicios), EC2 Kafka, RDS, ElastiCache, ALB (1 min).
3. Tácticas en el código, con la tabla de arriba (2 min). 4. Prueba en curso: k6 corriendo, `monitor.csv`
con `tail -f`, apagar Open Finance en ECS, `curl $COTIZACION_URL/cotizaciones` respondiendo 201 con
`origenPerfil: vista-local` (2,5 min). 5. Resultados (`resumen.md` y gráficas) (1,5 min).
