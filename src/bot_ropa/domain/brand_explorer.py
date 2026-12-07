"""Explorar marcas: muchas marcas y tiendas online, en el precio que elijas y sin repetir.

- Sin petición: marcas parecidas a las de tu armario y a tus favoritas.
- Con petición: lo que pidas con tus palabras («algo como Carhartt pero más barato»).
- `ya_recomendadas`: las que ya has visto; «Otras marcas» pide siempre nuevas.
- Las que están en nuestro catálogo llevan su web; las demás, una búsqueda (nunca una URL inventada).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote_plus

from .explore import StyleProfile, _norm, discover_brands, owned_brands
from .explore_ai import BASE_RULES, PRICES, _clean
from .explore_insights import similar_brands
from .style_catalog import BRANDS, PRICE_LABELS, STYLES, Brand
from .wardrobe import WardrobeItem

PRICE_NAMES = {1: "€ económico (prendas básicas por menos de ~30 €)", 2: "€€ precio medio (~30-100 €)",
               3: "€€€ alto o premium (más de ~100 €)"}
SHOP_KINDS = {"multimarca": "Tienda multimarca", "segunda_mano": "Segunda mano", "outlet": "Outlet",
              "lujo": "Lujo", "nicho": "Tienda de nicho"}
_BY_NAME = {_norm(b.name): b for b in BRANDS.values()}
_PRICE_OF = {v: k for k, v in PRICE_LABELS.items()}


def _entry(extra: dict) -> dict:
    props = {"name": {"type": "string"}, "why": {"type": "string"},
             "price": {"type": "string", "enum": PRICES}, **extra}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


BRAND_EXPLORE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["intro", "brands", "shops"],
    "properties": {
        "intro": {"type": "string"},
        "brands": {"type": "array", "items": _entry({
            "styles": {"type": "array", "items": {"type": "string", "enum": list(STYLES)}},
            "similar_to": {"type": "string", "description": "Marca suya a la que se parece, o vacío"},
        })},
        "shops": {"type": "array", "items": _entry({
            "kind": {"type": "string", "enum": list(SHOP_KINDS)},
        })},
    },
}

BRAND_EXPLORE_SYSTEM = BASE_RULES + """
Eres un experto en marcas de moda con un conocimiento muy amplio del mercado europeo y español.
Sé exhaustivo y variado:
- "brands": recomienda 12 marcas de ropa REALES que el usuario probablemente no conozca. Si hay "peticion",
  que encajen con ella; si no, que se parezcan a las marcas de su armario y a sus favoritas (di a cuál en
  "similar_to"). Mezcla marcas conocidas con otras de nicho, independientes, españolas y europeas; no te
  quedes solo en las más famosas.
- "shops": 6 tiendas online donde comprar ese tipo de ropa (multimarca como ASOS, Zalando o Farfetch, segunda
  mano, outlets o tiendas de nicho), adecuadas a su estilo y al precio buscado.
- PRECIO: respeta estrictamente "precio_buscado". Si busca precio económico, nada de marcas premium. Si es
  "cualquiera", mezcla precios, con mayoría de económicas y medias.
