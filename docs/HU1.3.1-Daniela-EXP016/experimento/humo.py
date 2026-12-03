import argparse
import json
import time
import uuid
from urllib.request import Request, urlopen

from clientes import clientes


def post(url, datos):
    solicitud = Request(url, json.dumps(datos).encode(), {"Content-Type": "application/json"})
    with urlopen(solicitud, timeout=10) as respuesta:
        return json.load(respuesta)


def probar(origen):
    corrida = f"humo-{uuid.uuid4().hex}"
    cliente = clientes(corrida, 1)[0]
    perfiles = "http://127.0.0.1:18002"
    cotizaciones = "http://127.0.0.1:18001/cotizaciones"
    semilla = post(perfiles + "/admin/perfiles/semilla-eventos", {"corrida": corrida, "cantidad": 1})
    assert semilla["creados"] == 1
    socio = str(uuid.uuid4())
    datos = {"clienteId": cliente, "productoId": "22222222-2222-2222-2222-222222222222", "socioDistribucionId": socio}
    for esperado in (40, 45):
        if esperado == 45:
            actualizado = post(f"{perfiles}/perfiles/{cliente}/recalcular", {"ajuste": 5})
            esperado = actualizado["score"]
            assert esperado != 40
        limite = time.monotonic() + 60
        while True:
            cotizacion = post(cotizaciones, datos)
            if cotizacion["origenPerfil"] == origen and cotizacion["score"] == esperado:
                assert cotizacion["clienteId"] == cliente
                assert uuid.UUID(cotizacion["id"])
                print(json.dumps(cotizacion))
                break
            if time.monotonic() >= limite:
                raise AssertionError(cotizacion)
            time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("origen", choices=["vista-local", "perfilamiento-rest"])
    probar(parser.parse_args().origen)
