// EXP-015 (H4.3.1) - Cotizacion en linea durante el reproceso masivo (k6).
// 50 cotizaciones/s constantes (igual que EXP-014) durante DURACION, sobre los clientes
// precargados de la corrida "linea" (preparar_linea.py). Exito = 201.
//
//   k6 run -e COTIZACION_URL=http://<alb> -e DURACION=4500s --out csv=resultados/r1/k6.csv carga.js
import http from 'k6/http';
import { check } from 'k6';
import { SharedArray } from 'k6/data';

const TPS = Number(__ENV.TPS || 50);
const DURACION = __ENV.DURACION || '4500s';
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
