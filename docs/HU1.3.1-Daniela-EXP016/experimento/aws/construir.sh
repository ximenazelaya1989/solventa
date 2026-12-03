#!/bin/bash
# EXP-016: construye y publica en ECR las imagenes de cotizacion, perfilamiento y el mock
# de Open Finance (etiqueta exp016). Corre en la EC2 de carga (rol LabRole), con el codigo
# que se sube a S3 desde el repo (services/ de la rama del experimento).
set -euo pipefail
BUCKET=${BUCKET:?}; TAG=${TAG:-exp016}
REGION=$(curl -s http://169.254.169.254/latest/meta-data/placement/region -H "X-aws-ec2-metadata-token: $(curl -sX PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')")
CUENTA=$(aws sts get-caller-identity --query Account --output text)
REG=$CUENTA.dkr.ecr.$REGION.amazonaws.com
rm -rf /tmp/build && mkdir -p /tmp/build && cd /tmp/build
aws s3 cp s3://$BUCKET/servicios.tgz . --quiet && tar xzf servicios.tgz
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $REG
for s in cotizacion perfilamiento mock-open-finance; do
  docker build -q -t $REG/solventa-$s:$TAG services/$s
  docker push -q $REG/solventa-$s:$TAG
done
echo IMAGENES_OK
