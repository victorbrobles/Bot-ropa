"""Casos de uso de las cuentas: registro, inicio y cierre de sesión."""

from __future__ import annotations

import hmac
import logging
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from ..domain.accounts import (
    AccountError, User, check_password, clean_name, hash_password, new_token, normalize_email, token_hash,
    verify_password,
)

log = logging.getLogger(__name__)
SESSION_DAYS = 30
MAX_FAILED_LOGINS = 8
LOCK_SECONDS = 900
# Hash de una contraseña cualquiera: si el email no existe, se compara igual (mismo tiempo de respuesta).
_DUMMY_HASH = hash_password("contraseña-de-relleno")


class AccountService:
    def __init__(self, users, registration_code: str | None = None, clock=time.time):
        self._users = users
        self._code = registration_code or None
        self._clock = clock
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._register_lock = threading.Lock()

    @property
    def code_required(self) -> bool:
        return self._code is not None

    def register(self, email: str, password: str, name: str, code: str | None = None) -> tuple[User, str]:
        if self._code and not hmac.compare_digest((code or "").strip(), self._code):
            raise AccountError("El código de invitación no es correcto")
        email, password, name = normalize_email(email), check_password(password), clean_name(name)
        with self._register_lock:  # para que solo el primero de verdad se quede con los datos anteriores
            if self._users.by_email(email):
                raise AccountError("Ya existe una cuenta con ese email")
            first = self._users.count() == 0
            user = User(uuid.uuid4().hex, email, name, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            self._users.add(user, hash_password(password))
            if first:
                moved = self._users.claim_existing_data(user.id)
                log.info("Primer usuario: se le asignan los datos anteriores %s", moved)
        return user, self._start_session(user.id)

    def login(self, email: str, password: str, ip: str) -> tuple[User, str]:
        key = f"{ip}|{(email or '').strip().lower()}"
        now = self._clock()
        self._failures[key] = [t for t in self._failures[key] if now - t < LOCK_SECONDS]
        if len(self._failures[key]) >= MAX_FAILED_LOGINS:
            raise AccountError("Demasiados intentos fallidos. Espera unos minutos y vuelve a probar.")
        try:
            found = self._users.by_email(normalize_email(email))
        except AccountError:
            found = None
        if not verify_password(password or "", found[1] if found else _DUMMY_HASH) or not found:
            self._failures[key].append(now)
            raise AccountError("Email o contraseña incorrectos")
        self._failures.pop(key, None)
        return found[0], self._start_session(found[0].id)

    def logout(self, token: str | None) -> None:
        if token:
            self._users.delete_session(token_hash(token))

    def user_for(self, token: str | None) -> User | None:
        if not token or len(token) > 100:
            return None
        user_id = self._users.session_user(token_hash(token), self._clock())
        return self._users.by_id(user_id) if user_id else None

    def _start_session(self, user_id: str) -> str:
        token, hashed = new_token()
        self._users.add_session(hashed, user_id, self._clock() + SESSION_DAYS * 86400)
        return token
