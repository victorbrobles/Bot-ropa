"""Investigar lo que añade el usuario: qué es una marca o quién es una persona y su estilo.

1. Si está en nuestro catálogo, ya lo sabemos.
2. Si no, buscamos en Wikipedia (información real).
3. La IA clasifica esa información (estilos, precio, sostenible). Sin IA,
   se clasifica por palabras clave del texto de Wikipedia.
4. El usuario siempre puede corregir los estilos.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .style_catalog import BRANDS, ICONS, PRICE_LABELS, STYLES

PRICES = {"€": 1, "€€": 2, "€€€": 3}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if c.isalnum() and not unicodedata.combining(c)).lower()


@dataclass
class Enriched:
    kind: str  # brand | icon
    name: str
    found: bool  # ¿sabemos qué es?
    description: str = ""
    styles: list[str] = field(default_factory=list)
    price: int | None = None
    sustainable: bool = False
    source: str = "usuario"  # usuario | wikipedia | ia | wikipedia+ia | palabras_clave | catalogo
    catalog_id: str | None = None  # si en realidad está en nuestro catálogo
    wiki_url: str | None = None


def from_catalog(kind: str, name: str) -> Enriched | None:
    key = _norm(name)
    if kind == "brand":
        for b in BRANDS.values():
            if _norm(b.name) == key:
                return Enriched("brand", b.name, True, f"Marca de nuestro catálogo ({PRICE_LABELS[b.price]})",
                                list(b.styles), b.price, b.sustainable, "catalogo", b.id)
    else:
        for i in ICONS.values():
            if _norm(i.name) == key:
                return Enriched("icon", i.name, True, "Ya está en nuestra lista de referentes",
                                list(i.styles), source="catalogo", catalog_id=i.id)
    return None


# ------------------------------------------------------------- palabras clave
_STYLE_WORDS: list[tuple[str, str]] = [
    (r"streetwear|urban|urbana|skate|hip.?hop|rap|trap|sudaderas", "streetwear"),
    (r"deportiv|sportswear|athletic|atletism|running|futbol|baloncesto|tenis", "deportivo"),
    (r"outdoor|monta[nñ]|trekking|escalada|esqu[ií]|mountain", "gorpcore"),
    (r"lujo|luxury|alta costura|haute couture|maison", "elegante"),
    (r"clasic|classic|preppy|sastrer|tailor", "clasico"),
    (r"minimal", "minimalista"),
    (r"vintage|retro|segunda mano", "vintage"),
    (r"bohem|boho|hippie", "bohemio"),
    (r"rock|punk|metal", "rockero"),
    (r"workwear|ropa de trabajo|denim|vaquer|jeans", "workwear"),
    (r"romantic|femenin|flores|floral", "romantico"),
    (r"casual|basicos|b[aá]sicos|moda masculina|moda femenina|fast fashion|tienda online|retailer", "casual"),
]
_CHEAP = r"bajo coste|low.?cost|fast fashion|asequible|barat|descuento|online retailer|tienda online"
_EXPENSIVE = r"lujo|luxury|alta costura|haute couture|premium|exclusiv"
_GREEN = r"sostenib|sustainab|reciclad|recycled|org[aá]nic|ecol[oó]gic|b corp"


def keyword_classify(text: str) -> tuple[list[str], int | None, bool]:
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    styles = []
    for pattern, style in _STYLE_WORDS:
        if re.search(pattern, t) and style not in styles:
            styles.append(style)
    price = 3 if re.search(_EXPENSIVE, t) else 1 if re.search(_CHEAP, t) else None
    return styles[:3], price, bool(re.search(_GREEN, t))


# ------------------------------------------------------------------------ IA
def _obj(props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


ENRICH_SCHEMA = _obj({
    "known": {"type": "boolean"},
    "description": {"type": "string"},
    "styles": {"type": "array", "items": {"type": "string", "enum": list(STYLES)}},
    "price": {"type": "string", "enum": ["€", "€€", "€€€", "desconocido"]},
    "sustainable": {"type": "boolean"},
})

ENRICH_SYSTEM = """Eres un experto en moda. Te doy el nombre de una {what} y, si la hay, información de Wikipedia.
Describe en español, en una frase de menos de 25 palabras, {desc}. Clasifica su estilo con 1 a 3 ids de
estilo de la lista permitida{price}.
Si no la conoces y la información no basta para saber qué es, pon "known": false, una descripción vacía y
ningún estilo. No inventes datos. Estilos disponibles: {styles}."""


def enrich_prompt(kind: str) -> str:
    styles = ", ".join(f"{s.id} ({s.label})" for s in STYLES.values())
    if kind == "brand":
        return ENRICH_SYSTEM.format(what="marca de ropa", desc="qué es la marca y qué tipo de ropa vende",
                                    price=", su precio orientativo (€ económico, €€ medio, €€€ alto) y si es sostenible",
                                    styles=styles)
    return ENRICH_SYSTEM.format(what="persona (influencer, famoso…)", desc="quién es y cómo es su estilo de vestir",
                                price=". Para personas: price 'desconocido' y sustainable false", styles=styles)


def validate_enrichment(kind: str, name: str, data: dict, source: str, wiki_url: str | None) -> Enriched:
    styles = [s for s in dict.fromkeys(data.get("styles") or []) if s in STYLES][:3]
    description = " ".join(str(data.get("description") or "").split())[:300]
    known = bool(data.get("known")) and bool(description or styles)
    return Enriched(kind, name, known, description if known else "", styles if known else [],
                    PRICES.get(data.get("price")) if kind == "brand" and known else None,
                    bool(data.get("sustainable")) and kind == "brand" and known,
                    source if known else "usuario", wiki_url=wiki_url)
