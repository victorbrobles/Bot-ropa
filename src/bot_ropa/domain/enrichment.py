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
from .wardrobe import ProductInfo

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


# ------------------------------------------------------------- pruebas reales
_FASHION = re.compile(r"\b(ropa|moda|prendas?|coleccion|collection|clothing|apparel|fashion|wear|streetwear|"
                      r"camisetas?|t-?shirts?|sudaderas?|hoodies?|zapatillas|sneakers|calzado|footwear|denim|"
                      r"vaqueros|vestidos|textil|tienda|shop|store|marca)\b")
_PERSON = re.compile(r"\b(naci[oó]|nacida|nacido|born|influencer|instagramer|youtuber|tiktoker|streamer|twitcher|"
                     r"creador(a)? de contenido|content creator|personalidad de internet|internet personality|"
                     r"modelo|model|cantante|singer|rapero|rapper|musico|musician|actor|actriz|actress|presentador|"
                     r"presentadora|empresaria|empresario|disenador|disenadora|designer|bloguera|blogger|celebrity|"
                     r"personalidad|deportista|futbolista|it girl|socialite|estilista|stylist)\b")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def name_matches(name: str, title: str) -> bool:
    """¿Este título es de lo que buscamos? Exige el nombre completo, no una palabra suelta.

    «Nude Project» NO casa con «HIZAKI Grace Project»; «Zara» NO casa con «Zaragoza»;
    «Boohooman» sí casa con «boohooMAN | Ropa de hombre»."""
    words = [_norm(w) for w in re.split(r"[\s|·\-–—:,()]+", title or "") if _norm(w)]
    joined = "".join(words)
    target = _norm(name)
    if not target:
        return False
    if target in {joined, *words}:
        return True
    tokens = [_norm(w) for w in name.split() if _norm(w)]
    if len(tokens) > 1 and all(t in words for t in tokens):
        return True
    # «nudeproject» dentro de «Nude Project Official Store» (palabras seguidas)
    for i in range(len(words)):
        acc = ""
        for w in words[i:i + 4]:
            acc += w
            if acc == target:
                return True
    return False


def site_candidates(name: str) -> list[str]:
    """Webs oficiales probables: nudeproject.com, nude-project.com, nudeproject.es…"""
    words = [_norm(w) for w in name.split() if _norm(w)]
    slugs = list(dict.fromkeys(["".join(words), "-".join(words)]))
    return [f"https://{slug}.{tld}" for tld in ("com", "es") for slug in slugs if len(slug) >= 3][:4]


def site_is_relevant(name: str, info: ProductInfo, check_name: bool = True) -> bool:
    text = _plain(" ".join(filter(None, [info.name, info.description, (info.page_text or "")[:20000]])))
    if check_name and not (name_matches(name, info.name or "") or name_matches(name, info.description or "")):
        return False
    return bool(_FASHION.search(text))


def wiki_is_relevant(kind: str, name: str, title: str, text: str) -> bool:
    if not name_matches(name, title):
        return False
    return bool((_FASHION if kind == "brand" else _PERSON).search(_plain(text)))


@dataclass
class Evidence:
    text: str
    summary: str  # frase corta para enseñar al usuario
    source: str  # web | wikipedia
    url: str | None


def name_variants(name: str) -> list[str]:
    """Variantes para buscar nombres de usuario: «byCalitos» -> «by Calitos», «Calitos»."""
    base = " ".join(name.replace("@", " ").replace("_", " ").replace(".", " ").split())
    spaced = re.sub(r"(?<=[a-záéíóúñ])(?=[A-ZÁÉÍÓÚÑ])", " ", base)  # camelCase -> camel Case
    out = [name.strip(), base, spaced]
    words = spaced.split()
    if len(words) > 1 and words[0].lower() in ("by", "the", "its", "soy", "im", "iam", "official", "real"):
        out.append(" ".join(words[1:]))
    return [v for v in dict.fromkeys(out) if len(v) >= 2]


def person_page_is_relevant(name: str, info: ProductInfo) -> bool:
    """Una web, canal o perfil pegado por el usuario: que hable de esa persona."""
    text = " ".join(filter(None, [info.name, info.description, (info.page_text or "")[:5000]]))
    return any(_norm(v) and _norm(v) in _norm(text) for v in name_variants(name))
