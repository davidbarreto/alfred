"""Google re-authorization link for pages backed by a Google integration (Calendar, Contacts)."""
import logging

from app.shared.forward import safe_get

logger = logging.getLogger(__name__)


async def google_reauth_url(integration: str) -> str | None:
    """The Google sign-in URL when `integration` (e.g. "google-calendar") is not authorized, else None.

    The backend drops the stored token when Google reports it expired or revoked, so an
    unauthorized status means the link needs renewing. An unreachable backend shows no button.
    """
    status = await safe_get(f"/integration/{integration}/status")
    if not isinstance(status, dict) or status.get("authorized", True):
        return None
    link = await safe_get(f"/integration/{integration}/oauth/url")
    if not isinstance(link, dict) or not link.get("url"):
        logger.warning("Portal: %s is not authorized but no sign-in URL came back", integration)
        return None
    return link["url"]
