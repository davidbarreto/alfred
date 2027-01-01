import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.working_memory.keys import GOOGLE_AUTH_CHECK_MARKER
from app.features.core.working_memory.repository import WorkingMemoryRepository
from app.features.core.working_memory.schemas import WorkingMemoryCreate, WorkingMemoryFilters
from app.integrations.google_oauth.client import GoogleOAuthClient, GoogleTokenExpiredError
from app.integrations.oauth_tokens.repository import delete_oauth_token, get_oauth_token

logger = logging.getLogger(__name__)

_CHECK_EVERY = timedelta(hours=24)


class GoogleAuthService:
    """Whether a stored Google authorization still works, confirmed with Google at most once a day."""

    def __init__(self, session: AsyncSession, client_id: str, client_secret: str, verify: bool = True) -> None:
        self._session = session
        self._client_id = client_id
        self._client_secret = client_secret
        self._verify = verify
        self._working_memory_repo = WorkingMemoryRepository(session)

    async def is_authorized(self, provider: str) -> bool:
        token = await get_oauth_token(self._session, provider)
        if token is None:
            return False
        if not self._verify:
            return True

        key = f"{GOOGLE_AUTH_CHECK_MARKER}:{provider}"
        if await self._working_memory_repo.list(WorkingMemoryFilters(key=key, expired="active", limit=1)):
            return True

        client = GoogleOAuthClient(provider, self._client_id, self._client_secret, token.refresh_token)
        try:
            await client.verify()
        except GoogleTokenExpiredError:
            await delete_oauth_token(self._session, provider)
            logger.info("Removed expired Google token: provider=%s", provider)
            return False
        except httpx.HTTPError as exc:
            # Google being unreachable says nothing about the token: keep it and check again next time.
            logger.warning("Google authorization check failed: provider=%s error=%s", provider, type(exc).__name__)
            return True

        await self._working_memory_repo.upsert(
            WorkingMemoryCreate(key=key, value="ok", expires_at=datetime.now(timezone.utc) + _CHECK_EVERY)
        )
        return True
