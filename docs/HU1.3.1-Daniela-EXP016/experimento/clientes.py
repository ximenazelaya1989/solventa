import argparse
import json
import uuid


def clientes(corrida, cantidad):
    namespace = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")
    return [str(uuid.uuid5(namespace, f"{corrida}:cliente:{indice}")) for indice in range(cantidad)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("corrida")
    parser.add_argument("--cantidad", type=int, default=100000)
    args = parser.parse_args()
    print(json.dumps(clientes(args.corrida, args.cantidad)))
