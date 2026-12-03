# EXP-016 · Cómo correr el experimento en AWS Academy

Escenario HU1.3.1 (escalabilidad). Hipótesis y diseño: Helix → EXP-016. La plantilla parte de la de EXP-014 (Giovanna) y reutiliza sin cambios los módulos compartidos (`perfiles_eventos.py`, `vista_perfiles.py`).

## Qué hay aquí

| Archivo | Qué hace | Elemento del modelo |
|---|---|---|
| `../infra/exp016.yaml` | CloudFormation: Cotización en ECS Fargate detrás de un ALB público con **step scaling** (alarma de CPU de un periodo de 60 s, +3/+5 tareas, máximo 16), Perfilamiento y mock de Open Finance tras un ALB interno, Kafka de 3 brokers KRaft en una EC2 (MSK no está permitido en Learner Lab), RDS PostgreSQL, ElastiCache Redis y una EC2 de carga | Despliegue · Microservicios |
| `construir.sh` | En la EC2 de carga: construye y publica en ECR las 3 imágenes (etiqueta `exp016`) | herramienta |
| `preparar.py` | Precarga 100.000 perfiles (perfil + evento en el outbox) y espera a que estén todos en la vista local (lag 0) | herramienta |
| `campana.js` | k6, tasa de llegada: 5 min a 500 cot/min → rampa de 1 min → 15 min a 100.000 cot/min → bajada de 1 min. Etiqueta cada solicitud con fase y minuto | herramienta |
| `actualizar.py` | Durante el pico, Perfilamiento actualiza 1.000 perfiles (motivo `ACTUALIZACION`, ~10/s) | herramienta |
| `monitor.py` | Cada 2 s: tareas deseadas/corriendo, destinos sanos en el ALB (con sus IP), estado de la alarma, lag del grupo `cotizacion-perfiles` | herramienta |
| `corrida.sh` | Orquesta una corrida y sube los resultados a S3 | herramienta |
| `analizar.py` | Resumen por fase y por minuto, reacción del autoescalado, propagación de las actualizaciones, criterios ✅/❌ y gráfica | herramienta |

Código nuevo en el servicio (solo agregado al final, detrás de `EXPERIMENTO_ADMIN_ENABLED`): `POST /admin/perfiles/{clienteId}/actualizar` en `services/perfilamiento/app/main.py`. Cambia el perfil y registra `PerfilActualizado` con motivo `ACTUALIZACION` en la misma transacción.

Tácticas → código / infraestructura:

| Táctica | Dónde |
|---|---|
| CQRS (vista local de perfiles en Redis) | `services/cotizacion/app/main.py` (`_perfil_desde_vista`), `vista_perfiles.py` |
| Publicar-suscribir con outbox | `services/perfilamiento/app/perfiles_eventos.py` (`registrar_evento`, `Relay`) |
| Consumidor idempotente | `vista_perfiles.py` (`_LUA_APLICAR`, commit del offset después de Redis) |
| Escalado horizontal con step scaling | `infra/exp016.yaml` (`CotizacionEscalable`, `EscalarArriba`, `AlarmaCpuAlta`) |
| Health check tolerante a la saturación (resultado del piloto) | `infra/exp016.yaml` (`CotizacionTG`: timeout de 4 s, 10 fallos) |

## Paso a paso

Desde cualquier máquina con AWS CLI y las credenciales del Learner Lab (AWS Details → AWS CLI):

```bash
BUCKET=solventa-exp016-<cuenta>; aws s3 mb s3://$BUCKET
for r in cotizacion perfilamiento mock-open-finance; do aws ecr create-repository --repository-name solventa-$r; done
tar czf servicios.tgz services/cotizacion services/perfilamiento services/mock-open-finance && aws s3 cp servicios.tgz s3://$BUCKET/
aws s3 cp --recursive docs/HU1.3.1-Daniela-EXP016/experimento/aws s3://$BUCKET/scripts/
aws s3 cp docs/HU1.3.1-Daniela-EXP016/experimento/infra/exp016.yaml s3://$BUCKET/
# Fase 1 (datos, Kafka, EC2 de carga) ~15 min
aws cloudformation create-stack --stack-name solventa-exp016 --template-url https://$BUCKET.s3.amazonaws.com/exp016.yaml \
  --parameters ParameterKey=VpcId,ParameterValue=<vpc> ParameterKey=SubnetA,ParameterValue=<subred-a> \
  ParameterKey=SubnetB,ParameterValue=<subred-b> ParameterKey=DbPassword,ParameterValue=<clave> ParameterKey=DesplegarServicios,ParameterValue=no
```

En la EC2 de carga (SSM Session Manager o SSH con `vockey`):

```bash
aws s3 cp --recursive s3://$BUCKET/scripts/ ~/exp/ && chmod +x ~/exp/*.sh
echo "export BUCKET=... REDIS_HOST=... DB_PASSWORD=..." >> ~/exp016.env   # salidas de la pila
BUCKET=$BUCKET ~/exp/construir.sh
```

Fase 2 (servicios de ECS): `update-stack` con `DesplegarServicios=si` y `TareasMin=12`. Luego:

```bash
cd ~/exp && python3 preparar.py                                  # 100.000 perfiles en la vista
CORRIDA=piloto1 BASE_MIN=1 PICO_MIN=4 ACTUALIZAR=100 ./corrida.sh  # calibración
CORRIDA=r1 ./corrida.sh                                          # repeticiones (22 min cada una)
```

Comparación síncrona: `update-stack` con `CotizacionModo=rest` (2 tareas fijas, sin autoescalado) y
`CORRIDA=ctl ORIGEN=perfilamiento-rest ACTUALIZAR=0 ./corrida.sh`.

Análisis (con las credenciales, para bajar CloudWatch): `aws s3 sync s3://$BUCKET/resultados/ resultados/`, luego `python3 analizar.py resultados/r1`.

Borrar todo: `aws cloudformation delete-stack --stack-name solventa-exp016`, borrar los repositorios de ECR y el bucket.
