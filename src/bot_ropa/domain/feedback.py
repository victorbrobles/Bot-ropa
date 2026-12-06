"""Outfits elegidos («me quedo con este») y su valoración.

Con las valoraciones la app aprende de cada usuario:
- Si suele pasar frío o calor → ajusta la temperatura con la que elige el abrigo.
- Qué prendas le funcionan y cuáles no → las favorece o las evita.
- Qué combinaciones le gustaron o no → se las cuenta a la IA.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

COMBINATIONS = {"encanta": "Me encantó", "bien": "Bien", "regular": "Regular", "mal": "No me convenció"}
THERMAL = {-2: "Mucho frío", -1: "Algo de frío", 0: "Perfecto", 1: "Algo de calor", 2: "Mucho calor"}
DEGREES_PER_STEP = 1.5  # «algo de frío» = vestir como si hiciera 1,5 °C menos
MAX_OFFSET = 4.0
HISTORY = 12  # valoraciones que se tienen en cuenta (las más recientes)


class InvalidFeedback(ValueError):
    pass


@dataclass(frozen=True)
class Feedback:
    rating: int  # 1-10
    combination: str  # clave de COMBINATIONS
    thermal: int  # -2 (mucho frío) .. 2 (mucho calor)
    disliked_items: tuple[str, ...] = ()
    comment: str | None = None

    @classmethod
    def from_dict(cls, data: Any, item_ids: list[str]) -> "Feedback":
        if not isinstance(data, dict):
            raise InvalidFeedback("Valoración no válida")
        try:
            rating = int(data.get("rating"))
            thermal = int(data.get("thermal"))
        except (TypeError, ValueError) as exc:
            raise InvalidFeedback("Pon una nota del 1 al 10 y dinos qué tal de temperatura") from exc
        if not 1 <= rating <= 10:
            raise InvalidFeedback("La nota va del 1 al 10")
        if thermal not in THERMAL:
            raise InvalidFeedback("Dinos qué tal de temperatura")
        combination = data.get("combination")
        if combination not in COMBINATIONS:
            raise InvalidFeedback("Dinos qué te pareció la combinación")
        disliked = tuple(i for i in dict.fromkeys(data.get("disliked_items") or []) if i in item_ids)
        comment = " ".join(str(data.get("comment") or "").split())[:300] or None
        return cls(rating, combination, thermal, disliked, comment)


@dataclass
class ChosenOutfit:
    id: str
    owner_id: str
    item_ids: list[str]
    context: dict  # tiempo, plan y nombres de las prendas en el momento de elegirlo
    chosen_at: float  # epoch
    status: str = "pendiente"  # pendiente | valorado | descartado
    feedback: Feedback | None = None

    def to_dict(self) -> dict:
        return {"id": self.id, "item_ids": self.item_ids, "context": self.context, "chosen_at": self.chosen_at,
                "status": self.status, "feedback": asdict(self.feedback) if self.feedback else None}


def clean_context(data: Any) -> dict:
    """Solo datos sencillos y acotados (los manda el navegador)."""
    if not isinstance(data, dict):
        return {}

    def num(v):
        return round(float(v), 1) if isinstance(v, (int, float)) and -60 < v < 60 else None

    def text(v, n=120):
        return " ".join(str(v).split())[:n] if v else None

    names = data.get("item_names") if isinstance(data.get("item_names"), dict) else {}
    return {
        "headline": text(data.get("headline"), 200),
        "condition": text(data.get("condition"), 40),
        "icon": text(data.get("icon"), 8),
        "min_feels": num(data.get("min_feels")),
        "max_feels": num(data.get("max_feels")),
        "place": text(data.get("place"), 80),
        "setting": text(data.get("setting"), 20),
        "occasion": text(data.get("occasion"), 20),
        "plan": text(data.get("plan"), 300),
        "item_names": {str(k)[:40]: text(v, 120) for k, v in list(names.items())[:12]},
    }


@dataclass
class Learning:
    """Lo aprendido de las valoraciones de un usuario."""
    thermal_offset: float = 0.0  # °C que se suman a la sensación térmica (negativo = suele pasar frío)
    affinity: dict[str, float] = field(default_factory=dict)  # prenda -> bonus (-3..+2)
    liked: list[list[str]] = field(default_factory=list)  # combinaciones (nombres) que le gustaron
    disliked: list[list[str]] = field(default_factory=list)
    disliked_items: list[str] = field(default_factory=list)  # nombres
    comments: list[str] = field(default_factory=list)
    count: int = 0

    @property
    def empty(self) -> bool:
        return self.count == 0

    @property
    def thermal_note(self) -> str | None:
        if self.thermal_offset <= -1:
            return "suele pasar frío"
        if self.thermal_offset >= 1:
            return "suele pasar calor"
        return None

    def for_ai(self) -> dict | None:
        if self.empty:
            return None
        return {
            "valoraciones": self.count,
            "temperatura": self.thermal_note or "suele ir bien de temperatura",
            "combinaciones_que_le_gustaron": self.liked[:4] or None,
            "combinaciones_que_no_le_gustaron": self.disliked[:4] or None,
            "prendas_que_no_le_convencen": self.disliked_items[:6] or None,
            "comentarios": self.comments[:4] or None,
        }


def learn(history: list[ChosenOutfit]) -> Learning:
    """Resume las últimas valoraciones (de más reciente a más antigua)."""
    rated = [o for o in history if o.status == "valorado" and o.feedback][:HISTORY]
    if not rated:
        return Learning()
    # Las recientes pesan más: los gustos y la sensibilidad al frío cambian con la estación.
    weights = [1 / (1 + 0.15 * i) for i in range(len(rated))]
    thermal = sum(w * o.feedback.thermal for w, o in zip(weights, rated)) / sum(weights)
    # Si pasa frío (thermal < 0), se viste como si hiciera más frío (offset negativo).
    offset = max(-MAX_OFFSET, min(MAX_OFFSET, thermal * DEGREES_PER_STEP))

    affinity: dict[str, float] = {}
    for w, o in zip(weights, rated):
        f = o.feedback
        delta = (f.rating - 6) / 2 + {"encanta": 1, "bien": 0.5, "regular": -0.5, "mal": -1.5}[f.combination]
        for item in o.item_ids:
            affinity[item] = affinity.get(item, 0) + w * delta * 0.5
        for item in f.disliked_items:
            affinity[item] = affinity.get(item, 0) - 2 * w
    affinity = {k: round(max(-3.0, min(2.0, v)), 2) for k, v in affinity.items()}

    def names(o: ChosenOutfit, ids=None) -> list[str]:
        table = o.context.get("item_names") or {}
        return [table[i] for i in (o.item_ids if ids is None else ids) if table.get(i)]

    learning = Learning(thermal_offset=round(offset, 1), affinity=affinity, count=len(rated))
    for o in rated:
        f = o.feedback
        if f.rating >= 8 and f.combination in ("encanta", "bien"):
            learning.liked.append(names(o))
        elif f.rating <= 4 or f.combination == "mal":
            learning.disliked.append(names(o))
        learning.disliked_items += [n for n in names(o, f.disliked_items) if n not in learning.disliked_items]
        if f.comment:
            learning.comments.append(f.comment)
    return learning
