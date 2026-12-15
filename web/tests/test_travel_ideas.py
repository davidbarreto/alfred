import re

import httpx
import pytest

CITY = {"id": 3, "name": "Seville", "country": {"id": 1, "name": "Spain", "code": "ES"}}


def _price(id=1, total="450.00", observed_on="2026-12-10", source="booking", **kw):
    return {
        "id": id, "idea_id": 5, "observed_on": observed_on, "depart_date": "2027-03-12", "return_date": "2027-03-16", "nights": 4,
        "city_id": None, "flights_eur": "150.00", "stay_eur": "300.00", "other_eur": None, "total_eur": total, "source": source,
        "url": None, "note": None, "created_at": "2026-12-10T00:00:00Z", **kw,
    }


def _figures(latest=None, **kw):
    return {
        "count": 1 if latest else 0, "lowest": latest, "latest": latest, "normal_eur": None, "normal_basis_count": 1 if latest else 0,
        "normal_enough": False, "latest_vs_normal_pct": None, "target_met": None, "notes": [], **kw,
    }


def _idea(id=5, **kw):
    idea = {
        "id": id, "title": "Seville weekend", "status": "idea", "dropped_reason": None, "region": None, "cities": [CITY],
        "window_start": "2027-03-10", "window_end": "2027-03-20", "nights_min": 3, "nights_max": 4, "season": None, "year": None,
        "strategy": "plan", "target_price_eur": None, "target_discount_pct": None, "travelers": "partner, child", "budget_eur": "900.00",
        "estimated_cost_eur": None, "estimate_breakdown": None, "estimated_on": None, "notes": None, "source": "advisor", "trip_id": None,
        "tags": ["city break"], "airports": None, "max_flight_hours": None, "direct_only": None, "likes": None, "dislikes": None,
        "profile_notes": None, "created_at": "2026-12-10T00:00:00Z", "updated_at": "2026-12-10T00:00:00Z", "figures": _figures(),
        "prices": [], "effective_profile": {
            "airports": {"value": ["LIS"], "source": "profile"}, "max_flight_hours": {"value": 4, "source": "profile"},
            "direct_only": {"value": False, "source": "profile"}, "likes": {"value": ["beach"], "source": "profile"},
            "dislikes": {"value": [], "source": "profile"}, "notes": {"value": "", "source": "profile"},
            "travelers": [{"relation": "child", "birth_year": 2019, "age": 8}], "with_kids": True,
        },
    }
    idea.update(kw)
    return idea


def _route(mock_api, routes):
    routes = {"/travel/ideas": [], "/travel/tags": [], "/travel/trips": [], "/travel/settings": None, "/finance/tags": [], **routes}

    async def get(path, params=None):
        value = routes[path] if path in routes else next(
            (routes[p] for p in sorted(routes, key=len, reverse=True) if path.startswith(p)), None)
        if callable(value):
            value = value(params or {})
        if isinstance(value, Exception):
            raise value
        return value

    mock_api["get"].side_effect = get


def _status_error(status, detail):
    request = httpx.Request("POST", "http://api/x")
    return httpx.HTTPStatusError("error", request=request, response=httpx.Response(status, request=request, json={"detail": detail}))


class TestIdeasOnTheTravelPage:
    def test_the_card_shows_five_and_links_to_all(self, client, mock_api):
        _route(mock_api, {"/travel/ideas": [_idea(id=i, title=f"Idea {i}") for i in range(1, 8)]})
        html = client.get("/travel").text
        assert 'id="travel-ideas"' in html and html.count('id="idea-') == 5
        assert "See all 7 ideas" in html and 'href="/travel/ideas"' in html

    def test_an_empty_card_still_offers_the_page(self, client, mock_api):
        _route(mock_api, {})
        html = client.get("/travel").text
        assert 'id="travel-ideas"' in html and "No ideas here yet." in html and "See all" not in html.split('id="travel-ideas"')[1].split("travel-settings")[0]

    def test_a_trip_page_does_not_break_when_ideas_are_unavailable(self, client, mock_api):
        _route(mock_api, {"/travel/ideas": _status_error(500, "x")})
        assert client.get("/travel").status_code == 200


