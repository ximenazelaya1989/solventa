# EXP-014 (HU10.1.3) - Copia los scripts de carga a la EC2 y, al terminar,
# trae de vuelta los resultados a docs\HU10.1.3-Giovanna-EXP014\resultados.
# La llave labsuser.pem se descarga del Learner Lab (AWS Details > Download PEM).
#
#   .\03-copiar-a-ec2.ps1 -Llave $HOME\Downloads\labsuser.pem            # subir scripts
#   .\03-copiar-a-ec2.ps1 -Llave $HOME\Downloads\labsuser.pem -Traer     # bajar resultados
param(
  [Parameter(Mandatory = $true)][string]$Llave,
  [switch]$Traer,
  [string]$Region = "us-east-1",
  [string]$Pila = "solventa-exp014"
)
$ErrorActionPreference = "Continue"

$ip = (aws ec2 describe-instances --region $Region `
  --filters "Name=tag:aws:cloudformation:stack-name,Values=$Pila" "Name=tag:aws:cloudformation:logical-id,Values=Carga" "Name=instance-state-name,Values=running" `
  --query "Reservations[0].Instances[0].PublicIpAddress" --output text)
if ($LASTEXITCODE -ne 0 -or -not $ip -or $ip.Trim() -eq "None") { throw "No encontre la EC2 de carga encendida (credenciales vencidas o Lab apagado?)" }
$ip = $ip.Trim()
Write-Host "EC2 de carga: $ip" -ForegroundColor Cyan

# El ssh de Windows rechaza llaves que otros usuarios pueden leer: se deja solo para ti.
icacls $Llave /inheritance:r /grant:r "$($env:USERNAME):(R)" | Out-Null

if ($Traer) {
  $destino = Join-Path $PSScriptRoot "..\..\resultados"
  New-Item -ItemType Directory -Force -Path $destino | Out-Null
  scp -i $Llave -o StrictHostKeyChecking=no -r "ec2-user@${ip}:~/resultados/*" $destino
  if ($LASTEXITCODE -ne 0) { throw "Fallo la copia de resultados" }
  Write-Host "Resultados copiados en $destino" -ForegroundColor Green
} else {
  $carga = Join-Path $PSScriptRoot "..\carga"
  ssh -i $Llave -o StrictHostKeyChecking=no "ec2-user@$ip" "mkdir -p ~/carga"
  # Solo los scripts (no la carpeta resultados de pilotos locales)
  $archivos = Get-ChildItem $carga -File | Where-Object { $_.Extension -in ".py", ".sh", ".js" } | ForEach-Object { $_.FullName }
  scp -i $Llave -o StrictHostKeyChecking=no $archivos "ec2-user@${ip}:~/carga/"
  if ($LASTEXITCODE -ne 0) { throw "Fallo la copia de scripts a la EC2" }
  # La llave tambien va a la EC2 de carga: con ella se reinicia un broker de Kafka por SSH.
  scp -i $Llave -o StrictHostKeyChecking=no $Llave "ec2-user@${ip}:~/labsuser.pem"
  ssh -i $Llave -o StrictHostKeyChecking=no "ec2-user@$ip" "chmod 400 ~/labsuser.pem; sed -i 's/\r$//' ~/carga/*.sh ~/carga/*.py && chmod +x ~/carga/*.sh"
  Write-Host "Scripts copiados. Conectate con: ssh -i $Llave ec2-user@$ip" -ForegroundColor Green
}
