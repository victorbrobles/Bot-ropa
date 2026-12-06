"""Identificar una prenda mirando sus fotos con IA (visión).

La IA ve la prenda y sus etiquetas (marca y composición) y rellena un esquema
fijo. Igual que en el resto de la app, la respuesta se valida: tipos del
catálogo, colores de la paleta, porcentajes coherentes. Si además hay enlace
del producto, la ficha de la tienda manda en marca, modelo, referencia y foto.
"""

from __future__ import annotations

from .catalog import CATALOG, LEVEL_LABELS
from .garment_analysis import Composition, FiberShare, colors_from_text, guess_base_type, thermal_levels
from .options import COLORS, OCCASIONS
from .wardrobe import FITS, PATTERNS, STYLE_TAGS, Identification, ProductInfo

PHOTO_ROLES = ("prenda", "etiqueta_marca", "etiqueta_composicion")
BASE_TYPES = {g.id: g for g in CATALOG}


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


VISION_SCHEMA = _obj({
    "is_garment": {"type": "boolean"},
    "base_type": {"type": "string", "enum": [g.id for g in CATALOG]},
    "name": {"type": "string"},
    "brand": _nullable({"type": "string"}),
    "colors": {"type": "array", "items": _obj({
        "name": {"type": "string"}, "palette_id": {"type": "string", "enum": list(COLORS)}})},
    "materials": {"type": "array", "items": _obj({
        "fiber": {"type": "string"}, "percent": _nullable({"type": "number"})})},
    "composition_read_from_label": {"type": "boolean"},
    "pattern": {"type": "string", "enum": list(PATTERNS)},
    "waterproof": {"type": "boolean"},
    "windproof": {"type": "boolean"},
    "levels": {"type": "array", "items": {"type": "integer", "enum": list(range(6))}},
    "occasions": {"type": "array", "items": {"type": "string", "enum": list(OCCASIONS)}},
    "tags": {"type": "array", "items": {"type": "string", "enum": list(STYLE_TAGS)}},
    "fit": {"type": "string", "enum": list(FITS)},
    "notes": _nullable({"type": "string"}),
})

_CATALOG_LINES = "\n".join(f"- {g.id}: {g.name}" for g in CATALOG)
_LEVEL_LINES = ", ".join(f"{k} = {v}" for k, v in LEVEL_LABELS.items())

VISION_SYSTEM = f"""Eres un experto en ropa. Identificas una prenda a partir de sus fotos para un armario digital.
Cada foto viene precedida de su papel: «prenda» (la prenda entera), «etiqueta_marca» o «etiqueta_composicion».

Reglas:
- base_type: el tipo más parecido de esta lista (fíjate en mangas, cuello, largo, tejido):
{_CATALOG_LINES}
- name: nombre corto en español, p. ej. «Camiseta oversize blanca con bordado».
- brand: SOLO si lees la marca en una etiqueta o un logo. Si no, null. No adivines.
- materials: copia la composición de la etiqueta de lavado si se lee (traduce las fibras al español:
  cotton = algodón, polyester = poliéster, elastane = elastano…). Si hay varios idiomas, una sola vez.
  composition_read_from_label = true solo si la has leído en la etiqueta. Si no hay etiqueta legible,
  estima el material por el aspecto con percent = null y composition_read_from_label = false.
- colors: del más al menos predominante, con el id de paleta más cercano y un nombre en español.
- levels: con qué tiempo es cómoda ({_LEVEL_LINES}), según tipo, grosor y material.
- waterproof/windproof: solo si lo es de verdad.
- is_garment = false si en las fotos no hay ninguna prenda o accesorio de ropa.
- notes: forro, relleno u otros detalles útiles de la etiqueta; si no hay, null."""


def vision_prompt(roles: list[str], product_url: str | None, description: str | None) -> str:
    lines = ["Identifica esta prenda. Fotos: " + ", ".join(roles) + "."]
    if description:
        lines.append(f"El usuario dice: {description}")
    if product_url:
        lines.append(f"(Hay un enlace del producto; ya leemos su ficha aparte: {product_url})")
    return "\n".join(lines)


