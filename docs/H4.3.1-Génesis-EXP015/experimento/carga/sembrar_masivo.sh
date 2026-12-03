#!/usr/bin/env bash
# EXP-015 - Precarga los perfiles que se van a reprocesar, directo en PostgreSQL
# (sin eventos: solo existen en Perfilamiento; Cotizacion los recibe al reprocesarlos).
# Los ids son los mismos que usa Perfilamiento: uuid5(NAMESPACE, "<corrida>:cliente:<i>").
#
#   TOTAL=20000000 ./sembrar_masivo.sh          # por bloques de 1 M, idempotente
set -euo pipefail
TOTAL="${TOTAL:-20000000}"
BLOQUE="${BLOQUE:-1000000}"
CORRIDA="${CORRIDA_MASIVA:-masivo}"
: "${PG_DSN:?falta PG_DSN}"

psql "$PG_DSN" -v ON_ERROR_STOP=1 -q -c 'CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'
for ((desde = 0; desde < TOTAL; desde += BLOQUE)); do
  hasta=$((desde + BLOQUE - 1)); ((hasta >= TOTAL)) && hasta=$((TOTAL - 1))
  t0=$(date +%s)
  psql "$PG_DSN" -v ON_ERROR_STOP=1 -q -c "
    INSERT INTO perfiles_riesgo (id, cliente_id, score, senales_open_finance, version)
    SELECT gen_random_uuid(),
           uuid_generate_v5('5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11'::uuid, '$CORRIDA:cliente:' || i),
           40 + (i % 50), '{\"origen\": \"semilla-masiva\"}'::json, 1
      FROM generate_series($desde, $hasta) AS i
    ON CONFLICT (cliente_id) DO NOTHING"
  echo "$(date -u +%H:%M:%S) perfiles $desde..$hasta listos ($(( $(date +%s) - t0 )) s)"
done
psql "$PG_DSN" -q -c "ANALYZE perfiles_riesgo"
psql "$PG_DSN" -At -c "SELECT 'perfiles en la BD: ' || count(*) FROM perfiles_riesgo"
