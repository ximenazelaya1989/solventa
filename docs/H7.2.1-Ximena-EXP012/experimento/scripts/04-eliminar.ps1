# EXP-012 (H7.2.1) - Borra toda la infraestructura del experimento para no gastar
# creditos (RDS, Kafka, ECS, ALBs, EC2). Las imagenes de ECR se conservan.
#
#   .\04-eliminar.ps1
param(
  [string]$Region = "us-east-1",
  [string]$Pila = "solventa-exp012"
)
$ErrorActionPreference = "Continue"  # PowerShell 5.1 trata la salida de error de aws/docker como excepcion con "Stop"; se valida $LASTEXITCODE

Write-Host "Eliminando la pila $Pila (tarda unos 10 minutos)..." -ForegroundColor Yellow
aws cloudformation delete-stack --region $Region --stack-name $Pila
aws cloudformation wait stack-delete-complete --region $Region --stack-name $Pila
Write-Host "Pila eliminada." -ForegroundColor Green
