"""Nombre del lugar a partir de coordenadas (geocodificación inversa).

Usa Nominatim de OpenStreetMap (gratis). Su política de uso pide pocas
peticiones (máx. 1/s) y un User-Agent identificable, así que guardamos el
resultado por zona (~1 km) y no repetimos consultas. Atribución obligatoria:
«© OpenStreetMap contributors». Para mucho tráfico, conviene un servidor
Nominatim propio o un proveedor comercial con el mismo puerto.
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from ...domain.weather import Location
from ...ports.weather import WeatherServiceError

log = logging.getLogger(__name__)
URL = "https://nominatim.openstreetmap.org/reverse"
HEADERS = {"User-Agent": "VestiaBot/0.1 (asistente de moda segun el tiempo)"}
ATTRIBUTION = "Nombres de lugares © OpenStreetMap contributors"


class NominatimReverseGeocoder:
    def __init__(self, client: httpx.AsyncClient | None = None, cache_size: int = 5000, contact: str = ""):
        headers = {"User-Agent": f"Vestia/0.1 (+{contact})"} if contact else HEADERS
        self._client = client or httpx.AsyncClient(timeout=8.0, headers=headers)
        self._cache: dict[tuple[float, float], Location | None] = {}
        self._max = cache_size
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def reverse(self, latitude: float, longitude: float) -> Location | None:
        key = (round(latitude, 2), round(longitude, 2))
        if key in self._cache:
            return self._cache[key]
        async with self._lock:  # respeta el máximo de 1 petición por segundo
            wait = 1.0 - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()
            try:
                res = await self._client.get(URL, params={
                    "format": "jsonv2", "lat": key[0], "lon": key[1], "zoom": 10, "accept-language": "es"})
                res.raise_for_status()
                address = res.json().get("address") or {}
            except (httpx.HTTPError, ValueError) as exc:
                # Nominatim bloquea a menudo las IPs de servidores en la nube: que pruebe el siguiente.
                raise WeatherServiceError(f"Nominatim no responde: {exc}") from exc
        name = next((address[k] for k in ("city", "town", "village", "municipality", "county") if address.get(k)), None)
        location = Location(name, latitude, longitude, address.get("state") or address.get("province"),
                            address.get("country")) if name else None
        if len(self._cache) >= self._max:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = location
        return location

    async def aclose(self):
        await self._client.aclose()
