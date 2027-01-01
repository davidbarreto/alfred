import asyncio
import logging
import os
from contextlib import asynccontextmanager

# Configure logging level from environment variable `LOG_LEVEL` (default: INFO)
level_name = os.getenv("LOG_LEVEL", "INFO").upper()
try:
    numeric_level = int(level_name)
except ValueError:
    numeric_level = getattr(logging, level_name, logging.INFO)

_LOG_FORMAT = "%(asctime)s %(levelname)s:%(name)s:%(message)s"

logging.basicConfig(level=numeric_level, format=_LOG_FORMAT, force=True)

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from typing import AsyncGenerator

from app.api.request_logging import ApiRequestLoggingMiddleware
from app.api.routes.watcher.watchers import router as watchers_router
from app.api.routes.watcher.alerts import router as alerts_router
from app.api.routes.watcher.executions import router as executions_router
from app.api.routes.integrations.provider_calls import router as provider_calls_router
from app.api.routes.integrations.llm_calls import router as llm_calls_router
from app.api.routes.integrations.embedding_calls import router as embedding_calls_router
from app.api.routes.integrations.google_calendar import router as google_calendar_oauth_router
from app.api.routes.integrations.google_contacts import router as google_contacts_router
from app.api.routes.integrations.telegram import router as telegram_router
from app.api.routes.commands import router as commands_router
from app.api.routes.organizer.tasks import router as tasks_router
from app.api.routes.organizer.notes import router as notes_router
from app.api.routes.organizer.calendar_events import router as calendar_events_router
from app.api.routes.organizer.calendar_notification_settings import router as calendar_notification_settings_router
from app.api.routes.organizer.calendar_notifications import router as calendar_notifications_router
from app.api.routes.organizer.contacts import router as contacts_router
from app.api.routes.organizer.contact_birthday_settings import router as contact_birthday_settings_router
from app.api.routes.organizer.contact_birthday_notifications import router as contact_birthday_notifications_router
from app.api.routes.organizer.shopping import shopping_router, wishlist_router, recurrence_router
from app.api.routes.organizer.shopping_categories import router as shopping_categories_router
from app.api.routes.organizer.shopping_products import router as shopping_products_router
from app.api.routes.organizer.places import router as everyday_places_router
from app.api.routes.organizer.holidays import router as holidays_router
from app.features.core.weather_settings.errors import WeatherPlaceInvalidError, WeatherPlaceNotFoundError
from app.features.location.errors import LocationConflictError, LocationNotFoundError, LocationValidationError
from app.features.organizer.shopping.errors import (
    ShoppingItemAlreadyPendingError,
    ShoppingProductBlockedError,
    ShoppingProductNameTakenError,
)
from app.api.routes.organizer.interviews.companies import router as interview_companies_router
from app.api.routes.organizer.interviews.processes import router as interview_processes_router
from app.api.routes.organizer.interviews.stages import router as interview_stages_router
from app.api.routes.organizer.interviews.links import router as interview_links_router
from app.api.routes.organizer.interviews.insights import router as interview_insights_router
from app.api.routes.organizer.interviews.preferences import router as interview_preferences_router
from app.api.routes.organizer.interviews.stories import router as interview_stories_router
from app.api.routes.organizer.interviews.prep_questions import router as interview_prep_questions_router
from app.api.routes.organizer.interviews.tags import router as interview_tags_router
from app.api.routes.organizer.interviews.candidate_questions import router as candidate_questions_router
from app.api.routes.finance.accounts import router as finance_accounts_router
from app.api.routes.finance.categories import router as finance_categories_router
from app.api.routes.finance.tags import router as finance_tags_router
from app.api.routes.finance.currencies import router as finance_currencies_router
from app.api.routes.finance.transactions import router as finance_transactions_router
from app.api.routes.finance.budgets import router as finance_budgets_router
from app.api.routes.finance.settings import router as finance_settings_router
from app.api.routes.finance.recurring_transactions import router as finance_recurring_router
from app.api.routes.finance.imports import router as finance_imports_router
from app.api.routes.finance.goals import router as finance_goals_router
from app.api.routes.finance.installment_plans import router as finance_installment_plans_router
from app.api.routes.finance.loans import router as finance_loans_router
from app.api.routes.finance.health import router as finance_health_router
from app.api.routes.finance.planning import router as finance_planning_router
from app.api.routes.finance.projection import router as finance_projection_router
from app.api.routes.core.sessions import router as core_sessions_router
from app.api.routes.core.messages import router as core_messages_router
from app.api.routes.core.command_executions import router as core_command_executions_router
from app.api.routes.core.memories import router as core_memories_router
from app.api.routes.core.working_memory import router as core_working_memory_router
from app.api.routes.core.embeddings import router as core_embeddings_router
from app.api.routes.core.transcription import router as core_transcription_router
from app.api.routes.core.chats import router as core_chats_router, stream_router as core_chats_stream_router
from app.api.routes.core.overload import router as core_overload_router
from app.api.routes.core.catchup import router as core_catchup_router
from app.api.routes.core.reminders import router as core_reminders_router
from app.api.routes.core.reminder_settings import router as core_reminder_settings_router
from app.api.routes.core.assistant_settings import router as core_assistant_settings_router
from app.api.routes.core.settings_catalog import router as core_settings_catalog_router
from app.api.routes.core.weather_settings import router as core_weather_settings_router
from app.api.routes.core.chat_settings import router as core_chat_settings_router
from app.api.routes.core.pause import router as core_pause_router
from app.api.routes.core.urgency_reset import router as core_urgency_reset_router
from app.api.routes.core.api_requests import router as core_api_requests_router
from app.api.routes.briefing import router as briefing_router
from app.api.routes.language.tracks import router as language_tracks_router
from app.api.routes.language.settings import router as language_settings_router
from app.api.routes.language.grammar_scope import router as language_grammar_scope_router
from app.api.routes.language.chunks import router as language_chunks_router
from app.api.routes.language.sessions import router as language_sessions_router
from app.api.routes.language.production import router as language_production_router
from app.api.routes.language.conversation import router as language_conversation_router
from app.api.routes.cs.platforms import router as cs_platforms_router
from app.api.routes.cs.problems import router as cs_problems_router
from app.api.routes.cs.submissions import router as cs_submissions_router
from app.api.routes.cs.stats import router as cs_stats_router
from app.api.routes.cs.settings import router as cs_settings_router
from app.api.routes.metrics.settings import router as metrics_settings_router
from app.api.routes.cs.recommendations import router as cs_recommendations_router
from app.api.routes.organizer.activities import router as activities_router
from app.api.routes.organizer.routines import router as routines_router
from app.api.routes.planning import router as planning_router
from app.api.routes.metrics.entries import router as metric_entries_router
from app.api.routes.metrics.quick import router as metric_quick_router
from app.api.routes.metrics.series import router as metric_series_router
from app.api.routes.metrics.stats import router as metric_stats_router
from app.api.routes.metrics.tags import router as metric_tags_router
from app.api.routes.travel.calendar_import import router as travel_calendar_import_router
from app.api.routes.travel.checklist import router as travel_checklist_router
from app.api.routes.travel.cities import router as travel_cities_router
from app.api.routes.location.cities import router as location_cities_router
from app.api.routes.location.places import router as location_places_router
from app.api.routes.location.countries import router as location_countries_router
from app.api.routes.location.covers import router as location_covers_router
from app.api.routes.location.map import router as location_map_router
from app.api.routes.location.residences import router as location_residences_router
from app.api.routes.travel.legs import router as travel_legs_router
from app.api.routes.travel.ideas import router as travel_ideas_router
from app.api.routes.travel.places import router as travel_places_router
from app.api.routes.travel.profile import router as travel_profile_router
from app.api.routes.travel.settings import router as travel_settings_router
from app.api.routes.travel.stays import router as travel_stays_router
from app.api.routes.travel.travelers import router as travel_travelers_router
from app.api.routes.travel.tags import router as travel_tags_router
from app.api.routes.travel.transactions import router as travel_transactions_router
from app.api.routes.travel.trips import router as travel_trips_router
from app.api.routes.travel.visits import router as travel_visits_router
from app.api.routes.travel.links import router as travel_links_router
from app.api.routes.culture.events import router as culture_events_router
from app.api.routes.culture.favourites import router as culture_favourites_router
from app.api.routes.culture.imports import router as culture_imports_router
from app.api.routes.culture.settings import router as culture_settings_router
from app.api.routes.integrations.spotify import router as spotify_router
from app.api.routes.music.theory import router as music_theory_router
from app.api.routes.study.items import router as study_items_router
from app.api.routes.study.plans import router as study_plans_router
from app.api.routes.study.settings import router as study_settings_router
from app.api.routes.study.today import router as study_today_router
from app.api.routes.study.tracks import router as study_tracks_router
from app.api.routes.study.units import router as study_units_router
from app.config import get_settings
from app.db.session import async_session
from app.dependencies import get_embedding_provider, get_notion_client
from app.integrations.google_oauth.client import GoogleRequestRejectedError, GoogleTokenExpiredError
from app.integrations.oauth_tokens.repository import delete_oauth_token