def identification_from_vision(data: dict, product: ProductInfo | None, product_error: str | None,
                               product_url: str | None, product_source: str = "web") -> Identification:
    """Convierte la respuesta de la IA (y la ficha de la tienda, si hay) en un borrador validado."""
    if not data.get("is_garment", True):
        return Identification("desconocida", {"base_type": None, "product_url": product_url},
                              "No hemos visto ninguna prenda en las fotos. Prueba con otra foto con buena luz.",
                              {}, ("tipo", "marca", "composicion", "colores"))
    prov: dict[str, str] = {}
    base_type = data.get("base_type") if data.get("base_type") in BASE_TYPES else None
    if product and (from_name := guess_base_type(product.name)):
        base_type, prov["base_type"] = from_name, product_source
    elif base_type:
        prov["base_type"] = "ia"

    draft: dict = {"product_url": product.url if product else product_url,
                   "image_url": product.image_url if product else None, "base_type": base_type}
    if product and product.brand:
        draft["brand"], prov["brand"] = product.brand, product_source
    elif (brand := " ".join(str(data.get("brand") or "").split())[:80]):
        draft["brand"], prov["brand"] = brand, "etiqueta"
    if product and product.name:
        draft["model"], prov["model"] = product.name, product_source
    if product and product.reference:
        draft["reference"], prov["reference"] = product.reference, product_source

    # Composición: validada para que, si dice leerla de la etiqueta, sume 100 %.
    shares = []
    for m in data.get("materials") or []:
        fiber = " ".join(str(m.get("fiber") or "").split()).lower()[:40]
        pct = m.get("percent")
        pct = float(pct) if isinstance(pct, (int, float)) and 0 < pct <= 100 else None
        if fiber:
            shares.append((fiber, pct))
    total = sum(p for _, p in shares if p)
    complete = bool(shares) and all(p for _, p in shares) and abs(total - 100) <= 1
    draft["materials"] = [{"fiber": f, "percent": p if complete else None} for f, p in shares[:6]]
    if shares:
        prov["materials"] = "etiqueta" if complete and data.get("composition_read_from_label") else "ia"
    if not complete and product and product.material:
        from .garment_analysis import parse_composition
        web = parse_composition(product.material)
        if web.complete:
            draft["materials"] = [{"fiber": s.fiber, "percent": s.percent} for s in web.main]
            prov["materials"], complete = product_source, True

    colors = []
    for c in data.get("colors") or []:
        if c.get("palette_id") in COLORS and c["palette_id"] not in [x["palette_id"] for x in colors]:
            name = " ".join(str(c.get("name") or "").split())[:40] or COLORS[c["palette_id"]].label.lower()
            colors.append({"name": name.lower(), "palette_id": c["palette_id"], "hex": COLORS[c["palette_id"]].hex})
    if not colors and product and (ids := colors_from_text(product.color)):
        colors = [{"name": COLORS[i].label.lower(), "palette_id": i, "hex": COLORS[i].hex} for i in ids[:3]]
        prov["colors"] = product_source
    elif colors:
        prov["colors"] = "ia"
    draft["colors"] = colors[:4]

    for key in ("pattern", "fit"):
        if data.get(key):
            draft[key] = data[key]
    draft["waterproof"] = bool(data.get("waterproof"))
    draft["windproof"] = bool(data.get("windproof"))
    draft["occasions"] = [o for o in data.get("occasions") or [] if o in OCCASIONS]
    draft["tags"] = [t for t in data.get("tags") or [] if t in STYLE_TAGS]
    levels = sorted({int(x) for x in data.get("levels") or [] if isinstance(x, int) and 0 <= x <= 5})
    if base_type:
        comp = Composition([FiberShare(m["fiber"], m["percent"]) for m in draft["materials"] if m["percent"]])
        draft["levels"] = levels or thermal_levels(base_type, comp)
    draft["notes"] = (" ".join(str(data.get("notes") or "").split())[:300] or None)
    draft["name"] = (product.name if product and product.name else
                     " ".join(str(data.get("name") or "").split())[:80] or (BASE_TYPES[base_type].name if base_type else None))

    unconfirmed = [k for k, ok in (("tipo", base_type), ("marca", "brand" in prov), ("modelo", "model" in prov),
                                   ("composicion", complete), ("colores", colors)) if not ok]
    status = "identificada" if base_type and "brand" in prov and complete else "parcial" if base_type else "desconocida"
    parts = []
    if product_error:
        parts.append(product_error)
    if prov.get("materials") == "etiqueta":
        parts.append("Composición leída en la etiqueta: " + ", ".join(f"{m['percent']:g} % {m['fiber']}" for m in draft["materials"]) + ".")
    elif "composicion" in unconfirmed:
        parts.append("No hemos podido leer la composición: una foto nítida de la etiqueta de lavado ayuda mucho.")
    if prov.get("brand") == "etiqueta":
        parts.append(f"Marca leída en la etiqueta o el logo: {draft['brand']}.")
    return Identification(status, draft, " ".join(parts) or "Hemos identificado la prenda con IA a partir de tus fotos.",
                          prov, tuple(unconfirmed), (product.url,) if product and product_source == "web" else ())
