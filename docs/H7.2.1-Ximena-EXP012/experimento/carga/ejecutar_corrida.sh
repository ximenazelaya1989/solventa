#!/usr/bin/env bash
# EXP-012 (H7.2.1) - Ejecuta UNA corrida completa del experimento:
#   1. vacia las tablas de siniestros_db y pagos_db
#   2. arranca el monitor del lag del grupo pagos (cada 2 s)
#   3. lanza k6: 50 aprobaciones/s durante 10 min (30.000)
#   4. en el minuto 5 apaga Pagos (desired-count 0), publica un mensaje
#      malformado y restaura Pagos para que la indisponibilidad sea ~60 s
#   5. espera a que el backlog se procese, verifica y analiza
#
#   ./ejecutar_corrida.sh tacticas-1            (pila desplegada en modo eventos)
#   ./ejecutar_corrida.sh control-1             (pila desplegada en modo control)
#   TPS=5 DURACION=180s T_CAIDA=60 ./ejecutar_corrida.sh piloto   # corrida corta para medir S_ARRANQUE
set -euo pipefail
cd "$(dirname "$0")"
source ~/exp012.env

NOMBRE=${1:?uso: ejecutar_corrida.sh <nombre>}
OUT=~/resultados/$NOMBRE
mkdir -p "$OUT"
export PGPASSWORD=$DB_PASSWORD PGSSLMODE=require CORRIDA=$NOMBRE

# Modo de la corrida segun la tarea de Siniestros desplegada
TD=$(aws ecs describe-services --cluster "$ECS_CLUSTER" --services siniestros \
  --query 'services[0].taskDefinition' --output text)
FLAG=$(aws ecs describe-task-definition --task-definition "$TD" \
  --query "taskDefinition.containerDefinitions[0].environment[?name=='EVENT_DRIVEN_ENABLED'].value" --output text)
MODO=$([ "$FLAG" = "true" ] && echo eventos || echo control)
echo "Corrida $NOMBRE | EVENT_DRIVEN_ENABLED=$FLAG (modo $MODO) | S_ARRANQUE=${S_ARRANQUE:-45}"

echo "Vaciando tablas..."
psql -h "$DB_HOST" -U "$DB_USER" -d siniestros_db -qc \
  "DO \$\$ BEGIN TRUNCATE siniestros; IF to_regclass('outbox_eventos') IS NOT NULL THEN TRUNCATE outbox_eventos; END IF; END \$\$;"
psql -h "$DB_HOST" -U "$DB_USER" -d pagos_db -qc "TRUNCATE pagos;"
sleep 30   # estabilizacion

INICIO=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)
python3 monitor_lag.py --salida "$OUT/lag.csv" > "$OUT/monitor.log" 2>&1 & MON=$!
./inyectar_caida.sh "$OUT/caida.csv" > "$OUT/caida.log" 2>&1 & INY=$!

k6 run --summary-export="$OUT/k6-resumen.json" \
  -e SINIESTROS_URL="$SINIESTROS_URL" -e MODO="$MODO" \
  -e TPS="${TPS:-50}" -e DURACION="${DURACION:-600s}" \
  carga.js 2>&1 | tee "$OUT/k6-consola.txt" || true

wait $INY || true
FIN=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)
cat > "$OUT/corrida.json" <<JSON
{"nombre": "$NOMBRE", "modo": "$MODO", "event_driven_enabled": "$FLAG", "inicio": "$INICIO", "fin": "$FIN",
 "tps": "${TPS:-50}", "duracion": "${DURACION:-600s}", "t_caida": "${T_CAIDA:-300}",
 "s_arranque": "${S_ARRANQUE:-45}", "task_definition_siniestros": "$TD"}
JSON

echo "Esperando que el backlog termine y verificando..."
python3 verificar.py --dir "$OUT"
kill $MON 2>/dev/null || true; wait $MON 2>/dev/null || true
aws ecs describe-services --cluster "$ECS_CLUSTER" --services pagos \
  --query 'services[0].events[0:15]' --output json > "$OUT/ecs-eventos-pagos.json" || true
echo "Analizando..."
python3 analizar.py "$OUT"
echo "Listo: $OUT"
