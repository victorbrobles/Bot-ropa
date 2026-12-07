"""Explorar con IA: marcas, artículos y tendencias a partir de tus gustos.

Igual que en el resto de la app, la IA propone y las reglas controlan:
- se le da contexto real (tu perfil, tu armario, el catálogo de marcas),
- su respuesta tiene un esquema fijo y se valida,
- las marcas que no están en nuestro catálogo se marcan como "sugeridas por
  la IA" y se enlazan con una búsqueda, nunca con una URL inventada,
- si la IA no está, se usan las recomendaciones por reglas.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from urllib.parse import quote_plus

from .catalog import SLOTS
from .explore import (
    GARMENTS, BasePiece, StyleProfile, _norm, complete_outfit, discover_brands, owned_brands, shop_links,
    style_affinity, wardrobe_gaps,
)
from .options import COLORS, OCCASIONS
from .style_catalog import BRANDS, ICONS, PRICE_LABELS, STYLES, Brand
from .wardrobe import WardrobeItem

PRICES = ["€", "€€", "€€€"]
ARTICLE_SLOTS = list(SLOTS) + ["complemento"]
SLOT_NAMES = {**SLOTS, "complemento": "Complemento"}


def _str(desc: str | None = None) -> dict:
    return {"type": "string", **({"description": desc} if desc else {})}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _arr(items: dict) -> dict:
    return {"type": "array", "items": items}


BRANDS_SCHEMA = _obj({"groups": _arr(_obj({
    "title": _str(),
    "brands": _arr(_obj({"name": _str(), "why": _str(), "price": {"type": "string", "enum": PRICES},
                         "styles": _arr({"type": "string", "enum": list(STYLES)})})),
}))})

ARTICLES_SCHEMA = _obj({
    "intro": _str(),
    "articles": _arr(_obj({
        "name": _str("Prenda concreta, p. ej. 'Abrigo largo de lana en camel'"),
        "slot": {"type": "string", "enum": ARTICLE_SLOTS},
        "color": {"type": "string", "enum": list(COLORS) + ["cualquiera"]},
        "description": _str(), "why": _str(),
        "price": {"type": "string", "enum": PRICES},
        "brands": _arr(_str()),
    })),
})

TRENDS_SCHEMA = _obj({"items": _arr(_obj({
    "title": _str(), "description": _str(), "how_to_wear": _str(), "search": _str("Búsqueda para encontrar prendas"),
}))})

BASE_RULES = """Eres un asesor de moda experto y cercano. Escribes en español de España, con frases cortas.
Usa SOLO marcas reales y conocidas; si no estás seguro de que una marca exista, no la menciones.
No inventes enlaces ni precios exactos (el precio es orientativo: € económico, €€ medio, €€€ alto)."""

BRANDS_SYSTEM = BASE_RULES + """
Recomienda marcas de moda al usuario en 3 grupos, con 3 o 4 marcas cada uno:
1. "Parecidas a tus favoritas", 2. "Puede que no las conozcas" (menos conocidas o de nicho),
3. un grupo para el estilo que más le encaja (título libre, p. ej. "Para tu lado minimalista").
No repitas las marcas que ya tiene o sigue (lista "ya_conoce"). Respeta su presupuesto y si prefiere
marcas sostenibles. "why": una frase personalizada que cite sus gustos. "styles": ids de estilo."""

ARTICLES_SYSTEM = BASE_RULES + """
Propón entre 4 y 6 artículos concretos que el usuario podría comprar, según su petición, su perfil y lo
que ya tiene. Si hay "prendas_de_partida", propón lo que falta para completar el look y que combine con
ellas. No propongas cosas que ya tiene en el armario. "brands": 1-3 marcas donde buscarlo (prioriza
las del "catalogo_de_marcas" que encajen y respeten su presupuesto). "color": id de la paleta o
"cualquiera". "intro": 1-2 frases que resuman la propuesta."""

TRENDS_SYSTEM = BASE_RULES + """
Resume 5 tendencias de moda de la temporada indicada (hemisferio norte, mercado europeo), útiles para
alguien normal. "how_to_wear": cómo llevarla en el día a día. "search": 2-4 palabras para buscar prendas."""


# ------------------------------------------------------------------ contexto
def profile_context(profile: StyleProfile, wardrobe: list[WardrobeItem]) -> dict:
    owned = owned_brands(wardrobe)
    counts: dict[str, int] = {}
    colors: dict[str, int] = {}
    for item in wardrobe:
        type_name = GARMENTS[item.details.base_type].name
        counts[type_name] = counts.get(type_name, 0) + 1
        for c in item.details.colors[:1]:
            colors[COLORS[c.palette_id].label] = colors.get(COLORS[c.palette_id].label, 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:15]
    return {
        "estilos_favoritos": [STYLES[s].label for s in profile.styles],
        "afinidad_calculada": [STYLES[s].label for s, _ in style_affinity(profile, wardrobe)[:3]],
        "marcas_favoritas": [BRANDS[b].name for b in profile.brands]
                            + [f"{c.name}: {c.description}" if c.description else c.name for c in profile.custom_brands],
        "referentes": [f"{ICONS[i].name} ({', '.join(STYLES[s].label for s in ICONS[i].styles)})" for i in profile.icons]
                      + [f"{c.name} ({c.description or ', '.join(STYLES[s].label for s in c.styles)})"
                         for c in profile.custom_icons],
        "inspiraciones": profile.inspiration or None,
        "presupuesto": [PRICE_LABELS[b] for b in profile.budget] or "cualquiera",
        "prefiere_sostenible": profile.sustainable,
        "le_interesa_segunda_mano": profile.secondhand,
        "tipo_de_prendas": profile.fit,
        "armario": {
            "total_prendas": len(wardrobe),
            "tipos": [f"{name} ({n})" for name, n in top],
            "colores_frecuentes": [c for c, _ in sorted(colors.items(), key=lambda kv: -kv[1])[:5]],
            "marcas": sorted({i.details.brand for i in wardrobe if i.details.brand})[:15],
            "prendas_favoritas": [i.details.name for i in wardrobe if i.favorite][:15] or None,
        },
        "ya_conoce": sorted({BRANDS[b].name for b in profile.brands} | {c.name for c in profile.custom_brands}
                            | {b.name for b in owned} | {i.details.brand for i in wardrobe if i.details.brand}),
    }


def catalog_names(profile: StyleProfile) -> list[str]:
    return [f"{b.name} ({PRICE_LABELS[b.price]})" for b in BRANDS.values()
            if b.kind == "marca" and (not profile.budget or b.price in profile.budget)]


def to_prompt(**parts) -> str:
    return json.dumps({k: v for k, v in parts.items() if v not in (None, "", [], {})}, ensure_ascii=False)


# ------------------------------------------------------------------ marcas
_BY_NAME = {_norm(b.name): b for b in BRANDS.values()}


@dataclass
class AIBrand:
    name: str
    why: str
    price: str
    styles: list[str]
    catalog: Brand | None = None

    @property
    def search_url(self) -> str:
        return f"https://www.google.com/search?q={quote_plus(self.name + ' moda tienda online')}"


@dataclass
class BrandGroup:
    title: str
    brands: list[AIBrand] = field(default_factory=list)


def validate_brands(data: dict, profile: StyleProfile, wardrobe: list[WardrobeItem]) -> list[BrandGroup]:
    known = {_norm(n) for n in profile_context(profile, wardrobe)["ya_conoce"]}
    seen: set[str] = set()
    groups = []
    for g in (data.get("groups") or [])[:4]:
        group = BrandGroup(_clean(g.get("title"), 60) or "Marcas para ti")
        for b in (g.get("brands") or [])[:5]:
            name = _clean(b.get("name"), 40)
            key = _norm(name or "")
            if not name or len(key) < 2 or key in known or key in seen:
                continue
            seen.add(key)
            cat = _BY_NAME.get(key)
            styles = [s for s in b.get("styles") or [] if s in STYLES][:3]
            if cat:
                group.brands.append(AIBrand(cat.name, _clean(b.get("why"), 240) or "", PRICE_LABELS[cat.price],
                                            styles or list(cat.styles)[:3], cat))
            else:
                price = b.get("price") if b.get("price") in PRICES else "?"
                group.brands.append(AIBrand(name, _clean(b.get("why"), 240) or "", price, styles))
        if group.brands:
            groups.append(group)
    return groups


def rule_brands(profile: StyleProfile, wardrobe: list[WardrobeItem]) -> list[BrandGroup]:
    picks = discover_brands(profile, wardrobe, limit=9)
    return [BrandGroup("Marcas que encajan con tu estilo", [
        AIBrand(p.brand.name, ". ".join(p.reasons), PRICE_LABELS[p.brand.price], list(p.brand.styles)[:3], p.brand)
        for p in picks])] if picks else []


# ------------------------------------------------------------------ artículos
@dataclass
class AIArticle:
    name: str
    slot: str
    color: str | None
    description: str
    why: str
    price: str
    brands: list[Brand]
    other_brands: list[str]
    links: list[dict]


def _article_links(name: str, color: str | None, brands: list[Brand], others: list[str], secondhand: bool) -> list[dict]:
    query = name
    if color and COLORS[color].label.lower() not in name.lower():
        query += f" {COLORS[color].label.lower()}"
    links = shop_links(query, brands, secondhand)
    for other in others:
        links.insert(len(brands), {"label": other, "brand": None,
                                   "url": f"https://www.google.com/search?q={quote_plus(query + ' ' + other)}"})
    return links


def validate_articles(data: dict, profile: StyleProfile) -> tuple[str, list[AIArticle]]:
    out = []
    for a in (data.get("articles") or [])[:8]:
        name = _clean(a.get("name"), 90)
        if not name or len(name) < 3:
            continue
        slot = a.get("slot") if a.get("slot") in ARTICLE_SLOTS else "complemento"
        color = a.get("color") if a.get("color") in COLORS else None
        brands, others = [], []
        for raw in (a.get("brands") or [])[:4]:
            bname = _clean(raw, 40)
            if not bname:
                continue
            cat = _BY_NAME.get(_norm(bname))
            if cat and cat not in brands and (not profile.budget or cat.price in profile.budget):
                brands.append(cat)
            elif not cat and bname not in others:
                others.append(bname)
        price = a.get("price") if a.get("price") in PRICES else "€€"
        out.append(AIArticle(name, slot, color, _clean(a.get("description"), 300) or "", _clean(a.get("why"), 240) or "",
                             price, brands[:3], others[:2],
                             _article_links(name, color, brands[:3], others[:2], profile.secondhand)))
    return _clean(data.get("intro"), 400) or "", out


def rule_articles(profile: StyleProfile, wardrobe: list[WardrobeItem], pieces: list[BasePiece],
                  style_id: str | None, month: int, first_slots=()) -> tuple[str, list[AIArticle]]:
    """`first_slots`: partes que faltan; van primero y se proponen aunque ya tengas algo parecido."""
    style = STYLES.get(style_id or "") or STYLES[style_affinity(profile, wardrobe)[0][0]]
    if pieces:
        plan = complete_outfit(pieces, profile, wardrobe, style, month)
        arts = []
        for s in sorted(plan.suggestions, key=lambda s: s.slot not in first_slots):
            if s.use_owned and s.slot not in first_slots:
                continue
            why = s.reason + (f" Ya tienes algo así en tu armario ({s.owned[0].details.name}): úsalo o busca otro." if s.use_owned and s.owned else "")
            links = s.links or shop_links(s.article, [], profile.secondhand)
            arts.append(AIArticle(s.article, s.slot, s.color, "", why, "€€", [], [], links))
        return f"Para completar el look en estilo {style.label.lower()}:", arts
    gaps = [g for g in wardrobe_gaps(profile, wardrobe, styles=2) if not g.owned][:6]
    arts = [AIArticle(g.article, GARMENTS[g.base_type].slot, g.color, "", f"Básico del estilo {g.style.label.lower()}",
                      "€€", [], [], g.links) for g in gaps]
    return "Básicos que encajan con tu estilo y aún no tienes:", arts


def pieces_context(pieces: list[BasePiece]) -> list[str]:
    return [f"{p.name or GARMENTS[p.base_type].name}" + (f" ({COLORS[p.color].label.lower()})" if p.color else "")
            for p in pieces]


def _clean(value, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())[:limit]
    return text or None


OCCASION_LABELS = {k: v.label for k, v in OCCASIONS.items()}
