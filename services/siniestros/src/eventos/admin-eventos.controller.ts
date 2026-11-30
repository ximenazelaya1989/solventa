import { Controller, Get, NotFoundException } from '@nestjs/common';
import { EVENTOS_ACTIVOS } from './kafka';
import { RelayOutboxService } from './relay.service';
import { ConsumidorPagosService } from './consumidor-pagos.service';

// Sprint 3 / EXP-012: estado del outbox y del relay para monitorear la corrida.
// Solo existe con EXPERIMENTO_ADMIN_ENABLED=true (ambiente del experimento).
@Controller('admin/eventos')
export class AdminEventosController {
  constructor(
    private readonly relay: RelayOutboxService,
    private readonly consumidor: ConsumidorPagosService,
  ) {}

  @Get('estado')
  async estado() {
    if (process.env.EXPERIMENTO_ADMIN_ENABLED !== 'true') {
      throw new NotFoundException();
    }
    return {
      modo: EVENTOS_ACTIVOS ? 'eventos' : 'sincrono',
      outboxPendientes: EVENTOS_ACTIVOS ? await this.relay.pendientes() : 0,
      relayPublicados: this.relay.publicados,
      relayErrores: this.relay.errores,
      relayUltimoError: this.relay.ultimoError,
      relayUltimaPublicacion: this.relay.ultimaPublicacion,
      pagosRealizadosAplicados: this.consumidor.aplicados,
    };
  }
}
