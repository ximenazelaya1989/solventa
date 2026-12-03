#!/usr/bin/env bash
# EXP-015 - Una corrida completa: linea base + reproceso masivo con cotizacion en linea.
#
#   CORRIDA=piloto TOTAL=1000000 RAMPA_S=60 BASE_S=120 ./ejecutar_corrida.sh   # ~6 min
#   CORRIDA=r1 ./ejecutar_corrida.sh                                           # ~75 min (20 M)
#
# Fases: base (BASE_S, solo cotizacion en linea a 50/s) -> reproceso (ordenes con el perfil
# del escenario) -> drenado (hasta lag 0 y outbox vacio) -> cola (COLA_S). Luego analiza.
set -uo pipefail
cd "$(dirname "$0")"
source ~/exp015.env 2>/dev/null || true
export CORRIDA="${CORRIDA:-r1}" TOTAL="${TOTAL:-20000000}" PICO="${PICO:-6061}" RAMPA_S="${RAMPA_S:-300}"
BASE_S="${BASE_S:-600}"; COLA_S="${COLA_S:-120}"; TPS="${TPS:-50}"; DESDE="${DESDE:-0}"; export DESDE
DIR="../resultados/$CORRIDA"; mkdir -p "$DIR"
marca() { echo "$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ),$1" >> "$DIR/eventos.csv"; echo ">>> $(date -u +%H:%M:%S) $1"; }
echo "ts,evento" > "$DIR/eventos.csv"

./preflight.sh || exit 1
redis-cli -u "$REDIS_URL" --raw HGETALL vista:stats > "$DIR/vista_stats_antes.txt"

python3 monitor.py "$DIR/monitor.csv" & MON=$!
k6 run -q -e COTIZACION_URL="$COTIZACION_URL" -e TPS="$TPS" -e DURACION=86400s \
  --out csv="$DIR/k6.csv" --summary-export "$DIR/k6_resumen.json" carga.js > "$DIR/k6.log" 2>&1 & K6=$!
marca base_inicio
sleep "$BASE_S"

marca reproceso_inicio
python3 publicar_ordenes.py "$DIR" | tee "$DIR/publicador.log"
marca ordenes_publicadas

echo "Esperando a que workers, relay y Cotizacion terminen (lag 0 y outbox vacio)..."
while true; do
  ult=$(tail -n 1 "$DIR/monitor.csv")
  IFS=, read -r _ts lagR lagC _a _d _o pend _wc _wd <<< "$ult"
  echo "  lagReproceso=$lagR lagCotizacion=$lagC outboxPendientes=$pend"
  [[ "$lagR" == "0" && "$lagC" == "0" && "$pend" == "0" ]] && break
  sleep 10
done
marca reproceso_fin
sleep "$COLA_S"
kill -INT "$K6"; wait "$K6" 2>/dev/null
marca fin
kill "$MON" 2>/dev/null

redis-cli -u "$REDIS_URL" --raw HGETALL vista:stats > "$DIR/vista_stats_despues.txt"
python3 verificar.py "$DIR" | tee "$DIR/verificacion.log"
gzip -f "$DIR/k6.csv"
python3 analizar.py "$DIR"
echo "Corrida $CORRIDA lista: $DIR/resumen.md"
if [[ -n "${RESULTADOS_BUCKET:-}" ]]; then
  aws s3 cp --recursive --quiet "$DIR" "s3://$RESULTADOS_BUCKET/resultados/$CORRIDA/" && echo "Subido a s3://$RESULTADOS_BUCKET/resultados/$CORRIDA/"
fi
