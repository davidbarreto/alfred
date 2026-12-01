import httpx
import pytest

from app.shared.google_auth import google_reauth_url

_SIGN_IN = "https://accounts.google.com/o/oauth2/auth?client_id=x"


def _backend(authorized: bool | None, url: str | None = _SIGN_IN, pages: tuple = ()):
    """api.get side effect: the given status and sign-in URL for any Google integration."""
    async def _get(path, params=None, **kwargs):
        if path.endswith("/status"):
            if authorized is None:
                raise httpx.ConnectError("down")
            return {"authorized": authorized}
        if path.endswith("/oauth/url"):
            return {"url": url} if url else {}
        return list(pages)
    return _get


class TestGoogleReauthUrl:
    async def test_unauthorized_returns_the_sign_in_url(self, mock_api):
        mock_api["get"].side_effect = _backend(authorized=False)

        assert await google_reauth_url("google-calendar") == _SIGN_IN
        paths = [call.args[0] for call in mock_api["get"].await_args_list]
        assert paths == ["/integration/google-calendar/status", "/integration/google-calendar/oauth/url"]

    async def test_authorized_returns_none_without_fetching_the_url(self, mock_api):
        mock_api["get"].side_effect = _backend(authorized=True)

        assert await google_reauth_url("google-contacts") is None
        assert mock_api["get"].await_count == 1

    async def test_unreachable_backend_returns_none(self, mock_api):
        mock_api["get"].side_effect = _backend(authorized=None)

        assert await google_reauth_url("google-calendar") is None

    async def test_missing_sign_in_url_returns_none(self, mock_api):
        mock_api["get"].side_effect = _backend(authorized=False, url=None)

        assert await google_reauth_url("google-calendar") is None


class TestPagesShowTheWarning:
    @pytest.mark.parametrize("page, service", [("/calendar/", "Calendar"), ("/contacts/", "Contacts")])
    def test_lost_connection_shows_warning_with_sign_in_link(self, client, mock_api, page, service):
        mock_api["get"].side_effect = _backend(authorized=False)

        html = client.get(page).text

        assert f"The connection with Google {service} was lost" in html
        assert f'href="{_SIGN_IN}"' in html

    @pytest.mark.parametrize("page", ["/calendar/", "/contacts/"])
    def test_connected_shows_no_warning(self, client, mock_api, page):
        mock_api["get"].side_effect = _backend(authorized=True)

        html = client.get(page).text

        assert "Sign in to Google" not in html

    def test_calendar_asks_about_the_calendar_integration(self, client, mock_api):
        mock_api["get"].side_effect = _backend(authorized=True)

        client.get("/calendar/")

        paths = [call.args[0] for call in mock_api["get"].await_args_list]
        assert "/integration/google-calendar/status" in paths
        assert "/integration/google-contacts/status" not in paths
