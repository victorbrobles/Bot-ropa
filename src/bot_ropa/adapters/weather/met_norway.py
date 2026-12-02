"""Previsión del Instituto Meteorológico de Noruega (MET Norway), de respaldo.

Gratis, cubre todo el mundo y PERMITE USO COMERCIAL (licencia CC BY 4.0, hay
que citar la fuente). Condiciones: identificarse con un User-Agent que incluya
una forma de contacto (la URL de la app) y no abusar (cacheamos por zona).
https://api.met.no/doc/TermsOfService

Devuelve las horas en UTC: el desfase horario lo pone la app con la zona
horaria del navegador.
"""

from __future__ import annotations

import math

import httpx

from ...domain.weather import Forecast, HourlyWeather, Location
from ...ports.weather import WeatherServiceError

URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
ATTRIBUTION = "Datos meteorológicos de MET Norway (CC BY 4.0)"

# symbol_code de MET -> código WMO que usa el resto de la app
_SYMBOLS = [
    ("thunder", 95), ("heavysnow", 75), ("lightsnow", 71), ("snow", 73), ("sleet", 66),
    ("heavyrainshowers", 82), ("lightrainshowers", 80), ("rainshowers", 81),
    ("heavyrain", 65), ("lightrain", 61), ("rain", 63), ("fog", 45),
    ("partlycloudy", 2), ("cloudy", 3), ("fair", 1), ("clearsky", 0),  # «partlycloudy» antes que «cloudy»
]


def wmo_code(symbol: str) -> int:
    base = (symbol or "").split("_")[0]
    return next((code for key, code in _SYMBOLS if key in base), 2)


def feels_like(temp: float, wind_kmh: float, humidity: float | None) -> float:
    """Sensación térmica: viento frío por debajo de 10 °C, índice de calor por encima de 27 °C."""
    if temp <= 10 and wind_kmh > 4.8:
        v = wind_kmh ** 0.16
        return 13.12 + 0.6215 * temp - 11.37 * v + 0.3965 * temp * v
    if temp >= 27 and humidity and humidity >= 40:
        f = temp * 9 / 5 + 32
        hi = (-42.379 + 2.04901523 * f + 10.14333127 * humidity - 0.22475541 * f * humidity
              - 0.00683783 * f * f - 0.05481717 * humidity ** 2 + 0.00122874 * f * f * humidity
              + 0.00085282 * f * humidity ** 2 - 0.00000199 * f * f * humidity ** 2)
        return (hi - 32) * 5 / 9
    return temp


class MetNorwayClient:
    def __init__(self, contact: str = "https://github.com", client: httpx.AsyncClient | None = None):
        headers = {"User-Agent": f"Vestia/0.1 (+{contact})"}
        self._client = client or httpx.AsyncClient(timeout=10.0, headers=headers)

    async def get_forecast(self, latitude: float, longitude: float, days: int = 3) -> Forecast:
        try:
            res = await self._client.get(URL, params={"lat": round(latitude, 4), "lon": round(longitude, 4)})
            if res.status_code >= 400:
                raise WeatherServiceError(f"MET Norway respondió {res.status_code}: {res.text[:150]}")
            data = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise WeatherServiceError(f"MET Norway no responde: {exc}") from exc
        return parse_met(data, latitude, longitude)


def parse_met(data: dict, latitude: float, longitude: float) -> Forecast:
    from datetime import datetime
    hours = []
    try:
        for entry in data["properties"]["timeseries"]:
            nxt = entry["data"].get("next_1_hours")
            if not nxt:
                continue  # más allá de ~2,5 días solo hay datos cada 6 h
            inst = entry["data"]["instant"]["details"]
            temp = float(inst["air_temperature"])
            wind = float(inst.get("wind_speed", 0)) * 3.6
            details = nxt.get("details", {})
            rain = float(details.get("precipitation_amount", 0) or 0)
            prob = details.get("probability_of_precipitation")
            if prob is None:
                prob = 80 if rain >= 0.5 else 60 if rain >= 0.1 else 10
            clouds = float(inst.get("cloud_area_fraction", 0) or 0) / 100
            uv = float(inst.get("ultraviolet_index_clear_sky", 0) or 0) * (1 - 0.6 * clouds)
            symbol = nxt.get("summary", {}).get("symbol_code", "")
            ts = int(datetime.fromisoformat(entry["time"].replace("Z", "+00:00")).timestamp())
            hours.append(HourlyWeather(
                timestamp=ts, temperature=round(temp, 1),
                apparent_temperature=round(feels_like(temp, wind, inst.get("relative_humidity")), 1),
                precipitation_probability=float(prob), precipitation=rain, wind_speed=round(wind, 1),
                uv_index=round(uv, 1), weather_code=wmo_code(symbol), is_day="_night" not in symbol,
            ))
    except (KeyError, TypeError, ValueError) as exc:
        raise WeatherServiceError(f"Respuesta inesperada de MET Norway: {exc}") from exc
    if not hours:
        raise WeatherServiceError("MET Norway no ha devuelto horas")
    return Forecast(Location("Ubicación", latitude, longitude), "UTC", 0, tuple(hours))