class TestIdeasPage:
    def test_lists_every_matching_idea_with_price_and_target(self, client, mock_api):
        met = _idea(id=1, title="Lisbon trip", target_price_eur="500.00", figures=_figures(_price(), target_met=True), status="shortlisted")
        _route(mock_api, {"/travel/ideas": [met, _idea(id=2, title="Rome city break")]})
        html = client.get("/travel/ideas?status=all").text
        assert "Lisbon trip" in html and "Rome city break" in html and "target met" in html and "last price 450 €" in html and "target 500 €" in html
        params = mock_api["get"].await_args_list[0].args[1] if len(mock_api["get"].await_args_list[0].args) > 1 else mock_api["get"].await_args_list[0].kwargs["params"]
        assert params["status"] == "all"

    def test_an_unknown_status_falls_back_to_the_open_ideas(self, client, mock_api):
        _route(mock_api, {})
        client.get("/travel/ideas?status=bogus")
        calls = [c for c in mock_api["get"].await_args_list if c.args[0] == "/travel/ideas"]
        assert calls[0].kwargs["params"]["status"] == "active"

    def test_the_city_filter_is_passed_on(self, client, mock_api):
        _route(mock_api, {})
        html = client.get("/travel/ideas?city=3").text
        assert "Clear city filter" in html
        calls = [c for c in mock_api["get"].await_args_list if c.args[0] == "/travel/ideas"]
        assert calls[0].kwargs["params"]["city"] == 3


