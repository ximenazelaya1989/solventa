#!/usr/bin/env bash
# EXP-015 (H4.3.1) - variables comunes. Se carga con "source". Pensado para AWS CloudShell.
set -euo pipefail
export AWS_REGION="${AWS_REGION:-us-east-2}"
export AWS_DEFAULT_REGION="$AWS_REGION"
export PILA="${PILA:-solventa-exp015}"
export RAMA="${RAMA:-exp015-genesis}"
export USAR_LAB_ROLE="${USAR_LAB_ROLE:-false}"   # true en AWS Academy
EXP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; export EXP_DIR

salida() { aws cloudformation describe-stacks --stack-name "$PILA" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
subred() { aws ec2 describe-subnets --filters Name=vpc-id,Values="$1" Name=availability-zone,Values="$2" \
  Name=default-for-az,Values=true --query "Subnets[0].SubnetId" --output text; }
