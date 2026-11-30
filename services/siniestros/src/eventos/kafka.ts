import { Admin, Kafka, logLevel } from 'kafkajs';

// Sprint 3 / EXP-012 (H7.2.1): integracion por eventos sobre Kafka (ADR-01).
// Convencion del equipo (ADR-03): topicos <servicio>.<algo>, clave = id de la
// entidad de negocio, eventos con eventoId, tipo, version y ocurridoEn.
export const EVENTOS_ACTIVOS = process.env.EVENT_DRIVEN_ENABLED === 'true';

export const TOPICO_SINIESTROS =
  process.env.KAFKA_TOPICO_SINIESTROS ?? 'siniestros.eventos';
export const TOPICO_PAGOS = process.env.KAFKA_TOPICO_PAGOS ?? 'pagos.eventos';

export const TIPO_SINIESTRO_APROBADO = 'SiniestroAprobado';
export const TIPO_PAGO_REALIZADO = 'PagoRealizado';
export const VERSION_ESQUEMA = 1;

const num = (v: string | undefined, d: number) => Number(v ?? d);

export function crearKafka(clientId: string): Kafka {
  const brokers = (process.env.KAFKA_BOOTSTRAP ?? 'localhost:19094')
    .split(',')
    .map((b) => b.trim())
    .filter(Boolean);
  return new Kafka({
    clientId,
    brokers,
    // MSK con TLS (puerto 9094): KAFKA_SSL=true. Kafka en EC2 / local: false.
    ssl: process.env.KAFKA_SSL === 'true',
    logLevel: logLevel.WARN,
    retry: { initialRetryTime: 300, retries: 8 },
  });
}

// Crea los topicos si no existen (idempotente). Particiones y replicas por
// variables: en AWS 12 particiones, factor 3 y min.insync.replicas=2.
export async function asegurarTopicos(
  kafka: Kafka,
  topicos: { nombre: string; particiones: number }[],
): Promise<void> {
  const replicas = num(process.env.KAFKA_REPLICAS, 1);
  const minIsr = num(process.env.KAFKA_MIN_ISR, 1);
  const admin: Admin = kafka.admin();
  await admin.connect();
  try {
    const existentes = new Set(await admin.listTopics());
    const nuevos = topicos.filter((t) => !existentes.has(t.nombre));
    if (nuevos.length > 0) {
      await admin.createTopics({
        waitForLeaders: true,
        topics: nuevos.map((t) => ({
          topic: t.nombre,
          numPartitions: t.particiones,
          replicationFactor: replicas,
          configEntries: [
            { name: 'min.insync.replicas', value: String(minIsr) },
            // Retencion de 7 dias: los eventos esperan aunque Pagos este caido.
            { name: 'retention.ms', value: String(7 * 24 * 3600 * 1000) },
          ],
        })),
      });
    }
  } finally {
    await admin.disconnect();
  }
}

export function log(evento: string, datos: Record<string, unknown> = {}): void {
  console.log(JSON.stringify({ ts: new Date().toISOString(), evento, ...datos }));
}
