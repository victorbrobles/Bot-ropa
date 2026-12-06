"""Datos de una prenda a partir del propio enlace de la tienda (sin descargar la página).

Muchas tiendas (ASOS, Zara, Mango…) bloquean las lecturas automáticas de su web, pero
sus enlaces ya dicen mucho: «/es/asos-design/camiseta-blanca-extragrande-con-estampado…/prd/209062042»
lleva la marca, el nombre del producto (tipo, color, corte) y la referencia.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from .wardrobe import ProductInfo

# Tienda -> marca (cuando la tienda vende solo su marca)
SHOP_BRANDS = {
    "zara.com": "Zara", "mango.com": "Mango", "pullandbear.com": "Pull&Bear", "bershka.com": "Bershka",
    "stradivarius.com": "Stradivarius", "massimodutti.com": "Massimo Dutti", "oysho.com": "Oysho",
    "lefties.com": "Lefties", "hm.com": "H&M", "www2.hm.com": "H&M", "shein.com": "SHEIN", "boohoo.com": "boohoo",
    "boohooman.com": "boohooMAN", "primark.com": "Primark", "uniqlo.com": "Uniqlo", "nike.com": "Nike",
    "adidas.es": "adidas", "adidas.com": "adidas", "springfield.com": "Springfield", "cortefiel.com": "Cortefiel",
    "desigual.com": "Desigual", "levi.com": "Levi's", "scalperscompany.com": "Scalpers", "ecoalf.com": "Ecoalf",
    "hollisterco.com": "Hollister", "abercrombie.com": "Abercrombie & Fitch", "cos.com": "COS",
    "arket.com": "Arket", "weekday.com": "Weekday", "stories.com": "& Other Stories", "newbalance.es": "New Balance",
    "ralphlauren.es": "Ralph Lauren", "tommy.com": "Tommy Hilfiger", "calvinklein.es": "Calvin Klein",
    "lacoste.com": "Lacoste", "thenorthface.es": "The North Face", "pepejeans.com": "Pepe Jeans",
    "elganso.com": "El Ganso", "silbonshop.com": "Silbon", "sfera.com": "Sfera", "kiabi.es": "Kiabi",
    "prettylittlething.com": "PrettyLittleThing", "nastygal.com": "Nasty Gal", "urbanoutfitters.com": "Urban Outfitters",
    "carhartt-wip.com": "Carhartt WIP", "dickies.com": "Dickies", "vans.es": "Vans", "converse.com": "Converse",
}
# Tiendas con muchas marcas: la marca va en el enlace
MULTIBRAND = ("asos.com", "zalando.es", "zalando.com", "elcorteingles.es", "aboutyou.es", "farfetch.com",
              "mytheresa.com", "endclothing.com", "footlocker.es", "jdsports.es", "privalia.com", "vinted.es")
# Palabras que no forman parte del nombre
NOISE = {"es", "en", "es_es", "es-es", "p", "prd", "product", "products", "producto", "productos", "item", "dp", "html",
         "shop", "tienda", "mujer", "hombre", "women", "men", "woman", "man", "ropa", "clothing", "detail", "pd"}
ACCENTS = {
    "grafico": "gráfico", "pequeno": "pequeño", "pequena": "pequeña", "diseno": "diseño", "nino": "niño",
    "nina": "niña", "munecos": "muñecos", "lena": "leña", "cuello-alto": "cuello alto", "algodon": "algodón", "basica": "básica", "basico": "básico",
    "poliester": "poliéster", "camiseton": "camisetón", "pantalon": "pantalón",
    "cinturon": "cinturón", "boton": "botón",
    "termico": "térmico", "termica": "térmica", "tecnico": "técnico",
    "tecnica": "técnica", "nautico": "náutico", "nauticos": "náuticos",
    "rustico": "rústico", "clasico": "clásico", "clasica": "clásica", "rapida": "rápida",
    "rapido": "rápido", "marron": "marrón",
    "elastico": "elástico", "elastica": "elástica",
}


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _match(host: str, domains) -> str | None:
    for d in domains:
        if host == d or host.endswith("." + d) or host.startswith(d.split(".")[0] + "."):
            return d
    return None


def _words(segment: str) -> list[str]:
    segment = unquote(segment).lower()
    segment = re.sub(r"\.(html?|php|aspx?)$", "", segment)
    return [w for w in re.split(r"[-_+\s]+", segment) if w]


def _title(words: list[str]) -> str:
    text = " ".join(ACCENTS.get(w, w) for w in words)
    return text[:1].upper() + text[1:]


def _brand_from_slug(slug: str) -> str:
    words = _words(slug)
    special = {"asos": "ASOS", "design": "DESIGN", "edition": "EDITION", "hm": "H&M"}
    return " ".join(special.get(w, w.capitalize()) for w in words)


def product_from_link(url: str) -> ProductInfo | None:
    """Nombre, marca y referencia que se deducen del enlace. None si el enlace no dice nada útil."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    host = _host(url)
    segments = [s for s in parsed.path.split("/") if s]

    reference = None
    for s in reversed(segments):
        if m := re.search(r"(?:^|[^a-z0-9])[a-z]?(\d{6,})(?:\.html?)?$", unquote(s).lower()):
            reference = m.group(1)
            break

    # El nombre: el tramo con más palabras de verdad (no ids ni secciones).
    best: list[str] = []
    for s in segments:
        # Fuera secciones y códigos («p04331410», «le222n01h»): una palabra con 2 o más cifras no es nombre.
        words = [w for w in _words(s) if w not in NOISE and len(re.findall(r"\d", w)) < 2]
        if len(words) > len(best):
            best = words
    if len(best) < 2:
        return None

    brand = None
    shop = _match(host, SHOP_BRANDS)
    if shop:
        brand = SHOP_BRANDS[shop]
    elif _match(host, MULTIBRAND) == "asos.com":
        # /es/<marca>/<nombre>/prd/<id>
        idx = next((i for i, s in enumerate(segments) if s.lower() in ("prd", "grp")), None)
        if idx is not None and idx >= 2:
            brand = _brand_from_slug(segments[idx - 2])
    if brand:
        # «… de asos design» al final del nombre sobra: ya es la marca.
        tail = [w.lower() for w in brand.replace("&", " ").split()]
        for cut in (["de", *tail], tail):
            if len(best) > len(cut) and best[-len(cut):] == cut:
                best = best[:-len(cut)]
                break
    name = _title(best)[:120]
    # El color suele ir en el nombre («camiseta blanca»): se usa como pista de color.
    return ProductInfo(url=url, name=name, brand=brand, reference=reference, color=name)
