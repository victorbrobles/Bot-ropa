"""Puerto de IA: un modelo de lenguaje que devuelve JSON con un esquema fijo.

Hay tres implementaciones intercambiables (LLM_PROVIDER en .env):
- ollama:    modelos abiertos en tu propio ordenador (gratis, para desarrollo)
- anthropic: Claude por API (producción, de pago por uso)
- none:      sin IA; la app usa solo las reglas
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class LLMUnavailable(RuntimeError):
    """La IA no está disponible o no ha dado una respuesta válida: hay que usar las reglas."""


@dataclass(frozen=True)
class LLMResult:
    data: dict
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0  # 0 en modelos locales


class LLMClient(Protocol):
    name: str

    async def complete_json(self, system: str, user: str, schema: dict,
                            images: list[tuple[bytes, str]] | None = None) -> LLMResult: ...
