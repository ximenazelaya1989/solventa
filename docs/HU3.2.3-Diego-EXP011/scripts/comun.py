"""Utilidades compartidas por los scripts del experimento HU3.2.3."""
import os
import time
import uuid

import jwt

NAMESPACE_EXPERIMENTO = uuid.UUID("5b0e7b9e-3f0a-4c1e-9a52-2f1d6a3c0e11")  # igual que en los servicios
JWT_SECRET = os.getenv("JWT_SECRET", "solventa-local")
CONSENTIMIENTO_URL = os.getenv("CONSENTIMIENTO_URL", "http://localhost:18005").rstrip("/")
PERFILAMIENTO_URL = os.getenv("PERFILAMIENTO_URL", "http://localhost:18002").rstrip("/")
# En AWS el ALB usa un certificado autofirmado: TLS_VERIFY=false (el trafico sigue cifrado).
VERIFY = os.getenv("TLS_VERIFY", "true").lower() != "false"


def cliente_id(corrida: str, i: int) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE_EXPERIMENTO, f"{corrida}:cliente:{i}")


def consentimiento_id(corrida: str, i: int) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE_EXPERIMENTO, f"{corrida}:consentimiento:{i}")


def token(sub: str, rol: str, scope: str) -> str:
    return jwt.encode({"sub": sub, "rol": rol, "scope": scope, "exp": int(time.time()) + 7200}, JWT_SECRET, "HS256")


def token_cliente(cid: uuid.UUID) -> str:
    """El titular revoca su propio consentimiento (sub = clienteId)."""
    return token(str(cid), "cliente", "consentimiento:write consentimiento:read")


def token_lector() -> str:
    """Quien consulta perfiles en la carga de fondo (p. ej. Cotizacion)."""
    return token("cotizacion", "servicio", "perfil:read")
