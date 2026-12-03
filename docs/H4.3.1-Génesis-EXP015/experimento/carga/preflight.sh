#!/usr/bin/env bash
# EXP-015 - Revisa que todo este listo antes de una corrida.
source ~/exp015.env 2>/dev/null || true
ok=1
chk() { if eval "$2" >/dev/null 2>&1; then echo "  OK  $1"; else echo "  FALLA $1"; ok=0; fi; }
echo "Preflight EXP-015"
chk "Cotizacion /health ($COTIZACION_URL)" "curl -sf $COTIZACION_URL/health"
chk "Perfilamiento /health ($PERFILAMIENTO_URL)" "curl -sf $PERFILAMIENTO_URL/health"
chk "Redis" "redis-cli -u $REDIS_URL PING"
chk "PostgreSQL" "psql \"$PG_DSN\" -Atc 'SELECT 1'"
chk "Kafka (topico perfilamiento.perfiles)" "python3 -c \"from confluent_kafka.admin import AdminClient as A; import os; t=A({'bootstrap.servers':os.environ['KAFKA_BOOTSTRAP']}).list_topics(timeout=10).topics; assert 'perfilamiento.perfiles' in t\""
chk "clientes.json (preparar_linea.py)" "test -s clientes.json"
chk "k6 instalado" "command -v k6"
if [[ -n "${ECS_CLUSTER:-}" ]]; then
  w=$(aws ecs describe-services --cluster "$ECS_CLUSTER" --services reproceso-workers --query 'services[0].runningCount' --output text)
  echo "  INFO workers corriendo: $w (minimo 2)"
fi
echo "  INFO perfiles en la BD: $(psql "$PG_DSN" -Atc 'SELECT count(*) FROM perfiles_riesgo' 2>/dev/null)"
[[ $ok == 1 ]] && echo "Todo listo." || { echo "Hay fallas: revisar antes de correr."; exit 1; }
