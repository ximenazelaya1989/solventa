import {
  BadRequestException,
  Injectable,
  OnApplicationBootstrap,
  OnApplicationShutdown,
} from '@nestjs/common';
import { randomUUID } from 'crypto';
import { Consumer, KafkaMessage, Partitioners, Producer } from 'kafkajs';
import { PagosService } from '../pagos/pagos.service';
import { instancia } from '../common/instancia';
import {
  EVENTOS_ACTIVOS,
  TIPO_PAGO_REALIZADO,
  TIPO_SINIESTRO_APROBADO,
  TOPICO_DLQ,
  TOPICO_PAGOS,
  TOPICO_SINIESTROS,
  VERSION_ESQUEMA,
  asegurarTopicos,
  crearKafka,
  log,
} from './kafka';

const num = (v: string | undefined, d: number) => Number(v ?? d);
const dormir = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface SiniestroAprobado {
  eventoId: string;
  tipo: string;
  version: number;
  ocurridoEn: string;
  siniestroId: string;
  polizaId?: string;
  monto: number;
  moneda?: string;
  claveIdempotencia: string;
}

// Error que no se arregla reintentando (mensaje malformado o invalido).
class ErrorPermanente extends Error {}

// Sprint 3 / EXP-012 (H7.2.1): Pagos consume SiniestroAprobado (grupo "pagos").
//  - Retencion de eventos en Kafka: si Pagos esta caido, los eventos esperan en
//    siniestros.eventos y el grupo retoma desde su ultimo offset confirmado.
//  - Consumo concurrente: varias particiones a la vez y, dentro de cada lote,
//    varios mensajes en paralelo (cada siniestro tiene un solo evento, asi que
//    no hay orden que cuidar entre mensajes de la misma particion).
//  - Commit del offset DESPUES de procesar: solo se resuelve el offset de un
//    bloque cuando todos sus pagos quedaron guardados y su PagoRealizado
//    publicado. Si Pagos cae a mitad, el bloque se vuelve a entregar.
//  - Idempotencia (mecanismo heredado del EXP-006): UNIQUE por llave y por
//    eventoId; un evento repetido devuelve el pago existente y no paga doble.
//  - DLQ: un mensaje que falla 3 veces por un error permanente se publica en
//    pagos.dlq y se confirma su offset, para no bloquear la particion.
//    Los errores transitorios (BD caida) NO van a la DLQ: se reintenta el lote.
@Injectable()
export class ConsumidorSiniestrosService
  implements OnApplicationBootstrap, OnApplicationShutdown
{
  private readonly particionesParalelas = num(
    process.env.CONSUMO_PARTICIONES_PARALELAS,
    10,
  );
  private readonly concurrenciaLote = num(process.env.CONSUMO_CONCURRENCIA_LOTE, 5);
  private readonly maxIntentos = num(process.env.DLQ_MAX_INTENTOS, 3);
  private readonly particionesPagos = num(process.env.KAFKA_PARTICIONES_PAGOS, 6);

  private consumer: Consumer | null = null;
  private producer: Producer | null = null;

  procesados = 0;
  repetidos = 0;
  enviadosDlq = 0;
  ultimoProcesado: Date | null = null;
  inicioConsumo: Date | null = null;

  constructor(private readonly pagos: PagosService) {}

  onApplicationBootstrap(): void {
    if (!EVENTOS_ACTIVOS) return;
    void this.iniciar();
  }

  async onApplicationShutdown(): Promise<void> {
    await this.consumer?.disconnect().catch(() => undefined);
    await this.producer?.disconnect().catch(() => undefined);
  }

  private async iniciar(): Promise<void> {
    for (;;) {
      try {
        const kafka = crearKafka(`pagos-${instancia()}`);
        await asegurarTopicos(kafka, [
          { nombre: TOPICO_PAGOS, particiones: this.particionesPagos },
          { nombre: TOPICO_DLQ, particiones: 1 },
        ]);
        this.producer = kafka.producer({
          idempotent: true,
          maxInFlightRequests: 1,
          createPartitioner: Partitioners.DefaultPartitioner,
        });
        await this.producer.connect();

        this.consumer = kafka.consumer({
          groupId: process.env.KAFKA_GRUPO_PAGOS ?? 'pagos',
          sessionTimeout: num(process.env.KAFKA_SESSION_TIMEOUT_MS, 10000),
          heartbeatInterval: 1000,
        });
        await this.consumer.connect();
        await this.consumer.subscribe({
          topic: TOPICO_SINIESTROS,
          fromBeginning: true,
        });
        this.consumer.on(this.consumer.events.GROUP_JOIN, (e) => {
          log('grupo_pagos_unido', {
            replica: instancia(),
            asignacion: e.payload.memberAssignment,
          });
        });
        await this.consumer.run({
          partitionsConsumedConcurrently: this.particionesParalelas,
          eachBatchAutoResolve: false,
          autoCommitInterval: 1000,
          eachBatch: async ({
            batch,
            resolveOffset,
            heartbeat,
            commitOffsetsIfNecessary,
            isRunning,
            isStale,
          }) => {
            const msgs = batch.messages;
            for (let i = 0; i < msgs.length; i += this.concurrenciaLote) {
              if (!isRunning() || isStale()) break;
              const bloque = msgs.slice(i, i + this.concurrenciaLote);
              await Promise.all(bloque.map((m) => this.procesarMensaje(m)));
              resolveOffset(bloque[bloque.length - 1].offset);
              await heartbeat();
              await commitOffsetsIfNecessary();
            }
          },
        });
        log('consumidor_siniestros_iniciado', {
          replica: instancia(),
          topico: TOPICO_SINIESTROS,
          particionesParalelas: this.particionesParalelas,
          concurrenciaLote: this.concurrenciaLote,
        });
        return;
      } catch (err) {
        log('consumidor_siniestros_error', { error: (err as Error).message });
        await this.consumer?.disconnect().catch(() => undefined);
        await this.producer?.disconnect().catch(() => undefined);
        await dormir(3000);
      }
    }
  }

  private async procesarMensaje(m: KafkaMessage): Promise<void> {
    let ultimoError = '';
    for (let intento = 1; intento <= this.maxIntentos; intento++) {
      try {
        const evento = this.parsear(m);
        await this.pagar(evento);
        return;
      } catch (err) {
        if (!(err instanceof ErrorPermanente) && !(err instanceof BadRequestException)) {
          // Transitorio (BD, pasarela, Kafka): no se confirma el offset y el
          // lote se vuelve a entregar.
          throw err;
        }
        ultimoError = (err as Error).message;
        await dormir(100 * intento);
      }
    }
    await this.enviarADlq(m, ultimoError);
  }

  private parsear(m: KafkaMessage): SiniestroAprobado {
    let e: SiniestroAprobado;
    try {
      e = JSON.parse(String(m.value)) as SiniestroAprobado;
    } catch {
      throw new ErrorPermanente('mensaje no es JSON valido');
    }
    if (!e || e.tipo !== TIPO_SINIESTRO_APROBADO) {
      throw new ErrorPermanente(`tipo de evento inesperado: ${e?.tipo}`);
    }
    if (!e.eventoId || !e.siniestroId || !e.claveIdempotencia) {
      throw new ErrorPermanente('faltan eventoId, siniestroId o claveIdempotencia');
    }
    return e;
  }

  private async pagar(e: SiniestroAprobado): Promise<void> {
    const sol = this.pagos.validar({
      claveIdempotencia: e.claveIdempotencia,
      siniestroId: e.siniestroId,
      polizaId: e.polizaId ?? null,
      monto: e.monto,
      moneda: e.moneda,
    });
    const { pago, idempotente } = await this.pagos.desembolsar(sol, {
      forzarIdempotencia: true,
      eventoId: e.eventoId,
    });
    // Se publica despues de guardar el pago. Si Pagos cae entre ambos pasos,
    // el SiniestroAprobado se vuelve a entregar, el pago se encuentra por su
    // llave y el PagoRealizado se publica de nuevo (Siniestros es idempotente).
    await this.producer!.send({
      topic: TOPICO_PAGOS,
      acks: -1,
      messages: [
        {
          key: e.siniestroId,
          value: JSON.stringify({
            eventoId: randomUUID(),
            tipo: TIPO_PAGO_REALIZADO,
            version: VERSION_ESQUEMA,
            ocurridoEn: new Date().toISOString(),
            siniestroId: e.siniestroId,
            pagoId: pago.id,
            claveIdempotencia: pago.claveIdempotencia,
            monto: pago.monto,
            moneda: pago.moneda,
            procesadoEn: (pago.fechaProcesado ?? new Date()).toISOString(),
            eventoOrigenId: e.eventoId,
          }),
          headers: { tipo: TIPO_PAGO_REALIZADO },
        },
      ],
    });
    if (idempotente) this.repetidos++;
    this.procesados++;
    this.ultimoProcesado = new Date();
    if (!this.inicioConsumo) this.inicioConsumo = this.ultimoProcesado;
  }

  private async enviarADlq(m: KafkaMessage, error: string): Promise<void> {
    await this.producer!.send({
      topic: TOPICO_DLQ,
      acks: -1,
      messages: [
        {
          key: m.key,
          value: m.value,
          headers: {
            error,
            intentos: String(this.maxIntentos),
            topicoOrigen: TOPICO_SINIESTROS,
            offsetOrigen: m.offset,
            enviadoEn: new Date().toISOString(),
          },
        },
      ],
    });
    this.enviadosDlq++;
    log('mensaje_a_dlq', { offset: m.offset, error });
  }
}
