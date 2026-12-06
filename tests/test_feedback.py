"""«Me quedo con este outfit», valoraciones, aprendizaje y variedad en «otro outfit»."""

import random

from bot_ropa.adapters.persistence.sqlite_feedback import SqliteFeedbackRepository
from bot_ropa.adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from bot_ropa.application.feedback import FeedbackService
from bot_ropa.domain.feedback import ChosenOutfit, Feedback, learn
from bot_ropa.domain.recommender import OutfitPreferences, Recommender
from bot_ropa.domain.wardrobe_picker import candidates, rule_pick
from conftest import summary
from test_wardrobe_ai import BODY, FakeLLM, add, item, make_client

MILD = summary([9, 11, 12])
TOPS = [item(f"t{n}", "camiseta", c) for n, c in enumerate(["blanco", "negro", "gris", "azul_marino", "verde"])]
REST = [item("j1", "jersey_fino", "azul_marino"), item("j2", "sudadera", "gris"), item("j3", "cardigan", "beige"),
        item("b1", "vaqueros", "azul"), item("b2", "chinos", "beige"), item("b3", "chinos", "negro"),
        item("s1", "zapatillas_urbanas", "blanco"), item("s2", "mocasines", "marron"), item("s3", "running", "negro")]


def test_new_outfit_keeps_varying_instead_of_bouncing_between_two():
    prefs = OutfitPreferences()
    outfit = Recommender().recommend(MILD, prefs)
    cands = candidates(outfit, TOPS + REST, prefs, MILD)
    seen, looks = [], []
    rng = random.Random(1)
    for _ in range(4):
        look = rule_pick(outfit, cands, avoid=[i for o in seen for i in o], rng=rng)
        ids = [p.item.id for p in look.items]
        looks.append(tuple(sorted(ids)))
        seen.append(ids)
    assert len(set(looks)) == 4  # cuatro looks distintos seguidos
    assert looks[2] != looks[0]  # el tercero no vuelve al primero


def chosen(thermal, rating=8, combination="bien", ids=("a", "b"), disliked=()):
    return ChosenOutfit("x", "u", list(ids), {"item_names": {i: f"prenda {i}" for i in ids}}, 0, "valorado",
                        Feedback(rating, combination, thermal, tuple(disliked)))


def test_learning_thermal_offset_and_affinity():
    cold = learn([chosen(-1), chosen(-2), chosen(-1)])
    assert cold.thermal_offset < -1 and cold.thermal_note == "suele pasar frío"
    hot = learn([chosen(2)])
    assert hot.thermal_offset > 1
    lr = learn([chosen(0, 9, "encanta", ("a", "b")), chosen(0, 3, "mal", ("c", "b"), disliked=("c",))])
    assert lr.affinity["a"] > 0 > lr.affinity["c"]
    assert lr.liked == [["prenda a", "prenda b"]] and lr.disliked_items == ["prenda c"]
    assert lr.for_ai()["valoraciones"] == 2
    assert learn([]).empty and learn([]).for_ai() is None


def test_feeling_cold_makes_the_rules_dress_you_warmer():
    normal = Recommender().recommend(summary([14, 16]), OutfitPreferences())
    chilly = Recommender().recommend(summary([14, 16]), OutfitPreferences(thermal_offset=-4))
    assert chilly.level > normal.level
    assert any("sueles pasar frío" in t for t in chilly.tips)


def test_service_asks_on_next_visit_only():
    clock = [1_000_000.0]
    wardrobe = SqliteWardrobeRepository(":memory:")
    for i in TOPS[:2]:
        wardrobe.add(i.__class__(**{**i.__dict__, "owner_id": "u"}))
    service = FeedbackService(SqliteFeedbackRepository(":memory:"), wardrobe, clock=lambda: clock[0])
    o = service.choose("u", ["t0", "t1", "otra-persona"], {"headline": "Look", "min_feels": 5})
    assert o.item_ids == ["t0", "t1"] and o.context["item_names"]["t0"]
    assert service.pending("u") is None  # nada más elegirlo, aún no
    clock[0] += 3 * 3600
    assert service.pending("u").id == o.id
    assert service.pending("otro") is None
    service.rate("u", o.id, {"rating": 7, "combination": "bien", "thermal": -1, "disliked_items": ["t1", "zz"]})
    assert service.pending("u") is None
    assert service.learning("u").thermal_offset < 0
    # Elegir otro descarta el anterior pendiente
    a = service.choose("u", ["t0"], {})
    b = service.choose("u", ["t1"], {})
    clock[0] += 3 * 3600
    assert service.pending("u").id == b.id and a.id != b.id


def test_feedback_api_flow(tmp_path, monkeypatch):
    c = make_client(tmp_path, False)
    for d in [("Camiseta", "camiseta"), ("Chinos", "chinos"), ("Zapatillas", "zapatillas_urbanas")]:
        add(c, {"name": d[0], "base_type": d[1], "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    look = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    ids = [p["item"]["id"] for p in look["items"]]
    res = c.post("/api/feedback/choose", json={"item_ids": ids, "context": {"headline": look["headline"]}})
    assert res.status_code == 201
    chosen_id = res.json()["id"]
    assert c.get("/api/feedback/pending").json()["outfit"] is None
    service = c.app.state.feedback
    monkeypatch.setattr(service, "_clock", lambda: __import__("time").time() + 4 * 3600)
    pending = c.get("/api/feedback/pending").json()
    assert pending["outfit"]["id"] == chosen_id and len(pending["outfit"]["items"]) == len(ids)
    assert pending["options"]["thermal"]
    assert c.post(f"/api/feedback/{chosen_id}", json={"rating": 11, "combination": "bien", "thermal": 0}).status_code == 422
    assert c.post(f"/api/feedback/{chosen_id}", json={"rating": 9, "combination": "encanta", "thermal": -2}).status_code == 200
    assert c.get("/api/feedback/pending").json()["outfit"] is None
    assert c.get("/api/feedback/learning").json()["thermal_note"] == "suele pasar frío"
    assert c.post("/api/feedback/nope", json={"rating": 5, "combination": "bien", "thermal": 0}).status_code == 404
    assert c.post("/api/feedback/choose", json={"item_ids": ["ajena"]}).status_code == 422


def test_history_reaches_the_ai(tmp_path, monkeypatch):
    llm = FakeLLM()
    c = make_client(tmp_path, llm)
    for d in [("Camiseta", "camiseta"), ("Chinos", "chinos"), ("Zapatillas", "zapatillas_urbanas")]:
        add(c, {"name": d[0], "base_type": d[1], "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    look = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    ids = [p["item"]["id"] for p in look["items"]]
    oid = c.post("/api/feedback/choose", json={"item_ids": ids}).json()["id"]
    c.post(f"/api/feedback/{oid}", json={"rating": 9, "combination": "encanta", "thermal": 1, "comment": "genial"})
    c.post("/api/outfit/wardrobe", json={**BODY, "mode": "nuevo", "seen": [ids]})
    prompt = llm.prompts[-1]
    assert prompt["historial"]["comentarios"] == ["genial"]
    assert prompt["outfits_ya_propuestos_hoy"]
