import asyncio
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from bot_ropa.adapters.knowledge.wikipedia import WikipediaClient, matches
from bot_ropa.adapters.persistence.photos import LocalPhotoStorage
from bot_ropa.adapters.persistence.sqlite_cache import SqliteCache
from bot_ropa.adapters.persistence.sqlite_outfits import SqliteOutfitRepository
from bot_ropa.adapters.persistence.sqlite_profiles import SqliteProfileRepository
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.application.ai_quota import AIQuota
from bot_ropa.application.explore_ai import ExploreAIService
from bot_ropa.config import Settings
from bot_ropa.domain.enrichment import from_catalog, keyword_classify
from bot_ropa.domain.explore import (
    CustomBrand, StyleProfile, complete_outfit, discover_brands, news_links, style_affinity,
)
from bot_ropa.domain.style_catalog import STYLES
from bot_ropa.main import create_app
from bot_ropa.ports.knowledge import KnowledgeSummary
from bot_ropa.ports.llm import LLMResult, LLMUnavailable
from conftest import FakeProductReader, FakeWeather

BOOHOO = KnowledgeSummary("boohooMAN", "Marca británica de moda", "boohooMAN es una tienda online de moda "
                          "masculina de bajo coste con ropa urbana y streetwear.", "https://es.wikipedia.org/wiki/Boohoo", "es")


class FakeKnowledge:
    def __init__(self, summary=None):
        self.summary, self.calls = summary, []

    async def lookup(self, name, hint=""):
        self.calls.append((name, hint))
        return self.summary

    async def entity(self, name):
        return None


class FakeLLM:
    name, model = "fake", "fake"

    def __init__(self, data=None, error=None):
        self.data, self.error, self.prompts = data, error, []

    async def complete_json(self, system, user, schema, images=None):
        self.prompts.append(json.loads(user))
        if self.error:
            raise LLMUnavailable(self.error)
        return LLMResult(self.data, "fake", 1, 1, 0)


class Profiles:
    def get(self, owner):
        return StyleProfile()


def service(llm=None, knowledge=None):
    return ExploreAIService(llm, Profiles(), SqliteWardrobeRepository(":memory:"), SqliteCache(":memory:"),
                            AIQuota(40), knowledge=knowledge)


def test_keyword_classify_and_catalog_lookup():
    styles, price, green = keyword_classify("Tienda online de bajo coste con streetwear y ropa deportiva reciclada")
    assert styles[:2] == ["streetwear", "deportivo"] and price == 1 and green
    assert from_catalog("brand", "carhartt wip").catalog_id == "carhartt"
    assert from_catalog("icon", "Dulceida").catalog_id == "dulceida"
    assert from_catalog("brand", "Boohooman") is None


def test_enrich_with_wikipedia_and_ai():
    llm = FakeLLM({"known": True, "description": "Tienda online británica de moda masculina urbana y económica",
                   "styles": ["streetwear", "casual", "inventado"], "price": "€", "sustainable": False})
    kb = FakeKnowledge(BOOHOO)
    s = service(llm, kb)
    e = asyncio.run(s.enrich("u", "brand", "Boohooman"))
    assert e.found and e.source == "wikipedia+ia" and e.styles == ["streetwear", "casual"] and e.price == 1
    assert "boohooMAN" in llm.prompts[0]["informacion_encontrada"]
    assert kb.calls == [("Boohooman", "marca de ropa")]
    # Segunda vez: de la caché, sin volver a buscar ni preguntar
    asyncio.run(s.enrich("otro", "brand", "boohooman"))
    assert len(kb.calls) == 1 and len(llm.prompts) == 1


def test_enrich_without_ai_uses_keywords_and_unknowns_stay_unknown():
    e = asyncio.run(service(None, FakeKnowledge(BOOHOO)).enrich("u", "brand", "Boohooman"))
    assert e.found and e.source == "wikipedia" and "streetwear" in e.styles and e.price == 1
    nothing = asyncio.run(service(FakeLLM({"known": False, "description": "", "styles": [], "price": "desconocido",
                                           "sustainable": False}), FakeKnowledge()).enrich("u", "icon", "Mi prima Lucía"))
    assert not nothing.found and nothing.styles == []
    down = asyncio.run(service(FakeLLM(error="cerrado"), FakeKnowledge(BOOHOO)).enrich("u", "brand", "Boohooman"))
    assert down.found and down.source in ("palabras_clave", "wikipedia")
    assert asyncio.run(service().enrich("u", "brand", "Zara")).source == "catalogo"
    with pytest.raises(ValueError):
        asyncio.run(service().enrich("u", "brand", " "))


