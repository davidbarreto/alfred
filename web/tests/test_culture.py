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

def _show(id=1, **kw):
    base = {
        "id": id, "category": "concert", "title": f"Show {id}", "city": {"id": 7, "name": "Exampleville"},
        "venue_place_id": None, "venue_name": "Example Hall", "starts_on": "2027-03-10", "start_time": "21:00:00",
        "ends_on": None, "on_sale_at": None, "book_by": None, "price_eur": None, "price_seen_on": None, "url": None,
        "reason": None, "status": "new", "dismissed_reason": None, "show_grade": None, "performers": [],
        "visit_date": None, "visit_time": None, "outcome": None, "venue_grade": None, "trip_id": None,
        "trip_name": None,
    }
    base.update(kw)
    return base


_BUDGET = {
    "year": 2027, "tag": "events", "from_date": "2027-01-01", "to_date": "2027-12-31", "budget_eur": "240.00",
    "spent_eur": "50.00", "committed_eur": "30.00", "left_eur": "160.00", "unpriced_booked": 0, "travel": None,
}


def _shows(new=(), event=None):
    def fake_get(path, params=None):
        if path == "/culture/budget":
            return _BUDGET
        if path == "/culture/events":
            return list(new) if params.get("status") == "new" else []
        if path == f"/culture/events/{(event or {}).get('id')}":
            return event
        raise httpx.ConnectError("missing")

    return fake_get


class TestShowPages:
    def test_overview_caps_each_list_and_links_the_money(self, client, mock_api):
        mock_api["get"].side_effect = _shows(new=[_show(i) for i in range(1, 8)])
        page = client.get("/culture").text
        assert "Show 5<" in page and "Show 6<" not in page
        assert "/culture/shows?view=new" in page and "See all 7" in page
        assert "160.00 EUR left" in page and "tags=events" in page

    def test_full_list_page(self, client, mock_api):
        mock_api["get"].side_effect = _shows(new=[_show(i) for i in range(1, 8)])
        page = client.get("/culture/shows?view=new").text
        assert "Show 7" in page
        assert mock_api["get"].await_args.kwargs["params"] == {"status": "new", "past": False, "limit": 51, "offset": 0}

    def test_an_open_show_offers_booking(self, client, mock_api):
        mock_api["get"].side_effect = _shows(event=_show(url="https://www.example.com/tickets"))
        page = client.get("/culture/events/1").text
        assert "I bought a ticket" in page and 'data-action="interested"' in page and "example.com" in page

    def test_a_past_booking_asks_whether_you_went(self, client, mock_api):
        booked = _show(status="booked", outcome="ask", visit_date="2027-03-10", trip_id=4, trip_name="Trip")
        mock_api["get"].side_effect = _shows(event=booked)
        page = client.get("/culture/events/1").text
        assert "I went" in page and "Did not go" in page and "/travel/4" in page
        assert "I bought a ticket" not in page

    def test_missing_show(self, client, mock_api):
        mock_api["get"].side_effect = _shows()
        assert client.get("/culture/events/9").status_code == 404

    def test_actions_are_forwarded(self, client, mock_api):
        mock_api["post"].return_value = {"clashes": []}
        assert client.post("/culture/events/1/book", json={"date": "2027-03-10"}).status_code == 200
        mock_api["post"].assert_awaited_with("/culture/events/1/book", json={"date": "2027-03-10"})
        assert client.post("/culture/events/1/delete", json={}).status_code == 404
