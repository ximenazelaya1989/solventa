#!/usr/bin/env bash
# EXP-014 - Revisa que todo este listo ANTES de lanzar (o grabar) una corrida.
#   ./preflight.sh
cd "$(dirname "$0")"
[ -f ~/exp014.env ] && source ~/exp014.env
ok=0
chk() { if eval "$2" > /dev/null 2>&1; then echo -e "  \033[32m✔\033[0m $1"; else echo -e "  \033[31m✘\033[0m $1"; ok=1; fi; }
echo "== Pre-flight EXP-014 $(date +%T) =="
chk "Credenciales de AWS vigentes"                "aws sts get-caller-identity"
chk "Cotizacion responde (ALB publico)"           "curl -sf -m 5 $COTIZACION_URL/health"
chk "Perfilamiento responde"                      "curl -sf -m 5 $PERFILAMIENTO_URL/health"
chk "Open Finance responde (/senales)"            "[ \$(curl -s -o /dev/null -m 5 -w '%{http_code}' $OPEN_FINANCE_URL/senales/11111111-1111-1111-1111-111111111111) = 200 ]"
chk "Cotizacion en modo vista"                    "curl -sf -m 5 $COTIZACION_URL/admin/vista/estado | grep -q '\"modo\": *\"vista\"'"
chk "2 tareas de cotizacion corriendo"            "[ \$(aws ecs describe-services --cluster $ECS_CLUSTER --services cotizacion --query 'services[0].runningCount' --output text) = 2 ]"
chk "1 tarea de open-finance corriendo"           "[ \$(aws ecs describe-services --cluster $ECS_CLUSTER --services open-finance --query 'services[0].runningCount' --output text) = 1 ]"
chk "3 brokers de Kafka arriba"                   "[ \$(ssh -i ~/labsuser.pem -o StrictHostKeyChecking=no -o ConnectTimeout=5 ec2-user@$KAFKA_IP 'sudo docker ps -q -f name=kafka | wc -l') = 3 ]"
chk "Ninguna otra corrida en marcha"              "! pgrep -x k6"
chk "k6 instalado"                                "command -v k6"
echo
curl -s -m 5 "$PERFILAMIENTO_URL/admin/open-finance/estado" | head -c 300; echo
[ $ok = 0 ] && echo -e "\033[32mTodo listo para lanzar.\033[0m" || echo -e "\033[31mHay algo que revisar antes de lanzar.\033[0m"
exit $ok