def test_custom_brand_changes_recommendations():
    boohoo = CustomBrand("Boohooman", ("streetwear", "casual"), 1, "Moda urbana económica", source="wikipedia+ia")
    profile = StyleProfile(custom_brands=(boohoo,))
    assert style_affinity(profile, [])[0][0] in ("streetwear", "casual")
    picks = discover_brands(profile, [])
    assert any("Si te gusta Boohooman" in r for p in picks for r in p.reasons)
    assert news_links(profile, picks)[0]["name"] == "Boohooman"
    plan = complete_outfit([], profile, [], STYLES["streetwear"], month=3)
    assert any(l["label"] == "Boohooman" for s in plan.suggestions for l in s.links)


def test_wikipedia_adapter():
    def handler(req):
        if "api.php" in req.url.path:
            q = req.url.params["srsearch"]
            hits = [{"title": "Boohoo"}] if "boohoo" in q.lower() else [{"title": "Otra cosa"}]
            return httpx.Response(200, json={"query": {"search": hits}})
        return httpx.Response(200, json={"type": "standard", "title": "Boohoo", "description": "Empresa",
                                         "extract": "Boohoo es una tienda online.",
                                         "content_urls": {"desktop": {"page": "https://es.wikipedia.org/wiki/Boohoo"}}})
    client = WikipediaClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    s = asyncio.run(client.lookup("Boohoo", "marca de ropa"))
    assert s.title == "Boohoo" and s.lang == "es"
    assert asyncio.run(client.lookup("Inexistente")) is None
    assert matches("Boohooman", "boohooMAN") and matches("Nude Project", "Nude Project Official Store")
    assert not matches("Boohooman", "Boohoo Group")
    assert not matches("Nude Project", "HIZAKI Grace Project") and not matches("eme studios", "American Sound Studio")
    assert not matches("Zara", "Zaragoza (ciudad)") and not matches("On", "Ontario")


def test_enrich_endpoint(tmp_path):
    app = create_app(Settings(), provider=FakeWeather(now=time.time()), product_reader=FakeProductReader(),
                     wardrobe_repo=SqliteWardrobeRepository(":memory:"), photo_storage=LocalPhotoStorage(tmp_path),
                     profile_repo=SqliteProfileRepository(":memory:"), outfit_repo=SqliteOutfitRepository(":memory:"),
                     llm=False, cache=SqliteCache(":memory:"), knowledge=FakeKnowledge(BOOHOO))
    c = TestClient(app)
    res = c.post("/api/explore/enrich", json={"kind": "brand", "name": "Boohooman"}).json()
    assert res["found"] and res["price_label"] == "€" and res["styles"][0]["id"] == "streetwear"
    assert c.post("/api/explore/enrich", json={"kind": "otro", "name": "x"}).status_code == 422
    # El perfil guarda la info y la devuelve
    saved = c.put("/api/explore/profile", json={"custom_brands": [{"name": "Boohooman", "styles": ["streetwear"],
                                                                   "price": 1, "description": "x", "source": "ia"}]}).json()
    assert saved["custom_brands"][0]["styles"] == ["streetwear"] and saved["custom_brands"][0]["source"] == "ia"
    cat = c.get("/api/explore/catalog").json()
    assert len(cat["brands"]) >= 100 and len(cat["icons"]) >= 60
    assert any(i["spanish"] and i["kind"] == "influencer" for i in cat["icons"])


# ------------------------------------------------------- casos reales de la captura
from bot_ropa.domain.wardrobe import ProductInfo
from bot_ropa.ports.wardrobe import ProductPageError


