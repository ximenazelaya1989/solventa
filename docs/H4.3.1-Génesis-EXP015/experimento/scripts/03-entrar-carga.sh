#!/usr/bin/env bash
# EXP-015 - Abre una terminal en la EC2 de carga (Session Manager, sin llave SSH).
source "$(dirname "$0")/00-config.sh"
aws ssm start-session --target "$(salida CargaInstancia)" \
  --document-name AWS-StartInteractiveCommand \
  --parameters command="sudo -iu ec2-user bash -c 'cd ~/solventa/docs/H4.3.1-Génesis-EXP015/experimento/carga 2>/dev/null; exec bash -l'"
