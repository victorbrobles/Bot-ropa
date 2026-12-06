"""Rutas de «me quedo con este outfit» y su valoración."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ...domain.feedback import COMBINATIONS, THERMAL, InvalidFeedback
from .wardrobe_api import _item, get_owner

router = APIRouter(prefix="/api/feedback")


class ChooseIn(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=12)
    context: dict = Field(default_factory=dict)


def get_service(request: Request):
    return request.app.state.feedback


@router.post("/choose", status_code=201)
async def choose(body: ChooseIn, owner: str = Depends(get_owner), service=Depends(get_service)):
    try:
        o = service.choose(owner, body.item_ids, body.context)
    except InvalidFeedback as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"id": o.id}


@router.get("/pending")
async def pending(request: Request, owner: str = Depends(get_owner), service=Depends(get_service)):
    o = service.pending(owner)
    if o is None:
        return {"outfit": None}
    mine = {i.id: i for i in request.app.state.wardrobe.list(owner)}
    items = []
    for item_id in o.item_ids:
        item = mine.get(item_id)
        items.append(_item(item) if item else {"id": item_id, "deleted": True,
                                               "name": o.context.get("item_names", {}).get(item_id)})
    return {"outfit": {**o.to_dict(), "items": items},
            "options": {"combination": [{"id": k, "label": v} for k, v in COMBINATIONS.items()],
                        "thermal": [{"id": k, "label": v} for k, v in THERMAL.items()]}}


@router.post("/{outfit_id}")
async def rate(outfit_id: str, data: dict = Body(...), owner: str = Depends(get_owner), service=Depends(get_service)):
    try:
        o = service.rate(owner, outfit_id, data)
    except KeyError as exc:
        raise HTTPException(404, "No encontramos ese outfit") from exc
    except InvalidFeedback as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"ok": True, "status": o.status}


@router.post("/{outfit_id}/dismiss", status_code=204)
async def dismiss(outfit_id: str, owner: str = Depends(get_owner), service=Depends(get_service)):
    try:
        service.dismiss(owner, outfit_id)
    except KeyError as exc:
        raise HTTPException(404, "No encontramos ese outfit") from exc


@router.get("/learning")
async def learning(owner: str = Depends(get_owner), service=Depends(get_service)):
    lr = service.learning(owner)
    return {"count": lr.count, "thermal_offset": lr.thermal_offset, "thermal_note": lr.thermal_note}