class FakeSites:
    """Webs que «existen»: url -> ProductInfo. El resto da error como un dominio inexistente."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    async def read(self, url):
        self.calls.append(url)
        if url not in self.pages:
            raise ProductPageError("No encontramos esa web.")
        return self.pages[url]


NUDE = ProductInfo(url="https://nudeproject.com", name="Nude Project | Official Store",
                   description="Nude Project: streetwear brand born in Valencia. Hoodies, t-shirts and more.",
                   page_text="Shop the new collection of hoodies and sweatpants")
WRONG_WIKI = KnowledgeSummary("HIZAKI Grace Project", "Proyecto musical",
                              "HIZAKI Grace Project es el proyecto como solista de HIZAKI guitarrista.", "https://x", "es")


def ai_service(llm=None, knowledge=None, sites=None):
    return ExploreAIService(llm, Profiles(), SqliteWardrobeRepository(":memory:"), SqliteCache(":memory:"),
                            AIQuota(40), knowledge=knowledge, site_reader=sites)


def test_finds_official_site_and_ignores_unrelated_wikipedia():
    sites = FakeSites({"https://nudeproject.com": NUDE})
    e = asyncio.run(ai_service(None, FakeKnowledge(WRONG_WIKI), sites).enrich("u", "brand", "nude project"))
    assert e.found and e.source == "web" and "Valencia" in e.description and "streetwear" in e.styles
    assert "https://nude-project.com" in sites.calls  # prueba varias webs probables


def test_wrong_wikipedia_article_is_never_used():
    e = asyncio.run(ai_service(None, FakeKnowledge(WRONG_WIKI), FakeSites({})).enrich("u", "brand", "nude project"))
    assert not e.found and e.description == ""


def test_ai_unknown_is_not_overridden_and_user_url_works():
    unknown = {"known": False, "description": "", "styles": [], "price": "desconocido", "sustainable": False}
    e = asyncio.run(ai_service(FakeLLM(unknown), FakeKnowledge(WRONG_WIKI), FakeSites({})).enrich("u", "brand", "eme studios"))
    assert not e.found
    page = ProductInfo(url="https://www.emestudios.es", name="Inicio", description="Ropa de punto hecha en España",
                       page_text="Colección otoño: jerséis y cárdigans")
    sites = FakeSites({"https://www.emestudios.es": page})
    e = asyncio.run(ai_service(None, None, sites).enrich("u", "brand", "eme studios", url="https://www.emestudios.es"))
    assert e.found and e.source == "web" and e.wiki_url == "https://www.emestudios.es"


def test_site_without_fashion_content_is_rejected():
    page = ProductInfo(url="https://emestudios.com", name="Eme Studios", description="Estudio de grabación en Memphis")
    e = asyncio.run(ai_service(None, None, FakeSites({"https://emestudios.com": page})).enrich("u", "brand", "eme studios"))
    assert not e.found


# ------------------------------------------------------------------ personas
from bot_ropa.domain.enrichment import name_variants


class WikidataOnly:
    """Sin artículo en Wikipedia, pero con ficha en Wikidata (caso habitual de influencers)."""

    def __init__(self):
        self.entity_calls = []

    async def lookup(self, name, hint=""):
        return None

    async def entity(self, name):
        self.entity_calls.append(name)
        if name == "by Calitos":
            return KnowledgeSummary("byCalitos", "youtuber e influencer español de moda",
                                    "byCalitos: youtuber e influencer español de moda", "https://www.wikidata.org/wiki/Q1", "wikidata")
        return None


def test_name_variants_for_handles():
    assert name_variants("byCalitos") == ["byCalitos", "by Calitos", "Calitos"]
    assert name_variants("@maria_pombo") == ["@maria_pombo", "maria pombo"]


def test_person_found_in_wikidata_via_variant():
    kb = WikidataOnly()
    e = asyncio.run(ai_service(None, kb, None).enrich("u", "icon", "byCalitos"))
    assert e.found and e.source == "wikidata" and "youtuber" in e.description
    assert "by Calitos" in kb.entity_calls


def test_person_from_pasted_link_must_mention_them():
    page = ProductInfo(url="https://www.youtube.com/@bycalitos", name="byCalitos - YouTube",
                       description="Vídeos de moda masculina, outfits y hauls")
    sites = FakeSites({"https://www.youtube.com/@bycalitos": page,
                       "https://otra.example": ProductInfo(url="https://otra.example", name="Recetas", description="Cocina")})
    s = ai_service(None, None, sites)
    assert asyncio.run(s.enrich("u", "icon", "byCalitos", url="https://www.youtube.com/@bycalitos")).found
    assert not asyncio.run(s.enrich("u", "icon", "byCalitos", url="https://otra.example")).found


def test_wikidata_adapter_matches_label_and_aliases():
    def handler(req):
        return httpx.Response(200, json={"search": [
            {"id": "Q9", "label": "Otra persona", "description": "pintor", "aliases": []},
            {"id": "Q1", "label": "Carlos Pérez", "description": "youtuber español", "aliases": ["byCalitos"]}]})
    client = WikipediaClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    s = asyncio.run(client.entity("byCalitos"))
    assert s and s.description == "youtuber español" and s.lang == "wikidata"
    assert s.title == "byCalitos" and "Carlos Pérez" in s.extract  # el alias permite validarlo después
