import os

# Must be set before any app module is imported — db/session.py and config.py
# read env vars at import time, and get_settings() is @lru_cache.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/testdb")
# Assigned, not setdefault: a real token exported in the shell must not leak in, or every
# authenticated test gets 401 (TEST_TOKEN below is what the tests send).
os.environ["ALFRED_API_TOKEN"] = "test-api-token"
os.environ.setdefault("NOTION_API_KEY", "test-notion-key")
os.environ.setdefault("NOTION_BASE_URL", "https://api.notion.com/v1")
os.environ.setdefault("NOTION_API_VERSION", "2022-06-28")
os.environ.setdefault("NOTION_TASKS_DATABASE_ID", "test-tasks-db-id")
os.environ.setdefault("NOTION_NOTES_DATABASE_ID", "test-notes-db-id")
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-gc-client-id")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test-gc-client-secret")
os.environ.setdefault("GOOGLE_CALENDAR_OAUTH_REDIRECT_URI", "http://localhost:8000/integration/google-calendar/oauth/callback")
os.environ.setdefault("GOOGLE_CALENDAR_ID", "primary")

os.environ.setdefault("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
os.environ.setdefault("LLM_CHAT_MODEL", "gemini-2.0-flash")
os.environ.setdefault("LLM_EXTRACTION_MODEL", "gemini-2.0-flash-lite")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from unittest.mock import AsyncMock

# Pre-load all ORM models so SQLAlchemy's mapper can resolve cross-module
# string references (e.g. Tag.notes → "Note") before any test instantiates a model.
from app.main import app as _app  # noqa: F401
from app.features.organizer.time_off.rules import TimeOff
from app.features.organizer.time_off.service import TimeOffService

TEST_TOKEN = "test-api-token"
AUTH_HEADERS = {"Authorization": f"Bearer {TEST_TOKEN}"}


@pytest.fixture(autouse=True)
def _no_api_request_db_writes(monkeypatch):
    """The app-level request-logging middleware would otherwise try to reach a real DB
    on every TestClient call."""
    monkeypatch.setattr("app.api.request_logging._record_to_db", AsyncMock())


@pytest.fixture(autouse=True)
def _no_time_off(monkeypatch):
    """No day is time off unless a test says so (tests of the lookup itself keep their own reference to it)."""
    monkeypatch.setattr(TimeOffService, "get", AsyncMock(return_value=TimeOff(work_tag="work")))


@pytest.fixture(scope="session")
def app():
    from app.main import app as fastapi_app
    return fastapi_app


@pytest.fixture(scope="session")
def client(app):
    return TestClient(app)


@pytest.fixture
def auth_headers():
    return AUTH_HEADERS.copy()


@pytest.fixture
def mock_session():
    return AsyncMock()


@pytest.fixture
async def db_session():
    """A session on a real, migrated Postgres (``TEST_DATABASE_URL``) for ``@pytest.mark.db`` tests.
    Everything the test writes lives in an outer transaction that is rolled back afterwards."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
            try:
                yield session
            finally:
                await session.close()
                await outer.rollback()
    finally:
        await engine.dispose()


@pytest.fixture
def chat_tuning(monkeypatch):
    """Chat settings (chat.*) on their defaults, for code that reads them through a real-looking session."""
    from app.features.core.chat_settings.schemas import ChatSettingsRead
    from app.features.core.chat_settings.service import ChatSettingsService

    settings = ChatSettingsRead(
        history_limit=10, memory_limit=5, memory_threshold=0.6, temperature=0.35, recall_threshold=0.5, recall_limit=8,
        memory_dedup_threshold=0.85, memory_importance_bump=0.1, intent_threshold=0.7, intent_shortlist_floor=0.4,
        intent_shortlist_k=5,
    )
    monkeypatch.setattr(ChatSettingsService, "get", AsyncMock(return_value=settings))
    return settings
