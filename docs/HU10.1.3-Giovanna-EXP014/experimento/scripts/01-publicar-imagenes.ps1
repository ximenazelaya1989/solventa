# EXP-014 (HU10.1.3) - Construye y publica en Amazon ECR las imagenes de los tres
# servicios del experimento: cotizacion, perfilamiento y mock-open-finance
# (etiqueta exp014, para no pisar las imagenes de otros experimentos).
# Requisitos: Docker Desktop corriendo y credenciales del Learner Lab en
# ~/.aws/credentials (AWS Details > AWS CLI > copiar).
#
#   .\01-publicar-imagenes.ps1
param(
  [string]$Region = "us-east-1",
  [string]$Tag = "exp014"
)
$ErrorActionPreference = "Continue"  # PowerShell 5.1 trata la salida de error de aws/docker como excepcion con "Stop"; se valida $LASTEXITCODE

$raiz = Resolve-Path (Join-Path $PSScriptRoot "..\..\..\..")
$cuenta = (aws sts get-caller-identity --query Account --output text)
if ($LASTEXITCODE -ne 0 -or -not $cuenta) { throw "Credenciales de AWS invalidas o vencidas" }
$cuenta = $cuenta.Trim()
$registro = "$cuenta.dkr.ecr.$Region.amazonaws.com"
Write-Host "Cuenta $cuenta - registro $registro" -ForegroundColor Cyan

# Por cmd: la tuberia de PowerShell 5.1 altera la clave y ECR responde 400 Bad Request.
cmd /c "aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $registro"
if ($LASTEXITCODE -ne 0) { throw "No se pudo iniciar sesion en ECR" }

$servicios = @(
  @{ repo = "solventa-cotizacion";        carpeta = "services\cotizacion" },
  @{ repo = "solventa-perfilamiento";     carpeta = "services\perfilamiento" },
  @{ repo = "solventa-mock-open-finance"; carpeta = "services\mock-open-finance" }
)

foreach ($s in $servicios) {
  $repo = $s.repo
  aws ecr describe-repositories --repository-names $repo --region $Region 2>$null | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-Host "Creando repositorio $repo" -ForegroundColor Yellow
    aws ecr create-repository --repository-name $repo --region $Region | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el repositorio $repo" }
  }
  $imagen = "$registro/${repo}:$Tag"
  Write-Host "Construyendo $imagen" -ForegroundColor Cyan
  # --platform: Fargate corre en x86_64
  docker build --platform linux/amd64 -t $imagen (Join-Path $raiz $s.carpeta)
  if ($LASTEXITCODE -ne 0) { throw "Fallo el build de $repo" }
  docker push $imagen
  if ($LASTEXITCODE -ne 0) { throw "Fallo el push de $repo" }
}
Write-Host "Imagenes publicadas." -ForegroundColor Green
