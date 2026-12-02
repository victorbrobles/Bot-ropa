"""Protección de toda la app con usuario y contraseña (HTTP Basic, sobre HTTPS).

Se activa poniendo BASIC_AUTH_USER y BASIC_AUTH_PASSWORD. El navegador pide
los datos una vez y los recuerda. /api/health queda libre para que el
servidor (Render) pueda comprobar que la app está viva.
Para frenar ataques de fuerza bruta, tras varios fallos seguidos desde la
misma IP se bloquea un rato.
"""

from __future__ import annotations

import base64
import secrets
import time
from collections import defaultdict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse

PUBLIC_PATHS = {"/api/health"}
MAX_FAILURES = 10
BLOCK_SECONDS = 600


class BasicAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, username: str, password: str, clock=time.monotonic):
        super().__init__(app)
        self._user = username.encode()
        self._password = password.encode()
        self._clock = clock
        self._failures: dict[str, list[float]] = defaultdict(list)

    async def dispatch(self, request: Request, call_next):
        if request.url.path in PUBLIC_PATHS:
            return await call_next(request)
        ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
              or (request.client.host if request.client else "?"))
        now = self._clock()
        recent = [t for t in self._failures[ip] if now - t < BLOCK_SECONDS]
        self._failures[ip] = recent
        if len(recent) >= MAX_FAILURES:
            return PlainTextResponse("Demasiados intentos. Prueba más tarde.", status_code=429)
        if self._valid(request.headers.get("authorization", "")):
            self._failures.pop(ip, None)
            request.state.auth_user = self._user.decode()
            return await call_next(request)
        if request.headers.get("authorization"):
            self._failures[ip].append(now)
        return PlainTextResponse("Acceso privado", status_code=401,
                                 headers={"WWW-Authenticate": 'Basic realm="Vestia", charset="UTF-8"'})

    def _valid(self, header: str) -> bool:
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "basic" or not value:
            return False
        try:
            user, _, password = base64.b64decode(value).partition(b":")
        except (ValueError, TypeError):
            return False
        # compare_digest: tiempo constante, no da pistas sobre qué parte falla
        return secrets.compare_digest(user, self._user) & secrets.compare_digest(password, self._password)
