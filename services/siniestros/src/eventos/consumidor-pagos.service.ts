import {
  Injectable,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import { Not, Repository } from 'typeorm';
import { Consumer } from 'kafkajs';
import { EstadoSiniestro } from '../entities/siniestro.entity';
import { SiniestroAsistido } from '../entities/siniestro-asistido.entity';
import {
  EVENTOS_ACTIVOS,
  TIPO_PAGO_REALIZADO,
  TOPICO_PAGOS,
  crearKafka,
  log,
} from './kafka';

interface PagoRealizado {
  eventoId: string;
  tipo: string;
  siniestroId: string;
  pagoId: string;
  procesadoEn?: string;
}

// Sprint 3 / EXP-012 (H7.2.1): Siniestros consume PagoRealizado (grupo
// "siniestros") y marca el siniestro como PAGADO. Es idempotente: si el evento
// llega repetido, el UPDATE no encuentra filas pendientes y no cambia nada.
// El offset se confirma despues de aplicar el cambio (autoCommit de kafkajs
// solo confirma mensajes cuyo handler termino sin error).
@Injectable()
export class ConsumidorPagosService
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private consumer: Consumer | null = null;
  aplicados = 0;

  constructor(
    @InjectRepository(SiniestroAsistido)
    private readonly siniestros: Repository<SiniestroAsistido>,
  ) {}

  onApplicationBootstrap(): void {
    if (!EVENTOS_ACTIVOS) return;
    void this.iniciar();
  }

  async onApplicationShutdown(): Promise<void> {
    await this.consumer?.disconnect().catch(() => undefined);
  }

  private async iniciar(): Promise<void> {
    for (;;) {
      try {
        const kafka = crearKafka('siniestros-consumidor');
        this.consumer = kafka.consumer({
          groupId: process.env.KAFKA_GRUPO_SINIESTROS ?? 'siniestros',
        });
        await this.consumer.connect();
        await this.consumer.subscribe({ topic: TOPICO_PAGOS, fromBeginning: true });
        await this.consumer.run({
          partitionsConsumedConcurrently: 3,
          eachMessage: async ({ message }) => {
            const evento = JSON.parse(String(message.value)) as PagoRealizado;
            if (evento.tipo !== TIPO_PAGO_REALIZADO) return;
            await this.aplicar(evento);
          },
        });
        log('consumidor_pagos_iniciado', { topico: TOPICO_PAGOS });
        return;
      } catch (err) {
        // El topico lo crea Pagos: si aun no existe, se reintenta.
        log('consumidor_pagos_error', { error: (err as Error).message });
        await this.consumer?.disconnect().catch(() => undefined);
        await new Promise((r) => setTimeout(r, 3000));
      }
    }
  }

  private async aplicar(e: PagoRealizado): Promise<void> {
    const r = await this.siniestros.update(
      { id: e.siniestroId, estado: Not(EstadoSiniestro.PAGADO) },
      {
        estado: EstadoSiniestro.PAGADO,
        pagoId: e.pagoId,
        fechaPago: e.procesadoEn ? new Date(e.procesadoEn) : new Date(),
      },
    );
    if (r.affected) this.aplicados++;
  }
}
