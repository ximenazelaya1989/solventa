// EXP-016 (HU1.3.1): campana de un socio. Tasa de llegada (no usuarios fijos):
// BASE min a 500 cot/min -> rampa de 1 min hasta TASA -> PICO min sostenidos -> bajada de 1 min.
// Cada solicitud lleva la fase y el minuto como etiquetas: el resumen trae p95/p99 por fase y por minuto.
import http from 'k6/http';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';
import { Rate, Counter } from 'k6/metrics';

const clientes = new SharedArray('clientes', () => JSON.parse(open(__ENV.CLIENTES)));
const invalidas = new Rate('cotizacion_invalida');
const porDefecto = new Counter('cotizacion_perfil_por_defecto');
const creadas = new Counter('cotizaciones_creadas');
const TASA = Number(__ENV.TASA || 100000);
const BASE = Number(__ENV.BASE_MIN || 5);
const PICO = Number(__ENV.PICO_MIN || 15);
const ORIGEN = __ENV.ORIGEN || 'vista-local';
const URL = __ENV.COTIZACION_URL + '/cotizaciones';
const SOCIO = __ENV.ID_CORRIDA;
const TOTAL = BASE + 1 + PICO + 1;

const umbrales = {
  'http_req_duration{fase:pico}': ['p(95)<=250', 'p(99)<=500'],
  'http_req_failed{fase:pico}': ['rate<=0.001'],
  'cotizacion_invalida{fase:pico}': ['rate<=0.001'],
  'http_req_duration{fase:base}': ['p(95)>=0'],
  'http_req_duration{fase:rampa}': ['p(95)>=0'],
  'http_req_duration{fase:bajada}': ['p(95)>=0'],
  'http_reqs{fase:pico}': ['count>=0'],
  'http_reqs{fase:base}': ['count>=0'],
  'http_reqs{fase:rampa}': ['count>=0'],
  'http_reqs{fase:bajada}': ['count>=0'],
  'http_req_failed{fase:rampa}': ['rate>=0'],
  'cotizacion_invalida{fase:rampa}': ['rate>=0'],
  dropped_iterations: ['count>=0'],
};
for (let m = 0; m < TOTAL + 1; m++) {
  umbrales[`http_req_duration{minuto:${m}}`] = ['p(95)>=0'];
  umbrales[`http_reqs{minuto:${m}}`] = ['count>=0'];
  umbrales[`http_req_failed{minuto:${m}}`] = ['rate>=0'];
}

export const options = {
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  discardResponseBodies: false,
  scenarios: {
    campana: {
      executor: 'ramping-arrival-rate', timeUnit: '1m', startRate: 500,
      preAllocatedVUs: Number(__ENV.VUS || 600), maxVUs: Number(__ENV.MAX_VUS || 4000),
      stages: [
        { duration: `${BASE}m`, target: 500 },
        { duration: '1m', target: TASA },
        { duration: `${PICO}m`, target: TASA },
        { duration: '1m', target: 500 },
      ],
    },
  },
  thresholds: umbrales,
};

function fase(seg) {
  if (seg < BASE * 60) return 'base';
  if (seg < (BASE + 1) * 60) return 'rampa';
  if (seg < (BASE + 1 + PICO) * 60) return 'pico';
  return 'bajada';
}

export default function () {
  const seg = (Date.now() - exec.scenario.startTime) / 1000;
  const tags = { fase: fase(seg), minuto: String(Math.floor(seg / 60)) };
  const cliente = clientes[exec.scenario.iterationInTest % clientes.length];
  const r = http.post(URL, JSON.stringify({
    clienteId: cliente, productoId: '22222222-2222-2222-2222-222222222222', socioDistribucionId: SOCIO,
  }), { headers: { 'Content-Type': 'application/json' }, tags, timeout: '10s' });
  let ok = false;
  if (r.status === 201) {
    creadas.add(1, tags);
    try {
      const d = r.json();
      ok = Boolean(d.id && d.clienteId === cliente && (d.origenPerfil === ORIGEN || d.origenPerfil === 'perfil-por-defecto'));
      if (d.origenPerfil === 'perfil-por-defecto') porDefecto.add(1, tags);
    } catch (_) {}
  }
  invalidas.add(!ok, tags);
}
