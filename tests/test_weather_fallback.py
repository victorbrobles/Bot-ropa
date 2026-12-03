import asyncio
import time

import httpx
from fastapi.testclient import TestClient

from bot_ropa.adapters.weather.fallback import FallbackChain
from bot_ropa.adapters.weather.met_norway import MetNorwayClient, feels_like, parse_met, wmo_code
from bot_ropa.adapters.weather.photon import PhotonClient
from bot_ropa.application.recommend_outfit import OutingPlan, RecommendOutfit
from bot_ropa.config import Settings
from bot_ropa.domain.recommender import OutfitPreferences
from bot_ropa.domain.weather import Location
from bot_ropa.main import create_app
from bot_ropa.ports.weather import WeatherServiceError
from conftest import FakeProductReader, FakeWeather

MET = {"properties": {"timeseries": [
    {"time": "2026-12-02T18:00:00Z", "data": {
        "instant": {"details": {"air_temperature": 5.0, "wind_speed": 5.0, "relative_humidity": 80,
                                "ultraviolet_index_clear_sky": 0, "cloud_area_fraction": 90}},
        "next_1_hours": {"summary": {"symbol_code": "lightrain_night"},
                         "details": {"precipitation_amount": 0.6, "probability_of_precipitation": 70}}}},
    {"time": "2026-12-02T19:00:00Z", "data": {
        "instant": {"details": {"air_temperature": 4.0, "wind_speed": 1.0}},
        "next_1_hours": {"summary": {"symbol_code": "clearsky_night"}, "details": {"precipitation_amount": 0}}}},
    {"time": "2026-12-05T00:00:00Z", "data": {"instant": {"details": {"air_temperature": 1}},
                                              "next_6_hours": {"summary": {"symbol_code": "snow"}}}},
]}}


def test_met_parsing():
    fc = parse_met(MET, 40.4, -3.7)
    assert len(fc.hours) == 2 and fc.timezone == "UTC"
    first = fc.hours[0]
    assert first.weather_code == 61 and first.precipitation_probability == 70 and not first.is_day
    assert first.wind_speed == 18.0 and first.apparent_temperature < first.temperature  # viento frío
    assert fc.hours[1].precipitation_probability == 10
    assert wmo_code("heavyrainshowers_day") == 82 and wmo_code("partlycloudy_day") == 2
    assert wmo_code("lightsnowshowers_night") == 71 and wmo_code("thunder") == 95
    assert feels_like(33, 5, 60) > 33 and feels_like(20, 30, 50) == 20


def test_met_client_sends_contact_user_agent():
    seen = {}

    def handler(req):
        seen.update(req.headers)
        seen["url"] = str(req.url)
        return httpx.Response(200, json=MET)
    client = MetNorwayClient("https://wixb.onrender.com", httpx.AsyncClient(
        transport=httpx.MockTransport(handler), headers={"User-Agent": "Vestia/0.1 (+https://wixb.onrender.com)"}))
    asyncio.run(client.get_forecast(40.416812345, -3.70381234))
    assert "wixb.onrender.com" in seen["user-agent"] and "lat=40.4168" in seen["url"]


class Broken:
    def __init__(self):
        self.calls = 0

    async def get_forecast(self, *a, **k):
        self.calls += 1
        raise WeatherServiceError("Open-Meteo respondió 429: Daily API request limit exceeded")


def test_chain_falls_back_and_cools_down():
    broken, backup = Broken(), FakeWeather()
    clock = [0.0]
    chain = FallbackChain([("open-meteo", broken), ("met-norway", backup)], cooldown=600, clock=lambda: clock[0])
    assert asyncio.run(chain.get_forecast(40.0, -3.7)).hours
    asyncio.run(chain.get_forecast(40.0, -3.7))
    assert broken.calls == 1  # apartado unos minutos: no se le vuelve a preguntar
    clock[0] = 700
    asyncio.run(chain.get_forecast(40.0, -3.7))
    assert broken.calls == 2 and "429" in chain.last_errors["open-meteo"]


def test_chain_reports_all_errors_when_everything_fails():
    chain = FallbackChain([("a", Broken()), ("b", Broken())])
    try:
        asyncio.run(chain.get_forecast(0, 0))
        raise AssertionError("debería fallar")
    except WeatherServiceError as exc:
        assert "a:" in str(exc) and "b:" in str(exc)


def test_photon_search_and_reverse():
    def handler(req):
        if req.url.path == "/reverse":
            return httpx.Response(200, json={"features": [{"properties": {"city": "Madrid", "state": "Comunidad de Madrid",
                                                                          "country": "España"}, "geometry": {"coordinates": [-3.7, 40.4]}}]})
        return httpx.Response(200, json={"features": [
            {"properties": {"name": "Madrid", "type": "city", "state": "Comunidad de Madrid", "country": "España"},
             "geometry": {"coordinates": [-3.70, 40.42]}},
            {"properties": {"name": "Calle de Madrid", "type": "street"}, "geometry": {"coordinates": [0, 0]}}]})
    p = PhotonClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    res = asyncio.run(p.search("Madrid"))
    assert [r.name for r in res] == ["Madrid"] and res[0].latitude == 40.42
    assert asyncio.run(p.reverse(40.4, -3.7)).region == "Comunidad de Madrid"


