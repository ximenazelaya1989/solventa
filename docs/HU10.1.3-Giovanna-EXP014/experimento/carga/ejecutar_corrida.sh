#!/usr/bin/env bash
# EXP-014 (HU10.1.3) - Una corrida completa del experimento.
#
#   Precarga (10.000 clientes, lag 0)
#   Fase normal        T_NORMAL s   50 cot/s                       (linea base)
#   Fase de falla      T_FALLA  s   mock de Open Finance apagado + 1 recalculo/s
#        + T_BROKER s dentro de la falla: reinicio de un broker de Kafka (docker restart kafka2)
#        + T_REPLICA s dentro de la falla: se detiene una replica de Cotizacion
#   Recuperacion       T_RECUP  s   Open Finance vuelve; 1.000 perfiles recalculados con datos modificados
#   Duplicados         se reinyectan 500 PerfilActualizado ya publicados
#
#   CORRIDA=c1 ./ejecutar_corrida.sh                         # corrida real (50 min de carga)
#   CORRIDA=ctl MODO=control T_NORMAL=60 T_FALLA=600 T_RECUP=0 ./ejecutar_corrida.sh   # control
#   LOCAL=1 CORRIDA=p1 T_NORMAL=30 T_FALLA=90 T_BROKER=30 T_REPLICA=60 T_RECUP=60 \
#     CLIENTES=1000 RECALCULOS=100 DUPLICADOS=50 ./ejecutar_corrida.sh   # piloto en docker compose
set -uo pipefail
cd "$(dirname "$0")"
[ -f ~/exp014.env ] && source ~/exp014.env

