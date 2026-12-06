"""Esquemas de entrada/salida de la API HTTP."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LocationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    region: str | None = None
    country: str | None = None


class OutfitRequestIn(BaseModel):
    origin: LocationIn
    destination: LocationIn | None = None
    hours: int = Field(8, ge=1, le=16)
    day_offset: int = Field(0, ge=0, le=1)
    start_hour: int | None = Field(None, ge=0, le=23)
    occasion: str = "diario"
    mood: str | None = None
    color: str | None = None
    fit: str = "cualquiera"
    plan_text: str | None = Field(None, max_length=300)
    setting: str = "auto"  # auto | fuera | mixto | dentro
    transport: str | None = None
    timezone: str | None = Field(None, max_length=60, pattern=r"^[A-Za-z_]+(/[A-Za-z0-9_+\-]+)*$")  # "cena con amigos y luego cine"


class WardrobeOutfitIn(OutfitRequestIn):
    mode: str | None = Field(None, pattern="^(nuevo|cambiar)$")
    keep_ids: list[str] = Field(default_factory=list, max_length=12)
    avoid_ids: list[str] = Field(default_factory=list, max_length=12)
    seen: list[list[str]] = Field(default_factory=list, max_length=12)  # outfits ya enseñados (ids)
