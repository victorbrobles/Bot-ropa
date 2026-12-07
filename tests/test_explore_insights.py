"""Explorar outfits rediseñado: favoritas, Mi estilo, marcas, completar outfit y lo que te falta."""

import dataclasses
import json
import time

import pytest
from fastapi.testclient import TestClient

from bot_ropa.adapters.persistence.photos import LocalPhotoStorage
from bot_ropa.adapters.persistence.sqlite_cache import SqliteCache
from bot_ropa.adapters.persistence.sqlite_outfits import SqliteOutfitRepository
from bot_ropa.adapters.persistence.sqlite_profiles import SqliteProfileRepository
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.config import Settings
from bot_ropa.domain.explore import StyleProfile
from bot_ropa.domain.explore_insights import (
    COMPLETE_SYSTEM, GAPS_SYSTEM, SUMMARY_SYSTEM, check_complete, similar_brands,
    validate_summary, wardrobe_stats,
)
from bot_ropa.domain.brand_explorer import BRAND_EXPLORE_SYSTEM, rule_explore, validate_explore
from bot_ropa.domain.recommender import OutfitPreferences, Recommender
from bot_ropa.domain.wardrobe_picker import _describe, candidates
from bot_ropa.main import create_app
from bot_ropa.ports.llm import LLMResult
from conftest import FakeProductReader, FakeWeather, summary
from test_wardrobe_ai import item

SUMMARY = {"title": "Casual minimalista", "summary": "Vistes sencillo y limpio.",
           "styles": [{"style": "minimalista", "why": "Neutros"}, {"style": "inventado", "why": "x"}],
           "signature": ["camiseta blanco", "Prenda que no existe"], "colors_note": "Neutros",
           "brands_note": "Básicos", "tips": ["Añade color"]}
ARTICLES = {"intro": "Te falta calzado", "articles": [
    {"name": "Mocasines de piel marrón", "slot": "calzado", "color": "marron", "description": "Con chinos",
     "why": "Combina con tus vaqueros", "price": "€€", "brands": ["Massimo Dutti"]}]}
BRANDS = {"intro": "Para ti", "brands": [
    {"name": "Boglioli", "why": "Americanas desestructuradas", "price": "€€€", "styles": ["clasico"], "similar_to": ""},
    {"name": "Arket", "why": "Básicos", "price": "€", "styles": [], "similar_to": "cos"},  # catálogo: €€
    {"name": "Marca Barata", "why": "Básicos baratos", "price": "€", "styles": ["casual"], "similar_to": "zara"},
    {"name": "COS", "why": "ya la tiene", "price": "€€", "styles": [], "similar_to": ""},
    {"name": "Ya Vista", "why": "repetida", "price": "€", "styles": [], "similar_to": ""}],
    "shops": [{"name": "asos", "why": "De todo", "price": "€", "kind": "multimarca"},
              {"name": "Farfetch", "why": "Lujo", "price": "€€€", "kind": "lujo"},
              {"name": "Tienda Rara", "why": "Nicho", "price": "€", "kind": "nicho"}]}


class FakeLLM:
    name, model = "fake", "fake-model"

    def __init__(self):
        self.calls = []

    async def complete_json(self, system, user, schema, images=None):
        self.calls.append((system, json.loads(user)))
        data = {SUMMARY_SYSTEM: SUMMARY, BRAND_EXPLORE_SYSTEM: BRANDS}.get(system, ARTICLES)
        return LLMResult(data, self.model, 10, 10, 0.0)


def client(tmp_path, llm=None):
    app = create_app(Settings(), provider=FakeWeather(now=time.time()), product_reader=FakeProductReader(),
                     wardrobe_repo=SqliteWardrobeRepository(":memory:"), photo_storage=LocalPhotoStorage(tmp_path),
                     profile_repo=SqliteProfileRepository(":memory:"), outfit_repo=SqliteOutfitRepository(":memory:"),
                     llm=llm, cache=SqliteCache(":memory:"))
    return TestClient(app)


def add(c, name, base_type, color="negro", brand=None):
    r = c.post("/api/wardrobe/items", data={"details": json.dumps({
        "name": name, "base_type": base_type, "brand": brand, "colors": [{"name": color, "palette_id": color}]})})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ------------------------------------------------------------------ favoritas
