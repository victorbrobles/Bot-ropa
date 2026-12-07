"""Elegir el outfit del día con TUS prendas.

Reparto de trabajo:
- Las reglas (gratis, fiables) deciden qué partes del cuerpo hay que cubrir
  y con cuánto abrigo, y preseleccionan las prendas candidatas.
- La IA (opcional) elige entre esas candidatas teniendo en cuenta el ánimo,
  el plan y el estilo, y lo explica. Si no hay IA, eligen las reglas.
- Las reglas validan la respuesta de la IA: solo ids existentes, una prenda
  por parte del cuerpo y nunca falta lo imprescindible.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .catalog import SLOTS
from .options import COLORS, MOODS, OCCASIONS, SETTINGS, TRANSPORTS
from .recommender import Outfit, OutfitPreferences
from .wardrobe import WardrobeItem
from .weather import WeatherSummary

MAX_CANDIDATES_PER_SLOT = 10


@dataclass
class PickedItem:
    item: WardrobeItem
    slot: str
    why: str


@dataclass
class MissingPiece:
    slot: str
    suggestion: str


@dataclass
class WardrobeOutfit:
    source: str  # "ia" | "reglas"
    model: str | None
    headline: str
    items: list[PickedItem]
    missing: list[MissingPiece]
    tips: list[str] = field(default_factory=list)
    notice: str | None = None  # p. ej. por qué no se ha usado la IA
    cost_usd: float = 0.0


# ------------------------------------------------------------ puntuación por reglas
def _score(item: WardrobeItem, rule_item, prefs: OutfitPreferences, weather: WeatherSummary) -> float:
    d, g = item.details, rule_item.garment
    score = 0.0
    if d.base_type == g.id:
        score += 4
    if set(d.levels) & set(g.levels):
        score += 3
    elif d.levels and g.levels:
        score -= 2 * min(abs(a - b) for a in d.levels for b in g.levels)  # abriga demasiado o demasiado poco
    if prefs.occasion in d.occasions:
        score += 2
    if weather.rain_likely and g.waterproof:
        score += 3 if d.waterproof else -2
    if prefs.mood and MOODS[prefs.mood].tags & set(d.tags):
        score += 1
    if prefs.color and any(c.palette_id == prefs.color for c in d.colors):
        score += 2
    return score


FAVORITE_BONUS = 1.5  # las favoritas salen más a menudo (sin quitar variedad)


def candidates(outfit: Outfit, wardrobe: list[WardrobeItem], prefs: OutfitPreferences,
               weather: WeatherSummary, exclude: set[str] = frozenset(),
               affinity: dict[str, float] | None = None) -> dict[str, list[tuple[float, WardrobeItem]]]:
    """Prendas tuyas que pueden cubrir cada parte del cuerpo, de más a menos adecuadas.

    `exclude`: ids que no se pueden usar (las que el usuario ha quitado o las que se quedan fijas)."""
    out: dict[str, list[tuple[float, WardrobeItem]]] = {}
    for rule_item in outfit.items:
        slot = rule_item.slot
        options = [(_score(i, rule_item, prefs, weather) + (affinity or {}).get(i.id, 0)
                    + (FAVORITE_BONUS if i.favorite else 0), i) for i in wardrobe
                   if i.id not in exclude and i.details.slot == slot and i.details.fit in ("unisex", prefs.fit if prefs.fit != "cualquiera" else i.details.fit)]
        options.sort(key=lambda x: -x[0])
        out[slot] = options[:MAX_CANDIDATES_PER_SLOT]
    # Si las reglas proponen parte de arriba + abajo, un vestido o mono tuyo también vale (y viceversa).
    return out


KEPT_WHY = "La mantienes"


def _slots_to_fill(outfit: Outfit, kept: dict[str, WardrobeItem]) -> list:
    """Partes del outfit de las reglas que hay que elegir (las fijas ya están; vestido ⇄ arriba + abajo)."""
    out = []
    for rule_item in outfit.items:
        slot = rule_item.slot
        if slot in kept:
            continue
        if slot in ("parte_superior", "parte_inferior") and "pieza_unica" in kept:
            continue
        if slot == "pieza_unica" and ({"parte_superior", "parte_inferior"} & set(kept)):
            continue
        out.append(rule_item)
    return out


def rule_pick(outfit: Outfit, cands: dict[str, list[tuple[float, WardrobeItem]]],
              keep: list[WardrobeItem] = (), avoid=(), rng: random.Random | None = None) -> WardrobeOutfit:
    """Elección por reglas.

    `keep`: prendas fijas. `avoid`: prendas ya vistas, de la más antigua a la más reciente; se evitan si hay
    alternativa y, si no, se repite la que hace más tiempo que salió. Con `rng` se elige al azar entre las
    buenas opciones (para «otro outfit»)."""
    kept = {i.details.slot: i for i in keep}
    seen = {item_id: n for n, item_id in enumerate(avoid)}  # más alto = visto más recientemente
    items = [PickedItem(item, slot, KEPT_WHY) for slot, item in kept.items()]
    missing = []
    for rule_item in _slots_to_fill(outfit, kept):
        options = [o for o in cands.get(rule_item.slot) or [] if o[0] >= 3]
        fresh = [o for o in options if o[1].id not in seen]
        if fresh:
            good = [o for o in fresh if o[0] >= fresh[0][0] - 2] if rng else fresh[:1]
            choice = rng.choice(good) if rng else good[0]
        elif options:
            choice = min(options, key=lambda o: (seen[o[1].id], -o[0]))  # la que hace más que no sale
        else:
            choice = None
        if choice:
            items.append(PickedItem(choice[1], rule_item.slot, rule_item.reason))
        else:
            missing.append(MissingPiece(rule_item.slot, f"{rule_item.garment.name} ({rule_item.reason.lower()})"))
    order = list(SLOTS)
    items.sort(key=lambda p: order.index(p.slot))
    return WardrobeOutfit("reglas", None, outfit.headline, items, missing, list(outfit.tips[:3]))


def repeated_notice(result: WardrobeOutfit, avoid) -> str | None:
    avoid = set(avoid)
    repeated = [p.item.details.name for p in result.items if p.item.id in avoid and p.why != KEPT_WHY]
    if not repeated:
        return None
    return ("Ya te hemos enseñado todas tus opciones adecuadas para hoy en algunas partes, así que repetimos: "
            + ", ".join(repeated).lower() + ".")


# ------------------------------------------------------------ IA
AI_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "why": {"type": "string"}},
            "required": ["id", "why"], "additionalProperties": False}},
        "missing": {"type": "array", "items": {
            "type": "object",
            "properties": {"slot": {"type": "string", "enum": list(SLOTS)}, "suggestion": {"type": "string"}},
            "required": ["slot", "suggestion"], "additionalProperties": False}},
        "tips": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "items", "missing", "tips"],
    "additionalProperties": False,
}

AI_SYSTEM = """Eres un estilista personal cercano. Eliges el outfit de hoy SOLO con prendas del armario del usuario.

