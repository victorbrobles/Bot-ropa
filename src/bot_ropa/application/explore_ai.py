"""Casos de uso de "Explorar con IA" (con caché, límite diario y vuelta a reglas)."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from urllib.parse import quote_plus
from datetime import datetime, timezone

from dataclasses import asdict

from ..domain.enrichment import (
    ENRICH_SCHEMA, Enriched, Evidence, _norm, enrich_prompt, from_catalog, keyword_classify, name_variants,
    person_page_is_relevant, site_candidates, site_is_relevant, validate_enrichment, wiki_is_relevant,
)
from ..domain.explore import GARMENTS, BasePiece, InvalidProfile
from ..domain.explore_insights import (
    COMPLETE_SYSTEM, GAPS_SYSTEM, GROUPS, SUMMARY_SCHEMA, SUMMARY_SYSTEM, check_complete,
    describe_item, inspirations_context, rule_summary, validate_summary, wardrobe_stats,
)
from ..domain.brand_explorer import (
    BRAND_EXPLORE_SCHEMA, BRAND_EXPLORE_SYSTEM, PRICE_NAMES, explore_catalog, rule_explore, validate_explore,
)
from ..domain.style_catalog import PRICE_LABELS
from ..domain.explore_ai import (
    ARTICLES_SCHEMA, ARTICLES_SYSTEM, BRANDS_SCHEMA, BRANDS_SYSTEM, TRENDS_SCHEMA, TRENDS_SYSTEM, AIArticle,
    BrandGroup, catalog_names, pieces_context, profile_context, rule_articles, rule_brands, to_prompt,
    validate_articles, validate_brands,
)
from ..domain.options import COLORS
from ..domain.style_catalog import SEASONS, STYLES
from ..ports.knowledge import KnowledgeSource
from ..ports.llm import LLMClient, LLMUnavailable
from ..ports.wardrobe import Cache, ProductPageError, ProductPageReader, ProfileRepository, WardrobeRepository
from .ai_quota import STATS, AIQuota

log = logging.getLogger(__name__)
HOURS = 3600
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre"]


@dataclass
class AIAnswer:
    source: str  # ia | reglas | cache
    model: str | None
    notice: str | None = None
    payload: dict = field(default_factory=dict)


def stats_for_ai(stats: dict) -> dict:
    return {"prendas": stats["total"], "favoritas": stats["favorites"],
            "colores": [f"{c['label']} ({c['pct']}%)" for c in stats["colors"]],
            "marcas": [f"{b['name']} ({b['count']})" for b in stats["brands"]],
            "estilos_calculados": [s["label"] for s in stats["styles"]]}


class ExploreAIService:
    def __init__(self, llm: LLMClient | None, profiles: ProfileRepository, wardrobe: WardrobeRepository,
                 cache: Cache, quota: AIQuota, clock=time.time, knowledge: KnowledgeSource | None = None,
                 site_reader: ProductPageReader | None = None, smart_llm: LLMClient | None = None):
        self._llm = llm
        self._smart = smart_llm or llm
        self._knowledge = knowledge
        self._sites = site_reader
        self._profiles = profiles
        self._wardrobe = wardrobe
        self._cache = cache
        self._quota = quota
        self._clock = clock

    @property
    def status(self) -> dict:
        return {"enabled": self._llm is not None, "provider": getattr(self._llm, "name", None),
                "model": getattr(self._llm, "model", None)}

    def _month(self) -> int:
        return datetime.fromtimestamp(self._clock(), timezone.utc).month

    async def _ask(self, owner: str, cache_key: str, max_age: float, refresh: bool,
                   system: str, prompt: str, schema: dict, llm: LLMClient | None = None):
        """Devuelve (datos, origen, modelo, aviso). Datos None => usar reglas."""
        key = f"{cache_key}:{hashlib.sha256(prompt.encode()).hexdigest()[:16]}"
        if not refresh and (hit := self._cache.get(key, max_age)):
            STATS.cache_hits += 1
            return hit["data"], "cache", hit["model"], None
        llm = llm or self._llm
        if llm is None:
            return None, "reglas", None, None
        if not self._quota.take(owner):
            return None, "reglas", None, "Has usado todas las consultas con IA de hoy: te mostramos recomendaciones por reglas."
        try:
            answer = await llm.complete_json(system, prompt, schema)
        except LLMUnavailable as exc:
            log.warning("IA no disponible: %s", exc)
            STATS.fallback(str(exc))
            return None, "reglas", None, f"La IA no está disponible ({exc}). Te mostramos recomendaciones por reglas."
        STATS.record(answer)
        log.info("IA %s: %s+%s tokens, %.5f $", answer.model, answer.input_tokens, answer.output_tokens, answer.cost_usd)
        self._cache.set(key, {"data": answer.data, "model": answer.model})
        return answer.data, "ia", answer.model, None

    # ---------------------------------------------------------------- marcas
    async def brands(self, owner: str, refresh: bool = False) -> AIAnswer:
        profile, wardrobe = self._profiles.get(owner), self._wardrobe.list(owner)
        ctx = profile_context(profile, wardrobe)
        prompt = to_prompt(perfil=ctx, catalogo_de_marcas=catalog_names(profile))
        data, source, model, notice = await self._ask(owner, f"brands:{owner}", 24 * HOURS, refresh,
                                                      BRANDS_SYSTEM, prompt, BRANDS_SCHEMA)
        groups: list[BrandGroup] = validate_brands(data, profile, wardrobe) if data else []
        if not groups:
            if data is not None:
                notice = "La IA no ha devuelto marcas válidas. Te mostramos recomendaciones por reglas."
            groups, source, model = rule_brands(profile, wardrobe), "reglas", None
        return AIAnswer(source, model, notice, {"groups": groups})

    # ------------------------------------------------------------- artículos
    async def articles(self, owner: str, query: str | None, pieces: list[dict] | None = None,
                       style_id: str | None = None, refresh: bool = False) -> AIAnswer:
        profile, wardrobe = self._profiles.get(owner), self._wardrobe.list(owner)
        base = self._pieces(pieces or [], wardrobe)
        query = " ".join((query or "").split())[:300] or None
        if not query and not base:
            raise InvalidProfile("Escribe qué buscas o elige alguna prenda para completar")
        style = STYLES.get(style_id or "")
        month = self._month()
        prompt = to_prompt(
            peticion=query, prendas_de_partida=pieces_context(base),
            estilo_pedido=style.label if style else None,
            temporada=f"{SEASONS[month][0]} ({MONTHS[month - 1]})",
            perfil=profile_context(profile, wardrobe), catalogo_de_marcas=catalog_names(profile),
        )
        data, source, model, notice = await self._ask(owner, f"articles:{owner}", 12 * HOURS, refresh,
                                                      ARTICLES_SYSTEM, prompt, ARTICLES_SCHEMA)
        intro, arts = validate_articles(data, profile) if data else ("", [])
        if not arts:
            if data is not None:
                notice = "La IA no ha devuelto artículos válidos. Te mostramos ideas por reglas."
            intro, arts = rule_articles(profile, wardrobe, base, style_id, month)
            source, model = "reglas", None
        return AIAnswer(source, model, notice, {"intro": intro, "articles": arts})

    def _pieces(self, pieces: list[dict], wardrobe) -> list[BasePiece]:
        by_id = {i.id: i for i in wardrobe}
        out = []
        for p in pieces[:6]:
            if p.get("item_id") in by_id:
                d = by_id[p["item_id"]].details
                out.append(BasePiece(d.base_type, d.colors[0].palette_id if d.colors else None, p["item_id"], d.name))
            elif p.get("base_type") in GARMENTS:
                out.append(BasePiece(p["base_type"], p.get("color") if p.get("color") in COLORS else None))
        return out

    # ------------------------------------------------------------- Mi estilo
    async def summary(self, owner: str, refresh: bool = False) -> AIAnswer:
        """Tu estilo resumido a partir de tu armario. Cambia en cuanto cambia el armario (va en la clave)."""
        profile, wardrobe = self._profiles.get(owner), self._wardrobe.list(owner)
        stats = wardrobe_stats(profile, wardrobe)
        if not wardrobe:
            return AIAnswer("reglas", None, None, {"stats": stats, "summary": None})
        prompt = to_prompt(armario=[describe_item(i) for i in wardrobe[:80]], resumen=stats_for_ai(stats),
                           inspiraciones=inspirations_context(profile))
        data, source, model, notice = await self._ask(owner, f"summary:{owner}", 30 * 24 * HOURS, refresh,
                                                      SUMMARY_SYSTEM, prompt, SUMMARY_SCHEMA)
        result = validate_summary(data, wardrobe) if data else None
        if result is None:
            if data is not None:
                notice = "La IA no ha devuelto un resumen válido. Te mostramos uno por reglas."
            result, source, model = rule_summary(profile, wardrobe, stats), "reglas", None
        return AIAnswer(source, model, notice, {"stats": stats, "summary": result})

    # ---------------------------------------------------------- explorar marcas
    async def explore_brands(self, owner: str, query: str | None = None, prices=(), exclude=()) -> AIAnswer:
        """Marcas y tiendas online: parecidas a las tuyas o según lo que pidas, en el precio que elijas.

        `exclude`: las que ya te hemos enseñado (para «Otras marcas»). Usa el modelo superior."""
        query = " ".join((query or "").split())[:300] or None
        prices = sorted({p for p in prices if p in PRICE_LABELS})
        exclude = list(dict.fromkeys(" ".join(str(x).split())[:40] for x in exclude if str(x).strip()))[:150]
        profile, wardrobe = self._profiles.get(owner), self._wardrobe.list(owner)
        prompt = to_prompt(
            peticion=query,
            precio_buscado=[PRICE_NAMES[p] for p in prices] or "cualquiera (mezcla precios)",
            ya_recomendadas=exclude, perfil=profile_context(profile, wardrobe),
            catalogo_de_marcas=explore_catalog(prices),
        )
        data, source, model, notice = await self._ask(owner, f"brandx:{owner}", 24 * HOURS, False,
                                                      BRAND_EXPLORE_SYSTEM, prompt, BRAND_EXPLORE_SCHEMA, self._smart)
        result = validate_explore(data, profile, wardrobe, prices, exclude) if data else None
        if not result or not result["brands"]:
            if data is not None:
                notice = "La IA no ha devuelto marcas válidas. Te mostramos recomendaciones por reglas."
            elif notice is None and query and self._llm is None:
                notice = "Sin IA no podemos entender tu búsqueda: te enseñamos marcas que encajan con tu estilo."
            result, source, model = rule_explore(profile, wardrobe, prices, exclude), "reglas", None
        return AIAnswer(source, model, notice, result)

    # --------------------------------------------------------- completar outfit
    async def complete(self, owner: str, item_ids: list[str]) -> AIAnswer:
        profile, wardrobe = self._profiles.get(owner), self._wardrobe.list(owner)
        by_id = {i.id: i for i in wardrobe}
        chosen = [by_id[i] for i in dict.fromkeys(item_ids) if i in by_id][:9]
        if len(chosen) != len(set(item_ids)):
            raise InvalidProfile("Alguna de esas prendas no está en tu armario")
        try:
            groups, missing = check_complete(chosen)
        except ValueError as exc:
            raise InvalidProfile(str(exc)) from exc
        month = self._month()
        prompt = to_prompt(
            prendas_elegidas={GROUPS[g][0]: [describe_item(i) for i in v] for g, v in groups.items() if v},
            falta=[GROUPS[g][0] for g in missing] or "nada: propón una capa o un complemento que lo mejore",
            temporada=f"{SEASONS[month][0]} ({MONTHS[month - 1]})",
            perfil=profile_context(profile, wardrobe), catalogo_de_marcas=catalog_names(profile),
        )
        data, source, model, notice = await self._ask(owner, f"complete:{owner}", 12 * HOURS, False,
                                                      COMPLETE_SYSTEM, prompt, ARTICLES_SCHEMA)
        intro, arts = validate_articles(data, profile) if data else ("", [])
        if not arts:
            if data is not None:
                notice = "La IA no ha devuelto propuestas válidas. Te mostramos ideas por reglas."
            pieces, slots = [], set()
            for item in chosen:  # las reglas trabajan con una prenda por parte del cuerpo
                if item.details.slot not in slots:
                    slots.add(item.details.slot)
                    d = item.details
                    pieces.append(BasePiece(d.base_type, d.colors[0].palette_id if d.colors else None, item.id, d.name))
            first = [slot for g in missing for slot in GROUPS[g][2]]
            intro, arts = rule_articles(profile, wardrobe, pieces, None, month, first)
            source, model = "reglas", None
        return AIAnswer(source, model, notice, {"intro": intro, "articles": arts, "missing": missing})

    # ---------------------------------------------------------- lo que te falta
    async def gaps(self, owner: str, refresh: bool = False) -> AIAnswer:
        profile, wardrobe = self._profiles.get(owner), self._wardrobe.list(owner)
        month = self._month()
        prompt = to_prompt(armario=[describe_item(i) for i in wardrobe[:80]] or "vacío",
                           temporada=f"{SEASONS[month][0]} ({MONTHS[month - 1]})",
                           perfil=profile_context(profile, wardrobe), catalogo_de_marcas=catalog_names(profile))
        data, source, model, notice = await self._ask(owner, f"gaps:{owner}", 7 * 24 * HOURS, refresh,
                                                      GAPS_SYSTEM, prompt, ARTICLES_SCHEMA)
        intro, arts = validate_articles(data, profile) if data else ("", [])
        if not arts:
            if data is not None:
                notice = "La IA no ha devuelto propuestas válidas. Te mostramos ideas por reglas."
            intro, arts = rule_articles(profile, wardrobe, [], None, month)
            source, model = "reglas", None
        return AIAnswer(source, model, notice, {"intro": intro, "articles": arts})

    # ------------------------------------------------------------ tendencias
    async def trends(self, owner: str, refresh: bool = False) -> AIAnswer:
        now = datetime.fromtimestamp(self._clock(), timezone.utc)
        prompt = to_prompt(temporada=f"{SEASONS[now.month][0]} de {now.year}", mes=f"{MONTHS[now.month - 1]} de {now.year}")
        # Una vez al mes para todos los usuarios (la clave no depende del usuario).
        data, source, model, notice = await self._ask(owner, f"trends:{now:%Y-%m}", 31 * 24 * HOURS, refresh,
                                                      TRENDS_SYSTEM, prompt, TRENDS_SCHEMA)
        items = []
        for t in (data or {}).get("items", [])[:6]:
            title = " ".join(str(t.get("title", "")).split())[:80]
            if title:
                search = " ".join(str(t.get("search") or title).split())[:60]
                items.append({"title": title, "description": str(t.get("description", ""))[:400],
                              "how_to_wear": str(t.get("how_to_wear", ""))[:300],
                              "search_url": f"https://www.google.com/search?tbm=shop&q={quote_plus(search)}"})
        if not items and notice is None:
            notice = ("Activa la IA para ver las tendencias del mes." if self._llm is None
                      else "No se han podido generar las tendencias.")
        return AIAnswer(source if items else "reglas", model, notice,
                        {"month": f"{MONTHS[now.month - 1]} de {now.year}", "items": items})

    # ------------------------------------------------- investigar lo que añades
    async def enrich(self, owner: str, kind: str, name: str, url: str | None = None) -> Enriched:
        """¿Qué es esta marca / quién es esta persona y qué estilo tiene?

        Busca pruebas reales (la web oficial de la marca, Wikipedia o la web que indique el usuario) y
        solo las usa si de verdad hablan de eso. La IA clasifica esas pruebas; sin IA, palabras clave."""
        name = " ".join((name or "").split())[:60]
        if kind not in ("brand", "icon") or len(name) < 2:
            raise InvalidProfile("Escribe el nombre de la marca o la persona")
        if not url and (known := from_catalog(kind, name)):
            return known
        key = f"enrich2:{kind}:{_norm(name)}"  # v2: se descartan resultados antiguos poco fiables
        if not url and (hit := self._cache.get(key, 90 * 24 * HOURS)):
            return Enriched(**hit)

        evidence = await self._find_evidence(kind, name, url)
        result = None
        if self._llm is not None and self._quota.take(owner):
            try:
                answer = await self._llm.complete_json(
                    enrich_prompt(kind), to_prompt(nombre=name, informacion_encontrada=evidence.text if evidence else None),
                    ENRICH_SCHEMA)
                source = f"{evidence.source}+ia" if evidence else "ia"
                result = validate_enrichment(kind, name, answer.data, source, evidence.url if evidence else None)
                STATS.record(answer)
            except LLMUnavailable as exc:
                STATS.fallback(str(exc))
                log.info("IA no disponible para investigar «%s»: %s", name, exc)
        if (result is None or not result.found) and evidence:
            styles, price, green = keyword_classify(evidence.text)
            result = Enriched(kind, name, True, evidence.summary, styles, price if kind == "brand" else None,
                              green and kind == "brand", evidence.source, wiki_url=evidence.url)
        result = result or Enriched(kind, name, False)
        if result.found:
            self._cache.set(key, asdict(result))
        return result

    async def _find_evidence(self, kind: str, name: str, url: str | None) -> Evidence | None:
        import asyncio
        # 1. La web que nos da el usuario (de una marca: que sea de moda; de una persona: que hable de ella).
        if url and self._sites is not None:
            ev = await self._read_site(url, name, check_name=False, person=kind == "icon")
            if ev:
                return ev
        # 2. Webs oficiales probables de la marca (nudeproject.com, nude-project.es…), en paralelo.
        if kind == "brand" and self._sites is not None:
            found = await asyncio.gather(*(self._read_site(u, name) for u in site_candidates(name)))
            if (ev := next((e for e in found if e), None)):
                return ev
        # 3. Wikipedia (artículo completo) y Wikidata (fichas cortas: cubre a muchos más influencers),
        #    solo si de verdad son sobre eso. Para nombres de usuario se prueban variantes («by Calitos»).
        if self._knowledge is not None:
            variants = name_variants(name) if kind == "icon" else [name]
            for variant in variants:
                for source in ("lookup", "entity"):
                    try:
                        fn = getattr(self._knowledge, source)
                        summary = await (fn(variant, "marca de ropa" if kind == "brand" else "")
                                         if source == "lookup" else fn(variant))
                    except Exception as exc:  # una web externa nunca debe romper la app
                        log.info("No se ha podido consultar %s: %s", source, exc)
                        summary = None
                    if not summary:
                        continue
                    text = f"{summary.description}. {summary.extract}"
                    if wiki_is_relevant(kind, variant, summary.title, text):
                        return Evidence(text[:2000], summary.description or summary.extract.split(". ")[0][:250],
                                        "wikidata" if summary.lang == "wikidata" else "wikipedia", summary.url)
        return None

    async def _read_site(self, url: str, name: str, check_name: bool = True, person: bool = False) -> Evidence | None:
        try:
            info = await self._sites.read(url)
        except (ProductPageError, Exception) as exc:  # dominio inexistente, bloqueos, etc.
            log.debug("Sin web en %s: %s", url, exc)
            return None
        if not (person_page_is_relevant(name, info) if person else site_is_relevant(name, info, check_name)):
            return None
        text = " · ".join(filter(None, [info.name, info.description, (info.page_text or "")[:1500]]))
        summary = info.description or info.name or ""
        return Evidence(text[:2000], summary[:250], "web", info.url)
