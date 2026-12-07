"""Casos de uso de "Mi armario"."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from ..domain.identification import identify
from ..domain.wardrobe import (
    SOURCES, AnalyzeRequest, GarmentDetails, Identification, Photo, WardrobeItem,
)
from ..ports.wardrobe import PhotoStorage, ProductPageError, ProductPageReader, WardrobeRepository

MAX_PHOTOS = 3


class LimitExceeded(RuntimeError):
    pass


class NotFound(LookupError):
    pass


class WardrobeService:
    def __init__(self, product_reader: ProductPageReader, repo: WardrobeRepository,
                 photos: PhotoStorage, daily_link_limit: int = 60, clock=time.time,
                 llm=None, quota=None):
        self._reader = product_reader
        self._llm = llm  # con visión: identifica la prenda mirando las fotos
        self._quota = quota
        self._repo = repo
        self._photos = photos
        self._limit = daily_link_limit
        self._clock = clock
        self._usage: dict[tuple[str, int], int] = defaultdict(int)

    async def analyze(self, owner_id: str, request: AnalyzeRequest) -> Identification:
        """Analiza la prenda sin coste. Solo leer un enlace hace una petición a otra web,
        así que esas lecturas se limitan por usuario y día para evitar abusos."""
        product, product_error, source = await self._read_link(owner_id, request.product_url)
        return identify(request, product, product_error, source)

    @property
    def vision_enabled(self) -> bool:
        return self._llm is not None

    async def analyze_photos(self, owner_id: str, photos: list[Photo], roles: list[str],
                             product_url: str | None = None, description: str | None = None):
        """Identifica la prenda mirando las fotos con IA. Devuelve (identificación, aviso).

        Si la IA no está disponible devuelve (None, motivo) y el navegador usa el lector gratuito."""
        from ..domain.vision_identify import VISION_SCHEMA, VISION_SYSTEM, identification_from_vision, vision_prompt
        from ..ports.llm import LLMUnavailable
        from .ai_quota import STATS
        if self._llm is None:
            return None, "La IA no está activada"
        if self._quota is not None and not self._quota.take(owner_id):
            return None, "Has usado todas las consultas con IA de hoy"
        product, product_error, source = await self._read_link(owner_id, product_url)
        try:
            answer = await self._llm.complete_json(VISION_SYSTEM, vision_prompt(roles, product_url, description),
                                                   VISION_SCHEMA, images=[(p.data, p.media_type) for p in photos])
        except LLMUnavailable as exc:
            STATS.fallback(str(exc))
            return None, str(exc)
        STATS.record(answer)
        return identification_from_vision(answer.data, product, product_error, product_url, source), None

    async def _read_link(self, owner_id: str, url: str | None):
        """Lee la ficha de la tienda. Si la tienda no lo permite, se aprovecha lo que dice el propio enlace.

        Devuelve (producto, aviso, origen) con origen "web" (ficha) o "enlace"."""
        if not url:
            return None, None, "web"
        self._count_link_read(owner_id)
        try:
            return await self._reader.read(url), None, "web"
        except ProductPageError as exc:
            error = str(exc)
        from ..domain.product_link import product_from_link
        from_link = product_from_link(url)
        if from_link is None:
            return None, error, "web"
        error = error.split(". ")[0].rstrip(".") + "."  # sin el «complétalo a mano»: algo sí sabemos
        return from_link, (error + " Hemos sacado del propio enlace lo que se puede (nombre, marca y referencia); "
                           "para la composición, sube una foto de la etiqueta o una captura de pantalla de la ficha de la tienda."), "enlace"

    def _count_link_read(self, owner_id: str) -> None:
        day = int(self._clock() // 86400)
        key = (owner_id, day)
        if self._usage[key] >= self._limit:
            raise LimitExceeded("Has leído muchos enlaces hoy. Completa los datos a mano o vuelve mañana.")
        self._usage[key] += 1
        for old in [k for k in self._usage if k[1] < day]:
            del self._usage[old]

    async def product_photo(self, image_url: str) -> Photo | None:
        """La foto del producto de la tienda (cuando la prenda se añadió por enlace y sin fotos propias)."""
        fetch = getattr(self._reader, "fetch_image", None)
        return await fetch(image_url) if fetch else None

    def add(self, owner_id: str, details: GarmentDetails, photos: list[Photo],
            source: str = "foto", confidence: float | None = None) -> WardrobeItem:
        now = _now()
        item = WardrobeItem(
            id=uuid.uuid4().hex,
            owner_id=owner_id,
            details=details,
            source=source if source in SOURCES else "manual",
            confidence=confidence,
            created_at=now,
            updated_at=now,
        )
        item.photos = [self._photos.save(owner_id, item.id, i, p.data, p.media_type)
                       for i, p in enumerate(photos[:MAX_PHOTOS])]
        try:
            self._repo.add(item)
        except Exception:
            self._photos.delete(item.photos)
            raise
        return item

    async def add_product_photo(self, owner_id: str, item_id: str) -> WardrobeItem:
        """Para prendas añadidas por enlace sin fotos: descarga la foto de la ficha de la tienda."""
        item = self.get(owner_id, item_id)
        if item.photos:
            return item
        if not item.details.product_url:
            raise NotFound("Esta prenda no tiene enlace del producto")
        try:
            product = await self._reader.read(item.details.product_url)
        except ProductPageError as exc:
            raise NotFound(str(exc)) from exc
        photo = await self.product_photo(product.image_url) if product.image_url else None
        if photo is None:
            raise NotFound("No hemos encontrado una foto en la ficha de la tienda")
        item.photos = [self._photos.save(owner_id, item.id, 0, photo.data, photo.media_type)]
        item.updated_at = _now()
        self._repo.update(item)
        return item

    def list(self, owner_id: str) -> list[WardrobeItem]:
        return self._repo.list(owner_id)

    def get(self, owner_id: str, item_id: str) -> WardrobeItem:
        item = self._repo.get(owner_id, item_id)
        if item is None:
            raise NotFound("Esa prenda no está en tu armario")
        return item

    def update(self, owner_id: str, item_id: str, details: GarmentDetails) -> WardrobeItem:
        item = self.get(owner_id, item_id)
        item.details = details
        item.updated_at = _now()
        self._repo.update(item)
        return item

    def set_favorite(self, owner_id: str, item_id: str, favorite: bool) -> WardrobeItem:
        item = self.get(owner_id, item_id)
        self._repo.set_favorite(owner_id, item_id, bool(favorite), _now())
        item.favorite = bool(favorite)
        return item

    def delete(self, owner_id: str, item_id: str) -> None:
        item = self.get(owner_id, item_id)
        self._repo.delete(owner_id, item_id)
        self._photos.delete(item.photos)

    def photo(self, owner_id: str, item_id: str, index: int) -> tuple[bytes, str]:
        item = self.get(owner_id, item_id)
        if not 0 <= index < len(item.photos):
            raise NotFound("Foto no encontrada")
        return self._photos.load(item.photos[index])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
