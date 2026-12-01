import asyncio
import time

import httpx
from fastapi.testclient import TestClient

from bot_ropa.adapters.weather.demo import DemoReverseGeocoder
from bot_ropa.adapters.weather.reverse import NominatimReverseGeocoder
from bot_ropa.config import Settings
from bot_ropa.main import create_app
from conftest import FakeProductReader, FakeWeather


def test_nominatim_parses_and_caches_by_zone():
    calls = []

    def handler(req):
        calls.append(dict(req.url.params))
        return httpx.Response(200, json={"address": {"city": "Madrid", "state": "Comunidad de Madrid", "country": "España"}})
    geo = NominatimReverseGeocoder(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    loc = asyncio.run(geo.reverse(40.4168, -3.7038))
    assert (loc.name, loc.region, loc.country) == ("Madrid", "Comunidad de Madrid", "España")
    assert calls[0]["accept-language"] == "es" and calls[0]["lat"] == "40.42"
    asyncio.run(geo.reverse(40.4171, -3.7041))  # misma zona: no vuelve a preguntar
    assert len(calls) == 1


def test_nominatim_failures_return_none():
    geo = NominatimReverseGeocoder(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert asyncio.run(geo.reverse(0, 0)) is None
    village = NominatimReverseGeocoder(httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"address": {"village": "Valdemorillo", "country": "España"}}))))
    assert asyncio.run(village.reverse(40.5, -4.06)).name == "Valdemorillo"


def test_reverse_endpoint():
    app = create_app(Settings(weather_provider="demo"), provider=FakeWeather(now=time.time()),
                     product_reader=FakeProductReader(), reverse_geocoder=DemoReverseGeocoder())
    c = TestClient(app)
    res = c.get("/api/reverse", params={"lat": 40.42, "lon": -3.70}).json()
    assert res["location"]["name"] == "Madrid" and "OpenStreetMap" in res["attribution"]
    assert c.get("/api/reverse", params={"lat": 0, "lon": -150}).json()["location"] is None
    assert c.get("/api/reverse", params={"lat": 100, "lon": 0}).status_code == 422