def test_favorites_are_stored_per_owner_and_removed_with_the_item():
    repo = SqliteWardrobeRepository(":memory:")
    a, b = item("a", "camiseta"), item("b", "vaqueros")
    repo.add(a)
    repo.add(b)
    repo.set_favorite("u", "a", True, "2026-01-01")
    repo.set_favorite("u", "a", True, "2026-01-01")  # dos veces no falla
    assert {i.id: i.favorite for i in repo.list("u")} == {"a": True, "b": False}
    assert repo.get("u", "a").favorite and repo.list("otro") == []
    repo.set_favorite("u", "a", False, "2026-01-02")
    assert not repo.get("u", "a").favorite
    repo.set_favorite("u", "b", True, "2026-01-02")
    repo.delete("u", "b")
    repo.add(b)
    assert not repo.get("u", "b").favorite


def test_favorites_are_proposed_more_often():
    cold = summary([8, 10, 12])
    wardrobe = [item("t1", "camiseta", "blanco"), item("t2", "camiseta", "blanco"),
                item("b1", "vaqueros", "azul"), item("s1", "zapatillas_urbanas", "blanco")]
    prefs = OutfitPreferences()
    outfit = Recommender().recommend(cold, prefs)
    first = candidates(outfit, wardrobe, prefs, cold)["parte_superior"]
    wardrobe[1] = dataclasses.replace(wardrobe[1], favorite=True)
    fav = candidates(outfit, wardrobe, prefs, cold)["parte_superior"]
    assert fav[0][1].id == "t2" and fav[0][0] > first[0][0]
    assert _describe(wardrobe[1])["favorita"] is True


def test_favorite_endpoint(tmp_path):
    c = client(tmp_path)
    tid = add(c, "Camiseta", "camiseta")
    assert c.put(f"/api/wardrobe/items/{tid}/favorite", json={"favorite": True}).json()["favorite"] is True
    assert c.get("/api/wardrobe/items").json()["items"][0]["favorite"] is True
    assert c.put("/api/wardrobe/items/nope/favorite", json={"favorite": True}).status_code == 404


# ------------------------------------------------------------------ Mi estilo
def test_stats_weight_favorites_and_summary_validation():
    wardrobe = [item("a", "camiseta", "blanco", brand="Zara"), item("b", "vaqueros", "azul", brand="zara"),
                dataclasses.replace(item("c", "botines", "marron"), favorite=True)]
    stats = wardrobe_stats(StyleProfile(), wardrobe)
    assert stats["total"] == 3 and stats["favorites"] == 1
    assert stats["colors"][0]["id"] == "marron"  # la favorita cuenta doble
    assert stats["brands"] == [{"name": "Zara", "count": 2}]
    assert [g["count"] for g in stats["groups"]] == [1, 1, 1]
    s = validate_summary(SUMMARY, wardrobe)
    assert [sid for sid, _ in s.styles] == ["minimalista"] and s.signature == ["camiseta blanco"]
    assert validate_summary({"title": "", "summary": "x"}, wardrobe) is None


def test_summary_endpoint_with_ai_cache_and_rules(tmp_path):
    llm = FakeLLM()
    c = client(tmp_path, llm)
    empty = c.post("/api/explore/ai/summary", json={}).json()
    assert empty["summary"] is None and empty["stats"]["total"] == 0 and not llm.calls
    add(c, "camiseta blanco", "camiseta", "blanco")
    res = c.post("/api/explore/ai/summary", json={}).json()
    assert res["source"] == "ia" and res["summary"]["title"] == "Casual minimalista"
    assert res["summary"]["styles"][0]["label"] and res["stats"]["total"] == 1
    assert c.post("/api/explore/ai/summary", json={}).json()["source"] == "cache"
    add(c, "Vaqueros", "vaqueros", "azul")  # el armario cambia -> nuevo resumen
    assert c.post("/api/explore/ai/summary", json={}).json()["source"] == "ia"
    assert len(llm.calls) == 2
    rules = client(tmp_path / "r")
    add(rules, "Camiseta", "camiseta", "blanco")
    r = rules.post("/api/explore/ai/summary", json={}).json()
    assert r["source"] == "reglas" and r["summary"]["title"]


# ------------------------------------------------------------------ marcas
def test_similar_brands_cite_owned_and_favorite_brands():
    wardrobe = [item("a", "camiseta", brand="COS")]
    picks, has_ref = similar_brands(StyleProfile(brands=("massimo_dutti",)), wardrobe)
    assert has_ref and picks
    assert all(p.brand.name not in ("COS", "Massimo Dutti") for p in picks)
    assert any(r.startswith("Parecida a") for p in picks for r in p.reasons)


