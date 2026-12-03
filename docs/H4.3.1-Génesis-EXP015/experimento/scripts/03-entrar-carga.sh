#!/usr/bin/env bash
# EXP-015 - Abre una terminal en la EC2 de carga (Session Manager, sin llave SSH).
# Ya adentro:  sudo -iu ec2-user  y  cd ~/solventa/docs/H4.3.1-G*/experimento/carga
source "$(dirname "$0")/00-config.sh"
aws ssm start-session --target "$(salida CargaInstancia)"
