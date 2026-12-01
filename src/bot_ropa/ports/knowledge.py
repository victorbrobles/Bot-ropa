"""Puerto de conocimiento: información real sobre marcas y personas (p. ej. Wikipedia)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class KnowledgeSummary:
    title: str
    description: str  # descripción corta ("Empresa británica de moda")
    extract: str  # primer párrafo
    url: str
    lang: str


class KnowledgeSource(Protocol):
    async def lookup(self, name: str, hint: str = "") -> KnowledgeSummary | None: ...
    async def entity(self, name: str) -> KnowledgeSummary | None: ...
