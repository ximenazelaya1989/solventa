#!/usr/bin/env bash
# EXP-015 - Crea la infraestructura SIN servicios (RDS, Redis, Kafka, ALB, ECR y la EC2 de carga).
# La EC2 de carga clona la rama, construye las imagenes y las publica en ECR (~10 min).
#   ./01-desplegar.sh <ClaveBD>          (solo letras y numeros)
source "$(dirname "$0")/00-config.sh"
CLAVE="${1:?uso: ./01-desplegar.sh <ClaveBD>}"
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SA=$(subred "$VPC" "${AWS_REGION}a"); SB=$(subred "$VPC" "${AWS_REGION}b")
echo "VPC $VPC | subredes $SA $SB | rama $RAMA"
aws cloudformation deploy --stack-name "$PILA" --template-file "$EXP_DIR/infra/exp015.yaml" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides VpcId="$VPC" SubnetA="$SA" SubnetB="$SB" DbPassword="$CLAVE" \
    ServiciosActivos=false UsarLabRole="$USAR_LAB_ROLE" RepoRama="$RAMA"
echo "$CLAVE" > ~/.exp015-clave && chmod 600 ~/.exp015-clave
aws cloudformation describe-stacks --stack-name "$PILA" --query 'Stacks[0].Outputs' --output table
