#!/bin/bash
# Una corrida de EXP-016 en la EC2 de carga.
#   CORRIDA=r1 ORIGEN=vista-local ./corrida.sh            (campana completa: 5 + 1 + 15 + 1 min)
#   CORRIDA=ctl ORIGEN=perfilamiento-rest ./corrida.sh    (comparacion sincrona)
#   CORRIDA=piloto BASE_MIN=1 PICO_MIN=3 TASA=20000 ./corrida.sh
set -uo pipefail
source ~/exp016.env
cd "$(dirname "$0")"
CORRIDA=${CORRIDA:?}; ORIGEN=${ORIGEN:-vista-local}; TASA=${TASA:-100000}
BASE_MIN=${BASE_MIN:-5}; PICO_MIN=${PICO_MIN:-15}; ACTUALIZAR=${ACTUALIZAR:-1000}
OUT=~/resultados/$CORRIDA; mkdir -p $OUT
ID=$(python3 -c 'import uuid;print(uuid.uuid4())')
curl -s -XPOST $COTIZACION_URL/admin/vista/reset-metricas > /dev/null
python3 monitor.py $OUT/monitor.csv 2> $OUT/monitor.err & MON=$!
sleep 4
INICIO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "{\"corrida\":\"$CORRIDA\",\"origen\":\"$ORIGEN\",\"tasa\":$TASA,\"base_min\":$BASE_MIN,\"pico_min\":$PICO_MIN,\"id_corrida\":\"$ID\",\"inicio\":\"$INICIO\"" > $OUT/meta.part
k6 run --quiet --summary-export=$OUT/k6_resumen.json \
  -e CLIENTES=$HOME/clientes.json -e COTIZACION_URL=$COTIZACION_URL -e ORIGEN=$ORIGEN -e TASA=$TASA \
  -e BASE_MIN=$BASE_MIN -e PICO_MIN=$PICO_MIN -e ID_CORRIDA=$ID campana.js > $OUT/k6.log 2>&1 & K6=$!
if [ "$ORIGEN" = vista-local ] && [ "$ACTUALIZAR" -gt 0 ]; then
  ( sleep $(( (BASE_MIN + 1) * 60 + 120 )); python3 actualizar.py $OUT/actualizaciones.csv $ACTUALIZAR > $OUT/actualizar.log 2>&1 ) & ACT=$!
fi
wait $K6; CODIGO=$?
[ -n "${ACT:-}" ] && wait $ACT
FIN=$(date -u +%Y-%m-%dT%H:%M:%SZ)
sleep 20; kill $MON; wait $MON 2>/dev/null
FILAS=$(PGPASSWORD=$DB_PASSWORD PGSSLMODE=require psql -h $DB_HOST -U postgres -d cotizacion_db -tAc "select count(*) from cotizaciones where socio_distribucion_id='$ID'")
curl -s $COTIZACION_URL/admin/vista/aplicados.csv > $OUT/aplicados.csv
cat $OUT/meta.part > $OUT/meta.json; rm $OUT/meta.part
echo ",\"fin\":\"$FIN\",\"k6_codigo\":$CODIGO,\"filas_bd\":${FILAS:-null}}" >> $OUT/meta.json
aws s3 cp --recursive --quiet $OUT s3://$BUCKET/resultados/$CORRIDA/
echo "CORRIDA_OK $CORRIDA k6=$CODIGO filas=$FILAS"
