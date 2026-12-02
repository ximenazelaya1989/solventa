// EXP-014 (HU10.1.3) - Carga sostenida de cotizaciones con k6.
// 50 cotizaciones/s (constant-arrival-rate) durante DURACION (por defecto 50 min:
// 10 normal + 30 falla + 10 recuperacion). Cliente al azar entre los precargados.
// Exito = 201 (la cotizacion se emitio; con perfil de la vista o perfil por defecto).
//
//   k6 run -e COTIZACION_URL=http://<alb> --out csv=resultados/c1/k6.csv carga.js
//   k6 run -e COTIZACION_URL=http://<alb> -e TPS=2 -e DURACION=30s carga.js   # humo
import http from 'k6/http';
import { check } from 'k6';
import { SharedArray } from 'k6/data';

const TPS = Number(__ENV.TPS || 50);
const DURACION = __ENV.DURACION || '3000s';
const clientes = new SharedArray('clientes', () => JSON.parse(open('./clientes.json')));

export const options = {
  scenarios: {
    cotizaciones: {
      executor: 'constant-arrival-rate',
      rate: TPS,
      timeUnit: '1s',
      duration: DURACION,
      preAllocatedVUs: 100,
      maxVUs: 1000,
    },
  },
  thresholds: {
    checks: ['rate>=0.9995'],                                     // disponibilidad >= 99,95 %
    'http_req_duration{name:cotizacion}': ['p(95)<=250', 'p(99)<=500'],
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(95)', 'p(99)', 'max'],
};

export default function () {
  const clienteId = clientes[Math.floor(Math.random() * clientes.length)];
  const res = http.post(
    `${__ENV.COTIZACION_URL}/cotizaciones`,
    JSON.stringify({ clienteId, productoId: '22222222-2222-2222-2222-222222222222' }),
    { headers: { 'content-type': 'application/json' }, timeout: '10s', tags: { name: 'cotizacion' } },
  );
  check(res, { 'cotizacion emitida (201)': (r) => r.status === 201 });
}
