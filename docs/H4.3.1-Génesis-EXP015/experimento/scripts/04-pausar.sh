#!/usr/bin/env bash
# EXP-015 - Apaga los servicios de ECS (sin borrar datos). RDS, Redis, Kafka y la EC2 siguen cobrando.
source "$(dirname "$0")/00-config.sh"
CL=$(salida EcsCluster)
aws application-autoscaling register-scalable-target --service-namespace ecs \
  --scalable-dimension ecs:service:DesiredCount --resource-id "service/$CL/reproceso-workers" \
  --min-capacity 0 --max-capacity 0 >/dev/null || true
for s in reproceso-workers cotizacion perfilamiento; do
  aws ecs update-service --cluster "$CL" --service "$s" --desired-count 0 >/dev/null && echo "$s -> 0"
done
