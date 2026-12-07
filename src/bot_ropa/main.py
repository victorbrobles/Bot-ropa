"""Punto de entrada: monta la app web (API + interfaz) y conecta los adaptadores."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .adapters.weather import demo, open_meteo
from .adapters.weather.cache import CachedWeatherProvider
from .adapters.persistence.photos import LocalPhotoStorage
from .adapters.persistence.sqlite_cache import SqliteCache
from .adapters.persistence.sqlite_outfits import SqliteOutfitRepository
from .adapters.persistence.sqlite_profiles import SqliteProfileRepository
from .adapters.product_page.reader import HttpProductPageReader
from .adapters.persistence.sqlite_wardrobe import SqliteWardrobeRepository
from .adapters.web import auth_api, explore_api, feedback_api, outfits_api, wardrobe_api
from .adapters.web.api import router
from .application.ai_quota import AIQuota
from .application.explore import ExploreService
from .application.explore_ai import ExploreAIService
from .application.outfits import OutfitsService
from .application.wardrobe import WardrobeService
from .application.recommend_outfit import RecommendOutfit
from .application.wardrobe_outfit import WardrobeOutfitService
from .config import Settings, get_settings

STATIC_DIR = Path(__file__).parent / "web" / "static"


def create_app(settings: Settings | None = None, provider=None, geocoder=None,
               attribution: str | None = None, product_reader=None, wardrobe_repo=None,
               photo_storage=None, profile_repo=None, outfit_repo=None, llm=None, cache=None,
               knowledge=None, reverse_geocoder=None) -> FastAPI:
    settings = settings or get_settings()
    client = None
    if provider is None:
        if settings.weather_provider == "demo":
            provider = demo.DemoWeatherProvider()
            attribution = attribution or demo.ATTRIBUTION
        else:
            # Open-Meteo y, si falla (p. ej. límite por IP en hostings compartidos), MET Norway.
            from .adapters.weather.fallback import FallbackChain
            from .adapters.weather.met_norway import MetNorwayClient
            from .adapters.weather.photon import PhotonClient
            client = open_meteo.OpenMeteoClient(api_key=settings.open_meteo_api_key)
            photon = PhotonClient(settings.app_url)
            provider = FallbackChain([("open-meteo", client), ("met-norway", MetNorwayClient(settings.app_url or "https://render.com"))])
            geocoder = geocoder or FallbackChain([("open-meteo", client), ("photon", photon)])
            attribution = attribution or "Datos meteorológicos: Open-Meteo.com y MET Norway (CC BY 4.0)"
    geocoder = geocoder or provider

    own_reader = product_reader is None
    product_reader = product_reader or HttpProductPageReader()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if client is not None:
            await client.aclose()
        if own_reader:
            await product_reader.aclose()

    app = FastAPI(title="Bot Ropa", lifespan=lifespan)
    cached = CachedWeatherProvider(provider, ttl_seconds=settings.weather_cache_minutes * 60)
    app.state.recommend_outfit = RecommendOutfit(cached)
    app.state.geocoder = geocoder
    app.state.attribution = attribution or ""
    db = _make_database(settings)  # SQLite en local; Postgres (Supabase) si hay DATABASE_URL
    wardrobe_repo = wardrobe_repo or SqliteWardrobeRepository(db)
    photo_storage = photo_storage or _make_photo_storage(settings)
    llm = (llm if llm is not None else _make_llm(settings)) or None
    quota = AIQuota(settings.ai_daily_limit)  # un único límite diario para todas las funciones con IA
    app.state.wardrobe = WardrobeService(
        product_reader,
        wardrobe_repo,
        photo_storage,
        daily_link_limit=settings.link_reads_daily_limit,
        llm=llm, quota=quota,
    )
    profile_repo = profile_repo or SqliteProfileRepository(db)
    app.state.explore = ExploreService(profile_repo, wardrobe_repo)
    from .adapters.persistence.sqlite_feedback import SqliteFeedbackRepository
    from .application.feedback import FeedbackService
    app.state.feedback = FeedbackService(SqliteFeedbackRepository(db), wardrobe_repo)
    app.state.wardrobe_outfit = WardrobeOutfitService(
        app.state.recommend_outfit, wardrobe_repo, profile_repo, llm, quota=quota, feedback=app.state.feedback)
    app.state.explore_ai = ExploreAIService(
        llm, profile_repo, wardrobe_repo, cache or SqliteCache(db), quota,
        knowledge=knowledge if knowledge is not None else _make_knowledge(), site_reader=product_reader,
        smart_llm=_smart_llm(llm, settings))
    app.state.outfits = OutfitsService(
        outfit_repo or SqliteOutfitRepository(db), photo_storage, wardrobe_repo)
    if reverse_geocoder is None:
        if settings.weather_provider == "demo":
            reverse_geocoder = demo.DemoReverseGeocoder()
        else:
            from .adapters.weather.fallback import FallbackChain
            from .adapters.weather.photon import PhotonClient
            from .adapters.weather.reverse import NominatimReverseGeocoder
            reverse_geocoder = FallbackChain([("nominatim", NominatimReverseGeocoder(contact=settings.app_url)),
                                              ("photon", PhotonClient(settings.app_url))])
    app.state.reverse_geocoder = reverse_geocoder
    app.state.weather_provider = provider
    app.state.llm = llm
    app.state.geocoder_raw = geocoder
    app.state.settings = settings
    from .adapters.weather.reverse import ATTRIBUTION as REVERSE_ATTRIBUTION
    app.state.reverse_attribution = REVERSE_ATTRIBUTION
    from .adapters.persistence.sqlite_users import SqliteUserRepository
    from .application.accounts import AccountService
    # Después de crear las demás tablas: el primer usuario hereda los datos que ya existían.
    app.state.accounts = AccountService(SqliteUserRepository(db), settings.registration_code)
    app.state.require_login = settings.require_login
    app.state.secure_cookies = settings.secure_cookies
    if settings.basic_auth_user and settings.basic_auth_password:
        from .adapters.web.auth import BasicAuthMiddleware
        app.add_middleware(BasicAuthMiddleware, username=settings.basic_auth_user,
                           password=settings.basic_auth_password)
    app.include_router(auth_api.router)
    app.include_router(router)
    app.include_router(wardrobe_api.router)
    app.include_router(explore_api.router)
    app.include_router(outfits_api.router)
    app.include_router(feedback_api.router)
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web")
    return app


_DATABASES: dict[str, object] = {}


def _make_database(settings: Settings):
    """Una sola conexión (o grupo de conexiones) por base de datos para toda la app."""
    from .adapters.persistence.db import Database
    url = settings.database_url or settings.database_path
    if url not in _DATABASES:
        _DATABASES[url] = Database(url)
    return _DATABASES[url]


def _make_photo_storage(settings: Settings):
    if settings.supabase_url and settings.supabase_service_key:
        from .adapters.persistence.supabase_photos import SupabasePhotoStorage
        return SupabasePhotoStorage(settings.supabase_url, settings.supabase_service_key, settings.supabase_bucket)
    return LocalPhotoStorage(settings.photos_dir)


def _make_knowledge():
    from .adapters.knowledge.wikipedia import WikipediaClient
    return WikipediaClient()


def _smart_llm(llm, settings: Settings):
    """Modelo superior para explorar marcas (solo con Anthropic; si no, el mismo)."""
    model = settings.anthropic_explore_model
    if llm is not None and model and hasattr(llm, "variant") and getattr(llm, "model", None) != model:
        return llm.variant(model, "medium")
    return llm


def _make_llm(settings: Settings):
    if settings.llm_provider == "ollama":
        from .adapters.llm.ollama import OllamaClient
        return OllamaClient(settings.ollama_model, settings.ollama_url, vision_model=settings.ollama_vision_model)
    if settings.llm_provider == "anthropic":
        from .adapters.llm.anthropic_llm import AnthropicClient
        return AnthropicClient(settings.anthropic_model)
    return False  # sin IA


app = create_app()
