import asyncio
import json
import time
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi.testclient import TestClient

from bot_ropa.adapters.llm.anthropic_llm import AnthropicClient
from bot_ropa.adapters.llm.ollama import OllamaClient
from bot_ropa.adapters.persistence.photos import LocalPhotoStorage
from bot_ropa.adapters.persistence.sqlite_outfits import SqliteOutfitRepository
from bot_ropa.adapters.persistence.sqlite_profiles import SqliteProfileRepository
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.config import Settings
from bot_ropa.domain.recommender import OutfitPreferences, Recommender
from bot_ropa.domain.wardrobe import GarmentDetails, WardrobeItem
from bot_ropa.domain.wardrobe_picker import AI_SCHEMA, build_prompt, candidates, rule_pick, validate_ai
from bot_ropa.main import create_app
from bot_ropa.ports.llm import LLMResult, LLMUnavailable
from conftest import FakeProductReader, FakeWeather, summary


def item(id, base_type, color="negro", **extra):
    d = GarmentDetails.from_dict({"name": f"{base_type} {color}", "base_type": base_type,
                                  "colors": [{"name": color, "palette_id": color}], **extra})
    return WardrobeItem(id=id, owner_id="u", details=d)


RAINY_COLD = summary([6, 8], prob=90, rain=3, code=63)
WARDROBE = [
    item("t1", "camiseta", "blanco"), item("t2", "manga_larga", "gris"),
    item("j1", "jersey_fino", "azul_marino"),
    item("c1", "abrigo_pano", "beige"), item("c2", "parka", "verde", waterproof=True),
    item("b1", "vaqueros", "azul"), item("s1", "botas_agua", "negro", waterproof=True), item("s2", "lona", "blanco"),
]


def plan_for(weather, wardrobe=WARDROBE, prefs=OutfitPreferences()):
    outfit = Recommender().recommend(weather, prefs)
    return outfit, candidates(outfit, wardrobe, prefs, weather)


def test_rule_pick_prefers_weather_appropriate_items():
    outfit, cands = plan_for(RAINY_COLD)
    picked = {p.slot: p.item.id for p in rule_pick(outfit, cands).items}
    assert picked["abrigo"] == "c2"  # la parka impermeable, no el abrigo de paño
    assert picked["calzado"] == "s1"  # botas de agua, no zapatillas de lona
    assert picked["parte_inferior"] == "b1"


def test_rule_pick_reports_missing_pieces():
    outfit, cands = plan_for(RAINY_COLD, wardrobe=[item("t1", "camiseta", "blanco")])
    result = rule_pick(outfit, cands)
    assert {m.slot for m in result.missing} >= {"abrigo", "calzado", "parte_inferior"}


def test_prompt_uses_short_ids_and_includes_context():
    outfit, cands = plan_for(RAINY_COLD)
    text, ids = build_prompt(outfit, cands, RAINY_COLD, OutfitPreferences(mood="cansado"), "cena con amigos",
                             {"estilos": ["Minimalista"]}, 6)
    data = json.loads(text)
    assert data["plan"]["descripcion"] == "cena con amigos" and data["plan"]["estado_de_animo"] == "Cansado"
    assert data["tiempo"]["lluvia_probable"] is True
    assert set(ids) == {f"p{i}" for i in range(1, len(ids) + 1)}


def test_validate_ai_rejects_invented_ids_and_fills_gaps():
    outfit, cands = plan_for(RAINY_COLD)
    text, ids = build_prompt(outfit, cands, RAINY_COLD, OutfitPreferences(), None, None, 6)
    fallback = rule_pick(outfit, cands)
    by_item = {v.id: k for k, v in ids.items()}
    answer = {"headline": "Look gris para la lluvia", "tips": ["Lleva paraguas"], "missing": [],
              "items": [{"id": by_item["t2"], "why": "abriga"}, {"id": "p999", "why": "inventada"},
                        {"id": by_item["t1"], "why": "segunda camiseta"}, {"id": by_item["c2"], "why": "impermeable"}]}
    result = validate_ai(answer, ids, outfit, fallback, "test", 0.0)
    slots = {p.slot: p.item.id for p in result.items}
    assert slots["parte_superior"] == "t2" and slots["abrigo"] == "c2"
    assert slots["calzado"] == "s1" and slots["parte_inferior"] == "b1"  # completado por las reglas
    assert result.source == "ia" and result.headline == "Look gris para la lluvia"
    with pytest.raises(ValueError):
        validate_ai({"items": [{"id": "nope", "why": ""}]}, ids, outfit, rule_pick(outfit, {}), "m", 0)


# ------------------------------------------------------------ adaptadores
def test_ollama_adapter_sends_schema_and_parses():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": json.dumps({"headline": "ok"})},
                                         "prompt_eval_count": 120, "eval_count": 30})
    client = OllamaClient("qwen2.5:14b", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    r = asyncio.run(client.complete_json("sys", "user", AI_SCHEMA))
    assert r.data == {"headline": "ok"} and r.model == "ollama/qwen2.5:14b" and r.cost_usd == 0
    assert seen["format"] == AI_SCHEMA and seen["stream"] is False


def test_ollama_adapter_errors_are_friendly():
    missing = OllamaClient("x", client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404))))
    with pytest.raises(LLMUnavailable, match="ollama pull x"):
        asyncio.run(missing.complete_json("s", "u", {}))

    def boom(req):
        raise httpx.ConnectError("refused")
    down = OllamaClient(client=httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    with pytest.raises(LLMUnavailable, match="abierto"):
        asyncio.run(down.complete_json("s", "u", {}))
    bad = OllamaClient(client=httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"message": {"content": "no es json"}}))))
    with pytest.raises(LLMUnavailable):
        asyncio.run(bad.complete_json("s", "u", {}))


