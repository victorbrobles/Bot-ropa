"""Pruebas contra un Postgres real (como el de Supabase).

Se ejecutan solo si VESTIA_TEST_PG apunta a una base de datos de pruebas, p. ej.:
VESTIA_TEST_PG=postgresql://postgres@127.0.0.1:54329/vestia_test pytest tests/test_postgres.py
"""

import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from bot_ropa.adapters.persistence.db import Database
from bot_ropa.adapters.persistence.photos import LocalPhotoStorage
from bot_ropa.adapters.persistence.sqlite_cache import SqliteCache
from bot_ropa.adapters.persistence.sqlite_outfits import SqliteOutfitRepository
from bot_ropa.adapters.persistence.sqlite_profiles import SqliteProfileRepository
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.config import Settings
from bot_ropa.domain.explore import StyleProfile
from bot_ropa.domain.outfits import OutfitInfo, SavedOutfit
from bot_ropa.domain.wardrobe import GarmentDetails, WardrobeItem
from bot_ropa.main import create_app
from conftest import FakeProductReader, FakeWeather

PG = os.environ.get("VESTIA_TEST_PG")
pytestmark = pytest.mark.skipif(not PG, reason="sin Postgres de pruebas (VESTIA_TEST_PG)")


@pytest.fixture
def db():
    database = Database(PG)
    for table in ("wardrobe_items", "favorite_items", "style_profiles", "saved_outfits", "ai_cache", "users", "sessions", "chosen_outfits"):
        database.execute(f"DROP TABLE IF EXISTS {table}")
    yield database
    database.close()


def test_repositories_on_postgres(db):
    wardrobe = SqliteWardrobeRepository(db)
    d = GarmentDetails.from_dict({"name": "Vaqueros", "base_type": "vaqueros",
                                  "materials": [{"fiber": "algodón", "percent": 100}]})
    wardrobe.add(WardrobeItem("i1", "owner1", d, ["owner1/i1_0.jpg"], "foto", 0.8, "2026-12-01T10:00:00", "2026-12-01T10:00:00"))
    wardrobe.add(WardrobeItem("i2", "owner1", d, [], "manual", None, "2026-12-02T10:00:00", "2026-12-02T10:00:00"))
    assert [i.id for i in wardrobe.list("owner1")] == ["i2", "i1"]  # más reciente primero
    item = wardrobe.get("owner1", "i1")
    assert item.details.materials_complete and item.confidence == pytest.approx(0.8)
    assert wardrobe.get("otro", "i1") is None and not wardrobe.delete("otro", "i1")
    wardrobe.set_favorite("owner1", "i2", True, "2026-12-03")
    wardrobe.set_favorite("owner1", "i2", True, "2026-12-03")
    assert wardrobe.get("owner1", "i2").favorite and not wardrobe.get("owner1", "i1").favorite
    assert wardrobe.delete("owner1", "i1") and len(wardrobe.list("owner1")) == 1

    profiles = SqliteProfileRepository(db)
    profiles.save("owner1", StyleProfile(styles=("minimalista",)))
    profiles.save("owner1", StyleProfile(styles=("streetwear",), inspiration="Copenhague"))  # actualiza
    assert profiles.get("owner1").styles == ("streetwear",) and profiles.get("nadie").empty

    outfits = SqliteOutfitRepository(db)
    o = SavedOutfit("o1", "owner1", OutfitInfo("Boda en verano", "etiqueta", ("verano",)), ["owner1/o1_0.jpg"],
                    created_at="2026-12-01", updated_at="2026-12-01")
    outfits.add(o)
    o.worn_count, o.last_worn = 2, "2026-12-02"
    outfits.update(o)
    assert outfits.get("owner1", "o1").worn_count == 2

    cache = SqliteCache(db, clock=lambda: 1_764_000_000.5)
    cache.set("k", {"a": "ñ"})
    cache.set("k", {"a": "b"})
    assert cache.get("k", 60) == {"a": "b"}


def test_full_app_on_postgres_and_same_data_on_every_device(db, tmp_path):
    settings = Settings(database_url=PG, require_login=True)
    app = create_app(settings, provider=FakeWeather(now=time.time()), product_reader=FakeProductReader(),
                     photo_storage=LocalPhotoStorage(tmp_path), llm=False)
    phone, laptop = TestClient(app), TestClient(app)
    account = {"email": "victor@example.com", "password": "clave-larga"}
    assert phone.post("/api/auth/register", json={**account, "name": "Víctor"}).status_code == 201
    assert laptop.post("/api/auth/login", json=account).status_code == 200
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 64
    res = phone.post("/api/wardrobe/items", data={"details": json.dumps({"name": "Sudadera", "base_type": "sudadera"})},
                     files=[("photos", ("a.jpg", jpeg, "image/jpeg"))])
    assert res.status_code == 201, res.text
    # Con cuenta, el armario es del usuario: el portátil ve lo que subió el móvil.
    items = laptop.get("/api/wardrobe/items").json()["items"]
    assert [i["details"]["name"] for i in items] == ["Sudadera"]
    assert laptop.get(items[0]["photos"][0]).content == jpeg
    laptop.put("/api/explore/profile", json={"styles": ["casual"]})
    assert phone.get("/api/explore/profile").json()["styles"] == ["casual"]


def test_first_account_claims_previous_data_on_postgres(db, tmp_path):
    def app(require_login):
        return create_app(Settings(database_url=PG, require_login=require_login), provider=FakeWeather(now=time.time()),
                          product_reader=FakeProductReader(), photo_storage=LocalPhotoStorage(tmp_path), llm=False)
    before = TestClient(app(False))
    res = before.post("/api/wardrobe/items", data={"details": json.dumps({"name": "Abrigo", "base_type": "sudadera"})})
    assert res.status_code == 201, res.text
    before.put("/api/explore/profile", json={"styles": ["casual"]})
    me = TestClient(app(True))
    assert me.post("/api/auth/register", json={"email": "v@example.com", "password": "clave-larga", "name": "V"}).status_code == 201
    assert [i["details"]["name"] for i in me.get("/api/wardrobe/items").json()["items"]] == ["Abrigo"]
    assert me.get("/api/explore/profile").json()["styles"] == ["casual"]