Reglas:
- Usa únicamente prendas de la lista "candidatas" (y las "prendas_fijas"), citándolas por su "id" exacto.
- Si hay "prendas_fijas", inclúyelas SIEMPRE y elige el resto para que combinen con ellas (colores, estilo).
- Si en una candidata pone "usada_antes": true, ya se la has propuesto hoy: evítala salvo que no haya otra
  opción razonable, y aun así busca una combinación que no se haya visto. El usuario quiere variedad.
- "historial" resume sus valoraciones de otros días: repite lo que le gustó (sin copiarlo siempre), evita
  lo que no y ten en cuenta si suele pasar frío o calor.
- Piensa en todo el plan, no solo en el tiempo de la calle. Si va a estar en sitios cerrados
  ("donde_estara" o lo que cuente del plan: cine, restaurante, oficina...), viste por capas: lo de debajo
  cómodo para unos 21 °C con calefacción y lo de abrigo, encima, fácil de quitar y de llevar. Explícalo en
  "tips" (qué se quita al llegar). Ten en cuenta también cómo se mueve ("transporte"): en moto o bici, algo
  cortavientos; andando mucho, calzado cómodo; en coche, menos abrigo pero algo para los ratos fuera.
- Una prenda por parte del cuerpo. Cubre todas las "partes_necesarias". Siempre calzado.
- Las candidatas ya están filtradas por el tiempo, pero ten en cuenta lluvia, viento y temperaturas.
- Ten muy en cuenta el plan, la ocasión, el estado de ánimo, el color preferido y el estilo del usuario.
- Las prendas con "favorita": true son las que más le gustan o más se pone: úsalas con más frecuencia
  que las demás cuando encajen, pero sin repetirlas siempre.
- Combina los colores con criterio.
- Si para alguna parte necesaria no hay ninguna candidata adecuada, no inventes: añádela a "missing" con
  una sugerencia breve de qué prenda le iría bien.