settings = get_settings()

logger = logging.getLogger(__name__)

def configure_logging() -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    if not root_logger.handlers:
        logging.basicConfig(level=numeric_level, format=_LOG_FORMAT, force=True)
    for handler in root_logger.handlers:
        handler.setLevel(numeric_level)
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(logger_name).setLevel(numeric_level)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging()
    logger.info("Startup logging configured: LOG_LEVEL=%s, root_level=%s", level_name, logging.getLogger().getEffectiveLevel())
    app.state.settings = settings
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, get_embedding_provider().warm_up)
    logger.info("Embedding model warmed up")
    yield
    await get_notion_client().aclose()


app = FastAPI(title="Alfred Backend", version="0.1.0", lifespan=lifespan)

_cors_origins = settings.cors_origin_list
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Alfred-Client"],
    )

# Added after CORS so it is the outermost middleware and sees every request, including rejected ones.
app.add_middleware(ApiRequestLoggingMiddleware)

app.include_router(watchers_router)
app.include_router(alerts_router)
app.include_router(executions_router)
app.include_router(provider_calls_router)
app.include_router(llm_calls_router)
app.include_router(embedding_calls_router)
app.include_router(google_calendar_oauth_router)
app.include_router(google_contacts_router)
app.include_router(telegram_router)
app.include_router(commands_router)
app.include_router(tasks_router)
app.include_router(notes_router)
app.include_router(calendar_events_router)
app.include_router(calendar_notification_settings_router)
app.include_router(calendar_notifications_router)
app.include_router(contacts_router)
app.include_router(contact_birthday_settings_router)
app.include_router(contact_birthday_notifications_router)
app.include_router(shopping_router)
app.include_router(wishlist_router)
app.include_router(recurrence_router)
app.include_router(shopping_categories_router)
app.include_router(shopping_products_router)
app.include_router(everyday_places_router)
app.include_router(holidays_router)
app.include_router(interview_companies_router)
app.include_router(interview_processes_router)
app.include_router(interview_stages_router)
app.include_router(interview_links_router)
app.include_router(interview_insights_router)
app.include_router(interview_preferences_router)
app.include_router(interview_stories_router)
app.include_router(interview_prep_questions_router)
app.include_router(interview_tags_router)
app.include_router(candidate_questions_router)
app.include_router(finance_accounts_router)
app.include_router(finance_categories_router)
app.include_router(finance_tags_router)
app.include_router(finance_currencies_router)
app.include_router(finance_transactions_router)
app.include_router(finance_budgets_router)
app.include_router(finance_settings_router)
app.include_router(finance_recurring_router)
app.include_router(finance_imports_router)
app.include_router(finance_installment_plans_router)
app.include_router(finance_goals_router)
app.include_router(finance_loans_router)
app.include_router(finance_health_router)
app.include_router(finance_planning_router)
app.include_router(finance_projection_router)
app.include_router(core_sessions_router)
app.include_router(core_messages_router)
app.include_router(core_command_executions_router)
app.include_router(core_memories_router)
app.include_router(core_working_memory_router)
app.include_router(core_embeddings_router)
app.include_router(core_transcription_router)
app.include_router(core_chats_router)
app.include_router(core_chats_stream_router)
app.include_router(core_reminders_router)
app.include_router(core_overload_router)
app.include_router(core_catchup_router)
app.include_router(core_reminder_settings_router)
app.include_router(core_assistant_settings_router)
app.include_router(core_settings_catalog_router)
app.include_router(core_weather_settings_router)
app.include_router(core_chat_settings_router)
app.include_router(core_pause_router)
app.include_router(core_urgency_reset_router)
app.include_router(core_api_requests_router)
app.include_router(briefing_router)
app.include_router(language_settings_router)
app.include_router(language_tracks_router)
app.include_router(language_grammar_scope_router)
app.include_router(language_chunks_router)
app.include_router(language_sessions_router)
app.include_router(language_production_router)
app.include_router(language_conversation_router)
app.include_router(cs_platforms_router)
app.include_router(cs_problems_router)
app.include_router(cs_submissions_router)
app.include_router(cs_settings_router)
app.include_router(metrics_settings_router)
app.include_router(cs_stats_router)
app.include_router(cs_recommendations_router)
app.include_router(routines_router)
app.include_router(activities_router)
app.include_router(planning_router)
app.include_router(metric_stats_router)
app.include_router(metric_series_router)
app.include_router(metric_entries_router)
app.include_router(metric_quick_router)
app.include_router(metric_tags_router)
app.include_router(study_tracks_router)
app.include_router(travel_settings_router)
app.include_router(travel_checklist_router)
app.include_router(travel_trips_router)
app.include_router(travel_legs_router)
app.include_router(travel_stays_router)
app.include_router(travel_travelers_router)
app.include_router(travel_profile_router)
app.include_router(travel_ideas_router)
app.include_router(travel_visits_router)
app.include_router(travel_places_router)
app.include_router(travel_cities_router)
app.include_router(location_cities_router)
app.include_router(location_places_router)
app.include_router(location_countries_router)
app.include_router(location_residences_router)
app.include_router(location_covers_router)
app.include_router(location_map_router)
app.include_router(travel_links_router)
app.include_router(travel_tags_router)
app.include_router(travel_calendar_import_router)
app.include_router(travel_transactions_router)
app.include_router(study_plans_router)
app.include_router(study_items_router)
app.include_router(study_today_router)
app.include_router(study_settings_router)
app.include_router(study_units_router)
app.include_router(music_theory_router)
app.include_router(culture_events_router)
app.include_router(culture_favourites_router)
app.include_router(culture_imports_router)
app.include_router(culture_settings_router)
app.include_router(spotify_router)

