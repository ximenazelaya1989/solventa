import { Column, CreateDateColumn, Entity, Index, PrimaryColumn } from 'typeorm';

// Sprint 3 / EXP-012 (H7.2.1): outbox transaccional (ADR-02).
// La fila se inserta en la MISMA transaccion que aprueba el siniestro: si la
// aprobacion se confirma, su evento SiniestroAprobado existe; si falla, no
// existe ninguno de los dos. El relay la publica en Kafka y marca publicadoEn.
// Mismo esquema que en Consentimiento (convencion del equipo, ADR-03).
@Entity('outbox_eventos')
@Index('ix_outbox_pendientes', ['creadoEn'], { where: '"publicado_en" IS NULL' })
export class OutboxEvento {
  // Es tambien el eventoId del mensaje (los consumidores deduplican por el).
  @PrimaryColumn({ type: 'uuid' })
  id!: string;

  @Column({ type: 'varchar' })
  tipo!: string; // SiniestroAprobado

  // Clave de particion en Kafka: siniestroId.
  @Column({ type: 'varchar' })
  clave!: string;

  @Column({ type: 'jsonb' })
  payload!: Record<string, unknown>;

  @CreateDateColumn({ name: 'creado_en', type: 'timestamptz' })
  creadoEn!: Date;

  @Column({ name: 'publicado_en', type: 'timestamptz', nullable: true })
  publicadoEn!: Date | null;
}
