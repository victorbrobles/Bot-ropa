"""Caso de uso: "¿Qué me pongo?" con TU armario (IA opcional, reglas siempre)."""

from __future__ import annotations

import logging
import time

from ..domain.recommender import OutfitPreferences
from ..domain.style_catalog import BRANDS, ICONS, STYLES
from ..domain.wardrobe_picker import (
    AI_SCHEMA, AI_SYSTEM, WardrobeOutfit, build_prompt, candidates, repeated_notice, rule_pick, validate_ai,
)
from ..domain.weather import Location
from ..ports.llm import LLMClient, LLMUnavailable
from ..ports.wardrobe import ProfileRepository, WardrobeRepository
from .ai_quota import STATS, AIQuota
from .recommend_outfit import OutingPlan, OutfitResult, RecommendOutfit

log = logging.getLogger(__name__)


class WardrobeOutfitService:
    def __init__(self, recommend: RecommendOutfit, wardrobe: WardrobeRepository, profiles: ProfileRepository,
                 llm: LLMClient | None, daily_limit: int = 40, clock=time.time, quota: AIQuota | None = None):
        self._recommend = recommend
        self._wardrobe = wardrobe
        self._profiles = profiles
        self._llm = llm
        self._quota = quota or AIQuota(daily_limit, clock)

    async def execute(self, owner: str, origin: Location, plan: OutingPlan, prefs: OutfitPreferences,
                      destination: Location | None = None, plan_text: str | None = None,
                      keep_ids: list[str] = (), avoid_ids: list[str] = (), mode: str | None = None,
                      ) -> tuple[OutfitResult, WardrobeOutfit | None]:
        """`mode`: None (normal), "nuevo" (otro look distinto: evita `avoid_ids` si puede) o "cambiar"
        (mantiene `keep_ids` y sustituye `avoid_ids`, que ya no se pueden usar)."""
        result = await self._recommend.execute(origin, plan, prefs, destination)
        wardrobe = self._wardrobe.list(owner)
        if not wardrobe:
            return result, None
        mine = {i.id: i for i in wardrobe}  # solo prendas del usuario
        keep = [mine[i] for i in dict.fromkeys(keep_ids) if i in mine] if mode == "cambiar" else []
        keep = list({i.details.slot: i for i in keep}.values())  # una por parte del cuerpo
        avoid = {i for i in avoid_ids if i in mine}
        banned = (avoid if mode == "cambiar" else set()) | {i.id for i in keep}
        soft = avoid if mode == "nuevo" else set()

        cands = candidates(result.outfit, wardrobe, prefs, result.overall, exclude=banned)
        fallback = rule_pick(result.outfit, cands, keep, soft)
        fallback.notice = repeated_notice(fallback, soft)
        if self._llm is None:
            return result, fallback
        if not self._quota.take(owner):
            fallback.notice = "Has usado todas las recomendaciones con IA de hoy: esta la han elegido las reglas."
            return result, fallback

        prompt, ids = build_prompt(result.outfit, cands, result.overall, prefs, plan_text,
                                   self._style(owner), plan.hours, keep, soft)
        try:
            answer = await self._llm.complete_json(AI_SYSTEM, prompt, AI_SCHEMA)
            STATS.record(answer)
            picked = validate_ai(answer.data, ids, result.outfit, fallback, answer.model, answer.cost_usd, keep)
            log.info("IA %s: %s tokens entrada, %s salida, %.5f $", answer.model,
                     answer.input_tokens, answer.output_tokens, answer.cost_usd)
            picked.notice = repeated_notice(picked, soft)
            return result, picked
        except (LLMUnavailable, ValueError) as exc:
            log.warning("IA no disponible, se usan las reglas: %s", exc)
            STATS.fallback(str(exc))
            fallback.notice = f"La IA no está disponible ({exc}). Esta selección la han hecho las reglas."
            return result, fallback

    def _style(self, owner: str) -> dict | None:
        p = self._profiles.get(owner)
        if p.empty:
            return None
        return {
            "estilos": [STYLES[s].label for s in p.styles],
            "referentes": [ICONS[i].name for i in p.icons] + [c.name for c in p.custom_icons],
            "marcas_favoritas": [BRANDS[b].name for b in p.brands] + [c.name for c in p.custom_brands],
        }
