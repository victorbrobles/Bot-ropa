"""Cuentas de usuario: validación y contraseñas.

Las contraseñas nunca se guardan: se guarda un hash scrypt con sal aleatoria
(función de la biblioteca estándar, lenta a propósito para frenar ataques).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[a-z]{2,}$", re.I)
MIN_PASSWORD = 8
_N, _R, _P = 2 ** 14, 8, 1


class AccountError(ValueError):
    """Mensaje apto para enseñar al usuario."""


@dataclass(frozen=True)
class User:
    id: str  # 32 caracteres hexadecimales: también es el «dueño» de sus datos
    email: str
    name: str
    created_at: str


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL.match(email) or len(email) > 254:
        raise AccountError("Escribe un email válido")
    return email


def check_password(password: str) -> str:
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres")
    if len(password) > 200:
        raise AccountError("La contraseña es demasiado larga")
    return password


def clean_name(name: str) -> str:
    name = " ".join((name or "").split())[:60]
    if not name:
        raise AccountError("Dinos cómo te llamas")
    return name


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=_N, r=_R, p=_P,
                                dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def new_token() -> tuple[str, str]:
    """Token de sesión (va en la cookie) y su hash (lo único que se guarda en la base de datos)."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
