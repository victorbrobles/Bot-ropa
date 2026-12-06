"""Rutas HTTP. Traduce JSON <-> casos de uso; no contiene lógica de negocio."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ...application.recommend_outfit import InvalidRequest, OutingPlan, OutfitResult, RecommendOutfit
from ...domain.catalog import CATALOG, SLOTS
from ...domain.options import COLORS, FITS, MOODS, OCCASIONS, SETTINGS, TRANSPORTS, infer_setting
from ...domain.wardrobe import PATTERNS, STYLE_TAGS
from ...domain.recommender import OutfitPreferences
from ...domain.weather import HourlyWeather, Location, WeatherSummary, describe_code
from ...ports.weather import Geocoder, WeatherServiceError
from .schemas import LocationIn, OutfitRequestIn, WardrobeOutfitIn
from .wardrobe_api import _item, get_owner

router = APIRouter(prefix="/api")


def get_use_case(request: Request) -> RecommendOutfit:
    return request.app.state.recommend_outfit


def get_geocoder(request: Request) -> Geocoder:
    return request.app.state.geocoder


def get_wardrobe_outfit(request: Request):
    return request.app.state.wardrobe_outfit


@router.post("/outfit/wardrobe")
async def outfit_from_wardrobe(body: WardrobeOutfitIn, request: Request,
                               owner: str = Depends(get_owner),
                               service=Depends(get_wardrobe_outfit)):
    """El outfit del día con TUS prendas (IA si está activada; si no, reglas).

    Con `mode` = "nuevo" propone otro look distinto (evita `avoid_ids`); con "cambiar" mantiene
    `keep_ids` y sustituye las prendas de `avoid_ids` por otras que combinen."""
    try:
        prefs = _prefs(body)
        plan = OutingPlan(hours=body.hours, day_offset=body.day_offset, start_hour=body.start_hour,
                          timezone=body.timezone)
        _, picked = await service.execute(
            owner, _to_location(body.origin), plan, prefs,
            _to_location(body.destination) if body.destination else None,
            (body.plan_text or "").strip() or None,
            keep_ids=body.keep_ids, avoid_ids=body.avoid_ids, mode=body.mode,
            seen=[ids[:12] for ids in body.seen])
    except (ValueError, InvalidRequest) as exc:
        raise HTTPException(422, str(exc)) from exc
    except WeatherServiceError as exc:
        raise HTTPException(502, "El servicio del tiempo no responde, inténtalo en un momento") from exc
    if picked is None:
        return {"wardrobe_outfit": None}
    return {"wardrobe_outfit": {
        "source": picked.source, "model": picked.model, "headline": picked.headline,
        "items": [{"slot": p.slot, "slot_label": SLOTS[p.slot], "why": p.why, "item": _item(p.item)} for p in picked.items],
        "missing": [{"slot": m.slot, "slot_label": SLOTS[m.slot], "suggestion": m.suggestion} for m in picked.missing],
        "tips": picked.tips, "notice": picked.notice,
    }}


@router.get("/diagnostics")
async def diagnostics(request: Request, probar_ia: bool = Query(False)):
    """Qué servicios externos funcionan desde el servidor (útil en Render). Protegido por el login."""
    import asyncio
    state = request.app.state

    async def check(name, coro):
        try:
            result = await asyncio.wait_for(coro, timeout=15)
            return name, {"ok": True, "detalle": result}
        except Exception as exc:  # queremos ver cualquier fallo
            return name, {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}

    async def forecast(provider):
        fc = await provider.get_forecast(40.4168, -3.7038, 1)
        return f"{len(fc.hours)} horas, zona {fc.timezone}"

    async def reverse():
        loc = await state.reverse_geocoder.reverse(40.4168, -3.7038)
        if loc is None:
            raise RuntimeError(f"sin nombre; errores: {getattr(state.reverse_geocoder, 'last_errors', {})}")
        return loc.label

    async def search():
        return [loc.name for loc in await state.geocoder_raw.search("Madrid", 2)]

    async def database():
        repo = state.explore._profiles  # cualquier consulta sirve
        repo.get("diagnostico")
        db = getattr(repo, "_db", None)
        return "postgres" if getattr(db, "is_postgres", False) else "sqlite"

    async def photos():
        storage = state.wardrobe._photos
        if hasattr(storage, "_ensure_bucket"):
            await asyncio.to_thread(storage._ensure_bucket)
        return type(storage).__name__

    async def ai():
        from ...application.ai_quota import STATS
        return {**state.explore_ai.status, "uso_desde_el_arranque": STATS.as_dict()}

    async def ai_probe():
        """Llamada real mínima a la IA (cuesta menos de una milésima de céntimo con Haiku)."""
        llm = state.llm
        if llm is None:
            raise RuntimeError("IA desactivada (LLM_PROVIDER)")
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                  "additionalProperties": False}
        r = await llm.complete_json("Responde solo con el JSON pedido.", 'Devuelve {"ok": true}', schema)
        from ...application.ai_quota import STATS
        STATS.record(r)
        return {"modelo": r.model, "respuesta": r.data, "tokens": r.input_tokens + r.output_tokens,
                "coste_usd": r.cost_usd}

    checks = [check("tiempo", forecast(state.weather_provider)), check("buscador", search()),
              check("nombre_ubicacion", reverse()), check("base_de_datos", database()),
              check("fotos", photos()), check("ia", ai())]
    if probar_ia:
        checks.append(check("ia_prueba_real", ai_probe()))
    for name, provider in getattr(state.weather_provider, "_providers", []):
        checks.append(check(f"tiempo_{name}", forecast(provider)))
    results = dict(await asyncio.gather(*checks))
    from fastapi.responses import JSONResponse
    # charset explícito: algunos navegadores móviles muestran mal los acentos si falta.
    # «tiempo_<proveedor>» es informativo: si el principal falla pero el respaldo funciona, todo va bien.
    essential = {k: v for k, v in results.items() if not k.startswith("tiempo_")}
    return JSONResponse({"todo_bien": all(r["ok"] for r in essential.values()), **results},
                        media_type="application/json; charset=utf-8")


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/options")
async def options():
    return {
        "moods": [{"id": m.id, "label": m.label, "icon": m.icon} for m in MOODS.values()],
        "occasions": [{"id": o.id, "label": o.label, "icon": o.icon} for o in OCCASIONS.values()],
        "colors": [{"id": c.id, "label": c.label, "hex": c.hex} for c in COLORS.values()],
        "fits": [{"id": k, "label": v} for k, v in FITS.items()],
        "max_hours": 16,
        "settings": [{"id": k, "label": v} for k, v in SETTINGS.items()],
        "transports": [{"id": k, "icon": i, "label": l} for k, (i, l) in TRANSPORTS.items()],
        "garment_types": [{"id": g.id, "name": g.name, "slot": g.slot, "slot_label": SLOTS[g.slot],
                           "icon": g.icon} for g in CATALOG],
        "slots": [{"id": k, "label": v} for k, v in SLOTS.items()],
        "patterns": list(PATTERNS),
        "style_tags": list(STYLE_TAGS),
    }


@router.get("/reverse")
async def reverse_location(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180),
                           request: Request = None):
    """Nombre de la zona para la ubicación del navegador ("Madrid, Comunidad de Madrid")."""
    place = await request.app.state.reverse_geocoder.reverse(lat, lon)
    return {"location": _location(place) if place else None,
            "attribution": request.app.state.reverse_attribution if place else None}


@router.get("/locations")
async def search_locations(q: str = Query(..., min_length=2, max_length=80),
                           geocoder: Geocoder = Depends(get_geocoder)):
    try:
        results = await geocoder.search(q)
    except WeatherServiceError as exc:
        raise HTTPException(502, "El buscador de localidades no responde") from exc
    return {"results": [_location(r) for r in results]}


@router.post("/outfit")
async def outfit(body: OutfitRequestIn, request: Request,
                 use_case: RecommendOutfit = Depends(get_use_case), owner: str = Depends(get_owner)):
    try:
        # También la sugerencia genérica se ajusta a si sueles pasar frío o calor.
        prefs, _ = request.app.state.wardrobe_outfit.personalize(owner, _prefs(body))
        plan = OutingPlan(hours=body.hours, day_offset=body.day_offset, start_hour=body.start_hour,
                          timezone=body.timezone)
        result = await use_case.execute(
            _to_location(body.origin), plan, prefs,
            _to_location(body.destination) if body.destination else None,
        )
    except (ValueError, InvalidRequest) as exc:
        raise HTTPException(422, str(exc)) from exc
    except WeatherServiceError as exc:
        raise HTTPException(502, "El servicio del tiempo no responde, inténtalo en un momento") from exc
    return _result(result, request.app.state.attribution, prefs.setting)


# ------------------------------------------------------------- serialización
def _prefs(body: OutfitRequestIn) -> OutfitPreferences:
    if body.setting not in SETTINGS:
        raise ValueError(f"Lugar desconocido: {body.setting}")
    setting = infer_setting(body.plan_text) if body.setting == "auto" else body.setting
    return OutfitPreferences(occasion=body.occasion, mood=body.mood, color=body.color, fit=body.fit,
                             setting=setting, transport=body.transport or None)


def _to_location(loc: LocationIn) -> Location:
    return Location(loc.name, loc.latitude, loc.longitude, loc.region, loc.country)


def _location(loc: Location) -> dict:
    return {"name": loc.name, "latitude": loc.latitude, "longitude": loc.longitude,
            "region": loc.region, "country": loc.country, "label": loc.label}


def _color(c) -> dict | None:
    return {"id": c.id, "label": c.label, "hex": c.hex} if c else None


def _summary(s: WeatherSummary) -> dict:
    return {
        "condition": {"key": s.condition_key, "label": s.condition_label, "icon": s.condition_icon},
        "min_temp": round(s.min_temp), "max_temp": round(s.max_temp),
        "min_feels": round(s.min_feels), "max_feels": round(s.max_feels),
        "precip_probability": round(s.max_precip_probability),
        "precipitation_mm": round(s.total_precipitation, 1),
        "max_wind": round(s.max_wind), "max_uv": round(s.max_uv, 1),
        "rain_likely": s.rain_likely, "snow": s.has_snow, "storm": s.has_storm,
    }


def _hour(h: HourlyWeather, offset: int) -> dict:
    _, label, icon = describe_code(h.weather_code)
    if not h.is_day and h.weather_code in (0, 1):
        icon = "🌙"
    return {
        "timestamp": h.timestamp,
        "local_hour": (h.timestamp + offset) % 86400 // 3600,
        "temperature": round(h.temperature),
        "feels_like": round(h.apparent_temperature),
        "precip_probability": round(h.precipitation_probability),
        "icon": icon, "label": label,
    }


def _result(r: OutfitResult, attribution: str, setting: str = "fuera") -> dict:
    o = r.outfit
    return {
        "outfit": {
            "headline": o.headline,
            "level": o.level,
            "level_label": o.level_label,
            "setting": setting,
            "items": [{
                "slot": i.slot, "slot_label": i.slot_label,
                "id": i.garment.id, "name": i.garment.name, "icon": i.garment.icon,
                "color": _color(i.color), "reason": i.reason,
                "alternatives": [a.name for a in i.alternatives],
            } for i in o.items],
            "accessories": [{"id": a.id, "name": a.name, "icon": a.icon, "reason": a.reason}
                            for a in o.accessories],
            "tips": o.tips,
            "palette": [_color(c) for c in o.palette],
        },
        "weather": {
            "overall": _summary(r.overall),
            "start_ts": r.start_ts,
            "end_ts": r.end_ts,
            "places": [{
                "location": _location(p.location),
                "timezone": p.timezone,
                "summary": _summary(p.summary),
                "hours": [_hour(h, p.utc_offset_seconds) for h in p.hours],
            } for p in r.places],
        },
        "attribution": attribution,
    }
