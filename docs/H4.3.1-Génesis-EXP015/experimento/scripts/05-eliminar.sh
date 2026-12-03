#!/usr/bin/env bash
# EXP-015 - Borra TODA la infraestructura del experimento (incluidas las imagenes de ECR).
# Antes: traer los resultados de la EC2 de carga.
source "$(dirname "$0")/00-config.sh"
read -r -p "Se borrara la pila $PILA y todos sus datos. Escriba BORRAR para seguir: " ok
[[ "$ok" == "BORRAR" ]] || { echo "Cancelado"; exit 1; }
aws cloudformation delete-stack --stack-name "$PILA"
aws cloudformation wait stack-delete-complete --stack-name "$PILA" && echo "Pila $PILA eliminada."
