"""Casos de uso: «me quedo con este outfit», valorarlo y aprender de las valoraciones."""

from __future__ import annotations

import time
import uuid

from ..domain.feedback import ChosenOutfit, Feedback, InvalidFeedback, Learning, clean_context, learn

ASK_AFTER_SECONDS = 2 * 3600  # se pregunta en la siguiente visita, no nada más elegirlo
FORGET_AFTER_SECONDS = 7 * 86400  # pasada una semana ya no se pregunta


class FeedbackService:
    def __init__(self, repo, wardrobe, clock=time.time):
        self._repo = repo
        self._wardrobe = wardrobe
        self._clock = clock

    def choose(self, owner: str, item_ids: list[str], context: dict) -> ChosenOutfit:
        mine = {i.id: i for i in self._wardrobe.list(owner)}
        ids = [i for i in dict.fromkeys(item_ids) if i in mine][:12]
        if not ids:
            raise InvalidFeedback("Ese outfit no tiene prendas de tu armario")
        ctx = clean_context(context)
        ctx["item_names"] = {i: mine[i].details.name for i in ids}  # la verdad la tiene el servidor
        # Solo cuenta el último elegido: los anteriores sin valorar se descartan.
        for old in self._repo.recent(owner, 10):
            if old.status == "pendiente":
                old.status = "descartado"
                self._repo.update(old)
        outfit = ChosenOutfit(uuid.uuid4().hex, owner, ids, ctx, self._clock())
        self._repo.add(outfit)
        return outfit

    def pending(self, owner: str) -> ChosenOutfit | None:
        now = self._clock()
        for o in self._repo.recent(owner, 5):
            if o.status == "pendiente":
                if ASK_AFTER_SECONDS <= now - o.chosen_at <= FORGET_AFTER_SECONDS:
                    return o
                return None
        return None

    def rate(self, owner: str, outfit_id: str, data: dict) -> ChosenOutfit:
        o = self._get(owner, outfit_id)
        o.feedback = Feedback.from_dict(data, o.item_ids)
        o.status = "valorado"
        self._repo.update(o)
        return o

    def dismiss(self, owner: str, outfit_id: str) -> None:
        o = self._get(owner, outfit_id)
        if o.status == "pendiente":
            o.status = "descartado"
            self._repo.update(o)

    def learning(self, owner: str) -> Learning:
        return learn(self._repo.recent(owner, 30))

    def _get(self, owner: str, outfit_id: str) -> ChosenOutfit:
        o = self._repo.get(owner, outfit_id)
        if o is None:
            raise KeyError(outfit_id)
        return o
