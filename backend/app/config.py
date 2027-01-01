from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

DEFAULT_HOLIDAY_CALENDARS = (
    "PT=pt.portuguese#holiday@group.v.calendar.google.com,BR=en.brazilian#holiday@group.v.calendar.google.com"
)


def parse_holiday_calendars(raw: str) -> dict[str, str]:
    """Parse "CODE=calendar_id,CODE=calendar_id" into {CODE: calendar_id}."""
    calendars: dict[str, str] = {}
    for pair in raw.split(","):
        if not pair.strip():
            continue
        code, sep, calendar_id = (part.strip() for part in pair.partition("="))
        if not sep or not code or not calendar_id:
            raise ValueError(f"HOLIDAY_CALENDARS entry {pair.strip()!r} must look like CODE=calendar_id")
        calendars[code] = calendar_id
    return calendars


class Settings(BaseSettings):
    database_url: str = Field(validation_alias="DATABASE_URL")
    
    # API auth
    alfred_api_token: str = Field(validation_alias="ALFRED_API_TOKEN")

    # Notion
    notion_api_key: str = Field(validation_alias="NOTION_API_KEY")
    notion_base_url: str = Field(default="https://api.notion.com/v1", validation_alias="NOTION_BASE_URL")
    notion_api_version: str = Field(default="2022-06-28", validation_alias="NOTION_API_VERSION")
    notion_tasks_database_id: str = Field(validation_alias="NOTION_TASKS_DATABASE_ID")
    notion_notes_database_id: str = Field(validation_alias="NOTION_NOTES_DATABASE_ID")

    # Google OAuth (shared client used by Calendar and Contacts)
    google_client_id: str = Field(validation_alias="GOOGLE_CLIENT_ID")
    google_client_secret: str = Field(validation_alias="GOOGLE_CLIENT_SECRET")
    google_calendar_oauth_redirect_uri: str = Field(validation_alias="GOOGLE_CALENDAR_OAUTH_REDIRECT_URI")
    google_calendar_id: str = Field(default="primary", validation_alias="GOOGLE_CALENDAR_ID")
    google_contacts_oauth_redirect_uri: str = Field(
        default="http://localhost:8000/integration/google-contacts/oauth/callback",
        validation_alias="GOOGLE_CONTACTS_OAUTH_REDIRECT_URI",
    )

    # Embeddings
    embedding_model: str = Field(default="all-MiniLM-L6-v2", validation_alias="EMBEDDING_MODEL")
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")

    # LLM (argument extraction via Gemini free tier) — AI Studio key, Generative Language API only
    gemini_api_key: str | None = Field(default=None, validation_alias="GEMINI_API_KEY")

    # General Google Cloud Platform API key (Public Holidays API, etc.) — separate from the
    # Gemini key above; named distinctly to avoid colliding with the google-genai SDK's
    # implicit GOOGLE_API_KEY/GEMINI_API_KEY env var detection (it warns if both are set)
    gcp_api_key: str | None = Field(default=None, validation_alias="GCP_API_KEY")
    # Public holiday calendars as "CODE=google_calendar_id" pairs, comma-separated; the code
    # (any label, e.g. a country code) is shown next to each holiday. Empty falls back to the default.
    holiday_calendars: str = Field(default=DEFAULT_HOLIDAY_CALENDARS, validation_alias="HOLIDAY_CALENDARS")
    llm_chat_model: str = Field(default="gemini-2.0-flash", validation_alias="LLM_CHAT_MODEL")
    llm_chat_temperature: float = Field(default=0.35, validation_alias="LLM_CHAT_TEMPERATURE")
    llm_extraction_model: str = Field(default="gemini-2.5-flash-lite", validation_alias="LLM_EXTRACTION_MODEL")
    llm_pronunciation_model: str = Field(default="gemini-2.5-flash", validation_alias="LLM_PRONUNCIATION_MODEL")
    llm_transcription_model: str = Field(default="gemini-2.5-flash", validation_alias="LLM_TRANSCRIPTION_MODEL")
    llm_conversation_model: str = Field(default="gemini-2.5-flash", validation_alias="LLM_CONVERSATION_MODEL")
    llm_conversation_tts_model: str = Field(
        default="gemini-2.5-flash-tts", validation_alias="LLM_CONVERSATION_TTS_MODEL"
    )
    conversation_tts_voice: str = Field(default="Enceladus", validation_alias="CONVERSATION_TTS_VOICE")
    intent_threshold: float = Field(default=0.7, validation_alias="INTENT_THRESHOLD")
    # Below intent_threshold but at/above this floor, top candidate intents are shortlisted
    # and handed to an LLM to classify + extract in one call, instead of dropping straight
    # to unknown/chat. Below the floor, embeddings carry no useful signal (confirmed against
    # real usage logs) so it's not worth the LLM round trip.
    intent_shortlist_floor: float = Field(default=0.4, validation_alias="INTENT_SHORTLIST_FLOOR")
    intent_shortlist_k: int = Field(default=5, validation_alias="INTENT_SHORTLIST_K")

    # Conversation/roleplay TTS audio (user recordings + synthesized replies) is not
    # persisted to disk by default — it's LLM-generated free text that's effectively
    # never repeated, so caching/storing it just grows disk with no reuse benefit.
    # Flip this on once there's an actual need to replay past turns.
    persist_conversation_audio: bool = Field(default=False, validation_alias="PERSIST_CONVERSATION_AUDIO")

    # Telegram
    telegram_bot_token: str | None = Field(default=None, validation_alias="TELEGRAM_BOT_TOKEN")

    # Local timezone (IANA name) — also mapped to n8n's GENERIC_TIMEZONE in docker-compose
    timezone: str = Field(default="Europe/Lisbon", validation_alias="TIMEZONE")

    # How long a chat session stays reusable after its last message before a new one is
    # started for the same source/external_id. Also shared with the web portal (which has
    # no other way to know a session is stale) to render an "expired" status in Insights.
    session_expiry_hours: int = Field(default=4, validation_alias="SESSION_EXPIRY_HOURS")

    # Audio storage — shadowing recordings + pronunciation TTS cache
    audio_storage_dir: str = Field(default="/data/audio", validation_alias="AUDIO_STORAGE_DIR")

    # Statement storage — original bank statement files kept per import batch
    statement_storage_dir: str = Field(default="/data/statements", validation_alias="STATEMENT_STORAGE_DIR")

    # Media storage — city and country cover photos
    media_storage_dir: str = Field(default="/data/media", validation_alias="MEDIA_STORAGE_DIR")

    # Spotify favourites import (events advisor); all three empty = not set up.
    spotify_client_id: str | None = Field(default=None, validation_alias="SPOTIFY_CLIENT_ID")
    spotify_client_secret: str | None = Field(default=None, validation_alias="SPOTIFY_CLIENT_SECRET")
    spotify_redirect_uri: str | None = Field(default=None, validation_alias="SPOTIFY_REDIRECT_URI")

    # CORS — comma-separated list of allowed origins for browser clients
    # e.g. "https://portal.example.com,http://localhost:8080". The first is also the portal's
    # public address, used for links in Telegram messages (see portal_url).
    cors_origins: str = Field(default="", validation_alias="CORS_ORIGINS")

    # Reminders — snooze/reset defaults (escalation and overload tuning live in core.settings)
    undated_task_snooze_days: int = Field(default=7, validation_alias="UNDATED_TASK_SNOOZE_DAYS")
    urgency_reset_days: int = Field(default=7, validation_alias="URGENCY_RESET_DAYS")

    # CS coach — LeetCode auth is a static session cookie (not a refreshable OAuth
    # token), copied from a logged-in browser session; it needs manual renewal in
    # the .env when it expires and sync starts failing auth.
    leetcode_session: str | None = Field(default=None, validation_alias="LEETCODE_SESSION")
    leetcode_csrf_token: str | None = Field(default=None, validation_alias="LEETCODE_CSRF_TOKEN")

    # CI / smoke-test mode — swaps external-provider dependencies (LLM, Notion) for
    # deterministic null implementations so the API can boot and be exercised by
    # Postman tests without real third-party credentials.
    disable_integrations: bool = Field(default=False, validation_alias="DISABLE_INTEGRATIONS")

    @field_validator("holiday_calendars")
    @classmethod
    def _holiday_calendars_valid(cls, value: str) -> str:
        if not value.strip():
            return DEFAULT_HOLIDAY_CALENDARS
        parse_holiday_calendars(value)
        return value

    @property
    def holiday_calendar_map(self) -> dict[str, str]:
        return parse_holiday_calendars(self.holiday_calendars)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def portal_url(self) -> str:
        """The portal's public address (the first CORS origin, no trailing slash); empty when none is set."""
        origins = self.cors_origin_list
        return origins[0].rstrip("/") if origins else ""


@lru_cache()
def get_settings() -> Settings:
    return Settings() # type: ignore[call-arg]
