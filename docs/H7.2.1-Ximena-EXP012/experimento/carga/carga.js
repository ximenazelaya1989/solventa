// EXP-012 (H7.2.1) - Carga de aprobaciones de siniestros con k6.
// 50 aprobaciones por segundo durante 10 minutos (30.000 aprobaciones).
// Disponibilidad de Siniestros = aprobaciones aceptadas / aprobaciones enviadas.
//   Modo eventos (tacticas): aceptada = 202 (aprobado + SiniestroAprobado en el outbox)
//   Modo control (sincrono): aceptada = 201 (Pagos confirmo el pago en la misma llamada)
//
//   k6 run -e SINIESTROS_URL=http://<alb> -e MODO=eventos carga.js
//   k6 run -e SINIESTROS_URL=http://<alb> -e TPS=1 -e DURACION=60s carga.js   # smoke test
import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

const TPS = Number(__ENV.TPS || 50);
const DURACION = __ENV.DURACION || '600s';
const ESPERADO = (__ENV.MODO || 'eventos') === 'eventos' ? 202 : 201;

export const options = {
  scenarios: {
    aprobaciones: {
      executor: 'constant-arrival-rate',
      rate: TPS,
      timeUnit: '1s',
      duration: DURACION,
      preAllocatedVUs: 100,
      // En modo control una aprobacion puede tardar hasta ~30 s reintentando:
      // a 50 TPS hacen falta muchos VUs en vuelo para no descartar iteraciones.
      maxVUs: 2000,
    },
  },
  // Criterio del ASR: disponibilidad >= 99,999 %
  thresholds: { checks: ['rate>=0.99999'] },
  summaryTrendStats: ['avg', 'min', 'med', 'p(95)', 'p(99)', 'max'],
};

const aceptadas = new Counter('aprobaciones_aceptadas');
const rechazadas = new Counter('aprobaciones_rechazadas');

export default function () {
  const res = http.post(
    `${__ENV.SINIESTROS_URL}/siniestros/indemnizaciones`,
    JSON.stringify({ monto: 1000, moneda: 'USD' }),
    {
      headers: { 'content-type': 'application/json' },
      // Mayor que el presupuesto de reintentos del modo control (30 s).
      timeout: '60s',
      tags: { name: 'aprobacion' },
    },
  );
  const ok = check(res, { [`aprobacion aceptada (${ESPERADO})`]: (r) => r.status === ESPERADO });
  if (ok) aceptadas.add(1);
  else rechazadas.add(1);
}
