#!/usr/bin/env bash
# EXP-011 · Paso 4: copia los scripts del experimento a la EC2 de carga, abre una sesion SSH
# (en la EC2 de carga o en la de Kafka) o trae los resultados de vuelta al repo.
# La llave se descarga del Learner Lab (AWS Details > Download PEM) a ~/Downloads/labsuser.pem
# (otra ruta: LLAVE=/ruta/labsuser.pem ./04-ec2.sh ...).
#
#   ./04-ec2.sh subir     copia scripts/ a ~/exp011/scripts en la EC2 de carga
#   ./04-ec2.sh ssh       abre una sesion en la EC2 de carga
#   ./04-ec2.sh kafka     abre una sesion en la EC2 de Kafka (comando `lag` para ver el grupo)
#   ./04-ec2.sh traer     baja ~/exp011/scripts/resultados a docs/HU3.2.3-Diego-EXP011/resultados
source "$(dirname "$0")/comun.sh"
ACCION="${1:-}"
verificar_credenciales
[ -f "$LLAVE" ] || { rojo "No encuentro la llave $LLAVE (Learner Lab > AWS Details > Download PEM)"; exit 1; }
chmod 400 "$LLAVE"
SSH_OPC="-i $LLAVE -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"

destino() {
  local ip; ip=$(ip_ec2 "$1")
  [ -n "$ip" ] && [ "$ip" != "None" ] || { rojo "No encontre la EC2 $1 encendida (¿Lab apagado o pila sin desplegar?)"; exit 1; }
  azul "EC2 $1: $ip" >&2
  echo "$ip"
}

case "$ACCION" in
  subir)
    IP=$(destino Carga)
    # shellcheck disable=SC2086
    ssh $SSH_OPC "ec2-user@$IP" "mkdir -p ~/exp011/scripts"
    # shellcheck disable=SC2086
    scp $SSH_OPC "$EXP"/scripts/*.py "$EXP/scripts/requirements.txt" "ec2-user@$IP:~/exp011/scripts/"
    # shellcheck disable=SC2086
    if ssh $SSH_OPC "ec2-user@$IP" "test -f ~/LISTO"; then
      verde "Scripts copiados y la EC2 ya termino de instalar. Conectate con: ./04-ec2.sh ssh"
    else
      azul "Scripts copiados. La EC2 aun esta instalando (2-3 min tras crearse); espera a que exista ~/LISTO."
    fi
    ;;
  ssh)
    IP=$(destino Carga)
    # shellcheck disable=SC2086
    exec ssh $SSH_OPC "ec2-user@$IP"
    ;;
  kafka)
    IP=$(destino Kafka)
    # shellcheck disable=SC2086
    exec ssh $SSH_OPC "ec2-user@$IP"
    ;;
  traer)
    IP=$(destino Carga)
    mkdir -p "$EXP/resultados"
    # shellcheck disable=SC2086
    scp -r $SSH_OPC "ec2-user@$IP:~/exp011/scripts/resultados/." "$EXP/resultados/"
    verde "Resultados en $EXP/resultados"
    ;;
  *)
    rojo "Uso: $0 subir | ssh | kafka | traer"; exit 1 ;;
esac
