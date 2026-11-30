import {
  Injectable,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from '@nestjs/common';
import { InjectDataSource } from '@nestjs/typeorm';
import { DataSource, IsNull } from 'typeorm';
import { CompressionTypes, Partitioners, Producer } from 'kafkajs';
import { OutboxEvento } from '../entities/outbox-evento.entity';
import {
  EVENTOS_ACTIVOS,
  TOPICO_SINIESTROS,
  asegurarTopicos,
  crearKafka,
  log,
} from './kafka';

const num = (v: string | undefined, d: number) => Number(v ?? d);
const dormir = (ms: number) => new Promise((r) => setTimeout(r, ms));

// Sprint 3 / EXP-012 (H7.2.1): relay outbox -> Kafka (ADR-02).
//  1. Lee un lote de filas sin publicar con FOR UPDATE SKIP LOCKED (varias
//     replicas de Siniestros pueden correr el relay sin pisarse).
//  2. Las publica en siniestros.eventos con clave = siniestroId, productor
//     idempotente y acks=all (-1): solo vuelve cuando min.insync.replicas
//     brokers guardaron el mensaje.
//  3. Marca publicado_en en la misma transaccion. Si Kafka no confirma, la
//     transaccion se revierte y el lote se reintenta: entrega al menos una vez,
//     por eso Pagos es idempotente.
// Solo corre con EVENT_DRIVEN_ENABLED=true.
@Injectable()
export class RelayOutboxService
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private readonly lote = num(process.env.RELAY_LOTE, 500);
  private readonly esperaMs = num(process.env.RELAY_ESPERA_MS, 50);
  private readonly particiones = num(process.env.KAFKA_PARTICIONES, 12);
  private producer: Producer | null = null;
  private detenido = false;

  publicados = 0;
  errores = 0;
  ultimoError: string | null = null;
  ultimaPublicacion: Date | null = null;

  constructor(@InjectDataSource() private readonly ds: DataSource) {}

  onApplicationBootstrap(): void {
    if (!EVENTOS_ACTIVOS) return;
    void this.correr();
  }

  async onApplicationShutdown(): Promise<void> {
    this.detenido = true;
    await this.producer?.disconnect().catch(() => undefined);
  }

  private async conectar(): Promise<Producer> {
    const kafka = crearKafka('siniestros-relay');
    await asegurarTopicos(kafka, [
      { nombre: TOPICO_SINIESTROS, particiones: this.particiones },
    ]);
    const producer = kafka.producer({
      idempotent: true,
      maxInFlightRequests: 1,
      createPartitioner: Partitioners.DefaultPartitioner,
    });
    await producer.connect();
    log('relay_conectado', { topico: TOPICO_SINIESTROS });
    return producer;
  }

  private async correr(): Promise<void> {
    while (!this.detenido) {
      try {
        if (!this.producer) this.producer = await this.conectar();
        const n = await this.publicarLote(this.producer);
        if (n === 0) await dormir(this.esperaMs);
      } catch (err) {
        this.errores++;
        this.ultimoError = (err as Error).message;
        log('relay_error', { error: this.ultimoError });
        await dormir(1000);
      }
    }
  }

  // Publica un lote del outbox. Devuelve cuantos eventos publico.
  async publicarLote(producer: Producer): Promise<number> {
    return this.ds.transaction(async (m) => {
      const filas = await m
        .getRepository(OutboxEvento)
        .createQueryBuilder('o')
        .where('o.publicado_en IS NULL')
        .orderBy('o.creado_en', 'ASC')
        .limit(this.lote)
        .setLock('pessimistic_write')
        .setOnLocked('skip_locked')
        .getMany();
      if (filas.length === 0) return 0;

      // Si Kafka no confirma, send() lanza y la transaccion se revierte.
      await producer.send({
        topic: TOPICO_SINIESTROS,
        acks: -1,
        compression: CompressionTypes.None,
        messages: filas.map((f) => ({
          key: f.clave,
          value: JSON.stringify(f.payload),
          headers: { tipo: f.tipo, eventoId: f.id },
        })),
      });

      const ahora = new Date();
      await m.getRepository(OutboxEvento).update(
        filas.map((f) => f.id),
        { publicadoEn: ahora },
      );
      this.publicados += filas.length;
      this.ultimaPublicacion = ahora;
      return filas.length;
    });
  }

  async pendientes(): Promise<number> {
    return this.ds
      .getRepository(OutboxEvento)
      .countBy({ publicadoEn: IsNull() });
  }
}