class FakeAnthropic:
    def __init__(self, response):
        self.response, self.calls = response, []
        self.messages = NS(create=self._create)
        self.beta = NS(messages=NS(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def test_anthropic_adapter_parses_json_and_estimates_cost():
    resp = NS(stop_reason="end_turn", content=[NS(type="thinking"), NS(type="text", text='{"headline": "hola"}')],
              usage=NS(input_tokens=5000, output_tokens=600))
    fake = FakeAnthropic(resp)
    r = asyncio.run(AnthropicClient(client=fake).complete_json("s", "u", AI_SCHEMA))
    assert r.data == {"headline": "hola"} and r.model == "claude-haiku-5-5"
    assert r.cost_usd == pytest.approx(0.0008)
    call = fake.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"]["format"]["schema"] == AI_SCHEMA


def test_anthropic_variant_uses_better_model_with_server_fallback():
    resp = NS(stop_reason="end_turn", model="claude-sonnet-5-5", content=[NS(type="text", text='{"a": 1}')],
              usage=NS(input_tokens=1000, output_tokens=1000))
    fake = FakeAnthropic(resp)
    smart = AnthropicClient(client=fake).variant("claude-sonnet-5-5", "medium")
    r = asyncio.run(smart.complete_json("s", "u", {}))
    assert r.model == "claude-sonnet-5-5" and r.cost_usd == pytest.approx(0.012)
    call = fake.calls[0]
    assert call["model"] == "claude-sonnet-5-5" and call["fallbacks"] == "default"
    assert call["output_config"]["effort"] == "medium"


def test_anthropic_refusal_falls_back():
    fake = FakeAnthropic(NS(stop_reason="refusal", content=[], usage=NS(input_tokens=1, output_tokens=0)))
    with pytest.raises(LLMUnavailable):
        asyncio.run(AnthropicClient(client=fake).complete_json("s", "u", {}))


# ------------------------------------------------------------ endpoint
class FakeLLM:
    name = "fake"

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.prompts = answer, error, []

    async def complete_json(self, system, user, schema, images=None):
        self.prompts.append(json.loads(user))
        if self.error:
            raise LLMUnavailable(self.error)
        cands = self.prompts[-1]["candidatas"]
        first = [opts[0]["id"] for opts in cands.values() if opts]
        return LLMResult({"headline": "Elegido por la IA", "items": [{"id": i, "why": "va bien"} for i in first],
                          "missing": [], "tips": []}, "fake-model", 100, 20, 0.0001)


def make_client(tmp_path, llm, limit=40):
    app = create_app(Settings(ai_daily_limit=limit), provider=FakeWeather(now=time.time()),
                     product_reader=FakeProductReader(), wardrobe_repo=SqliteWardrobeRepository(":memory:"),
                     photo_storage=LocalPhotoStorage(tmp_path), profile_repo=SqliteProfileRepository(":memory:"),
                     outfit_repo=SqliteOutfitRepository(":memory:"), llm=llm)
    return TestClient(app)


BODY = {"origin": {"name": "Madrid", "latitude": 40.4, "longitude": -3.7}, "hours": 6,
        "mood": "feliz", "plan_text": "comida familiar"}


def add(c, details):
    c.post("/api/wardrobe/items", data={"details": json.dumps(details)})


def test_endpoint_with_ai_rules_and_quota(tmp_path):
    llm = FakeLLM()
    c = make_client(tmp_path, llm, limit=1)
    assert c.post("/api/outfit/wardrobe", json=BODY).json() == {"wardrobe_outfit": None}  # armario vacío
    for d in [{"name": "Camiseta", "base_type": "camiseta"}, {"name": "Chinos", "base_type": "chinos"},
              {"name": "Zapatillas", "base_type": "zapatillas_urbanas"}]:
        add(c, {**d, "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    res = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    assert res["source"] == "ia" and res["model"] == "fake-model" and res["items"]
    assert llm.prompts[0]["plan"]["descripcion"] == "comida familiar"
    again = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    assert again["source"] == "reglas" and "IA de hoy" in again["notice"]


def test_endpoint_falls_back_when_ai_is_down(tmp_path):
    c = make_client(tmp_path, FakeLLM(error="No se puede conectar con Ollama"))
    add(c, {"name": "Camiseta", "base_type": "camiseta", "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    res = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    assert res["source"] == "reglas" and "Ollama" in res["notice"]


def test_endpoint_without_ai_uses_rules(tmp_path):
    c = make_client(tmp_path, False)
    add(c, {"name": "Camiseta", "base_type": "camiseta", "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    res = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    assert res["source"] == "reglas" and res["notice"] is None


def test_anthropic_without_key_falls_back(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(LLMUnavailable, match="ANTHROPIC_API_KEY"):
        asyncio.run(AnthropicClient().complete_json("s", "u", AI_SCHEMA))
