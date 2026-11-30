"""Caso de uso: "¿Qué me pongo?" con TU armario (IA opcional, reglas siempre)."""

from __future__ import annotations

import logging
import time
from collections import defaultdict

from ..domain.recommender import OutfitPreferences
from ..domain.style_catalog import BRANDS, ICONS, STYLES
from ..domain.wardrobe_picker import WardrobeOutfit, build_prompt, candidates, rule_pick, validate_ai, AI_SCHEMA, AI_SYSTEM
from ..domain.weather import Location
from ..ports.llm import LLMClient, LLMUnavailable
from ..ports.wardrobe import ProfileRepository, WardrobeRepository
from .recommend_outfit import OutingPlan, OutfitResult, RecommendOutfit

log = logging.getLogger(__name__)


class WardrobeOutfitService:
    def __init__(self, recommend: RecommendOutfit, wardrobe: WardrobeRepository, profiles: ProfileRepository,
                 llm: LLMClient | None, daily_limit: int = 40, clock=time.time):
        self._recommend = recommend
        self._wardrobe = wardrobe
        self._profiles = profiles
        self._llm = llm
        self._limit = daily_limit
        self._clock = clock
        self._usage: dict[tuple[str, int], int] = defaultdict(int)

    async def execute(self, owner: str, origin: Location, plan: OutingPlan, prefs: OutfitPreferences,
                      destination: Location | None = None, plan_text: str | None = None
                      ) -> tuple[OutfitResult, WardrobeOutfit | None]:
        result = await self._recommend.execute(origin, plan, prefs, destination)
        wardrobe = self._wardrobe.list(owner)
        if not wardrobe:
            return result, None
        cands = candidates(result.outfit, wardrobe, prefs, result.overall)
        fallback = rule_pick(result.outfit, cands)
        if self._llm is None:
            return result, fallback
        if not self._take_quota(owner):
            fallback.notice = "Has usado todas las recomendaciones con IA de hoy: esta la han elegido las reglas."
            return result, fallback

        prompt, ids = build_prompt(result.outfit, cands, result.overall, prefs, plan_text,
                                   self._style(owner), plan.hours)
        try:
            answer = await self._llm.complete_json(AI_SYSTEM, prompt, AI_SCHEMA)
            picked = validate_ai(answer.data, ids, result.outfit, fallback, answer.model, answer.cost_usd)
            log.info("IA %s: %s tokens entrada, %s salida, %.5f $", answer.model,
                     answer.input_tokens, answer.output_tokens, answer.cost_usd)
            return result, picked
        except (LLMUnavailable, ValueError) as exc:
            log.warning("IA no disponible, se usan las reglas: %s", exc)
            fallback.notice = f"La IA no está disponible ({exc}). Esta selección la han hecho las reglas."
            return result, fallback

    def _take_quota(self, owner: str) -> bool:
        day = int(self._clock() // 86400)
        if self._usage[(owner, day)] >= self._limit:
            return False
        self._usage[(owner, day)] += 1
        for old in [k for k in self._usage if k[1] < day]:
            del self._usage[old]
        return True

    def _style(self, owner: str) -> dict | None:
        p = self._profiles.get(owner)
        if p.empty:
            return None
        return {
            "estilos": [STYLES[s].label for s in p.styles],
            "referentes": [ICONS[i].name for i in p.icons] + [c.name for c in p.custom_icons],
            "marcas_favoritas": [BRANDS[b].name for b in p.brands] + list(p.custom_brands),
        }