class UtcWeather(FakeWeather):
    """Como MET Norway: horas en UTC, sin zona horaria."""

    async def get_forecast(self, latitude, longitude, days=3):
        from dataclasses import replace
        fc = await super().get_forecast(latitude, longitude, days)
        return replace(fc, timezone="UTC", utc_offset_seconds=0)


def test_browser_timezone_is_applied_to_utc_forecasts():
    now = 1_764_000_000  # noviembre 2025: Madrid = UTC+1
    uc = RecommendOutfit(UtcWeather(offset=0, now=now), clock=lambda: now)
    plan = OutingPlan(hours=3, day_offset=1, start_hour=9, timezone="Europe/Madrid")
    result = asyncio.run(uc.execute(Location("Madrid", 40.4, -3.7), plan, OutfitPreferences()))
    assert result.places[0].utc_offset_seconds == 3600
    assert (result.start_ts + 3600) % 86400 == 9 * 3600  # las 9:00 de Madrid, no de UTC
    bad = OutingPlan(hours=3, timezone="Nada/Inventada")
    assert asyncio.run(uc.execute(Location("X", 40, -3), bad, OutfitPreferences())).places[0].utc_offset_seconds == 0


def test_diagnostics_endpoint():
    app = create_app(Settings(weather_provider="demo"), provider=FallbackChain([("roto", Broken()), ("bien", FakeWeather(now=time.time()))]),
                     product_reader=FakeProductReader(), llm=False)
    data = TestClient(app).get("/api/diagnostics").json()
    assert data["tiempo"]["ok"] and not data["tiempo_roto"]["ok"] and "429" in data["tiempo_roto"]["error"]
    assert data["tiempo_bien"]["ok"] and data["base_de_datos"]["ok"] and data["nombre_ubicacion"]["ok"]
    assert data["todo_bien"]  # el respaldo funciona: que falle el principal no es un problema


def test_reverse_tries_next_provider_when_one_has_no_answer():
    class NoName:
        async def reverse(self, lat, lon):
            return None

    class Named:
        async def reverse(self, lat, lon):
            return Location("Madrid", lat, lon)
    chain = FallbackChain([("photon", NoName()), ("otro", Named())])
    assert asyncio.run(chain.reverse(40.4, -3.7)).name == "Madrid"
    assert asyncio.run(FallbackChain([("photon", NoName())]).reverse(0, 0)) is None


def test_photon_reverse_uses_radius_and_skips_unnamed_results():
    seen = {}

    def handler(req):
        seen.update(req.url.params)
        return httpx.Response(200, json={"features": [
            {"properties": {"type": "street", "name": "Calle Mayor"}, "geometry": {"coordinates": [0, 0]}},
            {"properties": {"town": "Alcobendas", "country": "España"}, "geometry": {"coordinates": [0, 0]}}]})
    p = PhotonClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert asyncio.run(p.reverse(40.5, -3.6)).name == "Alcobendas" and seen["radius"] == "15"


def test_diagnostics_declares_utf8():
    app = create_app(Settings(weather_provider="demo"), provider=FakeWeather(now=time.time()),
                     product_reader=FakeProductReader(), llm=False)
    assert "charset=utf-8" in TestClient(app).get("/api/diagnostics").headers["content-type"]


def test_diagnostics_ai_usage_and_probe():
    from bot_ropa.ports.llm import LLMResult

    class TinyLLM:
        name, model = "fake", "fake-model"

        async def complete_json(self, system, user, schema, images=None):
            return LLMResult({"ok": True}, "fake-model", 20, 3, 0.000004)
    app = create_app(Settings(weather_provider="demo"), provider=FakeWeather(now=time.time()),
                     product_reader=FakeProductReader(), llm=TinyLLM())
    c = TestClient(app)
    data = c.get("/api/diagnostics").json()
    assert "uso_desde_el_arranque" in data["ia"]["detalle"] and "ia_prueba_real" not in data
    probe = c.get("/api/diagnostics", params={"probar_ia": "true"}).json()["ia_prueba_real"]
    assert probe["ok"] and probe["detalle"]["respuesta"] == {"ok": True} and probe["detalle"]["modelo"] == "fake-model"
    no_ai = create_app(Settings(weather_provider="demo"), provider=FakeWeather(now=time.time()),
                       product_reader=FakeProductReader(), llm=False)
    assert not TestClient(no_ai).get("/api/diagnostics", params={"probar_ia": "1"}).json()["ia_prueba_real"]["ok"]
