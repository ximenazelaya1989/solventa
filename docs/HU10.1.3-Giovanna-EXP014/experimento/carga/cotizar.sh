#!/usr/bin/env bash
# EXP-014 - Una cotizacion "a mano" para mostrar la funcionalidad de negocio en el video.
#   ./cotizar.sh            cliente 7 de la corrida "video"
#   ./cotizar.sh 42 c1      cliente 42 de la corrida c1
#   ./cotizar.sh vigilar    una cotizacion cada 2 s (para dejarlo corriendo mientras cae Open Finance)
source ~/exp014.env
cd "$(dirname "$0")"
una() {
  local id; id=$(python3 -c "from comun import cliente; print(cliente(${1:-7}, '${2:-video}'))")
  curl -s -m 5 -w ' | HTTP %{http_code} en %{time_total}s' -X POST "$COTIZACION_URL/cotizaciones" \
    -H 'content-type: application/json' \
    -d "{\"clienteId\":\"$id\",\"productoId\":\"22222222-2222-2222-2222-222222222222\"}" |
    python3 -c "import sys,json; t=sys.stdin.read(); j,_,h=t.partition(' | '); d=json.loads(j) if j.startswith('{') else {}; print(f\"$(date +%T)  prima=\${d.get('prima')}  score={d.get('score')}  perfil={d.get('origenPerfil')}  | {h or t}\")"
}
if [ "${1:-}" = vigilar ]; then while true; do una $((RANDOM % 1000)) "${2:-video}"; sleep 2; done
else una "$@"; fi