- Escribe en español, con tono cercano. "why": una frase corta por prenda. "headline": una frase que
  resuma el look. "tips": como mucho 2 consejos breves."""


def _describe(item: WardrobeItem) -> dict:
    d = item.details
    return {
        "nombre": d.name, "marca": d.brand, "favorita": item.favorite or None,
        "colores": [c.name for c in d.colors],
        "materiales": ", ".join(f"{m.percent:g}% {m.fiber}" if m.percent else m.fiber for m in d.materials) or None,
        "impermeable": d.waterproof or None,
        "ocasiones": [OCCASIONS[o].label for o in d.occasions],
        "estilo": list(d.tags),
    }


def build_prompt(outfit: Outfit, cands, weather: WeatherSummary, prefs: OutfitPreferences,
                 plan_text: str | None, style: dict | None, hours: int,
                 keep: list[WardrobeItem] = (), avoid=(), history: dict | None = None,
                 seen_outfits: list[list[str]] | None = None) -> tuple[str, dict[str, WardrobeItem]]:
    """Texto para la IA y la tabla de ids cortos -> prendas (los ids cortos evitan errores de copia)."""
    import json
    ids: dict[str, WardrobeItem] = {}
    lines = {}
    fixed = []
    for i, item in enumerate(keep, 1):
        ids[f"f{i}"] = item
        fixed.append({"id": f"f{i}", "parte": SLOTS[item.details.slot], **_describe(item)})
    kept_slots = {i.details.slot for i in keep}
    n = 0
    for slot, options in cands.items():
        if slot in kept_slots:
            continue
        lines[SLOTS[slot]] = []
        for _, item in options:
            n += 1
            short = f"p{n}"
            ids[short] = item
            entry = {"id": short, **_describe(item)}
            if item.id in avoid:
                entry["usada_antes"] = True
            lines[SLOTS[slot]].append(entry)
    data = {
        "tiempo": {
            "estado": weather.condition_label,
            "sensacion_termica": f"{weather.min_feels:.0f} a {weather.max_feels:.0f} °C",
            "lluvia_probable": weather.rain_likely,
            "viento_max_kmh": round(weather.max_wind),
            "uv_max": round(weather.max_uv),
            "horas_fuera": hours,
        },
        "plan": {
            "descripcion": plan_text or None,
            "ocasion": OCCASIONS[prefs.occasion].label,
            "estado_de_animo": MOODS[prefs.mood].label if prefs.mood else None,
            "color_preferido": COLORS[prefs.color].label if prefs.color else None,
            "donde_estara": SETTINGS[prefs.setting],
            "transporte": TRANSPORTS[prefs.transport][1] if prefs.transport else None,
        },
        "prendas_fijas": fixed or None,
        "historial": history or None,
        "outfits_ya_propuestos_hoy": seen_outfits or None,
        "estilo_del_usuario": style or None,
        "partes_necesarias": [SLOTS[i.slot] for i in outfit.items if i.slot not in kept_slots],
        "sugerencia_de_las_reglas": [f"{SLOTS[i.slot]}: {i.garment.name}" for i in outfit.items],
        "candidatas": lines,
    }
    return json.dumps(data, ensure_ascii=False), ids


def validate_ai(data: dict, ids: dict[str, WardrobeItem], outfit: Outfit, fallback: WardrobeOutfit,
                model: str, cost: float, keep: list[WardrobeItem] = ()) -> WardrobeOutfit:
    """Comprueba la respuesta de la IA y completa con las reglas lo que falte."""
    picked: dict[str, PickedItem] = {i.details.slot: PickedItem(i, i.details.slot, KEPT_WHY) for i in keep}
    kept_ids = {i.id for i in keep}
    for entry in data.get("items") or []:
        item = ids.get(str(entry.get("id", "")).strip())
        if item and item.id in kept_ids:
            if entry.get("why"):  # la IA puede explicar por qué combina
                picked[item.details.slot].why = str(entry["why"])[:300]
            continue
        if not item or item.details.slot in picked:
            continue  # id inventado o segunda prenda para la misma parte
        picked[item.details.slot] = PickedItem(item, item.details.slot, str(entry.get("why", ""))[:300])
    if "pieza_unica" in picked and "pieza_unica" not in {i.details.slot for i in keep}:
        if {"parte_superior", "parte_inferior"} & {i.details.slot for i in keep}:
            picked.pop("pieza_unica")
    if "pieza_unica" in picked:
        picked.pop("parte_superior", None)
        picked.pop("parte_inferior", None)

    needed = [i.slot for i in outfit.items]
    covered = set(picked)
    if "pieza_unica" in covered:
        covered |= {"parte_superior", "parte_inferior"}
    if {"parte_superior", "parte_inferior"} <= covered:
        covered.add("pieza_unica")
    missing = [MissingPiece(m["slot"], str(m.get("suggestion", ""))[:200]) for m in data.get("missing") or []
               if m.get("slot") in SLOTS and m.get("slot") not in covered]
    missing_slots = {m.slot for m in missing}
    for slot in needed:  # lo que la IA se haya dejado, lo pone la regla
        if slot in covered or slot in missing_slots:
            continue
        rule = next((p for p in fallback.items if p.slot == slot), None)
        if rule:
            picked[slot] = rule
        else:
            missing += [m for m in fallback.missing if m.slot == slot]
    if not picked:
        raise ValueError("La IA no ha elegido ninguna prenda válida")
    order = list(SLOTS)
    items = sorted(picked.values(), key=lambda p: order.index(p.slot))
    tips = [str(t)[:200] for t in (data.get("tips") or [])][:2]
    headline = str(data.get("headline") or fallback.headline)[:200]
    return WardrobeOutfit("ia", model, headline, items, missing, tips, cost_usd=cost)
