import httpx
import pytest


def _favourite(id=1, name="The Examples", **kw):
    base = {
        "id": id, "kind": "band", "name": name, "categories": None, "rating": "like", "state": "confirmed",
        "family": False, "source": "manual", "external_id": None, "score": None,
    }
    base.update(kw)
    return base


def _routes(confirmed=(), suggested=(), spotify=None):
    def fake_get(path, params=None):
        if path == "/integration/spotify/status":
            return spotify or {"configured": True, "authorized": False}
        if path == "/culture/favourites":
            return list(suggested if params.get("state") == "suggested" else confirmed)
        if path == "/integration/spotify/oauth/url":
            return {"url": "https://example.com/authorize"}
        raise AssertionError(path)

    return fake_get


class TestFavouritesPage:
    def test_lists_favourites_and_offers_to_connect(self, client, mock_api):
        mock_api["get"].side_effect = _routes([_favourite()])
        response = client.get("/culture/favourites")
        assert response.status_code == 200
        assert "The Examples" in response.text and "/culture/spotify/connect" in response.text

    def test_suggestions_are_capped_at_five_with_a_link_to_all(self, client, mock_api):
        mock_api["get"].side_effect = _routes(
            suggested=[_favourite(i, f"Suggested {i}", state="suggested", source="spotify") for i in range(1, 8)],
            spotify={"configured": True, "authorized": True},
        )
        page = client.get("/culture/favourites").text
        assert "Suggested 5" in page and "Suggested 6" not in page
        assert "See all 7" in page and "spotify-import" in page

    def test_filters_reach_the_backend_and_pages_follow(self, client, mock_api):
        mock_api["get"].side_effect = _routes([_favourite(i, f"Band {i}") for i in range(51)])
        page = client.get("/culture/favourites?kind=band&q=ex&state=nope").text
        params = mock_api["get"].await_args_list[0].kwargs["params"]
        assert params == {"kind": "band", "q": "ex", "state": "confirmed", "limit": 51, "offset": 0}
        assert "offset=50" in page and "Band 50" not in page

    def test_backend_down(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")
        assert "unavailable" in client.get("/culture/favourites").text

    def test_suggestions_page(self, client, mock_api):
        mock_api["get"].side_effect = _routes(suggested=[_favourite(state="suggested")])
        page = client.get("/culture/favourites/suggestions").text
        assert "Confirm" in page and "The Examples" in page


class TestActions:
    def test_add_and_update_are_forwarded(self, client, mock_api):
        mock_api["post"].return_value = {"created": True}
        mock_api["patch"].return_value = {}
        assert client.post("/culture/favourites", json={"name": "x", "kind": "band"}).status_code == 200
        assert client.patch("/culture/favourites/3", json={"rating": "love"}).status_code == 200
        mock_api["patch"].assert_awaited_with("/culture/favourites/3", json={"rating": "love"})

    def test_remove_sets_the_state(self, client, mock_api):
        mock_api["patch"].return_value = {}
        client.delete("/culture/favourites/3")
        mock_api["patch"].assert_awaited_with("/culture/favourites/3", json={"state": "removed"})
        mock_api["delete"].assert_not_awaited()

    def test_spotify_connect_import_and_disconnect(self, client, mock_api):
        mock_api["get"].side_effect = _routes()
        response = client.get("/culture/spotify/connect", follow_redirects=False)
        assert response.headers["location"] == "https://example.com/authorize"
        mock_api["post"].return_value = {"message": "ok", "skipped": None}
        assert client.post("/culture/spotify/import").json()["message"] == "ok"
        assert client.delete("/culture/spotify").status_code == 200
        mock_api["delete"].assert_awaited_once_with("/integration/spotify")

    def test_home_redirects(self, client, mock_api):
        response = client.get("/culture", follow_redirects=False)
        assert response.headers["location"] == "/culture/favourites"