- No repitas NINGUNA de "ya_recomendadas" ni de "ya_conoce" (las que ya tiene o sigue).
- "why": una frase concreta y personal (qué prendas, qué estilo, por qué encaja con él).
- "styles": ids de estilo. "intro": una frase que resuma la selección.
Si no estás seguro de que una marca exista, no la incluyas."""


def explore_catalog(prices: list[int]) -> list[str]:
    """Marcas del catálogo en ese precio (pistas para la IA; puede proponer otras)."""
    return [f"{b.name} ({PRICE_LABELS[b.price]})" for b in BRANDS.values()
            if b.kind == "marca" and (not prices or b.price in prices)]


@dataclass
class Found:
    name: str
    why: str
    price: int | None
    styles: list[str]
    catalog: Brand | None = None
    similar_to: str = ""
    kind: str = "marca"  # marca | clave de SHOP_KINDS

    @property
    def url(self) -> str | None:
        return self.catalog.url if self.catalog else None

    @property
    def search_url(self) -> str:
        what = "tienda online ropa" if self.kind != "marca" else "moda tienda online"
        return f"https://www.google.com/search?q={quote_plus(f'{self.name} {what}')}"


def _known(profile: StyleProfile, wardrobe: list[WardrobeItem]) -> set[str]:
    return ({_norm(BRANDS[b].name) for b in profile.brands} | {_norm(c.name) for c in profile.custom_brands}
            | {_norm(b.name) for b in owned_brands(wardrobe)}
            | {_norm(i.details.brand) for i in wardrobe if i.details.brand})


def validate_explore(data: dict, profile: StyleProfile, wardrobe: list[WardrobeItem], prices: list[int],
                     exclude: list[str]) -> dict:
    known = _known(profile, wardrobe)
    seen = {_norm(x) for x in exclude}
    mine = {_norm(b.name): b.name for b in owned_brands(wardrobe)} | {_norm(BRANDS[b].name): BRANDS[b].name for b in profile.brands}
    mine |= {_norm(c.name): c.name for c in profile.custom_brands}
    mine |= {_norm(i.details.brand): i.details.brand for i in wardrobe if i.details.brand}

    def parse(raw: dict, shop: bool) -> Found | None:
        name = _clean(raw.get("name"), 40)
        key = _norm(name or "")
        if not name or len(key) < 2 or key in seen or (not shop and key in known):
            return None
        cat = _BY_NAME.get(key)
        price = cat.price if cat else _PRICE_OF.get(raw.get("price"))
        if prices and price is not None and price not in prices:
            return None  # fuera del precio que busca
        if shop and cat and cat.kind == "marca":
            return None
        seen.add(key)
        why = _clean(raw.get("why"), 260) or ""
        if shop:
            kind = raw.get("kind") if raw.get("kind") in SHOP_KINDS else (
                "segunda_mano" if cat and cat.kind == "segunda_mano" else "multimarca")
            return Found(cat.name if cat else name, why, price, [], cat, kind=kind)
        styles = [s for s in raw.get("styles") or [] if s in STYLES][:3] or (list(cat.styles)[:3] if cat else [])
        similar = mine.get(_norm(raw.get("similar_to") or ""), "")
        return Found(cat.name if cat else name, why, price, styles, cat if cat and cat.kind == "marca" else None, similar)

    brands = [f for f in (parse(b, False) for b in (data.get("brands") or [])[:20] if isinstance(b, dict)) if f]
    shops = [f for f in (parse(s, True) for s in (data.get("shops") or [])[:10] if isinstance(s, dict)) if f]
    return {"intro": _clean(data.get("intro"), 300) or "", "brands": brands[:14], "shops": shops[:8]}


def rule_explore(profile: StyleProfile, wardrobe: list[WardrobeItem], prices: list[int], exclude: list[str]) -> dict:
    """Sin IA: marcas del catálogo parecidas a las tuyas y tiendas, en ese precio y sin repetir."""
    seen = {_norm(x) for x in exclude}
    picks, has_reference = similar_brands(profile, wardrobe, limit=80)
    if not picks:
        picks = discover_brands(profile, wardrobe, limit=80)
    brands = []
    for p in picks:
        b = p.brand
        if _norm(b.name) in seen or (prices and b.price not in prices):
            continue
        similar = next((r.removeprefix("Parecida a ").split(",")[0] for r in p.reasons if r.startswith("Parecida a")), "")
        why = ". ".join(r for r in p.reasons if not r.startswith("Parecida a")) or ". ".join(p.reasons)
        brands.append(Found(b.name, why, b.price, list(b.styles)[:3], b, similar))
    shops = [Found(b.name, "", b.price, [], b, kind="segunda_mano" if b.kind == "segunda_mano" else "multimarca")
             for b in BRANDS.values() if b.kind != "marca" and _norm(b.name) not in seen
             and (not prices or b.price in prices)]
    intro = ("Marcas parecidas a las de tu armario y a tus favoritas." if has_reference
             else "Marcas que encajan con tu estilo.")
    return {"intro": intro, "brands": brands[:12], "shops": shops[:6]}
