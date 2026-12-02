"""Buscador de lugares Photon (Komoot, datos de OpenStreetMap), de respaldo.

Gratis y sin clave, con uso razonable. Atribución: © OpenStreetMap contributors.
Sirve para buscar ciudades y para poner nombre a la ubicación del GPS.
"""

from __future__ import annotations

import httpx

from ...domain.weather import Location
from ...ports.weather import WeatherServiceError

BASE = "https://photon.komoot.io"
PLACE_TYPES = {"city", "town", "village", "locality", "district", "municipality", "hamlet", "suburb", "county"}


class PhotonClient:
    def __init__(self, contact: str = "", client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(timeout=8.0, headers={"User-Agent": f"Vestia/0.1 (+{contact})"})

    async def _get(self, path: str, params: dict) -> list[dict]:
        try:
            res = await self._client.get(f"{BASE}{path}", params=params)
            if res.status_code >= 400:
                raise WeatherServiceError(f"Photon respondió {res.status_code}")
            return res.json().get("features", [])
        except (httpx.HTTPError, ValueError) as exc:
            raise WeatherServiceError(f"Photon no responde: {exc}") from exc

    async def search(self, query: str, limit: int = 6) -> list[Location]:
        features = await self._get("/api/", {"q": query, "limit": limit * 2, "osm_tag": "place"})
        out = []
        for f in features:
            p = f.get("properties", {})
            if p.get("type") in PLACE_TYPES or p.get("osm_key") == "place":
                lon, lat = f["geometry"]["coordinates"]
                out.append(Location(p.get("name", ""), lat, lon, p.get("state"), p.get("country")))
        return [loc for loc in out if loc.name][:limit]

    async def reverse(self, latitude: float, longitude: float) -> Location | None:
        # Radio amplio (km) y varios resultados: el punto exacto puede no tener nada cerca.
        features = await self._get("/reverse", {"lat": latitude, "lon": longitude, "limit": 5, "radius": 15})
        for f in features:
            p = f.get("properties", {})
            name = p.get("city") or p.get("town") or p.get("village") or p.get("county") or (
                p.get("name") if p.get("type") in PLACE_TYPES else None)
            if name:
                return Location(name, latitude, longitude, p.get("state"), p.get("country"))
        return None