def test_validate_explore_respects_price_known_and_already_seen():
    wardrobe = [item("a", "camiseta", brand="COS")]
    res = validate_explore(BRANDS, StyleProfile(), wardrobe, [1], ["ya vista"])
    names = [f.name for f in res["brands"]]
    assert names == ["Marca Barata"]  # Boglioli y Arket no son €; COS ya la tiene; «Ya Vista» ya se vio
    assert res["shops"][0].name == "ASOS" and res["shops"][0].url == "https://www.asos.com"
    assert [s.name for s in res["shops"]] == ["ASOS", "Tienda Rara"]
    assert res["shops"][1].url is None and "Tienda+Rara" in res["shops"][1].search_url
    every = validate_explore(BRANDS, StyleProfile(), wardrobe, [], [])
    assert [f.name for f in every["brands"]][:3] == ["Boglioli", "Arket", "Marca Barata"]
    assert every["brands"][1].similar_to == "COS" and every["brands"][2].similar_to == ""


def test_rule_explore_filters_price_and_excludes_seen():
    wardrobe = [item("a", "camiseta", brand="Zara")]
    first = rule_explore(StyleProfile(), wardrobe, [1], [])
    assert first["brands"] and all(f.price == 1 for f in first["brands"] + first["shops"])
    seen = [f.name for f in first["brands"] + first["shops"]]
    second = rule_explore(StyleProfile(), wardrobe, [1], seen)
    assert not {f.name for f in second["brands"] + second["shops"]} & set(seen)


def test_brand_explore_endpoint_uses_smart_model(tmp_path):
    llm = FakeLLM()
    c = client(tmp_path, llm)
    res = c.post("/api/explore/ai/brand-explore", json={"query": "sastrería", "prices": [3], "exclude": ["Ya Vista"]}).json()
    assert res["source"] == "ia" and [b["name"] for b in res["brands"]] == ["Boglioli", "COS"]
    assert [s["name"] for s in res["shops"]] == ["Farfetch"] and res["shops"][0]["kind_label"] == "Lujo"
    sent = llm.calls[-1]
    assert sent[0] == BRAND_EXPLORE_SYSTEM and sent[1]["peticion"] == "sastrería"
    assert sent[1]["ya_recomendadas"] == ["Ya Vista"] and "€€€" in sent[1]["precio_buscado"][0]
    rules = client(tmp_path / "r").post("/api/explore/ai/brand-explore", json={"prices": [2]}).json()
    assert rules["source"] == "reglas" and all(b["price"] == 2 for b in rules["brands"])


# ------------------------------------------------------------ completar
def test_complete_needs_two_of_three_groups():
    with pytest.raises(ValueError):
        check_complete([item("a", "camiseta"), item("b", "jersey_fino")])
    groups, missing = check_complete([item("a", "camiseta"), item("b", "vaqueros")])
    assert missing == ["calzado"] and len(groups["arriba"]) == 1
    _, missing = check_complete([item("d", "vestido_coctel"), item("s", "botines")])
    assert missing == []


def test_complete_and_gaps_endpoints(tmp_path):
    llm = FakeLLM()
    c = client(tmp_path, llm)
    top, bottom = add(c, "Camiseta", "camiseta"), add(c, "Vaqueros", "vaqueros", "azul")
    jumper = add(c, "Jersey", "jersey_fino", "gris")
    assert c.post("/api/explore/ai/complete", json={"item_ids": [top, jumper]}).status_code == 422
    assert c.post("/api/explore/ai/complete", json={"item_ids": [top, "otro"]}).status_code == 422
    res = c.post("/api/explore/ai/complete", json={"item_ids": [top, jumper, bottom]}).json()
    assert res["missing"] == ["Calzado"] and res["articles"][0]["name"] == "Mocasines de piel marrón"
    assert res["articles"][0]["links"]
    sent = llm.calls[-1]
    assert sent[0] == COMPLETE_SYSTEM and sent[1]["falta"] == ["Calzado"]
    assert len(sent[1]["prendas_elegidas"]["Partes de arriba"]) == 2
    c.put(f"/api/wardrobe/items/{bottom}/favorite", json={"favorite": True})
    gaps = c.post("/api/explore/ai/gaps", json={}).json()
    assert gaps["source"] == "ia" and gaps["intro"] == "Te falta calzado"
    sent = llm.calls[-1][1]
    assert llm.calls[-1][0] == GAPS_SYSTEM and len(sent["armario"]) == 3
    assert sent["perfil"]["armario"]["prendas_favoritas"] == ["Vaqueros"]
    rules = client(tmp_path / "r")
    t, b = add(rules, "Camiseta", "camiseta"), add(rules, "Vaqueros", "vaqueros", "azul")
    r = rules.post("/api/explore/ai/complete", json={"item_ids": [t, b]}).json()
    assert r["source"] == "reglas" and r["articles"][0]["slot"] == "calzado"
    assert rules.post("/api/explore/ai/gaps", json={}).json()["articles"]