export CORRIDA=${CORRIDA:-c1}
export CLIENTES=${CLIENTES:-10000}
MODO=${MODO:-vista}
LOCAL=${LOCAL:-0}
TPS=${TPS:-50}
T_NORMAL=${T_NORMAL:-600}
T_FALLA=${T_FALLA:-1800}
T_BROKER=${T_BROKER:-600}
T_REPLICA=${T_REPLICA:-1200}
T_RECUP=${T_RECUP:-600}
RECALCULOS=${RECALCULOS:-1000}
DUPLICADOS=${DUPLICADOS:-500}
if [ "$LOCAL" = 1 ]; then
  export COTIZACION_URL=${COTIZACION_URL:-http://localhost:18001}
  export PERFILAMIENTO_URL=${PERFILAMIENTO_URL:-http://localhost:18002}
  export OPEN_FINANCE_URL=${OPEN_FINANCE_URL:-http://localhost:18009}
  unset ECS_CLUSTER
fi
OUT=resultados/$CORRIDA
mkdir -p "$OUT"
EVENTOS=$OUT/eventos.csv
echo "evento,ts_iso,ts_ms" > "$EVENTOS"
marca() { echo "$1,$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ),$(date +%s%3N)" >> "$EVENTOS"; echo "$(date +%T) >> $1"; }

# ---------- inyeccion de fallas ----------
# Se sondea /senales (ruta del mock): /health del ALB interno es de Perfilamiento.
SONDA_OF="$OPEN_FINANCE_URL/senales/11111111-1111-1111-1111-111111111111"
of_responde() { [ "$(curl -s -o /dev/null -m 2 -w '%{http_code}' "$SONDA_OF")" = "200" ]; }
apagar_open_finance() {
  if [ "$LOCAL" = 1 ]; then docker stop solventa-mock-open-finance > /dev/null
  else aws ecs update-service --cluster "$ECS_CLUSTER" --service open-finance --desired-count 0 > /dev/null; fi
}
restaurar_open_finance() {
  if [ "$LOCAL" = 1 ]; then docker start solventa-mock-open-finance > /dev/null
  else aws ecs update-service --cluster "$ECS_CLUSTER" --service open-finance --desired-count 1 > /dev/null; fi
  until of_responde; do sleep 1; done
}
reiniciar_broker() {
  if [ "$LOCAL" = 1 ]; then docker restart solventa-kafka > /dev/null   # local: un solo broker
  else ssh -i ~/labsuser.pem -o StrictHostKeyChecking=no "ec2-user@$KAFKA_IP" "sudo docker restart kafka2"; fi
}
detener_replica_cotizacion() {
  if [ "$LOCAL" = 1 ]; then docker restart solventa-cotizacion > /dev/null
  else
    TAREA=$(aws ecs list-tasks --cluster "$ECS_CLUSTER" --service-name cotizacion --query 'taskArns[0]' --output text)
    aws ecs stop-task --cluster "$ECS_CLUSTER" --task "$TAREA" --reason "EXP-014: falla de una replica" > /dev/null
    echo "  replica detenida: $TAREA (ECS lanza otra)"
  fi
}

# ---------- corrida ----------
echo "== EXP-014 corrida=$CORRIDA modo=$MODO local=$LOCAL =="
# Panel en vivo (progreso.py): por defecto si hay terminal. PANEL=0 lo desactiva.
# Con panel, el detalle de cada paso va a $OUT/corrida.log.
if [ -z "${PANEL:-}" ]; then if [ -t 1 ]; then PANEL=1; else PANEL=0; fi; fi
if [ "$PANEL" = 1 ]; then
  export T_NORMAL T_FALLA T_BROKER T_REPLICA T_RECUP MODO
  python3 progreso.py "$OUT" > /dev/tty & PID_PANEL=$!
  exec 3>&1 > "$OUT/corrida.log" 2>&1
  trap 'kill $PID_PANEL 2>/dev/null' EXIT
fi
INICIO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
python3 preparar.py || exit 1
marca precarga_lista

python3 monitor.py "$OUT/monitor.csv" & PID_MON=$!
DURACION=$((T_NORMAL + T_FALLA + T_RECUP))
k6 run -q -e COTIZACION_URL="$COTIZACION_URL" -e TPS="$TPS" -e DURACION="${DURACION}s" \
  --out csv="$OUT/k6.csv" --summary-export "$OUT/k6_resumen.json" carga.js > "$OUT/k6.log" 2>&1 & PID_K6=$!
marca carga_inicio

sleep "$T_NORMAL"
marca falla_inicio
apagar_open_finance
marca open_finance_apagado
( while of_responde; do sleep 0.5; done; marca open_finance_caido ) &
python3 recalculos.py falla "$T_FALLA" "$OUT/recalculos_falla.csv" & PID_REC=$!

# T_BROKER / T_REPLICA = -1 omiten esa falla
[ "$T_BROKER" -ge 0 ] && (
  sleep "$T_BROKER";  marca broker_reinicio;  reiniciar_broker;  marca broker_reiniciado
) &
[ "$T_REPLICA" -ge 0 ] && (
  sleep "$T_REPLICA"; marca replica_detenida; detener_replica_cotizacion
) &

sleep "$T_FALLA"
wait $PID_REC
marca falla_fin
if [ "$T_RECUP" -gt 0 ]; then
  restaurar_open_finance
  marca open_finance_restaurado
  marca recalculo_inicio
  python3 recalculos.py recuperacion "$RECALCULOS" "$OUT/recalculos_recuperacion.csv"
  marca recalculo_fin
else
  restaurar_open_finance
fi

wait $PID_K6
marca carga_fin

curl -s -X POST "$PERFILAMIENTO_URL/admin/perfiles/reinyectar" -H 'content-type: application/json' \
  -d "{\"cantidad\":$DUPLICADOS}" > "$OUT/reinyectados.json"
marca duplicados_reinyectados
sleep 60
kill $PID_MON 2>/dev/null

# ---------- evidencias ----------
curl -s "$PERFILAMIENTO_URL/admin/perfiles/outbox.csv?desde=$INICIO" > "$OUT/outbox.csv"
curl -s "$PERFILAMIENTO_URL/admin/perfiles/outbox" > "$OUT/outbox_estado.json"
curl -s "$PERFILAMIENTO_URL/admin/open-finance/estado" > "$OUT/open_finance_estado.json"
curl -s "$COTIZACION_URL/admin/vista/aplicados.csv" > "$OUT/aplicados.csv"
curl -s "$COTIZACION_URL/admin/vista/estado" > "$OUT/vista_estado.json"
marca evidencias
if [ "$PANEL" = 1 ]; then
  python3 analizar.py "$OUT"
  kill $PID_PANEL 2>/dev/null; sleep 1
  exec 1>&3 2>&1
  clear; echo "== EXP-014 corrida=$CORRIDA terminada $(date +%T) =="; cat "$OUT/resumen.md"
else
  python3 analizar.py "$OUT"
fi
