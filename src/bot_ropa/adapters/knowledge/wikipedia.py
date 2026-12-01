"""Búsqueda en Wikipedia (gratis): qué es una marca o quién es una persona.

Usa la API pública de Wikipedia (contenido CC BY-SA). Prueba en español y,
si no encuentra nada, en inglés. Solo acepta resultados cuyo título se
parezca al nombre buscado, para no confundir una marca con otra cosa.
"""

from __future__ import annotations

import logging
import unicodedata
from urllib.parse import quote

import httpx

from ...ports.knowledge import KnowledgeSummary

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "VestiaBot/0.1 (asistente de moda)"}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if c.isalnum() and not unicodedata.combining(c)).lower()


def matches(name: str, title: str) -> bool:
    from ...domain.enrichment import name_matches
    return name_matches(name, title.split("(")[0])


class WikipediaClient:
    def __init__(self, client: httpx.AsyncClient | None = None, langs: tuple[str, ...] = ("es", "en")):
        self._client = client or httpx.AsyncClient(timeout=8.0, headers=HEADERS, follow_redirects=True)
        self._langs = langs

    async def lookup(self, name: str, hint: str = "") -> KnowledgeSummary | None:
        for lang in self._langs:
            for query in ([f"{name} {hint}"] if hint else []) + [name]:
                try:
                    title = await self._search(lang, query, name)
                    if title:
                        summary = await self._summary(lang, title)
                        if summary:
                            return summary
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    log.info("Wikipedia (%s) no responde: %s", lang, exc)
                    break
        return None

    async def _search(self, lang: str, query: str, name: str) -> str | None:
        res = await self._client.get(f"https://{lang}.wikipedia.org/w/api.php", params={
            "action": "query", "list": "search", "srsearch": query, "srlimit": 5, "format": "json"})
        res.raise_for_status()
        for hit in res.json().get("query", {}).get("search", []):
            if matches(name, hit["title"]):
                return hit["title"]
        return None

    async def _summary(self, lang: str, title: str) -> KnowledgeSummary | None:
        res = await self._client.get(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}")
        if res.status_code != 200:
            return None
        data = res.json()
        if data.get("type") == "disambiguation" or not data.get("extract"):
            return None
        return KnowledgeSummary(
            title=data.get("title", title), description=data.get("description") or "",
            extract=data["extract"][:1500], url=data.get("content_urls", {}).get("desktop", {}).get("page", ""), lang=lang)

    async def entity(self, name: str) -> KnowledgeSummary | None:
        """Wikidata: fichas de muchas más personas y marcas que Wikipedia (con descripción corta)."""
        from ...domain.enrichment import name_variants
        for variant in name_variants(name):
            try:
                res = await self._client.get("https://www.wikidata.org/w/api.php", params={
                    "action": "wbsearchentities", "search": variant, "language": "es", "uselang": "es",
                    "type": "item", "limit": 7, "format": "json"})
                res.raise_for_status()
                hits = res.json().get("search", [])
            except (httpx.HTTPError, ValueError) as exc:
                log.info("Wikidata no responde: %s", exc)
                return None
            for hit in hits:
                label = hit.get("label") or ""
                aliases = [a for a in (hit.get("aliases") or []) if isinstance(a, str)]
                match = hit.get("match", {}).get("text", "")
                matched = next((t for t in [label, match, *aliases] if t
                                and any(matches(v, t) for v in name_variants(name))), None)
                description = hit.get("description") or ""
                if matched and description:
                    # Título = el nombre con el que ha coincidido (puede ser un alias como «byCalitos»).
                    extra = f" ({label})" if label and label != matched else ""
                    return KnowledgeSummary(matched, description, f"{matched}{extra}: {description}",
                                            f"https://www.wikidata.org/wiki/{hit['id']}", "wikidata")
        return None

    async def aclose(self):
        await self._client.aclose()
