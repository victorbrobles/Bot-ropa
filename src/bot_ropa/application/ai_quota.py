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
