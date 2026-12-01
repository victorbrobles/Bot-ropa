import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from bot_ropa.adapters.persistence.photos import LocalPhotoStorage
from bot_ropa.adapters.persistence.sqlite_cache import SqliteCache
from bot_ropa.adapters.persistence.sqlite_outfits import SqliteOutfitRepository
from bot_ropa.adapters.persistence.sqlite_profiles import SqliteProfileRepository
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.application.ai_quota import AIQuota
from bot_ropa.application.explore_ai import ExploreAIService
from bot_ropa.config import Settings
from bot_ropa.domain.explore import StyleProfile
from bot_ropa.domain.explore_ai import BRANDS_SYSTEM, TRENDS_SYSTEM, validate_articles, validate_brands
from bot_ropa.main import create_app
from bot_ropa.ports.llm import LLMResult, LLMUnavailable
from conftest import FakeProductReader, FakeWeather

BRANDS_ANSWER = {"groups": [
    {"title": "Parecidas a tus favoritas", "brands": [
        {"name": "Arket", "why": "Básicos limpios como los de COS", "price": "€€", "styles": ["minimalista"]},
        {"name": "zara", "why": "ya la sigue", "price": "€€", "styles": []},
        {"name": "ARKET", "why": "repetida", "price": "€€", "styles": []}]},
    {"title": "Puede que no las conozcas", "brands": [
        {"name": "Marca Nórdica Ejemplo", "why": "Punto de lana de nicho", "price": "€€€", "styles": ["minimalista", "inventado"]}]},
    {"title": "Vacío", "brands": [{"name": "", "why": "", "price": "€", "styles": []}]},
]}
ARTICLES_ANSWER = {"intro": "Ideas para tu boda de invierno", "articles": [
    {"name": "Abrigo largo de lana", "slot": "abrigo", "color": "beige", "description": "Corte recto",
     "why": "Elegante y abriga", "price": "€€€", "brands": ["Massimo Dutti", "Marca Rara"]},
    {"name": "Fular de seda", "slot": "zapato_raro", "color": "rosa_neon", "description": "", "why": "",
     "price": "x", "brands": ["Primark"]},
    {"name": "x", "slot": "abrigo", "color": "negro", "description": "", "why": "", "price": "€", "brands": []},
]}
TRENDS_ANSWER = {"items": [{"title": "Tonos chocolate", "description": "El marrón manda",
                            "how_to_wear": "Con beige", "search": "jersey marrón"}]}


class FakeLLM:
    name, model = "fake", "fake-model"

    def __init__(self, error=None):
        self.calls, self.error = [], error

    async def complete_json(self, system, user, schema, images=None):
        self.calls.append((system, json.loads(user)))
        if self.error:
            raise LLMUnavailable(self.error)
        data = BRANDS_ANSWER if system == BRANDS_SYSTEM else TRENDS_ANSWER if system == TRENDS_SYSTEM else ARTICLES_ANSWER
        return LLMResult(data, self.model, 10, 10, 0.0)


class Profiles:
    def __init__(self, profile):
        self.profile = profile

    def get(self, owner):
        return self.profile


def service(llm, profile=StyleProfile(styles=("minimalista",), brands=("zara",)), limit=40):
    return ExploreAIService(llm, Profiles(profile), SqliteWardrobeRepository(":memory:"), SqliteCache(":memory:"),
                            AIQuota(limit))


def test_validate_brands_filters_known_duplicates_and_marks_unknown():
    groups = validate_brands(BRANDS_ANSWER, StyleProfile(brands=("zara",)), [])
    assert [g.title for g in groups] == ["Parecidas a tus favoritas", "Puede que no las conozcas"]
    first = groups[0].brands
    assert [b.name for b in first] == ["Arket"] and first[0].catalog.domain == "arket.com"
    unknown = groups[1].brands[0]
    assert unknown.catalog is None and unknown.styles == ["minimalista"]
    assert "google.com/search" in unknown.search_url


