import httpx


def _http_error(status: int, detail: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://api/integration/google-contacts/sync")
    response = httpx.Response(status, json={"detail": detail}, request=request)
    return httpx.HTTPStatusError("error", request=request, response=response)


class TestSyncWithGoogle:
    def test_posts_to_the_backend_and_returns_the_count(self, client, mock_api):
        mock_api["post"].return_value = {"synced": 42}

        resp = client.post("/contacts/sync")

        assert resp.status_code == 200
        assert resp.json() == {"synced": 42}
        mock_api["post"].assert_awaited_once_with("/integration/google-contacts/sync", timeout=55.0)

    def test_relays_the_backend_message(self, client, mock_api):
        mock_api["post"].side_effect = _http_error(409, "Google Contacts not authorized.")

        resp = client.post("/contacts/sync")

        assert resp.status_code == 409
        assert "not authorized" in resp.json()["error"]

    def test_backend_unreachable_is_a_502(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ReadTimeout("timed out")

        resp = client.post("/contacts/sync")

        assert resp.status_code == 502
        assert resp.json() == {"error": "Sync with Google Contacts failed."}

    def test_page_has_the_sync_button(self, client, mock_api):
        mock_api["get"].return_value = []

        resp = client.get("/contacts/")

        assert 'onclick="syncGoogleContacts()"' in resp.text
        assert 'id="sync-google-result"' in resp.text
