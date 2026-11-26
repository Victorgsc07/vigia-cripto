"""Autenticación: contraseña con PBKDF2, tokens de sesión firmados con HMAC y API key del LLM.

Solo usa la biblioteca estándar. La UI recibe un token de sesión al iniciar sesión y lo guarda
en memoria; no existe ningún secreto en el código de React ni en variables VITE_.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

ITERACIONES = 240_000


class ErrorAutenticacion(Exception):
    """Credenciales, token o API key ausentes o incorrectos."""


def hash_password(password: str, sal: str | None = None) -> str:
    sal = sal or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), sal.encode(), ITERACIONES)
    return f"pbkdf2_sha256${ITERACIONES}${sal}${dk.hex()}"


def verificar_password(password: str, guardado: str) -> bool:
    try:
        _, it, sal, hx = guardado.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), sal.encode(), int(it))
    return hmac.compare_digest(dk.hex(), hx)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def crear_token(usuario: str, secreto: str, minutos: int, ahora: float | None = None) -> str:
    ahora = time.time() if ahora is None else ahora
    cuerpo = _b64(json.dumps({"sub": usuario, "exp": int(ahora + minutos * 60)}).encode())
    firma = _b64(hmac.new(secreto.encode(), cuerpo.encode(), hashlib.sha256).digest())
    return f"{cuerpo}.{firma}"


def verificar_token(token: str | None, secreto: str, ahora: float | None = None) -> str:
    if not token or "." not in token:
        raise ErrorAutenticacion("Falta el token de sesión.")
    cuerpo, firma = token.rsplit(".", 1)
    esperada = _b64(hmac.new(secreto.encode(), cuerpo.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(firma, esperada):
        raise ErrorAutenticacion("Token de sesión inválido.")
    datos = json.loads(_unb64(cuerpo))
    if datos["exp"] < (time.time() if ahora is None else ahora):
        raise ErrorAutenticacion("La sesión expiró. Inicia sesión de nuevo.")
    return datos["sub"]


def verificar_api_key(recibida: str | None, esperada: str) -> None:
    """Rechaza claves ausentes o incorrectas (comparación en tiempo constante)."""
    if not esperada:
        raise ErrorAutenticacion("El servidor no tiene LLM_API_KEY configurada.")
    if not recibida:
        raise ErrorAutenticacion("Falta la API key (cabecera X-API-Key).")
    if not hmac.compare_digest(recibida.encode(), esperada.encode()):
        raise ErrorAutenticacion("API key incorrecta.")


def enmascarar(texto: str, secretos: list[str]) -> str:
    """Quita secretos de cualquier texto antes de guardarlo en logs o en la base de datos."""
    for s in secretos:
        if s:
            texto = texto.replace(s, "***")
    return texto