def test_validate_articles_maps_brands_and_cleans_fields():
    intro, arts = validate_articles(ARTICLES_ANSWER, StyleProfile(budget=(3,)))
    assert intro.startswith("Ideas") and len(arts) == 2
    coat, scarf = arts
    assert [b.name for b in coat.brands] == ["Massimo Dutti"] and coat.other_brands == ["Marca Rara"]
    assert any("Marca+Rara" in l["url"] for l in coat.links)
    assert scarf.slot == "complemento" and scarf.color is None and scarf.brands == []  # Primark fuera de presupuesto


def test_service_uses_cache_and_refresh():
    llm = FakeLLM()
    s = service(llm)
    first = asyncio.run(s.brands("u"))
    assert first.source == "ia" and first.payload["groups"]
    assert asyncio.run(s.brands("u")).source == "cache" and len(llm.calls) == 1
    assert asyncio.run(s.brands("u", refresh=True)).source == "ia" and len(llm.calls) == 2
    prompt = llm.calls[0][1]
    assert "Zara" in prompt["perfil"]["ya_conoce"] and prompt["catalogo_de_marcas"]


def test_service_falls_back_to_rules():
    down = asyncio.run(service(FakeLLM(error="Ollama cerrado")).brands("u"))
    assert down.source == "reglas" and "Ollama cerrado" in down.notice and down.payload["groups"]
    none = asyncio.run(service(None).articles("u", "algo para una boda"))
    assert none.source == "reglas" and none.payload["articles"]
    limited = service(FakeLLM(), limit=0)
    assert "consultas con IA de hoy" in asyncio.run(limited.articles("u", "boda")).notice


def test_articles_require_query_or_pieces_and_pass_pieces():
    llm = FakeLLM()
    s = service(llm)
    with pytest.raises(ValueError):
        asyncio.run(s.articles("u", "  "))
    asyncio.run(s.articles("u", None, [{"base_type": "vaqueros", "color": "negro"}], "rockero"))
    prompt = llm.calls[-1][1]
    assert prompt["prendas_de_partida"] == ["Vaqueros (negro)"] and prompt["estilo_pedido"] == "Rockero"


def test_trends_are_shared_across_users_for_the_month():
    llm = FakeLLM()
    s = service(llm)
    assert asyncio.run(s.trends("a")).payload["items"][0]["title"] == "Tonos chocolate"
    assert asyncio.run(s.trends("b")).source == "cache" and len(llm.calls) == 1
    assert "Activa la IA" in asyncio.run(service(None).trends("u")).notice


def test_inspiration_round_trip():
    p = StyleProfile.from_dict({"inspiration": "  street style   de Copenhague "})
    assert p.inspiration == "street style de Copenhague" and not p.empty
    assert StyleProfile.from_dict(p.to_dict()) == p


def test_api_endpoints(tmp_path):
    app = create_app(Settings(), provider=FakeWeather(now=time.time()), product_reader=FakeProductReader(),
                     wardrobe_repo=SqliteWardrobeRepository(":memory:"), photo_storage=LocalPhotoStorage(tmp_path),
                     profile_repo=SqliteProfileRepository(":memory:"), outfit_repo=SqliteOutfitRepository(":memory:"),
                     llm=FakeLLM(), cache=SqliteCache(":memory:"))
    c = TestClient(app)
    assert c.get("/api/explore/ai/status").json() == {"enabled": True, "provider": "fake", "model": "fake-model"}
    brands = c.post("/api/explore/ai/brands", json={}).json()
    assert brands["source"] == "ia" and brands["groups"][0]["brands"][0]["url"] == "https://www.arket.com"
    arts = c.post("/api/explore/ai/articles", json={"query": "boda de invierno"}).json()
    assert arts["articles"][0]["slot_label"] == "Abrigo" and arts["articles"][0]["color"]["id"] == "beige"
    assert c.post("/api/explore/ai/articles", json={}).status_code == 422
    trends = c.post("/api/explore/ai/trends", json={}).json()
    assert trends["items"][0]["search_url"].endswith("jersey+marr%C3%B3n")
