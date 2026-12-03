import http from 'k6/http';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';
import { Rate } from 'k6/metrics';

const clientes = new SharedArray('clientes', () => JSON.parse(open(__ENV.CLIENTES)));
const fallos = new Rate('cotizacion_invalida');
const piloto = __ENV.PILOTO === '1';
const tasa = Number(__ENV.TASA || (piloto ? 500 : 100000));
const segundos = Number(__ENV.SEGUNDOS || 0);
if (!__ENV.COTIZACION_URL || !['vista-local', 'perfilamiento-rest'].includes(__ENV.ORIGEN)) {
  throw new Error('Configurar COTIZACION_URL y ORIGEN antes de iniciar');
}

export const options = {
  summaryTrendStats: ['avg', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    cotizaciones: segundos ? {
      executor: 'constant-arrival-rate', rate: tasa, timeUnit: '1m', duration: segundos + 's',
      preAllocatedVUs: 40, maxVUs: 40,
    } : {
      executor: 'ramping-arrival-rate', timeUnit: '1m', startRate: 500,
      preAllocatedVUs: piloto ? 20 : 1000, maxVUs: piloto ? 50 : 3000,
      stages: [{ duration: '1m', target: tasa }, { duration: piloto ? '1m' : '15m', target: tasa }],
    },
  },
  thresholds: {
    'http_req_duration{fase:meseta}': ['p(95)<=250', 'p(99)<=500'],
    'cotizacion_invalida{fase:meseta}': ['rate<=0.001'],
    dropped_iterations: ['count==0'],
  },
};

export default function () {
  const cliente = clientes[exec.scenario.iterationInTest % clientes.length];
  const tags = { fase: !segundos && Date.now() - exec.scenario.startTime < 60000 ? 'rampa' : 'meseta' };
  const respuesta = http.post(__ENV.COTIZACION_URL + '/cotizaciones', JSON.stringify({
    clienteId: cliente, productoId: '22222222-2222-2222-2222-222222222222',
    socioDistribucionId: __ENV.ID_CORRIDA,
  }), { headers: { 'Content-Type': 'application/json' }, tags });
  let valida = false;
  if (respuesta.status === 201) {
    try {
      const datos = respuesta.json();
      valida = Boolean(datos.id && datos.clienteId === cliente && datos.origenPerfil === __ENV.ORIGEN);
    } catch (_) {}
  }
  fallos.add(!valida, tags);
}
