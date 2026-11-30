import { Controller, Get, NotFoundException } from '@nestjs/common';
import { EVENTOS_ACTIVOS } from './kafka';
import { ConsumidorSiniestrosService } from './consumidor-siniestros.service';
import { instancia } from '../common/instancia';

// Sprint 3 / EXP-012: contadores del consumidor para monitorear la corrida.
// Solo existe con EXPERIMENTO_ADMIN_ENABLED=true (ambiente del experimento).
@Controller('admin/eventos')
export class AdminEventosController {
  constructor(private readonly consumidor: ConsumidorSiniestrosService) {}

  @Get('estado')
  estado() {
    if (process.env.EXPERIMENTO_ADMIN_ENABLED !== 'true') {
      throw new NotFoundException();
    }
    return {
      modo: EVENTOS_ACTIVOS ? 'eventos' : 'sincrono',
      replica: instancia(),
      procesados: this.consumidor.procesados,
      repetidos: this.consumidor.repetidos,
      enviadosDlq: this.consumidor.enviadosDlq,
      inicioConsumo: this.consumidor.inicioConsumo,
      ultimoProcesado: this.consumidor.ultimoProcesado,
    };
  }
}
