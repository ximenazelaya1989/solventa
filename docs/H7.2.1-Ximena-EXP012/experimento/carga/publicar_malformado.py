"""EXP-012: publica un mensaje malformado en siniestros.eventos.
Pagos debe intentarlo 3 veces, enviarlo a pagos.dlq y seguir con el resto."""
import os
import sys

from kafka import KafkaProducer

corrida = sys.argv[1] if len(sys.argv) > 1 else "corrida"
p = KafkaProducer(bootstrap_servers=os.environ["KAFKA_BOOTSTRAP"].split(","), acks="all")
p.send("siniestros.eventos", key=f"malformado-{corrida}".encode(), value=b"{esto no es un evento valido")
p.flush(10)
print("mensaje malformado publicado")
