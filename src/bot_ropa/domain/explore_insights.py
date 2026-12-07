"""«Explorar outfits»: tu estilo resumido, marcas a tu medida, completar un outfit y lo que te falta.

Todo sale de lo mismo: tu armario (con tus favoritas) y tus inspiraciones (estilos, marcas y referentes).
Por eso, en cuanto añades una prenda, marcas una favorita o una marca, cambian las recomendaciones.
La IA propone con un esquema fijo y se valida; sin IA hay una versión por reglas.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .catalog import SLOTS
from .explore import GARMENTS, StyleProfile, _norm, discover_brands, owned_brands, style_affinity
from .explore_ai import BASE_RULES, _clean
from .options import COLORS
from .style_catalog import BRANDS, STYLES
from .wardrobe import WardrobeItem

# ------------------------------------------------------------ grupos de prendas
GROUPS = {
    "arriba": ("Partes de arriba", "👕", ("parte_superior", "capa_intermedia", "abrigo", "pieza_unica")),
    "abajo": ("Partes de abajo", "👖", ("parte_inferior",)),
    "calzado": ("Calzado", "👟", ("calzado",)),
}


def group_of(slot: str) -> str | None:
    return next((g for g, (_, _, slots) in GROUPS.items() if slot in slots), None)


# ------------------------------------------------------------ datos del armario
def describe_item(item: WardrobeItem) -> dict:
    d = item.details
    return {k: v for k, v in {
        "nombre": d.name, "tipo": GARMENTS[d.base_type].name if d.base_type in GARMENTS else d.base_type,
        "marca": d.brand, "colores": [c.name for c in d.colors][:3] or None,
        "estilo": list(d.tags)[:4] or None, "favorita": item.favorite or None,
    }.items() if v}


def wardrobe_stats(profile: StyleProfile, wardrobe: list[WardrobeItem]) -> dict:
    """Lo que se puede contar del armario sin IA (se ve siempre, al instante)."""
    total = len(wardrobe)
    colors: Counter = Counter()
    for item in wardrobe:
        for c in item.details.colors[:1]:
            colors[c.palette_id] += 2 if item.favorite else 1  # las favoritas dicen más de tus gustos
    color_total = sum(colors.values()) or 1
    brands: Counter = Counter()
    names: dict[str, str] = {}
    for item in wardrobe:
        if item.details.brand:
            key = _norm(item.details.brand)
            names.setdefault(key, item.details.brand)
            brands[key] += 1
    groups = Counter(group_of(i.details.slot) or "otros" for i in wardrobe)
    affinity = style_affinity(profile, wardrobe)[:4]
    aff_total = sum(v for _, v in affinity) or 1
    return {
        "total": total,
        "favorites": sum(1 for i in wardrobe if i.favorite),
        "groups": [{"id": g, "label": label, "icon": icon, "count": groups.get(g, 0)}
                   for g, (label, icon, _) in GROUPS.items()],
        "colors": [{"id": c, "label": COLORS[c].label, "hex": COLORS[c].hex, "pct": round(100 * n / color_total)}
                   for c, n in colors.most_common(6) if c in COLORS],
        "brands": [{"name": names[k], "count": n} for k, n in brands.most_common(8)],
        "styles": [{"id": s, "label": STYLES[s].label, "emoji": STYLES[s].emoji, "pct": round(100 * v / aff_total)}
                   for s, v in affinity],
    }


def inspirations_context(profile: StyleProfile) -> dict:
    from .style_catalog import ICONS
    return {k: v for k, v in {
        "estilos_que_le_gustan": [STYLES[s].label for s in profile.styles],
        "marcas_favoritas": [BRANDS[b].name for b in profile.brands] + [c.name for c in profile.custom_brands],
        "referentes": [ICONS[i].name for i in profile.icons] + [c.name for c in profile.custom_icons],
        "inspiraciones": profile.inspiration or None,
    }.items() if v}


# ================================================================== Mi estilo
SUMMARY_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "summary", "styles", "signature", "colors_note", "brands_note", "tips"],
    "properties": {
        "title": {"type": "string", "description": "Nombre corto de su estilo, p. ej. 'Casual minimalista con toque urbano'"},
        "summary": {"type": "string"},
        "styles": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["style", "why"],
                                              "properties": {"style": {"type": "string", "enum": list(STYLES)},
                                                             "why": {"type": "string"}}}},
        "signature": {"type": "array", "items": {"type": "string"}, "description": "Prendas que le definen"},
        "colors_note": {"type": "string"},
        "brands_note": {"type": "string"},
        "tips": {"type": "array", "items": {"type": "string"}},
    },
}

SUMMARY_SYSTEM = BASE_RULES + """
Analiza el armario real del usuario (y, si las hay, sus inspiraciones) y describe su estilo como lo haría
un estilista que le conoce. Habla de tú. Basa todo en sus prendas: cita prendas concretas.
Las prendas con "favorita": true son las que más le gustan: pesan más.
- "title": nombre corto y con gracia para su estilo (máximo 6 palabras).
- "summary": 2-3 frases sobre cómo viste.
- "styles": 1-3 estilos principales (ids), de más a menos, con una frase que explique por qué.
- "signature": 2-4 prendas de su armario que mejor le definen (su nombre tal cual).
- "colors_note": una frase sobre su paleta de colores.
- "brands_note": una frase sobre sus marcas (o qué tipo de marcas encajan si no hay marcas).
- "tips": 2 consejos breves para sacar más partido a lo que ya tiene.
Si sus inspiraciones no encajan con lo que tiene, dilo con tacto."""


@dataclass
class StyleSummary:
    title: str
    summary: str
    styles: list[tuple[str, str]] = field(default_factory=list)  # (id, por qué)
    signature: list[str] = field(default_factory=list)
    colors_note: str = ""
    brands_note: str = ""
    tips: list[str] = field(default_factory=list)


def validate_summary(data: dict, wardrobe: list[WardrobeItem]) -> StyleSummary | None:
    title, summary = _clean(data.get("title"), 70), _clean(data.get("summary"), 600)
    if not title or not summary:
        return None
    styles, seen = [], set()
    for s in (data.get("styles") or [])[:3]:
        if isinstance(s, dict) and s.get("style") in STYLES and s["style"] not in seen:
            seen.add(s["style"])
            styles.append((s["style"], _clean(s.get("why"), 240) or ""))
    names = {_norm(i.details.name): i.details.name for i in wardrobe}
    signature = [names[_norm(n)] for n in (data.get("signature") or [])[:6] if isinstance(n, str) and _norm(n) in names][:4]
    return StyleSummary(title, summary, styles, signature, _clean(data.get("colors_note"), 240) or "",
                        _clean(data.get("brands_note"), 240) or "",
                        [t for t in (_clean(x, 200) for x in (data.get("tips") or [])[:3]) if t])


def rule_summary(profile: StyleProfile, wardrobe: list[WardrobeItem], stats: dict) -> StyleSummary:
    top = stats["styles"][:2]
    labels = [s["label"].lower() for s in top]
    title = " con toque ".join(labels).capitalize() if labels else "Tu estilo"
    colors = [c["label"].lower() for c in stats["colors"][:3]]
    favorites = [i.details.name for i in wardrobe if i.favorite][:4]
    signature = favorites or [i.details.name for i in wardrobe[:3]]
    brands = [b["name"] for b in stats["brands"][:3]]
    summary = (f"Con {stats['total']} prendas en tu armario, tu ropa apunta sobre todo a un estilo {labels[0]}"
               + (f", con un punto {labels[1]}" if len(labels) > 1 else "") + "."
               if labels else "Añade prendas a tu armario para descubrir tu estilo.")
    return StyleSummary(
        title, summary,
        [(s["id"], STYLES[s["id"]].description) for s in top],
        signature,
        f"Tus colores más repetidos: {', '.join(colors)}." if colors else "",
        f"Las marcas que más tienes: {', '.join(brands)}." if brands else "Aún no has indicado marcas en tus prendas.",
        ["Marca tus prendas favoritas para que te las propongamos más a menudo."] if not favorites else [],
    )


# ============================================================ Explorar marcas
BRAND_SEARCH_SYSTEM = BASE_RULES + """
El usuario describe qué tipo de marcas busca. Recomiéndale entre 5 y 8 marcas reales que encajen con lo
que pide y, en lo posible, con su perfil (estilo, presupuesto, armario). Prioriza marcas que probablemente
NO conozca (nicho, independientes, europeas, españolas) frente a las muy masivas, y no repitas las de
"ya_conoce". Devuelve un único grupo cuyo "title" resuma la búsqueda en pocas palabras.
"why": una frase concreta que explique por qué encaja con lo que ha pedido."""


def similar_brands(profile: StyleProfile, wardrobe: list[WardrobeItem], limit: int = 12):
    """Marcas parecidas a las que ya tienes en el armario y a tus favoritas (por reglas, al instante)."""
    picks = discover_brands(profile, wardrobe, limit=60)
    mine = owned_brands(wardrobe) + [BRANDS[b] for b in profile.brands]
    out = []
    for p in picks:
        similar = [m.name for m in mine if set(m.styles) & set(p.brand.styles) and abs(m.price - p.brand.price) <= 1]
        similar += [c.name for c in profile.custom_brands if set(c.styles) & set(p.brand.styles)]
        if similar:
            p.reasons = [f"Parecida a {', '.join(dict.fromkeys(similar[:2]))}"] + [r for r in p.reasons if not r.startswith("Si te gusta")]
            p.score += 1 + 0.3 * min(len(set(similar)), 3)
        out.append(p)
    out.sort(key=lambda p: -p.score)
    return out[:limit], bool(mine or profile.custom_brands)


# ============================================================ Completar outfit
COMPLETE_SYSTEM = BASE_RULES + """
El usuario ha elegido unas prendas de su armario ("prendas_elegidas", agrupadas en arriba / abajo /
calzado) y quiere saber qué le falta para completar el outfit. Propón entre 2 y 4 prendas GENÉRICAS
(tipo de prenda + color + detalle, p. ej. "Mocasines de piel marrón") que combinen con ellas:
primero la parte que falta ("falta"), y después, si suma, una capa o un complemento.
No propongas lo que ya ha elegido. "brands": 1-3 marcas o tiendas reales donde encontrarla (prioriza
sus marcas favoritas y las del "catalogo_de_marcas" que encajen con su presupuesto).
"why": por qué combina con lo elegido (colores, estilo). "intro": 1-2 frases sobre el outfit completo."""


def check_complete(items: list[WardrobeItem]) -> tuple[dict[str, list[WardrobeItem]], list[str]]:
    """Agrupa lo elegido (arriba / abajo / calzado). Hacen falta prendas de al menos dos grupos."""
    by_group: dict[str, list[WardrobeItem]] = {g: [] for g in GROUPS}
    for item in items:
        g = group_of(item.details.slot)
        if g:
            by_group[g].append(item)
    if any(i.details.slot == "pieza_unica" for i in by_group["arriba"]) and not by_group["abajo"]:
        by_group["abajo"] = [i for i in by_group["arriba"] if i.details.slot == "pieza_unica"]  # un vestido cubre las dos
    filled = [g for g, v in by_group.items() if v]
    missing = [g for g, v in by_group.items() if not v]
    if len(filled) < 2:
        raise ValueError("Elige prendas de al menos dos de las tres partes: arriba, abajo y calzado")
    return by_group, missing


# ============================================================ Lo que te falta
GAPS_SYSTEM = BASE_RULES + """
Examina TODAS las prendas del armario del usuario y propón entre 5 y 7 prendas GENÉRICAS que todavía NO
tiene y que le darían más variedad: que combinen con muchas de sus prendas (sobre todo con sus favoritas),
que cubran huecos (una parte del cuerpo, una ocasión, una estación o un color que falte) y que encajen con
su estilo y sus inspiraciones. Nada que ya tenga o muy parecido.
- "name": tipo de prenda + color + detalle, p. ej. "Sobrecamisa de pana verde oliva".
- "why": con qué prendas suyas concretas combinaría (cítalas) y qué hueco cubre.
- "description": cómo llevarla, en una frase.
- "brands": 1-3 marcas o tiendas reales donde buscarla, dentro de su presupuesto.
- "intro": 1-2 frases con el diagnóstico de su armario (qué tiene de sobra y qué le falta).
Ordénalas de más a menos útil."""


def slot_label(slot: str) -> str:
    return SLOTS.get(slot, "Complemento")
