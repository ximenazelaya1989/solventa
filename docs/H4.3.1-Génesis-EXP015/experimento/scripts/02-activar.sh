#!/usr/bin/env bash
# EXP-015 - Espera las imagenes en ECR y enciende los servicios (Perfilamiento, Cotizacion x4,
# workers x2) junto con el autoescalado por lag.
source "$(dirname "$0")/00-config.sh"
CLAVE="$(cat ~/.exp015-clave)"
REPO=$(salida RepoPerfilamiento)
echo -n "Esperando imagenes en ECR"
until aws ecr describe-images --repository-name "${PILA}-cotizacion" --image-ids imageTag=latest >/dev/null 2>&1 \
   && aws ecr describe-images --repository-name "$REPO" --image-ids imageTag=latest >/dev/null 2>&1; do
  echo -n "."; sleep 20
done; echo " listas"
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SA=$(subred "$VPC" "${AWS_REGION}a"); SB=$(subred "$VPC" "${AWS_REGION}b")
aws cloudformation deploy --stack-name "$PILA" --template-file "$EXP_DIR/infra/exp015.yaml" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides VpcId="$VPC" SubnetA="$SA" SubnetB="$SB" DbPassword="$CLAVE" \
    ServiciosActivos=true UsarLabRole="$USAR_LAB_ROLE" RepoRama="$RAMA"
CL=$(salida EcsCluster)
aws ecs wait services-stable --cluster "$CL" --services perfilamiento cotizacion reproceso-workers
aws ecs describe-services --cluster "$CL" --services perfilamiento cotizacion reproceso-workers \
  --query 'services[].[serviceName,desiredCount,runningCount]' --output table
