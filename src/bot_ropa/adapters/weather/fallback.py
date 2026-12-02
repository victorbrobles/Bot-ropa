"""Varios proveedores en cadena: si el primero falla, se usa el siguiente.

Un proveedor que falla se aparta unos minutos para no hacer esperar al usuario
en cada petición (p. ej. Open-Meteo devolviendo 429 por exceso de uso en las
IPs compartidas de un hosting gratuito).
"""

from __future__ import annotations

import logging
import time

from ...ports.weather import WeatherServiceError

log = logging.getLogger(__name__)


class FallbackChain:
    def __init__(self, providers: list[tuple[str, object]], cooldown: float = 600, clock=time.monotonic):
        self._providers = providers
        self._cooldown = cooldown
        self._clock = clock
        self._down_until: dict[str, float] = {}
        self.last_errors: dict[str, str] = {}

    async def _call(self, method: str, *args, none_is_miss: bool = False, **kwargs):
        errors = []
        now = self._clock()
        candidates = [p for p in self._providers if self._down_until.get(p[0], 0) <= now] or self._providers
        for name, provider in candidates:
            fn = getattr(provider, method, None)
            if fn is None:
                continue
            try:
                result = await fn(*args, **kwargs)
                self._down_until.pop(name, None)
                if result is None and none_is_miss:
                    self.last_errors[name] = "sin resultado"
                    errors.append(f"{name}: sin resultado")
                    continue  # este no lo sabe: que pruebe el siguiente
                return result
            except WeatherServiceError as exc:
                log.warning("%s.%s ha fallado: %s", name, method, exc)
                self.last_errors[name] = str(exc)
                self._down_until[name] = now + self._cooldown
                errors.append(f"{name}: {exc}")
        raise WeatherServiceError("; ".join(errors) or "Ningún proveedor disponible")

    async def get_forecast(self, latitude, longitude, days=3):
        return await self._call("get_forecast", latitude, longitude, days)

    async def search(self, query, limit=6):
        return await self._call("search", query, limit)

    async def reverse(self, latitude, longitude):
        try:
            return await self._call("reverse", latitude, longitude, none_is_miss=True)
        except WeatherServiceError:
            return None
