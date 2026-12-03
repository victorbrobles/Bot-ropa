"""Límite diario de consultas con IA por usuario (compartido por todas las funciones)."""

from __future__ import annotations

import time
from collections import defaultdict


class AIQuota:
    def __init__(self, daily_limit: int = 40, clock=time.time):
        self.limit = daily_limit
        self._clock = clock
        self._usage: dict[tuple[str, int], int] = defaultdict(int)

    def take(self, owner: str) -> bool:
        day = int(self._clock() // 86400)
        if self._usage[(owner, day)] >= self.limit:
            return False
        self._usage[(owner, day)] += 1
        for old in [k for k in self._usage if k[1] < day]:
            del self._usage[old]
        return True


class AIStats:
    """Cuánto se usa la IA desde que arrancó el servidor (para el diagnóstico)."""

    def __init__(self):
        self.calls = 0
        self.cache_hits = 0
        self.fallbacks = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0
        self.last_error: str | None = None
        self.last_model: str | None = None

    def record(self, result) -> None:
        self.calls += 1
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens
        self.cost_usd += result.cost_usd
        self.last_model = result.model

    def fallback(self, reason: str) -> None:
        self.fallbacks += 1
        self.last_error = reason[:300]

    def as_dict(self) -> dict:
        return {"llamadas_a_la_ia": self.calls, "respuestas_de_cache": self.cache_hits,
                "veces_que_uso_reglas": self.fallbacks, "tokens_entrada": self.input_tokens,
                "tokens_salida": self.output_tokens, "coste_estimado_usd": round(self.cost_usd, 5),
                "ultimo_modelo": self.last_model, "ultimo_error": self.last_error}


STATS = AIStats()
