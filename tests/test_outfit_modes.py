"""Lugar del plan (calle / sitio cerrado), transporte y pedir otro outfit o cambiar prendas."""

import json

from bot_ropa.domain.options import infer_setting
from bot_ropa.domain.recommender import OutfitPreferences, Recommender
from bot_ropa.domain.wardrobe_picker import build_prompt, candidates, rule_pick, validate_ai
from conftest import summary
from test_wardrobe_ai import BODY, FakeLLM, add, item, make_client

COLD = summary([2, 5, 6])
WARDROBE = [
    item("t1", "camiseta", "blanco"), item("t2", "manga_larga", "gris"), item("t3", "jersey_cuello_alto", "negro"),
    item("j1", "jersey_fino", "azul_marino"), item("j2", "jersey_lana", "beige"),
    item("c1", "abrigo_pano", "camel"), item("c2", "plumifero", "negro"),
    item("b1", "vaqueros", "azul"), item("b2", "chinos", "beige"),
    item("s1", "zapatillas_urbanas", "blanco"), item("s2", "botines", "marron"),
]


def slots(outfit):
    return {i.slot: i.garment for i in outfit.items}


def test_infer_setting_from_plan():
    assert infer_setting("cine y luego cena") == "dentro"
    assert infer_setting("paseo por el parque y luego al cine") == "mixto"
    assert infer_setting("ruta por la montaña") == "fuera"
    assert infer_setting(None) == "fuera"


def test_indoor_plan_keeps_base_layer_light_and_coat_removable():
    outside = slots(Recommender().recommend(COLD, OutfitPreferences()))
    indoor = Recommender().recommend(COLD, OutfitPreferences(setting="dentro"))
    inside = slots(indoor)
    assert 1 in inside["parte_superior"].levels  # cómoda a unos 21 °C
    assert 1 not in outside["parte_superior"].levels  # en la calle, más abrigada
    assert "abrigo" in inside  # el abrigo se lleva para el trayecto
    assert any("te lo quitas" in t or "te los quitas" in t for t in indoor.tips)


def test_transport_adds_advice():
    tips = Recommender().recommend(COLD, OutfitPreferences(transport="moto")).tips
    assert any("cortavientos" in t for t in tips)


def test_keep_some_items_and_replace_the_rest():
    prefs = OutfitPreferences()
    outfit = Recommender().recommend(COLD, prefs)
    first = {p.slot: p.item.id for p in rule_pick(outfit, candidates(outfit, WARDROBE, prefs, COLD)).items}
    keep = [i for i in WARDROBE if i.id in (first["parte_inferior"], first["calzado"])]
    removed = {first["abrigo"], first["parte_superior"]}
    cands = candidates(outfit, WARDROBE, prefs, COLD, exclude=removed | {i.id for i in keep})
    second = {p.slot: p.item.id for p in rule_pick(outfit, cands, keep).items}
    assert second["parte_inferior"] == first["parte_inferior"] and second["calzado"] == first["calzado"]
    assert second["abrigo"] != first["abrigo"] and second["parte_superior"] != first["parte_superior"]


def test_new_outfit_avoids_previous_items_when_possible():
    prefs = OutfitPreferences()
    outfit = Recommender().recommend(COLD, prefs)
    cands = candidates(outfit, WARDROBE, prefs, COLD)
    first = {p.item.id for p in rule_pick(outfit, cands).items}
    second = {p.item.id for p in rule_pick(outfit, cands, avoid=first).items}
    assert len(first & second) <= 1  # casi todo distinto (solo repite si no hay alternativa)


def test_prompt_marks_fixed_and_used_items_and_ai_cannot_drop_fixed():
    prefs = OutfitPreferences(setting="mixto", transport="bici")
    outfit = Recommender().recommend(COLD, prefs)
    keep = [WARDROBE[7]]  # vaqueros
    cands = candidates(outfit, WARDROBE, prefs, COLD, exclude={"b1"})
    text, ids = build_prompt(outfit, cands, COLD, prefs, "cine", None, 5, keep, {"c2"})
    data = json.loads(text)
    assert data["prendas_fijas"][0]["nombre"] == WARDROBE[7].details.name
    assert data["plan"]["transporte"] == "En bici" and "sitios cerrados" in data["plan"]["donde_estara"]
    assert "Parte de abajo" not in data["partes_necesarias"]
    flat = [c for opts in data["candidatas"].values() for c in opts]
    assert any(c.get("usada_antes") for c in flat)
    # La IA «olvida» la prenda fija: se añade igualmente.
    fallback = rule_pick(outfit, cands, keep)
    result = validate_ai({"items": [], "missing": [], "tips": [], "headline": "x"} | {"items": [{"id": "p1", "why": "y"}]},
                         ids, outfit, fallback, "m", 0, keep)
    assert "b1" in {p.item.id for p in result.items}


def test_endpoint_modes(tmp_path):
    c = make_client(tmp_path, False)
    for d in [("Camiseta", "camiseta"), ("Camiseta 2", "camiseta"), ("Chinos", "chinos"), ("Vaqueros", "vaqueros"),
              ("Zapatillas", "zapatillas_urbanas"), ("Mocasines", "mocasines")]:
        add(c, {"name": d[0], "base_type": d[1], "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    first = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    ids = [p["item"]["id"] for p in first["items"]]
    new = c.post("/api/outfit/wardrobe", json={**BODY, "mode": "nuevo", "avoid_ids": ids}).json()["wardrobe_outfit"]
    assert not set(ids) & {p["item"]["id"] for p in new["items"]}
    top = next(p["item"]["id"] for p in first["items"] if p["slot"] == "parte_superior")
    keep = [i for i in ids if i != top]
    changed = c.post("/api/outfit/wardrobe", json={**BODY, "mode": "cambiar", "keep_ids": keep, "avoid_ids": [top]}
                     ).json()["wardrobe_outfit"]
    got = {p["item"]["id"] for p in changed["items"]}
    assert set(keep) <= got and top not in got
    assert c.post("/api/outfit/wardrobe", json={**BODY, "transport": "avion"}).status_code == 422
    assert c.post("/api/outfit", json={**BODY, "plan_text": "cine"}).json()["outfit"]["setting"] == "dentro"
    opts = c.get("/api/options").json()
    assert opts["settings"] and opts["transports"]


def test_endpoint_sends_kept_items_to_ai(tmp_path):
    llm = FakeLLM()
    c = make_client(tmp_path, llm)
    for d in [("Camiseta", "camiseta"), ("Chinos", "chinos"), ("Zapatillas", "zapatillas_urbanas")]:
        add(c, {"name": d[0], "base_type": d[1], "colors": [{"name": "blanco", "palette_id": "blanco"}]})
    first = c.post("/api/outfit/wardrobe", json=BODY).json()["wardrobe_outfit"]
    keep = [first["items"][0]["item"]["id"]]
    c.post("/api/outfit/wardrobe", json={**BODY, "mode": "cambiar", "keep_ids": keep, "avoid_ids": []})
    assert llm.prompts[-1]["prendas_fijas"][0]["nombre"] == first["items"][0]["item"]["details"]["name"]
