# EXP-014 (HU10.1.3) - Borra toda la infraestructura del experimento para no gastar
# creditos (RDS, Redis, Kafka, ECS, ALBs, EC2). Las imagenes de ECR se conservan.
#
#   .\04-eliminar.ps1
param(
  [string]$Region = "us-east-1",
  [string]$Pila = "solventa-exp014"
)
$ErrorActionPreference = "Continue"

Write-Host "Eliminando la pila $Pila (tarda unos 10-15 minutos)..." -ForegroundColor Yellow
aws cloudformation delete-stack --region $Region --stack-name $Pila
aws cloudformation wait stack-delete-complete --region $Region --stack-name $Pila
Write-Host "Pila eliminada." -ForegroundColor Green