class TestIdeaPage:
    def test_detail_shows_where_when_the_profile_and_who_goes(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/5": _idea(airports="opo", effective_profile={
            **_idea()["effective_profile"], "airports": {"value": ["OPO"], "source": "idea"}}), "/travel/ideas/5/links": []})
        html = client.get("/travel/ideas/5").text
        assert "Seville weekend" in html and 'href="/places/cities/3"' in html and "900 €" in html
        assert "child" in html and "ages 8" in html
        profile = html.split('id="idea-profile"')[1].split('id="idea-prices"')[0]
        assert "OPO" in profile and "this idea" in profile and "4 h" in profile
        assert "Booked: create the trip" in html and 'id="book-dialog"' in html

    def test_prices_are_capped_at_five_with_a_link_to_the_rest(self, client, mock_api):
        prices = [_price(id=i, total=str(100 + i), observed_on=f"2026-12-{i:02d}") for i in range(1, 8)]
        idea = _idea(prices=prices, figures=_figures(prices[-1], lowest=prices[0], target_met=True), target_price_eur="400.00")
        _route(mock_api, {"/travel/ideas/5": idea, "/travel/ideas/5/links": []})
        html = client.get("/travel/ideas/5").text
        assert len(re.findall(r'id="price-\d+"', html)) == 5 and "See all 7 prices" in html and 'href="/travel/ideas/5/prices"' in html
        assert "107 €" in html and "met" in html
        # newest first
        assert html.index('id="price-7"') < html.index('id="price-3"')

    def test_not_enough_data_for_a_normal_price_is_said(self, client, mock_api):
        idea = _idea(prices=[_price()], figures=_figures(_price(), notes=["Not enough data for a normal price: 1 comparable observation(s), 5 needed (same parts, nights and month)."]))
        _route(mock_api, {"/travel/ideas/5": idea, "/travel/ideas/5/links": []})
        html = client.get("/travel/ideas/5").text
        assert "not enough data" in html and "1 of 5 comparable" in html

    def test_a_booked_idea_links_to_its_trip_and_hides_the_booking_button(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/5": _idea(status="booked", trip_id=9), "/travel/ideas/5/links": []})
        html = client.get("/travel/ideas/5").text
        assert 'href="/travel/9"' in html and 'id="book-idea"' not in html

    def test_a_dropped_idea_shows_why(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/5": _idea(status="dropped", dropped_reason="too far"), "/travel/ideas/5/links": []})
        assert "Dropped: too far" in client.get("/travel/ideas/5").text

    def test_links_use_the_shared_card_with_the_idea_as_owner(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/5": _idea(), "/travel/ideas/5/links": []})
        html = client.get("/travel/ideas/5").text
        assert 'data-owner-kind="idea" data-owner-id="5"' in html and 'id="web-link-dialog"' in html

    def test_an_unknown_idea_is_a_404_page(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/9": None, "/travel/ideas/9/links": []})
        resp = client.get("/travel/ideas/9")
        assert resp.status_code == 404 and "does not exist" in resp.text

    def test_all_prices_page(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/5": _idea(prices=[_price(id=1), _price(id=2, total="400.00")])})
        html = client.get("/travel/ideas/5/prices").text
        assert "450 €" in html and "400 €" in html and 'href="/travel/ideas/5"' in html

    def test_all_prices_of_an_unknown_idea_goes_back_to_the_list(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/9": None})
        resp = client.get("/travel/ideas/9/prices", follow_redirects=False)
        assert resp.status_code == 302 and resp.headers["location"] == "/travel/ideas"

    def test_all_links_page_is_the_shared_one(self, client, mock_api):
        _route(mock_api, {"/travel/ideas/5": _idea(), "/travel/ideas/5/links": []})
        html = client.get("/travel/ideas/5/links").text
        assert 'data-owner-kind="idea"' in html and 'href="/travel/ideas/5"' in html


class TestIdeaWrites:
    def test_create_turns_city_names_into_ids(self, client, mock_api):
        _route(mock_api, {"/location/cities": [CITY, {**CITY, "id": 8, "name": "Seville East"}]})
        mock_api["post"].return_value = {"id": 5}
        resp = client.post("/travel/ideas", json={"title": "x", "cities": "Seville, 12"})
        assert resp.status_code == 200
        mock_api["post"].assert_awaited_once_with("/travel/ideas", json={"title": "x", "city_ids": [3, 12]})

    def test_an_unknown_city_name_is_a_400_and_nothing_is_posted(self, client, mock_api):
        _route(mock_api, {"/location/cities": []})
        resp = client.post("/travel/ideas", json={"title": "x", "cities": "Atlantis"})
        assert resp.status_code == 400 and "Atlantis" in resp.json()["error"]
        mock_api["post"].assert_not_awaited()

    def test_an_ambiguous_city_name_is_refused(self, client, mock_api):
        _route(mock_api, {"/location/cities": [CITY, {**CITY, "id": 8}]})
        resp = client.post("/travel/ideas", json={"title": "x", "cities": "Seville"})
        assert resp.status_code == 400 and "several" in resp.json()["error"]

    def test_update_without_cities_is_passed_through(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 5}
        client.patch("/travel/ideas/5", json={"status": "shortlisted"})
        mock_api["patch"].assert_awaited_once_with("/travel/ideas/5", json={"status": "shortlisted"})

    def test_backend_errors_are_relayed(self, client, mock_api):
        mock_api["patch"].side_effect = _status_error(422, "window_start and window_end go together")
        resp = client.patch("/travel/ideas/5", json={"window_start": "2027-03-01"})
        assert resp.status_code == 422 and "go together" in resp.json()["error"]

    @pytest.mark.parametrize("method,path,api_path,body", [
        ("post", "/travel/ideas/5/book", "/travel/ideas/5/book", {"trip_id": 9}),
        ("post", "/travel/ideas/5/prices", "/travel/ideas/5/prices", {"flights_eur": "80", "source": "web"}),
        ("post", "/travel/ideas/5/links", "/travel/ideas/5/links", {"url": "https://example.com/a"}),
    ])
    def test_writes_are_forwarded(self, client, mock_api, method, path, api_path, body):
        mock_api[method].return_value = {"id": 1}
        assert client.post(path, json=body).status_code == 200
        mock_api[method].assert_awaited_once_with(api_path, json=body)

    def test_deletes_are_forwarded(self, client, mock_api):
        mock_api["delete"].return_value = None
        client.delete("/travel/ideas/5/prices/2")
        mock_api["delete"].assert_awaited_with("/travel/ideas/5/prices/2")
        client.delete("/travel/ideas/5")
        mock_api["delete"].assert_awaited_with("/travel/ideas/5")


class TestIdeasOnACityPage:
    def test_the_city_page_lists_its_ideas_capped_with_a_link_to_the_rest(self, client, mock_api):
        from test_place_geo import _route as route_city

        routes = {
            "/location/cities/4": {"id": 4, "name": "Alpha", "country": {"id": 2, "name": "Examplia", "code": None}, "latitude": None,
                                   "longitude": None, "has_cover": False, "default_tag_names": None},
            "/travel/cities/4/links": [], "/travel/cities/4/legs": [], "/location/countries": [], "/location/places": [],
            "/travel/ideas": [_idea(id=i, title=f"Idea {i}") for i in range(1, 8)],
        }
        from test_place_geo import _travel_city
        routes["/travel/cities/4"] = _travel_city()
        route_city(mock_api, routes)
        html = client.get("/places/cities/4").text
        assert 'id="city-ideas"' in html and "See all 7 ideas" in html and "/travel/ideas?city=4&status=all" in html
