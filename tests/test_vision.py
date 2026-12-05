import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from bot_ropa.adapters.llm.ollama import OllamaClient
from bot_ropa.adapters.persistence.photos import LocalPhotoStorage
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.config import Settings
from bot_ropa.domain.vision_identify import VISION_SCHEMA, identification_from_vision
from bot_ropa.domain.wardrobe import ProductInfo
from bot_ropa.main import create_app
from bot_ropa.ports.llm import LLMResult, LLMUnavailable
from conftest import FakeProductReader, FakeWeather

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
TEE = {"is_garment": True, "base_type": "camiseta", "name": "Camiseta oversize blanca con bordado",
       "brand": "boohooMAN", "colors": [{"name": "blanco roto", "palette_id": "blanco"}, {"name": "x", "palette_id": "inventado"}],
       "materials": [{"fiber": "Algodón", "percent": 60}, {"fiber": "poliéster", "percent": 40}],
       "composition_read_from_label": True, "pattern": "liso", "waterproof": False, "windproof": False,
       "levels": [0, 1, 9], "occasions": ["diario", "boda"], "tags": ["relajado"], "fit": "unisex", "notes": None}


def test_vision_answer_is_validated():
    r = identification_from_vision(TEE, None, None, None)
    c = r.candidate
    assert r.status == "identificada" and c["base_type"] == "camiseta" and c["brand"] == "boohooMAN"
    assert c["materials"] == [{"fiber": "algodón", "percent": 60.0}, {"fiber": "poliéster", "percent": 40.0}]
    assert r.provenance == {"base_type": "ia", "brand": "etiqueta", "materials": "etiqueta", "colors": "ia"}
    assert [x["palette_id"] for x in c["colors"]] == ["blanco"] and c["levels"] == [0, 1]
    assert c["occasions"] == ["diario"] and "Composición leída en la etiqueta" in r.message


def test_estimated_composition_is_not_presented_as_exact():
    guess = {**TEE, "brand": None, "composition_read_from_label": False,
             "materials": [{"fiber": "algodón", "percent": None}]}
    r = identification_from_vision(guess, None, None, None)
    assert r.status == "parcial" and r.provenance["materials"] == "ia"
    assert {"marca", "composicion"} <= set(r.unconfirmed)
    assert r.candidate["materials"] == [{"fiber": "algodón", "percent": None}]


def test_shop_page_wins_on_name_brand_and_photo():
    product = ProductInfo(url="https://eu.boohoo.com/p", name="Oversized Boxy Embroidered Cross T-Shirt", brand="boohooMAN",
                          reference="CMM23796", image_url="https://cdn/img.jpg", description="cotton jersey")
    r = identification_from_vision({**TEE, "base_type": "jersey_fino"}, product, None, product.url)
    assert r.candidate["base_type"] == "camiseta" and r.provenance["base_type"] == "web"
    assert r.candidate["reference"] == "CMM23796" and r.candidate["image_url"] == "https://cdn/img.jpg"


def test_not_a_garment():
    r = identification_from_vision({**TEE, "is_garment": False}, None, None, None)
    assert r.status == "desconocida" and "ninguna prenda" in r.message


class VisionLLM:
    name, model = "fake", "fake-vision"

    def __init__(self, error=None):
        self.error, self.calls = error, []

    async def complete_json(self, system, user, schema, images=None):
        self.calls.append((user, schema, images))
        if self.error:
            raise LLMUnavailable(self.error)
        return LLMResult(TEE, "fake-vision", 1500, 200, 0.00025)


def client(tmp_path, llm):
    app = create_app(Settings(), provider=FakeWeather(), product_reader=FakeProductReader(), llm=llm,
                     wardrobe_repo=SqliteWardrobeRepository(":memory:"), photo_storage=LocalPhotoStorage(tmp_path))
    return TestClient(app)


def test_endpoint_sends_photos_with_roles(tmp_path):
    llm = VisionLLM()
    c = client(tmp_path, llm)
    files = [("photos", (f"{i}.jpg", JPEG, "image/jpeg")) for i in range(2)]
    res = c.post("/api/wardrobe/analyze-photos", files=files,
                 data={"roles": json.dumps(["prenda", "etiqueta_composicion"])}).json()
    assert res["ai"] and res["candidate"]["base_type_name"] == "Camiseta de manga corta"
    user, schema, images = llm.calls[0]
    assert "prenda, etiqueta_composicion" in user and schema == VISION_SCHEMA
    assert len(images) == 2 and images[0][1] == "image/jpeg"
    assert c.post("/api/wardrobe/analyze-photos", data={"roles": "[]"}).status_code == 422


def test_endpoint_without_ai_tells_the_browser_to_use_ocr(tmp_path):
    files = [("photos", ("a.jpg", JPEG, "image/jpeg"))]
    assert client(tmp_path, False).post("/api/wardrobe/analyze-photos", files=files).json() == \
        {"ai": False, "reason": "La IA no está activada"}
    down = client(tmp_path, VisionLLM(error="sin saldo")).post("/api/wardrobe/analyze-photos", files=files).json()
    assert down == {"ai": False, "reason": "sin saldo"}


def test_ollama_uses_vision_model_only_for_images():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": json.dumps({"ok": True})}})
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    asyncio.run(OllamaClient("qwen2.5:14b", client=http, vision_model="qwen2.5vl:7b").complete_json("s", "u", {}, images=[(JPEG, "image/jpeg")]))
    asyncio.run(OllamaClient("qwen2.5:14b", client=http, vision_model="qwen2.5vl:7b").complete_json("s", "u", {}))
    assert seen[0]["model"] == "qwen2.5vl:7b" and seen[0]["messages"][1]["images"]
    assert seen[1]["model"] == "qwen2.5:14b"
    with pytest.raises(LLMUnavailable, match="qwen2.5vl"):
        asyncio.run(OllamaClient("qwen2.5:14b", client=http).complete_json("s", "u", {}, images=[(JPEG, "image/jpeg")]))
