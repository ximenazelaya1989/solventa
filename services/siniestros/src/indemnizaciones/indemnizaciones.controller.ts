import { Body, Controller, Get, Param, Post, Res } from '@nestjs/common';
import type { Response } from 'express';
import { IndemnizacionesService } from './indemnizaciones.service';
import type { SolicitudIndemnizacion } from './indemnizaciones.service';

@Controller('siniestros')
export class IndemnizacionesController {
  constructor(private readonly servicio: IndemnizacionesService) {}

  // Aprueba un siniestro y ordena el desembolso de su indemnizacion (H7.2.1).
  //   Modo sincrono (EXP-006 / control del EXP-012):
  //     201: pago confirmado por Pagos   503: no se pudo completar el pago
  //   Modo eventos (EXP-012, EVENT_DRIVEN_ENABLED=true):
  //     202: aprobado y SiniestroAprobado guardado en el outbox
  @Post('indemnizaciones')
  async aprobarYPagar(
    @Body() body: SolicitudIndemnizacion,
    @Res({ passthrough: true }) res: Response,
  ) {
    const r = await this.servicio.aprobarYPagar(body ?? {});
    res.status(this.servicio.modo === 'eventos' ? 202 : 201);
    return r;
  }

  @Get(':id')
  consultar(@Param('id') id: string) {
    return this.servicio.consultar(id);
  }
}