@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    try:
        body = await request.body()
    except RuntimeError:
        # Form/multipart bodies are already consumed by FastAPI's form parsing
        # before validation runs, so re-reading the stream here would raise.
        body = b"<unavailable: form/multipart body already consumed>"
    logger.warning(
        "Request validation error %s %s body=%s errors=%s",
        request.method,
        request.url.path,
        body,
        exc.errors(),
    )
    # exc.errors() can hold the raw ValueError from a custom validator (ctx.error), which JSONResponse can't serialise
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(exc.errors())})


@app.exception_handler(GoogleTokenExpiredError)
async def _google_token_expired_handler(request: Request, exc: GoogleTokenExpiredError) -> JSONResponse:
    logger.warning("Google OAuth token expired: provider=%s", exc.provider)
    async with async_session() as session:
        await delete_oauth_token(session, exc.provider)
    reauth_path = exc.provider.replace("_", "-")
    return JSONResponse(
        status_code=401,
        content={
            "detail": (
                f"Google authorization for '{exc.provider}' has expired or was revoked. "
                f"Re-authorize via GET /integration/{reauth_path}/oauth/url."
            )
        },
    )


@app.exception_handler(GoogleRequestRejectedError)
async def _google_request_rejected_handler(request: Request, exc: GoogleRequestRejectedError) -> JSONResponse:
    logger.warning("Google rejected request: provider=%s status=%s", exc.provider, exc.status_code)
    detail = f"Google rejected this change ({exc.provider}, HTTP {exc.status_code})"
    if exc.reason:
        detail += f": {exc.reason}"
    return JSONResponse(status_code=422, content={"detail": detail})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.exception_handler(ShoppingItemAlreadyPendingError)
@app.exception_handler(ShoppingProductNameTakenError)
@app.exception_handler(ShoppingProductBlockedError)
async def _shopping_conflict_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.info("Shopping conflict: %s", exc)
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(LocationConflictError)
async def _location_conflict_handler(request: Request, exc: LocationConflictError) -> JSONResponse:
    logger.info("Location conflict: %s", exc)
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(LocationNotFoundError)
async def _location_not_found_handler(request: Request, exc: LocationNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(WeatherPlaceNotFoundError)
async def _weather_place_not_found_handler(request: Request, exc: WeatherPlaceNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(WeatherPlaceInvalidError)
async def _weather_place_invalid_handler(request: Request, exc: WeatherPlaceInvalidError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(LocationValidationError)
async def _location_validation_handler(request: Request, exc: LocationValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})
