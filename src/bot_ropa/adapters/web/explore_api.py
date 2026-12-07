"""Rutas HTTP de "Explorar outfits"."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ...application.explore import ExploreService
from ...domain.catalog import SLOTS
from ...domain.explore import InvalidProfile, OutfitPlan, StyleProfile
from ...domain.options import COLORS
from ...domain.style_catalog import BRANDS, ICONS, PRICE_LABELS, STYLES
from .wardrobe_api import _item, get_owner

router = APIRouter(prefix="/api/explore")


def get_ai(request: Request):
    return request.app.state.explore_ai


def get_service(request: Request) -> ExploreService:
    return request.app.state.explore


@router.get("/catalog")
async def catalog():
    return {
        "styles": [{"id": s.id, "label": s.label, "emoji": s.emoji, "description": s.description,
                    "palette": [COLORS[c].hex for c in s.palette]} for s in STYLES.values()],
        "brands": [_brand(b) for b in BRANDS.values()],
        "icons": [{"id": i.id, "name": i.name, "styles": list(i.styles), "kind": i.kind, "spanish": i.spanish}
                  for i in ICONS.values()],
        "prices": [{"id": k, "label": v} for k, v in PRICE_LABELS.items()],
    }


@router.get("/profile")
async def get_profile(owner: str = Depends(get_owner), service: ExploreService = Depends(get_service)):
    return service.profile(owner).to_dict()


@router.put("/profile")
async def put_profile(data: dict = Body(...), owner: str = Depends(get_owner),
                      service: ExploreService = Depends(get_service)):
    try:
        return service.save_profile(owner, data).to_dict()
    except InvalidProfile as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/feed")
async def feed(month: int | None = Query(None, ge=1, le=12), owner: str = Depends(get_owner),
               service: ExploreService = Depends(get_service)):
    f = service.feed(owner, month)
    profile: StyleProfile = f["profile"]
    return {
        "profile_empty": profile.empty,
        "wardrobe_count": f["wardrobe_count"],
        "affinity": [{"id": s, "label": STYLES[s].label, "emoji": STYLES[s].emoji, "score": v}
                     for s, v in f["affinity"][:5]],
        "ideas": [{"title": i.title, "style": i.style.id, "reason": i.reason, **_plan(i.plan)} for i in f["ideas"]],
        "brands": [_pick(p) for p in f["brands"]],
        "gaps": [{"style": e.style.label, "article": e.article, "slot_label": SLOTS[_slot(e.base_type)],
                  "color": _color(e.color), "owned": _item(e.owned) if e.owned else None, "links": e.links}
                 for e in f["gaps"]],
        "news": f["news"],
    }


@router.get("/groups")
async def groups():
    """Partes del cuerpo para «Completar outfit»."""
    from ...domain.explore_insights import GROUPS
    return {"groups": [{"id": g, "label": label, "icon": icon, "slots": list(slots)}
                       for g, (label, icon, slots) in GROUPS.items()]}


@router.get("/brands")
async def brands(owner: str = Depends(get_owner), service: ExploreService = Depends(get_service)):
    return {"brands": [_pick(p) for p in service.brands(owner)]}


class PieceIn(BaseModel):
    item_id: str | None = Field(None, max_length=64)
    base_type: str | None = Field(None, max_length=40)
    color: str | None = Field(None, max_length=20)


class CompleteIn(BaseModel):
    pieces: list[PieceIn] = Field(max_length=6)
    style: str | None = None
    occasion: str | None = None
    month: int | None = Field(None, ge=1, le=12)


@router.post("/complete")
async def complete(body: CompleteIn, owner: str = Depends(get_owner),
                   service: ExploreService = Depends(get_service)):
    try:
        plan = service.complete(owner, [p.model_dump() for p in body.pieces], body.style, body.occasion, body.month)
    except InvalidProfile as exc:
        raise HTTPException(422, str(exc)) from exc
    return _plan(plan)


# ------------------------------------------------------------ serialización
def _slot(base_type: str) -> str:
    from ...domain.explore import GARMENTS
    return GARMENTS[base_type].slot


def _color(cid: str | None):
    if not cid or cid not in COLORS:
        return None
    c = COLORS[cid]
    return {"id": c.id, "label": c.label, "hex": c.hex}


def _brand(b) -> dict:
    return {"id": b.id, "name": b.name, "url": b.url, "price": b.price, "price_label": PRICE_LABELS[b.price],
            "styles": [{"id": s, "label": STYLES[s].label} for s in b.styles], "sustainable": b.sustainable,
            "kind": b.kind, "slots": sorted(b.slots) if b.slots else None}


def _pick(p) -> dict:
    return {**_brand(p.brand), "score": p.score, "reasons": p.reasons}


def _plan(plan: OutfitPlan) -> dict:
    from ...domain.explore import GARMENTS
    return {
        "style": {"id": plan.style.id, "label": plan.style.label, "emoji": plan.style.emoji},
        "season": plan.season,
        "base": [{"name": b.name or GARMENTS[b.base_type].name, "base_type": b.base_type, "item_id": b.item_id,
                  "icon": GARMENTS[b.base_type].icon, "slot_label": SLOTS[GARMENTS[b.base_type].slot],
                  "color": _color(b.color),
                  "photo": f"/api/wardrobe/items/{b.item_id}/photos/0" if b.item_id and b.has_photo else None} for b in plan.base],
        "suggestions": [{
            "slot": s.slot, "slot_label": SLOTS[s.slot], "base_type": s.base_type,
            "icon": GARMENTS[s.base_type].icon, "article": s.article, "color": _color(s.color),
            "reason": s.reason, "use_owned": s.use_owned, "links": s.links,
            "owned": [_item(i) for i in s.owned],
        } for s in plan.suggestions],
        "accessories": plan.accessories,
        "palette": [c for c in (_color(c) for c in plan.palette) if c],
        "tips": plan.tips,
    }


# ======================================================================= IA
class AIBrandsIn(BaseModel):
    refresh: bool = False


class AIArticlesIn(BaseModel):
    query: str | None = Field(None, max_length=300)
    pieces: list[PieceIn] = Field(default_factory=list, max_length=6)
    style: str | None = None
    refresh: bool = False


class EnrichIn(BaseModel):
    kind: str = Field(pattern="^(brand|icon)$")
    name: str = Field(min_length=2, max_length=60)
    url: str | None = Field(None, max_length=300, pattern=r"^https?://")


@router.post("/enrich")
async def enrich(body: EnrichIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    """Investiga una marca o persona añadida a mano (Wikipedia + IA) para saber su estilo."""
    try:
        e = await ai.enrich(owner, body.kind, body.name, body.url)
    except InvalidProfile as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"kind": e.kind, "name": e.name, "found": e.found, "description": e.description,
            "styles": [{"id": s, "label": STYLES[s].label} for s in e.styles],
            "price": e.price, "price_label": PRICE_LABELS.get(e.price) if e.price else None,
            "sustainable": e.sustainable, "source": e.source, "catalog_id": e.catalog_id, "wiki_url": e.wiki_url}


@router.get("/ai/status")
async def ai_status(ai=Depends(get_ai)):
    return ai.status


@router.post("/ai/brands")
async def ai_brands(body: AIBrandsIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    return _groups(await ai.brands(owner, body.refresh))


def _groups(a) -> dict:
    return {**_meta(a), "groups": [{"title": g.title, "brands": [{
        "name": b.name, "why": b.why, "price_label": b.price,
        "styles": [{"id": s, "label": STYLES[s].label} for s in b.styles],
        "in_catalog": b.catalog is not None, "id": b.catalog.id if b.catalog else None,
        "url": b.catalog.url if b.catalog else None, "search_url": b.search_url,
        "sustainable": bool(b.catalog and b.catalog.sustainable),
    } for b in g.brands]} for g in a.payload["groups"]]}


@router.post("/ai/articles")
async def ai_articles(body: AIArticlesIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    try:
        a = await ai.articles(owner, body.query, [p.model_dump() for p in body.pieces], body.style, body.refresh)
    except InvalidProfile as exc:
        raise HTTPException(422, str(exc)) from exc
    return _articles(a)


def _articles(a) -> dict:
    from ...domain.explore_ai import SLOT_NAMES
    return {**_meta(a), "intro": a.payload["intro"], "articles": [{
        "name": x.name, "slot": x.slot, "slot_label": SLOT_NAMES[x.slot], "color": _color(x.color),
        "description": x.description, "why": x.why, "price_label": x.price,
        "brands": [b.name for b in x.brands] + x.other_brands, "links": x.links,
    } for x in a.payload["articles"]]}


# ------------------------------------------------------- Explorar (rediseño)
class CompleteAIIn(BaseModel):
    item_ids: list[str] = Field(min_length=2, max_length=9)


@router.post("/ai/summary")
async def ai_summary(body: AIBrandsIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    """Mi estilo: datos del armario y el resumen de la IA."""
    a = await ai.summary(owner, body.refresh)
    s = a.payload["summary"]
    return {**_meta(a), "stats": a.payload["stats"], "summary": None if s is None else {
        "title": s.title, "summary": s.summary,
        "styles": [{"id": sid, "label": STYLES[sid].label, "emoji": STYLES[sid].emoji, "why": why} for sid, why in s.styles],
        "signature": s.signature, "colors_note": s.colors_note, "brands_note": s.brands_note, "tips": s.tips,
    }}


class BrandExploreIn(BaseModel):
    query: str | None = Field(None, max_length=300)
    prices: list[int] = Field(default_factory=list, max_length=3)
    exclude: list[str] = Field(default_factory=list, max_length=150)


@router.post("/ai/brand-explore")
async def ai_brand_explore(body: BrandExploreIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    """Marcas y tiendas online, parecidas a las tuyas o según lo que pidas, en el precio elegido."""
    from ...domain.brand_explorer import SHOP_KINDS
    a = await ai.explore_brands(owner, body.query, body.prices, body.exclude)

    def entry(f) -> dict:
        return {"name": f.name, "why": f.why, "price": f.price, "price_label": PRICE_LABELS.get(f.price, "?"),
                "styles": [{"id": s, "label": STYLES[s].label} for s in f.styles],
                "in_catalog": f.catalog is not None, "id": f.catalog.id if f.catalog else None,
                "url": f.url, "search_url": f.search_url, "similar_to": f.similar_to or None,
                "sustainable": bool(f.catalog and f.catalog.sustainable),
                "kind": f.kind, "kind_label": SHOP_KINDS.get(f.kind)}

    return {**_meta(a), "intro": a.payload["intro"], "brands": [entry(f) for f in a.payload["brands"]],
            "shops": [entry(f) for f in a.payload["shops"]]}


@router.post("/ai/complete")
async def ai_complete(body: CompleteAIIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    from ...domain.explore_insights import GROUPS
    try:
        a = await ai.complete(owner, body.item_ids)
    except InvalidProfile as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**_articles(a), "missing": [GROUPS[g][0] for g in a.payload["missing"]]}


@router.post("/ai/gaps")
async def ai_gaps(body: AIBrandsIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    return _articles(await ai.gaps(owner, body.refresh))


@router.post("/ai/trends")
async def ai_trends(body: AIBrandsIn, owner: str = Depends(get_owner), ai=Depends(get_ai)):
    a = await ai.trends(owner, body.refresh)
    return {**_meta(a), **a.payload}


def _meta(a) -> dict:
    return {"source": a.source, "model": a.model, "notice": a.notice}
