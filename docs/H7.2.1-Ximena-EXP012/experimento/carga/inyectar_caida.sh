#!/usr/bin/env bash
# EXP-012 (H7.2.1) - Caida total de Pagos durante ~60 s.
#   T_CAIDA     segundos desde el inicio de la carga hasta apagar Pagos (300 = minuto 5)
#   DUR_CAIDA   indisponibilidad buscada (60 s)
#   S_ARRANQUE  segundos que tarda una tarea de Fargate en arrancar y quedar sana
#               (se mide en la corrida piloto). La orden de restaurar se da
#               S_ARRANQUE segundos antes de cumplir DUR_CAIDA.
# Escribe un CSV con evento,ts_iso,ts_ms (reloj de esta EC2).
set -uo pipefail
source ~/exp012.env
SALIDA=${1:?uso: inyectar_caida.sh <salida.csv>}
T_CAIDA=${T_CAIDA:-300}
DUR_CAIDA=${DUR_CAIDA:-60}
S_ARRANQUE=${S_ARRANQUE:-45}
CORRIDA=${CORRIDA:-corrida}

marca() { echo "$1,$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ),$(date +%s%3N)" >> "$SALIDA"; echo "$(date +%T) $1"; }
pagos_sanos() {
  aws elbv2 describe-target-health --target-group-arn "$PAGOS_TG" \
    --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])" --output text
}
tareas_pagos() {
  aws ecs describe-services --cluster "$ECS_CLUSTER" --services pagos \
    --query 'services[0].runningCount' --output text
}

echo "evento,ts_iso,ts_ms" > "$SALIDA"
sleep "$T_CAIDA"

marca orden_apagar
aws ecs update-service --cluster "$ECS_CLUSTER" --service pagos --desired-count 0 > /dev/null
# Mensaje malformado: debe terminar en pagos.dlq sin bloquear el drenaje
python3 publicar_malformado.py "$CORRIDA" && marca malformado_publicado

while [ "$(tareas_pagos)" != "0" ]; do sleep 1; done
marca pagos_detenido
T_DET=$(date +%s)

ESPERA=$(( DUR_CAIDA - S_ARRANQUE ))
[ $ESPERA -lt 0 ] && ESPERA=0
sleep "$ESPERA"
marca orden_restaurar
aws ecs update-service --cluster "$ECS_CLUSTER" --service pagos --desired-count 1 > /dev/null

while [ "$(tareas_pagos)" != "1" ]; do sleep 1; done
marca pagos_running
while [ "$(pagos_sanos)" -lt 1 ]; do sleep 1; done
marca pagos_saludable
echo "Indisponibilidad efectiva: $(( $(date +%s) - T_DET )) s (detenido -> saludable)"
