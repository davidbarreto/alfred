from datetime import date
from urllib.parse import parse_qs

import httpx
import pytest

from app.templates_config import _short_date


def _trip(id=1, status="upcoming", tags=None, **kw):
    return {
        "id": id, "name": kw.get("name", "Example trip"), "start_date": "2026-12-17", "end_date": "2026-12-24",
        "travelers": kw.get("travelers"), "preferences": None, "checklist_note_id": None, "notes": kw.get("notes"),
        "default_tag_names": None, "tags": tags or [], "status": status,
        "cities": kw.get("cities", []), "countries": kw.get("countries", []),
        "created_at": "2026-11-01T00:00:00Z", "updated_at": "2026-11-01T00:00:00Z",
    }


def _leg(id=1):
    return {
        "id": id, "trip_id": 1, "mode": "flight", "origin": "Alpha", "destination": "Beta", "origin_code": None,
        "destination_code": None, "departs_at": "2026-12-17T06:00:00Z", "arrives_at": "2026-12-17T09:00:00Z",
        "departs_tz": "UTC", "arrives_tz": "Europe/Stockholm", "departs_local": "2026-12-17T06:00:00",
        "arrives_local": "2026-12-17T10:00:00", "carrier": "XX", "number": "12", "booking_ref": "ABC123",
        "booking_url": None, "seat": "1A", "notes": None, "check_flight_url": "https://www.google.com/search?q=flight+XX+12",
    }


def _city(name="Beta", country="Testland", code=None):
    return {"id": 1, "name": name, "country": {"id": 1, "name": country, "code": code}}


def _place(**kw):
    place = {"id": 3, "kind": "hotel", "name": "Hotel Example", "city": _city("Beta"), "maps_url": None,
             "latitude": None, "longitude": None, "address": None, "notes": None, "maps_link": "https://maps.example/x",
             "tags": [], "grade": None, "grade_count": 0}
    place.update(kw)
    return place


def _visit(id=11, status="planned", day="2026-12-18", grade=None, **kw):
    return {
        "id": id, "place_id": 3, "place": {"id": 3, "kind": "restaurant", "name": "Cafe Example", "city": _city("Beta"),
                                          "maps_url": None, "latitude": None, "longitude": None, "maps_link": "https://maps.example/c"},
        "trip_id": 1, "trip_name": "Example trip", "status": status, "visit_date": day,
        "visit_time": kw.get("time", "20:00:00"), "notes": kw.get("notes"), "grade": grade,
    }


def _stay(id=7):
    return {
        "id": id, "trip_id": 1, "place_id": 3, "place": _place(), "check_in_at": "2026-12-17T14:00:00Z",
        "check_out_at": "2026-12-19T10:00:00Z", "timezone": "Europe/Stockholm",
        "check_in_local": "2026-12-17T15:00:00", "check_out_local": "2026-12-19T11:00:00",
        "booking_ref": None, "booking_url": None, "notes": None, "grade": 4,
    }


def _visit_row(id=11, local="2026-12-18T20:00:00", **kw):
    row = {"kind": "visit", "at": f"{local}Z", "local": local, "timezone": "UTC", "title": "Cafe Example",
           "ref_id": id, "links": {"map": "https://maps.example/c"}, "city": _city("Beta"), "status": "planned", "timed": True}
    row.update(kw)
    return row


def _detail(**kw):
    detail = {
        **_trip(), "legs": [_leg()], "stays": [_stay()],
        "timeline": [
            {"kind": "leg", "at": "2026-12-17T06:00:00Z", "local": "2026-12-17T06:00:00", "timezone": "UTC",
             "title": "Alpha → Beta", "subtitle": "flight · XX 12", "ref_id": 1,
             "links": {"directions": "https://maps.example/dir", "check_flight": "https://example.com/flight"}},
            {"kind": "check_in", "at": "2026-12-17T14:00:00Z", "local": "2026-12-17T15:00:00",
             "timezone": "Europe/Stockholm", "title": "Check in: Hotel Example", "subtitle": "Beta", "ref_id": 7,
             "links": {"map": "https://maps.example/x", "cafes": "https://maps.example/c", "luggage": "https://maps.example/l"}},
        ],
        "warnings": [{"kind": "long_wait_before_check_in", "message": "Arrives 5 h before check-in", "leg_id": 1, "stay_id": 7}],
        "leave_home_at": None, "visits": [], "hidden_visit_count": 0,
    }
    detail.update(kw)
    return detail


def _route(mock_api, routes):
    routes = {"/travel/trips/1/other-events": [], "/travel/trips/1/links": [], "/travel/places/3/links": [], "/travel/cities/1/links": [], "/travel/countries/1/links": [], "/travel/trips/1/forecast": None, "/travel/trips/1/while-away": None, "/travel/trips/1/unlinked-transactions": [], "/travel/trips/1/tagged-transactions": {"transactions": [], "cost": None}, "/organizer/notes": [], "/organizer/locations": [], "/travel/tags": [], "/travel/ideas": [], "/finance/tags": [], **routes}

    async def get(path, params=None):
        for prefix in sorted(routes, key=len, reverse=True):
            if path == prefix or path.startswith(prefix):
                value = routes[prefix]
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected GET {path}")

    mock_api["get"].side_effect = get


def _status_error(status, detail):
    request = httpx.Request("POST", "http://api/x")
    return httpx.HTTPStatusError("error", request=request, response=httpx.Response(status, request=request, json={"detail": detail}))


def test_short_date():
    assert _short_date("2026-12-17") == "17 Dec 2026"
    assert _short_date("2026-12-17T10:00:00") == "17 Dec 2026"
    assert _short_date(None) == ""
    assert _short_date("garbage") == "garbage"


class TestTripsPage:
    def test_lists_trips_with_status_and_tags(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [_trip(tags=["Family"], travelers="Test travelers")], "/travel/tags": [{"id": 1, "name": "Family", "trip_count": 1}], "/travel/settings": None})
        html = client.get("/travel").text
        assert "Example trip" in html and "17 Dec 2026" in html and "upcoming" in html
        assert "Family" in html and 'href="/travel/1"' in html

    def test_trip_shows_its_cities_and_countries_below_the_title(self, client, mock_api):
        trip = _trip(cities=["Alpha", "Beta"], countries=["Examplia"])
        _route(mock_api, {"/travel/trips": [trip, _trip(id=2)], "/travel/tags": [], "/travel/settings": None})
        html = client.get("/travel/list").text
        assert html.count("data-trip-places") == 1
        assert "Alpha, Beta · Examplia" in html and html.index("Example trip") < html.index("Alpha, Beta")

    def test_city_and_country_filters_autocomplete_from_the_trip_locations(self, client, mock_api):
        _route(mock_api, {"/travel/trips/locations": {"cities": ["Alpha", "Beta"], "countries": ["Examplia"]},
                          "/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        html = client.get("/travel").text
        assert 'name="city" value="" list="city-options"' in html and 'name="country" value="" list="country-options"' in html
        assert '<option value="Alpha">' in html and '<option value="Examplia">' in html

    def test_filters_still_render_when_locations_are_unavailable(self, client, mock_api):
        _route(mock_api, {"/travel/trips/locations": _status_error(500, "x"), "/travel/trips": [], "/travel/tags": [],
                          "/travel/settings": None})
        assert 'id="city-options"' in client.get("/travel").text

    def test_default_filter_is_current_and_page_size_plus_one(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        client.get("/travel")
        params = dict(mock_api["get"].await_args_list[0].kwargs["params"])
        assert params["status"] == "current" and params["limit"] == 21

    def test_filters_are_forwarded(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        client.get("/travel/list?status=past&tag=Family&tag=Work&q=ex&date_from=2026-01-01")
        params = mock_api["get"].await_args_list[0].kwargs["params"]
        assert ("status", "past") in params and ("tag", "Family") in params and ("tag", "Work") in params
        assert ("q", "ex") in params and ("date_from", "2026-01-01") in params

    def test_tag_filter_is_a_chip_input_not_checkboxes(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [{"id": 1, "name": "Family"}, {"id": 2, "name": "Work"}],
                          "/travel/settings": None})
        html = client.get("/travel?tag=Family").text
        assert 'type="checkbox" name="tag"' not in html
        assert 'name="tags" value="Family"' in html and "data-known-only" in html
        assert "data-known='[\"Family\", \"Work\"]'" in html

    def test_comma_separated_tags_are_forwarded_as_repeated_tags(self, client, mock_api):
        _route(mock_api, {"/travel/trips": []})
        client.get("/travel/list?tags=Family, Work,&tag=Family")
        params = mock_api["get"].await_args_list[0].kwargs["params"]
        assert [v for k, v in params if k == "tag"] == ["Family", "Work"]

    def test_list_remembers_the_filters_in_a_cookie(self, client, mock_api):
        _route(mock_api, {"/travel/trips": []})
        resp = client.get("/travel/list?status=past&tags=Family&city=Lisbon&offset=20")
        cookie = resp.cookies.get("travel_trip_filters")
        assert cookie and "offset" not in cookie
        assert parse_qs(cookie.strip('"')) == {"status": ["past"], "city": ["Lisbon"], "tag": ["Family"]}

    def test_page_without_filters_uses_the_remembered_ones(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [{"id": 1, "name": "Family"}], "/travel/settings": None})
        client.cookies.set("travel_trip_filters", "status=past&tag=Family&city=Lisbon")
        html = client.get("/travel").text
        params = mock_api["get"].await_args_list[0].kwargs["params"]
        assert ("status", "past") in params and ("tag", "Family") in params and ("city", "Lisbon") in params
        assert 'name="city" value="Lisbon"' in html and 'name="tags" value="Family"' in html
        assert '<option value="past" selected>' in html

    def test_explicit_filters_win_over_the_remembered_ones(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        client.cookies.set("travel_trip_filters", "status=past&tag=Family")
        client.get("/travel?status=all")
        params = mock_api["get"].await_args_list[0].kwargs["params"]
        assert ("status", "all") in params and ("tag", "Family") not in params

    def test_unknown_status_falls_back_to_current(self, client, mock_api):
        _route(mock_api, {"/travel/trips": []})
        client.get("/travel/list?status=bogus")
        assert ("status", "current") in mock_api["get"].await_args_list[0].kwargs["params"]

    def test_pagination_next_keeps_filters(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [_trip(id=i) for i in range(1, 23)]})
        html = client.get("/travel/list?status=all&tag=Family").text
        assert html.count('id="trip-') == 20
        assert "offset=20" in html and "tag=Family" in html and "Previous" not in html

    def test_second_page_has_previous(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [_trip()]})
        html = client.get("/travel/list?offset=20").text
        assert "Previous" in html and "offset=0" in html

    def test_empty_state(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        assert "No trips match" in client.get("/travel").text

    def test_backend_down(self, client, mock_api):
        _route(mock_api, {"/travel": httpx.ConnectError("down")})
        resp = client.get("/travel")
        assert resp.status_code == 200 and "unavailable" in resp.text

    def test_requires_login(self, anon_client):
        assert anon_client.get("/travel", follow_redirects=False).status_code == 302

    def test_nav_link_present(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        assert 'href="/travel"' in client.get("/travel").text


class TestTripListSpend:
    def test_spend_chip_links_to_the_trips_charges(self, client, mock_api):
        trip = {**_trip(), "spend_eur": "1240.40", "spend_unconverted": 2}
        _route(mock_api, {"/travel/trips": [trip]})
        html = client.get("/travel/list").text
        assert "data-trip-spend" in html and "1,240 €" in html and "2 unconverted" in html
        assert "/travel/charges?scope=trip&id=1&part=overall" in html
        # The card opens through its title, so the chip is not a link nested inside another link.
        assert 'href="/travel/1" class="after:absolute after:inset-0"' in html and '<a href="/travel/1" class="card' not in html

    def test_no_chip_without_spend(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [{**_trip(), "spend_eur": "0.00", "spend_unconverted": 0}, _trip(id=2)]})
        assert "data-trip-spend" not in client.get("/travel/list").text

    def test_trips_page_links_to_insights(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        assert 'href="/travel/insights"' in client.get("/travel").text


def _year(year, **kw):
    base = {
        "year": year, "trips": 2, "days": 10, "nights": 8, "cities": 3, "countries": 2, "new_cities": 1,
        "new_countries": 0, "places_visited": 5, "legs": 4,
        "legs_by_mode": {"flight": 2, "train": 1, "bus": 0, "ferry": 0, "car": 1, "other": 0},
        "spend": {"total_eur": "1500.00", "linked_eur": "1200.00", "tagged_eur": "300.00",
                  "by_kind": {"flight": "700.00", "lodging": "500.00"}, "unconverted_count": 1},
    }
    base.update(kw)
    return base


def _insights(years):
    totals = {k: v for k, v in _year(0).items() if k != "year"}
    return {"include_upcoming": False, "tags": [], "years": years, "totals": {**totals, "trips": 7, "legs": 9}}


class TestInsightsPage:
    def _get(self, client, mock_api, insights, url="/travel/insights"):
        _route(mock_api, {"/travel/trips/insights": insights, "/travel/tags": [{"id": 1, "name": "family"}]})
        return client.get(url)

    def _params(self, mock_api):
        call = next(c for c in mock_api["get"].await_args_list if c.args[0] == "/travel/trips/insights")
        return call.kwargs["params"]

    def test_tiles_link_to_their_sources(self, client, mock_api):
        html = self._get(client, mock_api, _insights([_year(2024), _year(2025)])).text
        assert 'id="stat-trips"' in html and 'href="/travel?status=all"' in html
        assert 'href="/places/countries"' in html and 'href="/places/cities"' in html
        assert 'href="/places?view=visited"' in html and "1,500 €" in html and "of 9 legs" in html

    def test_chart_data_per_year(self, client, mock_api):
        html = self._get(client, mock_api, _insights([_year(2024), _year(2025, trips=5)])).text
        assert '"years": [2024, 2025]' in html and '"trips": [2, 5]' in html
        assert '"legs": [["flight", [2, 2]], ["train", [1, 1]], ["car", [1, 1]]]' in html
        assert '"spend": [["flight", [700.0, 700.0]], ["lodging", [500.0, 500.0]]]' in html
        assert '"tagged": [300.0, 300.0]' in html and "chart-spend" in html

    def test_table_lists_years_newest_first_with_links_to_their_trips(self, client, mock_api):
        html = self._get(client, mock_api, _insights([_year(2024), _year(2025)])).text
        assert html.index('data-year="2025"') < html.index('data-year="2024"')
        assert 'href="/travel?status=all&date_from=2025-01-01&date_to=2025-12-31"' in html
        assert "(1 new)" in html

    def test_empty_state(self, client, mock_api):
        html = self._get(client, mock_api, _insights([])).text
        assert 'id="insights-empty"' in html and "chart-trips" not in html

    def test_backend_down(self, client, mock_api):
        html = self._get(client, mock_api, _status_error(500, "x")).text
        assert "unavailable right now" in html

    def test_filters_are_sent_and_remembered(self, client, mock_api):
        resp = self._get(client, mock_api, _insights([]), "/travel/insights?upcoming=1&upcoming=0&tags=Family, work")
        params = self._params(mock_api)
        assert ("include_upcoming", "true") in params and ("tag", "Family") in params and ("tag", "work") in params
        cookie = resp.cookies.get("travel_insights_filters")
        assert parse_qs(cookie.strip('"')) == {"upcoming": ["1"], "tag": ["Family", "work"]}

    def test_unchecked_upcoming_overrides_the_cookie(self, client, mock_api):
        client.cookies.set("travel_insights_filters", "upcoming=1&tag=family")
        self._get(client, mock_api, _insights([]), "/travel/insights?upcoming=0&tags=")
        params = self._params(mock_api)
        assert ("include_upcoming", "false") in params and not [p for p in params if p[0] == "tag"]

    def test_page_without_filters_uses_the_remembered_ones(self, client, mock_api):
        client.cookies.set("travel_insights_filters", "upcoming=1&tag=family")
        html = self._get(client, mock_api, _insights([])).text
        params = self._params(mock_api)
        assert ("include_upcoming", "true") in params and ("tag", "family") in params
        assert 'value="1" class="checkbox checkbox-sm" checked' in html and 'name="tags" value="family"' in html

    def test_tag_filter_carries_to_the_trip_links(self, client, mock_api):
        html = self._get(client, mock_api, _insights([_year(2025)]), "/travel/insights?tags=family").text
        assert 'href="/travel?status=all&amp;tag=family"' in html


class TestTripPage:
    def test_renders_timeline_warnings_legs_and_stays(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": [_place()]})
        html = client.get("/travel/1").text
        assert "Alpha → Beta" in html and "Check in: Hotel Example" in html
        assert "Arrives 5 h before check-in" in html
        assert "06:00" in html and "15:00" in html
        assert "Check flight" in html and "Cafes nearby" in html and "Luggage storage" in html
        assert "Ref ABC123" in html and "Grade 4/5" in html
        legs = html[html.index('id="leg-'):]
        assert 'href="https://www.google.com/search?q=flight+XX+12"' in legs

    def test_stay_card_links_to_the_places_map(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": [_place()]})
        html = client.get("/travel/1").text
        stay_card = html[html.index('id="stay-'):]
        assert 'href="https://maps.example/x"' in stay_card[: stay_card.index("Edit")]

    def test_timeline_rows_with_warnings_are_highlighted(self, client, mock_api):
        detail = _detail()
        detail["timeline"][0]["warnings"] = ["Arrives 5 h before check-in"]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        html = client.get("/travel/1").text
        # the timeline row plus the leg and stay the default warning points at
        assert html.count("data-warning-row") == 3

    def test_timeline_tints_rows_by_city_and_labels_each_change_of_city(self, client, mock_api):
        detail = _detail()
        other = _visit_row(12, local="2026-12-18T22:00:00", title="Bar Example", city={**_city("Gamma"), "id": 9})
        detail["timeline"] = [_visit_row(11, local="2026-12-18T20:00:00"), other]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        html = client.get("/travel/1").text
        assert html.count('class="place-head"') == 2 and html.count("place-row") >= 2

    def test_timeline_has_no_city_labels_for_a_single_city(self, client, mock_api):
        detail = _detail()
        detail["timeline"] = [_visit_row(11), _visit_row(12, local="2026-12-18T22:00:00")]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'class="place-head"' not in html and "place-row" in html

    def test_visits_card_tints_rows_by_city_and_labels_each_change_of_city(self, client, mock_api):
        other = _visit(13, time="22:00:00")
        other["place"] = {**other["place"], "city": {**_city("Gamma"), "id": 9}}
        detail = _detail(visits=[_visit(11), other, _visit(14, day=None), {**other, "id": 15, "visit_date": None}, _visit(16, day=None)])
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        card = client.get("/travel/1").text.split('id="visits"')[1].split('id="travelers"')[0]
        # one label per city on the day, and one per city among the undated visits (grouped by city)
        assert card.count('class="place-head"') == 4 and card.count("place-row") == 5

    def test_visits_card_has_no_city_labels_for_a_single_city(self, client, mock_api):
        detail = _detail(visits=[_visit(11), _visit(12)])
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        card = client.get("/travel/1").text.split('id="visits"')[1].split('id="travelers"')[0]
        assert 'class="place-head"' not in card and card.count("place-row") == 2

    def test_checklist_note_picker_lists_notes_and_preselects_the_linked_one(self, client, mock_api):
        detail = _detail(checklist_note_id=5)
        notes = [{"id": 4, "title": "Packing", "content": "socks"}, {"id": 5, "title": "Pre-trip", "content": "passport\nvisa"}]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": [],
                          "/organizer/notes/5": notes[1], "/organizer/notes": notes})
        html = client.get("/travel/1").text
        assert '<select name="checklist_note_id"' in html
        assert '<option value="5" selected>Pre-trip</option>' in html and '<option value="4" >Packing</option>' in html
        assert 'id="checklist-note"' in html and "Checklist note: <strong>Pre-trip</strong>" in html and "passport" in html

    def test_unavailable_linked_note_is_kept_selectable(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(checklist_note_id=9), "/travel/places": [],
                          "/organizer/notes/9": None})
        html = client.get("/travel/1").text
        assert '<option value="9" selected>#9</option>' in html
        assert "Checklist note #9 (archived or unavailable)" in html

    def test_no_linked_note_shows_no_note_line(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'id="checklist-note"' not in html and '<option value="">None</option>' in html

    def test_travelers_is_a_textarea_shown_on_its_own_lines(self, client, mock_api):
        detail = _detail()
        detail["travelers"] = "Ana, 34, partner\nLeo, 5, son"
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        html = client.get("/travel/1").text
        assert '<textarea name="travelers"' in html and "Leo, 5, son" in html

    def test_trip_page_offers_the_map_download(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'href="/travel/1/map.csv"' in html and 'href="/travel/1/map.csv?scope=visited"' in html
        assert 'href="/travel/1/map.csv?scope=planned"' in html and 'href="/travel/1/map.csv?scope=missed"' in html

    def test_long_timeline_is_cut_with_a_link_to_the_full_page(self, client, mock_api):
        detail = _detail()
        detail["timeline"] = [
            {**detail["timeline"][0], "title": f"Step {n}", "local": f"2026-12-{10 + n:02d}T06:00:00"} for n in range(12)
        ]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        html = client.get("/travel/1").text
        assert "Step 7" in html and "Step 8" not in html
        assert 'href="/travel/1/timeline"' in html and "See all 12 steps" in html

    @pytest.mark.parametrize("path", ["/travel/1", "/travel/1/timeline"])
    def test_timeline_highlights_todays_day(self, client, mock_api, monkeypatch, path):
        detail = _detail()
        detail["timeline"][0]["local"] = "2026-12-17T06:00:00"
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        monkeypatch.setattr("app.routes.travel.local_today", lambda: date(2026, 12, 17))
        assert client.get(path).text.count("data-today-row") == 1
        monkeypatch.setattr("app.routes.travel.local_today", lambda: date(2026, 12, 16))
        assert "data-today-row" not in client.get(path).text

    def test_while_away_and_ideas_cards_show_an_empty_state(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1/cards/more").text + client.get("/travel/1").text
        assert 'id="while-away"' in html and "No birthdays, tasks or recurring charges" in html
        assert 'id="ideas"' in html and "No ideas left to plan" in html

    def test_short_timeline_has_no_see_all_link(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        assert "See all" not in client.get("/travel/1").text

    def test_timeline_page_lists_every_step(self, client, mock_api):
        detail = _detail()
        detail["timeline"] = [
            {**detail["timeline"][0], "title": f"Step {n}", "local": f"2026-12-{10 + n:02d}T06:00:00"} for n in range(12)
        ]
        _route(mock_api, {"/travel/trips/1": detail})
        html = client.get("/travel/1/timeline").text
        assert "Step 0" in html and "Step 11" in html and "See all" not in html

    def test_timeline_page_for_unknown_trip_redirects(self, client, mock_api):
        _route(mock_api, {"/travel/trips/9": None})
        resp = client.get("/travel/9/timeline", follow_redirects=False)
        assert resp.status_code == 302 and resp.headers["location"] == "/travel"

    def test_groups_timeline_by_local_day(self, client, mock_api):
        detail = _detail()
        detail["timeline"][1]["local"] = "2026-12-18T09:00:00"
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
        html = client.get("/travel/1").text
        assert "17 Dec 2026" in html and "18 Dec 2026" in html

    def test_no_warnings_block_when_clean(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(warnings=[]), "/travel/places": []})
        assert 'id="warnings"' not in client.get("/travel/1").text

    def test_empty_trip_explains_what_to_add(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(legs=[], stays=[], timeline=[], warnings=[]), "/travel/places": []})
        assert "Nothing booked yet" in client.get("/travel/1").text

    def test_unknown_trip_redirects_to_the_list(self, client, mock_api):
        _route(mock_api, {"/travel/trips/9": httpx.HTTPStatusError("x", request=httpx.Request("GET", "http://a"), response=httpx.Response(404))})
        resp = client.get("/travel/9", follow_redirects=False)
        assert resp.status_code == 302 and resp.headers["location"] == "/travel"

    def test_stay_form_offers_known_hotels(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": [_place()]})
        assert 'value="3"' in client.get("/travel/1").text


class TestCities:
    def test_search_forwards_the_query_to_the_backend(self, client, mock_api):
        mock_api["get"].return_value = [_city("Alpha")]
        resp = client.get("/travel/cities/search?q= alp ")
        assert resp.status_code == 200 and resp.json()[0]["name"] == "Alpha"
        mock_api["get"].assert_awaited_once_with("/location/cities", params={"q": "alp"})

    def test_search_failure_is_502(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")
        assert client.get("/travel/cities/search?q=al").status_code == 502

    def test_create_is_proxied_and_a_conflict_is_relayed(self, client, mock_api):
        body = {"name": "Alpha", "country": "Testland", "country_code": "TL"}
        mock_api["post"].return_value = _city("Alpha")
        assert client.post("/travel/cities", json=body).status_code == 200
        mock_api["post"].assert_awaited_once_with("/location/cities", json=body)
        mock_api["post"].side_effect = _status_error(409, "Alpha already exists in Testland")
        resp = client.post("/travel/cities", json=body)
        assert resp.status_code == 409 and "already exists" in resp.json()["error"]


class TestLegFormCities:
    def test_each_end_has_a_city_picker_and_the_new_city_dialog_exists(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": [_place()]})
        html = client.get("/travel/1").text
        for name in ("origin_city_text", "origin_city_id", "destination_city_text", "destination_city_id", 'id="city-dialog"'):
            assert name in html
        assert "/static/js/travel-city-picker.js" in html

    def test_a_stay_shows_its_places_city_name(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": [_place()]})
        assert "Hotel Example (Beta)" in client.get("/travel/1").text


class TestWrites:
    @pytest.mark.parametrize("path,api_path", [("/travel/trips", "/travel/trips"), ("/travel/legs", "/travel/legs"),
                                               ("/travel/travelers", "/travel/travelers"),
                                               ("/travel/stays", "/travel/stays"), ("/travel/places", "/travel/places")])
    def test_post_is_proxied(self, client, mock_api, path, api_path):
        mock_api["post"].return_value = {"id": 5}
        resp = client.post(path, json={"name": "x"})
        assert resp.status_code == 200 and resp.json() == {"id": 5}
        mock_api["post"].assert_awaited_once_with(api_path, json={"name": "x"})

    @pytest.mark.parametrize("kind", ["trips", "legs", "stays", "travelers"])
    def test_patch_is_proxied(self, client, mock_api, kind):
        mock_api["patch"].return_value = {"id": 5}
        assert client.patch(f"/travel/{kind}/5", json={"notes": "n"}).status_code == 200
        mock_api["patch"].assert_awaited_once_with(f"/travel/{kind}/5", json={"notes": "n"})

    @pytest.mark.parametrize("kind", ["trips", "legs", "stays", "travelers"])
    def test_delete_is_proxied(self, client, mock_api, kind):
        mock_api["delete"].return_value = None
        assert client.delete(f"/travel/{kind}/5").status_code == 200
        mock_api["delete"].assert_awaited_once_with(f"/travel/{kind}/5")

    def test_backend_error_message_is_relayed(self, client, mock_api):
        mock_api["post"].side_effect = _status_error(422, "arrives_at cannot be before departs_at")
        resp = client.post("/travel/legs", json={})
        assert resp.status_code == 422 and resp.json() == {"error": "arrives_at cannot be before departs_at"}

    def test_unreachable_backend_is_502(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ConnectError("down")
        assert client.post("/travel/trips", json={}).status_code == 502


class TestSettings:
    def test_page_summarises_the_settings_with_a_link(self, client, mock_api):
        settings = {"airport_buffer_min": 150, "home_to_airport_min": 40, "snooze_other_events": True,
                    "home_city": {"id": 4, "name": "Alpha", "country": _country()}}
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": settings})
        html = client.get("/travel").text
        card = html.split('id="travel-settings"')[1]
        assert "at the airport 150 min before, 40 min ride" in card and "home city Alpha" in card
        assert "other events snoozed" in card and 'href="/settings#travel"' in card

    def test_settings_form_moved_to_the_settings_page(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": {"airport_buffer_min": 150, "home_to_airport_min": 40}})
        html = client.get("/travel").text
        assert 'name="airport_buffer_min"' not in html and 'id="travel-settings-form"' not in html
        assert 'id="city-dialog"' not in html and "home city not set" in html

    def test_page_works_when_settings_are_unavailable(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": httpx.ConnectError("down")})
        resp = client.get("/travel")
        assert resp.status_code == 200 and 'id="travel-settings"' not in resp.text


def test_timeline_shows_the_leave_home_item(client, mock_api):
    detail = _detail()
    detail["timeline"].insert(0, {
        "kind": "leave_home", "at": "2026-12-17T03:00:00Z", "local": "2026-12-17T03:00:00", "timezone": "UTC",
        "title": "Leave home for the airport", "subtitle": "Alpha → Beta", "ref_id": 1, "links": {},
    })
    _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": []})
    html = client.get("/travel/1").text
    assert "Leave home for the airport" in html and "ti-door-exit" in html


class TestVisitsCard:
    def test_visits_are_grouped_by_day_with_undated_last(self, client, mock_api):
        visits = [_visit(id=1, day="2026-12-18"), _visit(id=2, day="2026-12-19", status="visited", grade=4), _visit(id=3, day=None, time=None)]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(visits=visits), "/travel/places": [_place()]})
        html = client.get("/travel/1").text
        assert html.index("18 Dec 2026") < html.index("19 Dec 2026") < html.index("No day yet")
        assert "Cafe Example" in html and "20:00" in html and "4/5" in html

    def test_planned_visit_offers_visited_and_missed(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(visits=[_visit()]), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'data-status="visited"' in html and 'data-status="missed"' in html

    def test_visited_visit_offers_no_status_shortcuts(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(visits=[_visit(status="visited", grade=5)]), "/travel/places": []})
        assert 'class="btn btn-xs btn-ghost mark-visit"' not in client.get("/travel/1").text

    def test_empty_visits_card_explains_itself(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        assert "Nothing planned" in client.get("/travel/1").text

    def test_hidden_visits_offer_a_toggle(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(hidden_visit_count=3), "/travel/places": []})
        html = client.get("/travel/1").text
        assert "Show 3 planned/missed" in html and "all_visits=1" in html

    def test_toggle_asks_the_backend_for_everything(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(status="past"), "/travel/places": []})
        html = client.get("/travel/1?all_visits=1").text
        assert mock_api["get"].await_args_list[0].kwargs["params"] == {"all_visits": "true"}
        assert "Hide planned/missed" in html

    def test_visit_dialog_offers_known_places(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": [_place(id=9, name="Museum Example", kind="museum")]})
        html = client.get("/travel/1").text
        assert 'id="visit-dialog"' in html and "Museum Example" in html and 'name="place_kind"' in html


class TestVisitAndPlaceWrites:
    def test_visit_post_patch_delete_are_proxied(self, client, mock_api):
        mock_api["post"].return_value = {"id": 1}
        mock_api["patch"].return_value = {"id": 1}
        mock_api["delete"].return_value = None
        assert client.post("/travel/visits", json={"place_id": 3}).status_code == 200
        assert client.patch("/travel/visits/1", json={"status": "visited"}).status_code == 200
        assert client.delete("/travel/visits/1").status_code == 200
        mock_api["post"].assert_awaited_once_with("/travel/visits", json={"place_id": 3})
        mock_api["patch"].assert_awaited_once_with("/travel/visits/1", json={"status": "visited"})
        mock_api["delete"].assert_awaited_once_with("/travel/visits/1")

def _cost(total="120.00", count=1, unconverted=0, **kw):
    return {"total_eur": total, "transaction_count": count, "unconverted_count": unconverted, **kw}


def _costs(**kw):
    costs = {
        "total": _cost("250.00", 3, 1), "tagged": _cost("0.00", 0), "overall": _cost("250.00", 3, 1),
        "by_kind": [{"kind": "flight", **_cost("120.00")}, {"kind": "lodging", **_cost("130.00", 2, 1)}],
        "legs": [{"id": 1, **_cost("120.00")}],
        "stays": [{"id": 7, **_cost("130.00", 2, 1)}],
        "visits": [{"id": 11, **_cost("35.50")}],
    }
    costs.update(kw)
    return costs


class TestCosts:
    def test_trip_page_shows_total_kinds_and_per_item_costs(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": _costs(), "/travel/trips/1": _detail(visits=[_visit()]), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'id="trip-costs"' in html and "250.00 €" in html and "each counted once" in html
        assert "1 without an EUR amount yet" in html
        assert "flight: <a" in html and "<strong>120.00 €</strong>" in html and "<strong>130.00 €</strong>" in html
        assert "120.00 €" in html.split('id="leg-1"')[1].split("</div>")[0]
        assert "1 unconverted" in html.split('id="stay-7"')[1].split("</div>")[0]
        assert "35.50 €" in html.split('id="visit-11"')[1].split("</div>")[0]

    def test_no_cost_card_without_linked_transactions(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": _costs(total=_cost("0.00", 0), legs=[], stays=[], visits=[]),
                          "/travel/trips/1": _detail(), "/travel/places": []})
        assert 'id="trip-costs"' not in client.get("/travel/1").text

    def test_page_still_renders_when_costs_are_unavailable(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": httpx.ConnectError("down"), "/travel/trips/1": _detail(), "/travel/places": []})
        resp = client.get("/travel/1")
        assert resp.status_code == 200 and 'id="trip-costs"' not in resp.text

    def test_every_item_offers_the_transactions_dialog(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(visits=[_visit()]), "/travel/places": []})
        html = client.get("/travel/1").text
        for kind in ("legs", "stays", "visits"):
            assert f'data-kind="{kind}"' in html
        assert 'id="tx-dialog"' in html

class TestTransactionLinkProxies:
    def test_search_needs_a_query(self, client, mock_api):
        resp = client.get("/travel/transactions/search?q=")
        assert resp.json() == [] and not mock_api["get"].await_count

    def test_search_uses_the_finance_search(self, client, mock_api):
        mock_api["get"].return_value = [{"id": 9}]
        assert client.get("/travel/transactions/search?q=flight").json() == [{"id": 9}]
        mock_api["get"].assert_awaited_once_with("/finance/transactions", params={"search": "flight", "limit": 10})

    def test_search_backend_down(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")
        assert client.get("/travel/transactions/search?q=x").status_code == 502

    def test_list_link_unlink_are_proxied(self, client, mock_api):
        mock_api["get"].return_value = {"transactions": [], "cost": _cost("0.00", 0)}
        mock_api["post"].return_value = {"transactions": [], "cost": _cost()}
        mock_api["delete"].return_value = None
        assert client.get("/travel/links/legs/4").status_code == 200
        assert client.post("/travel/links/stays/4", json={"transaction_id": 9}).status_code == 200
        assert client.delete("/travel/links/visits/4/9").status_code == 200
        mock_api["get"].assert_awaited_once_with("/travel/legs/4/transactions")
        mock_api["post"].assert_awaited_once_with("/travel/stays/4/transactions", json={"transaction_id": 9})
        mock_api["delete"].assert_awaited_once_with("/travel/visits/4/transactions/9")

    def test_unknown_link_kind_never_reaches_the_backend(self, client, mock_api):
        assert client.get("/travel/links/trips/4").status_code == 404
        assert not mock_api["get"].await_count

    def test_transfer_refusal_is_relayed(self, client, mock_api):
        mock_api["post"].side_effect = _status_error(422, "Transfers can't be linked to a trip")
        resp = client.post("/travel/links/legs/4", json={"transaction_id": 9})
        assert resp.status_code == 422 and "Transfers" in resp.json()["error"]


class TestDefaultTagsAndCalendarImport:
    def test_apply_trip_tags_forwards_the_rows(self, client, mock_api):
        mock_api["post"].return_value = {"tags": ["travel"], "added": 1}
        body = {"before": 1, "after": 0, "items": [{"transaction_id": 4, "marked": True, "place": "review"}]}
        assert client.post("/travel/trips/1/apply-default-tags", json=body).json()["added"] == 1
        mock_api["post"].assert_awaited_once_with("/travel/trips/1/apply-default-tags", json=body)

    def test_trip_tags_preview_forwards_the_extra_days(self, client, mock_api):
        mock_api["get"].return_value = {"trip_id": 1, "tags": ["travel"], "candidates": []}
        assert client.get("/travel/trips/1/default-tags/preview?before=2&after=3").json()["tags"] == ["travel"]
        mock_api["get"].assert_awaited_once_with("/travel/trips/1/default-tags/preview", params={"before": 2, "after": 3})

    def test_trip_page_has_the_apply_tags_dialog(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/places": [], "/travel/trips/1": _detail(default_tag_names="travel")})
        html = client.get("/travel/1").text
        assert 'id="tags-dialog"' in html and "default-tags/preview" in html and 'id="tags-before"' in html

    def test_apply_button_only_when_the_trip_has_default_tags_or_stays(self, client, mock_api):
        routes = {"/travel/trips/1/costs": None, "/travel/places": []}
        _route(mock_api, {**routes, "/travel/trips/1": {**_detail(), "stays": []}})
        assert 'id="apply-tags"' not in client.get("/travel/1").text
        _route(mock_api, {**routes, "/travel/trips/1": _detail()})
        assert 'id="apply-tags"' in client.get("/travel/1").text
        _route(mock_api, {**routes, "/travel/trips/1": _detail(default_tag_names="Travel, Hotel")})
        assert 'id="apply-tags"' in client.get("/travel/1").text

    def test_calendar_events_are_proxied(self, client, mock_api):
        mock_api["get"].return_value = [{"event_id": 1}]
        assert client.get("/travel/trips/1/calendar-events").json() == [{"event_id": 1}]
        mock_api["get"].assert_awaited_once_with("/travel/trips/1/calendar-events")

    def test_trip_page_has_the_import_button_and_dialog(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'id="import-calendar"' in html and 'id="calendar-dialog"' in html


def _recap(**kw):
    recap = {
        "trip_id": 1, "name": "Example trip", "start_date": "2031-12-17", "end_date": "2031-12-24", "status": "past", "days": 8,
        "leg_count": 2, "stay_count": 1, "visits_visited": 3, "visits_missed": 1, "visits_planned": 2,
        "cities": ["Lisbon", "Porto"], "countries": ["Portugal"],
        "spend": _cost("250.00", 3, 1), "spend_tagged": _cost("0.00", 0), "spend_overall": _cost("250.00", 3, 1), "spend_by_kind": [{"kind": "flight", **_cost("120.00")}],
        "to_complete": [
            {"kind": "visit", "id": 11, "place_id": 31, "place_name": "Cafe Example", "day": "2031-12-19", "missing": ["grade", "notes"]},
            {"kind": "stay", "id": 7, "place_id": 3, "place_name": "Hotel Example", "day": None, "missing": ["grade"]},
        ],
        "highlights": [{"kind": "visit", "id": 12, "place_id": 32, "place_name": "Museum Example", "grade": 5}],
    }
    recap.update(kw)
    return recap


class TestRecapPage:
    def test_shows_numbers_highlights_and_what_is_left(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/recap": _recap()})
        html = client.get("/travel/1/recap").text
        assert "250.00 €" in html and "1 not in EUR yet" in html and "8 days" in html
        assert "Lisbon, Porto" in html and "Portugal" in html and "flight: <strong>120.00 €</strong>" in html
        assert "1 missed · 2 never done" in html
        assert "Museum Example" in html and "5/5" in html
        assert "grade and notes missing" in html and "grade missing" in html and 'href="/places/31"' in html

    def test_each_missing_item_links_to_its_edit_dialog_on_the_trip_page(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/recap": _recap()})
        html = client.get("/travel/1/recap").text
        assert "/travel/1?all_visits=1&amp;edit=visit-11&amp;back=/travel/1/recap" in html or "edit=visit-11&back=/travel/1/recap" in html
        assert "edit=stay-7" in html

    def test_nothing_left_to_write_down(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/recap": _recap(to_complete=[], highlights=[])})
        html = client.get("/travel/1/recap").text
        assert "Every visit and stay has a grade and notes" in html and 'id="recap-highlights"' not in html

    def test_unfinished_trip_says_so(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/recap": _recap(status="upcoming")})
        assert "not finished yet" in client.get("/travel/1/recap").text

    def test_unknown_trip_goes_back_to_the_trip_page(self, client, mock_api):
        _route(mock_api, {"/travel/trips/9/recap": httpx.HTTPStatusError("x", request=httpx.Request("GET", "http://a"), response=httpx.Response(404))})
        resp = client.get("/travel/9/recap", follow_redirects=False)
        assert resp.status_code == 302 and resp.headers["location"] == "/travel/9"

    def test_trip_page_links_to_the_recap(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        assert 'href="/travel/1/recap"' in client.get("/travel/1").text


class TestSearchFilters:
    def test_trip_city_and_country_filters_are_forwarded(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [_trip()]})
        client.get("/travel/list?status=all&city=Lisbon&country=Portugal")
        params = mock_api["get"].await_args_list[0].kwargs["params"]
        assert ("city", "Lisbon") in params and ("country", "Portugal") in params

    def test_trip_pagination_keeps_city_and_country(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [_trip(id=i) for i in range(1, 23)]})
        html = client.get("/travel/list?city=Lisbon&country=Portugal").text
        assert "city=Lisbon" in html and "country=Portugal" in html and "offset=20" in html

    def test_trip_filter_inputs_are_prefilled(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": None})
        html = client.get("/travel?city=Lisbon&country=Portugal").text
        assert 'name="city" value="Lisbon"' in html and 'name="country" value="Portugal"' in html

class TestAirportPicker:
    def test_trip_page_loads_picker_script(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert "/static/js/airport-input.js" in html and html.count("initTerminalInput({") == 2

    def test_airport_data_is_served_with_zones(self, client):
        rows = client.get("/static/js/airports.json").json()
        by_code = {row[0]: row for row in rows}
        assert by_code["OPO"][1] == "Porto" and by_code["OPO"][4] == "Europe/Lisbon"
        assert by_code["LHR"][4] == "Europe/London" and by_code["ARN"][4] == "Europe/Stockholm"
        assert all(len(row) == 5 and len(row[0]) == 3 and row[4] for row in rows)

    def test_station_data_is_served_with_zones_and_codes_that_fit_the_leg_column(self, client):
        rows = client.get("/static/js/stations.json").json()
        by_code = {row[0]: row for row in rows if row[0]}
        assert by_code["9430007"][1:4] == ["Lisboa Santa Apolónia", "PT", "Europe/Lisbon"]
        assert all(len(row) == 6 and len(row[0]) <= 8 and row[1] and len(row[2]) == 2 and "/" in row[3] for row in rows)

    def test_airport_rail_stations_and_stations_without_a_uic_code_are_listed(self, client):
        names = {row[1] for row in client.get("/static/js/stations.json").json()}
        assert {"Schiphol Airport", "Frankfurt (M) Flughafen Fernbf", "Lisboa Oriente"} <= names

    def test_place_forms_load_city_picker(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert html.index("/static/js/airport-input.js") < html.index("/static/js/travel-visits.js")
        assert "initCityInput" in html and "initCityInput" in client.get("/static/js/airport-input.js").text


class TestTripMapDownload:
    def test_csv_has_one_row_per_pin(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/map": {"trip_id": 1, "name": "T", "points": [
            {"name": "Hotel Example", "address": "Hotel Example, Lisbon", "category": "lodging", "status": "visited", "description": "Stay 02 Mar"},
            {"name": "OPO airport", "address": "OPO airport", "category": "airport", "status": "planned", "description": None},
        ]}})
        resp = client.get("/travel/1/map.csv")
        assert resp.headers["content-type"].startswith("text/csv") and "attachment" in resp.headers["content-disposition"]
        lines = resp.text.strip().splitlines()
        assert lines[0] == "Name,Address,Category,Status,Description"
        assert lines[1] == 'Hotel Example,"Hotel Example, Lisbon",lodging,visited,Stay 02 Mar'
        assert lines[2] == "OPO airport,OPO airport,airport,planned,"
        assert "map.csv" in resp.headers["content-disposition"] and "visited" not in resp.headers["content-disposition"]

    def test_visited_scope_is_forwarded_and_named_in_the_file(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/map": {"trip_id": 1, "name": "T", "points": []}})
        resp = client.get("/travel/1/map.csv?scope=visited")
        assert mock_api["get"].await_args.kwargs["params"] == {"scope": "visited"}
        assert "map-visited.csv" in resp.headers["content-disposition"]

    def test_each_scope_is_forwarded_and_named_in_the_file(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/map": {"trip_id": 1, "name": "T", "points": []}})
        for scope in ("planned", "visited", "missed"):
            resp = client.get(f"/travel/1/map.csv?scope={scope}")
            assert mock_api["get"].await_args.kwargs["params"] == {"scope": scope}
            assert f"map-{scope}.csv" in resp.headers["content-disposition"]

    def test_unknown_scope_falls_back_to_all(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/map": {"trip_id": 1, "name": "T", "points": []}})
        client.get("/travel/1/map.csv?scope=whatever")
        assert mock_api["get"].await_args.kwargs["params"] == {"scope": "all"}

    def test_unknown_trip_redirects_to_the_trip_page(self, client, mock_api):
        _route(mock_api, {"/travel/trips/9/map": None})
        resp = client.get("/travel/9/map.csv", follow_redirects=False)
        assert resp.status_code == 302 and resp.headers["location"] == "/travel/9"


class TestChecklist:
    def test_the_template_is_edited_in_settings_not_here(self, client, mock_api):
        settings = {"airport_buffer_min": 120, "home_to_airport_min": 45, "home_city": None, "snooze_other_events": False}
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/travel/settings": settings})
        html = client.get("/travel").text
        assert 'id="checklist-card"' not in html and 'href="/settings#travel"' in html
        assert "/travel/checklist-template" not in [c.args[0] for c in mock_api["get"].await_args_list]

    def test_generate_proxies_to_the_backend(self, client, mock_api):
        mock_api["post"].return_value = {"created": ["a (T)"], "skipped": []}
        assert client.post("/travel/trips/1/checklist").json() == {"created": ["a (T)"], "skipped": []}


class TestTimelineHomeOffset:
    def test_offset_and_sleep_hint_are_shown(self, client, mock_api):
        timeline = _detail()["timeline"]
        timeline[0].update(home_offset="-3h", sleep_hint="-3h behind home: expect jet lag, try to sleep on local time")
        _route(mock_api, {"/travel/trips/1": _detail(timeline=timeline), "/travel/trips/1/costs": None})
        html = client.get("/travel/1/timeline").text
        assert "(-3h vs home)" in html and "expect jet lag" in html


class TestIdeas:
    def test_ideas_card_lists_undated_places_by_city(self, client, mock_api):
        idea = _visit(21, day=None)
        idea["trip_id"] = None
        ideas = [{"city": "Beta", "visits": [idea]}]
        _route(mock_api, {"/travel/trips/1": _detail(ideas=ideas), "/travel/places": [], "/travel/trips/1/costs": None})
        html = client.get("/travel/1").text
        assert "Ideas to plan" in html and "Cafe Example" in html and "wishlist" in html and "Plan on day" in html

    def test_empty_state_without_ideas(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(ideas=[]), "/travel/places": [], "/travel/trips/1/costs": None})
        assert "No ideas left to plan" in client.get("/travel/1").text


class TestVisitEvents:
    def test_delete_forwards_the_event_choice(self, client, mock_api):
        mock_api["delete"].return_value = None
        assert client.delete("/travel/visits/5?delete_event=true").status_code == 200
        mock_api["delete"].assert_awaited_with("/travel/visits/5?delete_event=true")
        client.delete("/travel/visits/5")
        mock_api["delete"].assert_awaited_with("/travel/visits/5")

    def test_row_shows_the_event_icon_and_marks_the_delete_button(self, client, mock_api):
        visit = _visit(21)
        visit["calendar_event_id"] = 77
        _route(mock_api, {"/travel/trips/1": _detail(visits=[visit]), "/travel/places": [], "/travel/trips/1/costs": None})
        html = client.get("/travel/1").text
        assert "ti-calendar-event" in html and 'data-event="77"' in html


class TestTripPageLayout:
    """The trip page keeps text short: icons for warnings, one menu for the head actions, a section bar."""

    def _html(self, client, mock_api, **kw):
        _route(mock_api, {"/travel/trips/1": _detail(**kw), "/travel/places": [], "/travel/trips/1/costs": None})
        return client.get("/travel/1").text

    def test_head_actions_live_in_one_menu_and_keep_their_ids(self, client, mock_api):
        html = self._html(client, mock_api)
        menu = html[html.index('aria-label="Trip actions"'):html.index('id="generate-checklist-msg"')]
        for needle in ("/travel/1/print", "/travel/1/recap", "map.csv", 'id="import-calendar"', 'id="generate-checklist"',
                       'id="edit-trip-btn"', 'id="delete-trip"'):
            assert needle in menu

    def test_warning_text_is_behind_an_icon_not_printed_in_the_row(self, client, mock_api):
        html = self._html(client, mock_api)
        assert 'class="warn-btn"' in html and "text-amber-900" not in html
        assert 'data-pop-title="Heads up"' in html and 'id="pop-dialog"' in html

    def test_section_bar_links_the_main_sections(self, client, mock_api):
        html = self._html(client, mock_api)
        for anchor in ("#timeline-card", "#visits", "#travelers", "#legs", "#stays"):
            assert f'href="{anchor}"' in html
        assert 'id="legs"' in html and 'id="stays"' in html

    def test_travellers_card_lists_people_with_age_and_needs_and_has_the_editor(self, client, mock_api):
        people = [
            {"id": 3, "trip_id": 1, "label": "grandmother", "age": None, "birth_year": 1950, "age_on_trip": 76,
             "needs": ["no_stairs", "heat_sensitive"]},
            {"id": 4, "trip_id": 1, "label": "child", "age": None, "birth_year": None, "age_on_trip": None, "needs": []},
        ]
        html = self._html(client, mock_api, people=people)
        assert 'id="traveler-3"' in html and "grandmother" in html and "76 y" in html
        assert "no stairs" in html and "heat sensitive" in html
        assert 'id="traveler-4"' in html and "</i> child" in html
        assert 'id="traveler-dialog"' in html and 'id="add-traveler"' in html
        assert 'name="need" value="wheelchair"' in html and 'name="need" value="no_heights"' in html
        assert 'data-url="/travel/travelers/3"' in html

    def test_travellers_card_says_so_when_nobody_is_added(self, client, mock_api):
        html = self._html(client, mock_api)
        assert 'id="travelers"' in html and "Nobody added yet" in html

    def test_ongoing_trip_gets_a_primary_today_button_and_a_day_counter(self, client, mock_api, monkeypatch):
        monkeypatch.setattr("app.routes.travel.local_today", lambda: date(2026, 12, 19))
        html = self._html(client, mock_api, status="ongoing", start_date="2026-12-17", end_date="2026-12-21")
        assert 'btn btn-sm btn-primary" href="/travel/1/today"' in html and "Day 3 of 5" in html


    def test_scripts_carry_a_cache_buster_and_the_menu_script_loads(self, client, mock_api):
        html = self._html(client, mock_api)
        assert '/static/js/travel-detail.js?v=' in html and '/static/js/travel-ui.js?v=' in html

    def test_detail_click_ignores_the_menu_summary(self):
        from pathlib import Path

        script = (Path(__file__).parent.parent / "app/static/js/travel-detail.js").read_text()
        assert "summary" in script.split("closest(")[1].split(")")[0]


class TestTripWhen:
    def test_labels(self, monkeypatch):
        from app.routes.travel import _trip_when

        monkeypatch.setattr("app.routes.travel.local_today", lambda: date(2026, 12, 10))
        assert _trip_when({"start_date": "2026-12-09", "end_date": "2026-12-12"}) == "Day 2 of 4"
        assert _trip_when({"start_date": "2026-12-11", "end_date": "2026-12-12"}) == "Tomorrow"
        assert _trip_when({"start_date": "2026-12-20", "end_date": "2026-12-22"}) == "In 10 days"
        assert _trip_when({"start_date": "2026-12-01", "end_date": "2026-12-09"}) == "Ended yesterday"
        assert _trip_when({"start_date": "2026-11-01", "end_date": "2026-11-10"}) == "Ended 30 days ago"
        assert _trip_when({"start_date": "bad"}) == ""


class TestCurrentTripLink:
    def _trips(self, mock_api, ongoing, upcoming):
        async def get(path, params=None):
            return {"ongoing": ongoing, "upcoming": upcoming}.get(dict(params or []).get("status"), [])

        mock_api["get"].side_effect = get

    def _current(self, mock_api, ongoing, upcoming, **routes):
        _route(mock_api, {"/travel/trips/4": _detail(status="ongoing"), "/travel/trips/4/costs": None, "/travel/places": [],
                          "/travel/trips/4/links": [], "/travel/trips/4/other-events": [], "/travel/trips/4/forecast": None,
                          "/travel/trips/4/while-away": None, "/travel/trips/4/unlinked-transactions": [],
                          "/travel/trips/4/tagged-transactions": {"transactions": [], "cost": None}, **routes})
        routed = mock_api["get"].side_effect

        async def get(path, params=None):
            if path == "/travel/trips":
                return {"ongoing": ongoing, "upcoming": upcoming}.get(dict(params or []).get("status"), [])
            return await routed(path, params=params)

        mock_api["get"].side_effect = get

    @pytest.mark.parametrize("ongoing,upcoming", [([{"id": 4}], [{"id": 9}]), ([], [{"id": 4}])])
    def test_shows_the_current_trip_without_leaving_the_address(self, client, mock_api, ongoing, upcoming):
        self._current(mock_api, ongoing, upcoming)
        response = client.get("/travel/current", follow_redirects=False)
        assert response.status_code == 200 and "Example trip" in response.text
        assert 'href="/travel/current/timeline"' in response.text and 'href="/travel/current/today"' in response.text
        assert "<title>Current trip" in response.text.replace("[DEV] ", "")

    def test_timeline_filters_stay_on_the_current_address(self, client, mock_api):
        self._current(mock_api, [{"id": 4}], [])
        response = client.get("/travel/current/timeline?day=1", follow_redirects=False)
        assert response.status_code == 200
        assert 'href="/travel/current/timeline?day=2"' in response.text and "/travel/4/timeline" not in response.text

    def test_today_variant_stays_on_its_address(self, client, mock_api):
        today = {"trip_id": 4, "trip_name": "Example trip", "date": "2026-12-18", "timezone": "UTC", "next_item": None,
                 "minutes_until_next": None, "visits": [], "items": [], "to_mark": 0}
        self._current(mock_api, [{"id": 4}], [], **{"/travel/trips/4/today": today})
        response = client.get("/travel/current/today?day=3", follow_redirects=False)
        assert response.status_code == 200 and 'href="/travel/current/timeline"' in response.text
        assert 'href="/travel/current/today?day=4"' in response.text

    @pytest.mark.parametrize("path", ["/travel/current", "/travel/current/today", "/travel/current/timeline"])
    def test_without_a_trip_goes_to_the_list(self, client, mock_api, path):
        self._current(mock_api, [], [])
        assert client.get(path, follow_redirects=False).headers["location"] == "/travel"

    def test_list_page_links_to_it(self, client, mock_api):
        _route(mock_api, {"/travel/trips": [], "/travel/tags": [], "/finance/tags": [], "/travel/settings": None,
                          "/travel/trips/locations": {"cities": [], "countries": []}})
        assert 'id="current-trip-link"' in client.get("/travel").text


class TestTodayPage:
    def _today(self, **kw):
        item = {"kind": "leg", "at": "2026-12-18T10:00:00Z", "local": "2026-12-18T11:00:00", "timezone": "UTC",
                "title": "Beta → Gamma", "subtitle": "train", "ref_id": 1, "links": {"directions": "https://maps.example/d"}}
        today = {"trip_id": 1, "trip_name": "Example trip", "date": "2026-12-18", "timezone": "UTC",
                 "next_item": item, "minutes_until_next": 135, "visits": [_visit(11)], "items": [item, _visit_row(11)], "to_mark": 1}
        today.update(kw)
        return today

    def _open(self, client, mock_api, query="", today="2026-12-18", rows=None, **view):
        rows = [_visit_row(11)] if rows is None else rows
        _route(mock_api, {"/travel/trips/1/today": self._today(date=today, **view), "/travel/trips/1": _detail(timeline=rows)})
        return client.get(f"/travel/1/today{query}").text

    def test_shows_the_next_step_with_countdown_and_the_visits_to_mark(self, client, mock_api):
        html = self._open(client, mock_api)
        assert "Beta → Gamma" in html and "in 2 h 15 min" in html and "Cafe Example" in html
        assert "1 to mark" in html and "Visited" in html and "Transit" in html

    def test_empty_day(self, client, mock_api):
        html = self._open(client, mock_api, rows=[], next_item=None, minutes_until_next=None)
        assert "Nothing left on the timeline" in html and "Nothing on today" in html

    def test_before_the_trip_shows_day_one_without_marking(self, client, mock_api):
        rows = [_visit_row(11, "2026-12-17T20:00:00")]
        html = self._open(client, mock_api, today="2026-12-16", rows=rows)
        assert "Cafe Example" in html and "starts tomorrow" in html and 'data-status="visited"' not in html
        assert 'href="/travel/1/today?day=2"' in html and "to mark" not in html

    def test_a_chosen_day_links_its_neighbours_and_back_to_today(self, client, mock_api):
        rows = [_visit_row(11), _visit_row(12, "2026-12-19T10:00:00", title="Museum Example")]
        html = self._open(client, mock_api, "?day=3", rows=rows)
        assert "Museum Example" in html and "Cafe Example" not in html and 'data-status="visited"' not in html
        assert 'href="/travel/1/today?day=2"' in html and 'href="/travel/1/today?day=4"' in html
        assert 'href="/travel/1/today">Today' in html

    def test_an_earlier_day_can_still_be_marked(self, client, mock_api):
        assert 'data-status="visited"' in self._open(client, mock_api, "?day=2", today="2026-12-19")

    def test_the_evening_before_shows_what_happens_that_day(self, client, mock_api):
        rows = [_visit_row(11, "2026-12-16T21:00:00", title="Night train")]
        assert "Night train" in self._open(client, mock_api, today="2026-12-16", rows=rows)

    @pytest.mark.parametrize("query", ["?day=0", "?day=99", "?day=abc"])
    def test_unknown_day_shows_today(self, client, mock_api, query):
        assert "Cafe Example" in self._open(client, mock_api, query)

    def test_unknown_trip_redirects(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/today": _status_error(404, "Trip not found"), "/travel/trips/1": _status_error(404, "Trip not found")})
        assert client.get("/travel/1/today", follow_redirects=False).status_code == 302

    def test_link_only_while_ongoing(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(status="ongoing"), "/travel/places": [], "/travel/trips/1/costs": None})
        assert "/travel/1/today" in client.get("/travel/1").text
        _route(mock_api, {"/travel/trips/1": _detail(status="upcoming"), "/travel/places": [], "/travel/trips/1/costs": None})
        assert "/travel/1/today" not in client.get("/travel/1").text


class TestWarningsPreview:
    def _warnings(self, n, kind="visit_without_stay"):
        return [{"kind": kind, "message": f"Warning {i}", "visit_id": i} for i in range(n)]

    def _events(self, n):
        return [{"event_id": i, "title": f"Event {i}", "start_datetime": "2026-12-18T07:00:00+00:00",
                 "end_datetime": "2026-12-18T08:00:00+00:00", "all_day": False, "recurring": False, "snoozed": False}
                for i in range(n)]

    def test_trip_page_shows_only_a_warnings_title_linking_to_the_full_page(self, client, mock_api):
        warnings = self._warnings(8) + self._warnings(2, "tight_connection")
        _route(mock_api, {"/travel/trips/1": _detail(warnings=warnings), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/other-events": self._events(7)})
        html = client.get("/travel/1").text
        assert 'id="warnings" href="/travel/1/warnings"' in html and "Warning 0" not in html
        assert "Worth a look" in html and "10 warnings" in html
        assert 'id="other-events" href="/travel/1/warnings#other-events"' in html and "Event 0" not in html
        assert "7 other calendar events during the trip" in html

    def test_warnings_page_lists_every_group_foldable(self, client, mock_api):
        warnings = self._warnings(8) + self._warnings(2, "tight_connection")
        _route(mock_api, {"/travel/trips/1": _detail(warnings=warnings), "/travel/trips/1/other-events": self._events(7)})
        html = client.get("/travel/1/warnings").text
        assert html.count("<details") == 3
        assert "Warning 7" in html and "Event 6" in html
        assert 'id="visit_without_stay"' in html and 'id="other-events"' in html

    def test_warnings_page_redirects_for_a_missing_trip(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": None})
        response = client.get("/travel/1/warnings", follow_redirects=False)
        assert response.status_code == 302 and response.headers["location"] == "/travel"


class TestUnlinkedPreview:
    def _charges(self, n):
        return [{"id": i, "date": "2026-12-18", "merchant": f"Shop {i}", "amount": "5.00", "currency": "EUR", "type": "expense"}
                for i in range(n)]

    def test_trip_page_shows_five_charges_and_a_link_to_the_rest(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/unlinked-transactions": self._charges(8)})
        html = client.get("/travel/1/cards/more").text
        assert "Shop 4" in html and "Shop 5" not in html
        assert 'href="/travel/1/unlinked"' in html and "See all 8" in html

    def test_unlinked_page_lists_every_charge(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/trips/1/unlinked-transactions": self._charges(8)})
        html = client.get("/travel/1/unlinked").text
        assert "Shop 7" in html and html.count("data-unlinked=") == 8

    def test_charge_without_merchant_or_description_shows_the_bank_text(self, client, mock_api):
        charge = {"id": 1, "date": "2026-12-18", "merchant": None, "description": None,
                  "bank_description": "SOME SHOP 123", "amount": "5.00", "currency": "EUR", "type": "expense"}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/trips/1/unlinked-transactions": [charge]})
        assert "SOME SHOP 123" in client.get("/travel/1/unlinked").text

    def test_unlinked_page_redirects_for_a_missing_trip(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": None})
        response = client.get("/travel/1/unlinked", follow_redirects=False)
        assert response.status_code == 302 and response.headers["location"] == "/travel"


class TestTaggedCharges:
    def _tagged(self, n, linked_every=2):
        items = [{"id": i, "date": "2026-12-18", "merchant": f"Shop {i}", "amount": "5.00", "currency": "EUR", "type": "expense",
                  "linked": i % linked_every == 0} for i in range(n)]
        return {"transactions": items, "cost": _cost("15.00", 3)}

    def _costs(self):
        return {"total": _cost("100.00", 2), "tagged": _cost("15.00", 3), "overall": _cost("115.00", 5),
                "by_kind": [], "legs": [], "stays": [], "visits": []}

    def test_trip_page_lists_five_with_a_link_to_the_rest_and_marks_the_linked_ones(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/tagged-transactions": self._tagged(8)})
        html = client.get("/travel/1/cards/more").text
        assert "Shop 4" in html and "Shop 5" not in html
        assert 'href="/travel/1/tagged"' in html and "See all 8" in html
        assert "added to cost" in html and ">linked<" in html

    def test_unlinked_tagged_charges_get_link_controls_and_linked_ones_do_not(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/tagged-transactions": self._tagged(2)})
        html = client.get("/travel/1/cards/more").text
        assert html.count("link-unlinked") == 1 and 'value="legs:' in html
        assert client.get("/travel/1/tagged").text.count("unlinked-target") == 1

    def test_cost_card_shows_the_tagged_part_apart_and_the_overall_total(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": self._costs()})
        html = client.get("/travel/1").text
        assert "115.00 €" in html and 'id="cost-tagged"' in html
        assert "Linked to the trip: <a" in html and "<strong>100.00 €" in html and "Tagged, not linked: <a" in html and "<strong>15.00 €" in html

    def test_cost_card_appears_for_tagged_charges_alone(self, client, mock_api):
        costs = {**self._costs(), "total": _cost("0.00", 0), "overall": _cost("15.00", 3)}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": costs})
        assert 'id="trip-costs"' in client.get("/travel/1").text

    def test_no_tagged_charges_means_an_empty_card_and_no_tagged_part(self, client, mock_api):
        costs = {**self._costs(), "tagged": _cost("0.00", 0), "overall": _cost("100.00", 2)}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": costs})
        html = client.get("/travel/1").text + client.get("/travel/1/cards/more").text
        assert 'id="tagged"' in html and "no default tags yet" in html and 'id="cost-tagged"' not in html

    def test_card_shows_an_empty_message_when_the_trip_has_default_tags_but_no_charges(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(default_tag_names="travel, hotel"), "/travel/places": [], "/travel/trips/1/costs": None})
        html = client.get("/travel/1/cards/more").text
        assert 'id="tagged"' in html and "No charges carry the trip's tags yet" in html

    def test_tagged_page_lists_every_charge(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/trips/1/tagged-transactions": self._tagged(8)})
        html = client.get("/travel/1/tagged").text
        assert "Shop 7" in html and html.count("data-tagged=") == 8 and "15.00 €" in html

    def test_tagged_page_redirects_for_a_missing_trip(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": None})
        response = client.get("/travel/1/tagged", follow_redirects=False)
        assert response.status_code == 302 and response.headers["location"] == "/travel"

    def test_recap_shows_the_tagged_part_separately(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/recap": _recap(spend_tagged=_cost("40.00", 2), spend_overall=_cost("290.00", 5))})
        html = client.get("/travel/1/recap").text
        assert "290.00 €" in html and 'id="recap-parts"' in html and "Tagged, not linked: <strong>40.00 €" in html

    def test_recap_without_tagged_charges_has_no_separate_part(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/recap": _recap()})
        assert 'id="recap-parts"' not in client.get("/travel/1/recap").text


class TestTransactionDetail:
    _tx = {"id": 9, "account_id": 2, "date": "2026-12-18T12:30:00", "amount": "42.50", "currency": "USD", "amount_eur": "39.10",
           "type": "expense", "category_id": 4, "merchant": "Some Shop", "description": "Souvenirs", "bank_description": "SOME SHOP 123",
           "note": "Gift", "tags": ["Travel"]}

    def test_detail_partial_shows_the_fields_with_account_and_category_names(self, client, mock_api):
        _route(mock_api, {"/finance/transactions/9": self._tx, "/finance/accounts": [{"id": 2, "name": "Test Account"}],
                          "/finance/categories": [{"id": 4, "name": "Shopping"}]})
        html = client.get("/travel/transactions/9/detail").text
        for expected in ("Some Shop", "Souvenirs", "SOME SHOP 123", "Gift", "Test Account", "Shopping", "42.50 USD", "39.10 EUR", "Travel"):
            assert expected in html

    def test_detail_shows_the_id_and_when_it_was_imported(self, client, mock_api):
        tx = {**self._tx, "created_at": "2026-07-19T23:22:13.749018", "import_batch_id": 11}
        _route(mock_api, {"/finance/transactions/9": tx, "/finance/accounts": [], "/finance/categories": []})
        html = client.get("/travel/transactions/9/detail").text
        assert "<dd>#9</dd>" in html and "Imported" in html and "20 Jul 2026 00:22" in html and "(import #11)" in html

    def test_detail_of_a_manual_transaction_says_added(self, client, mock_api):
        tx = {**self._tx, "created_at": "2026-12-01T10:00:00", "import_batch_id": None}
        _route(mock_api, {"/finance/transactions/9": tx, "/finance/accounts": [], "/finance/categories": []})
        html = client.get("/travel/transactions/9/detail").text
        assert ">Added</dt>" in html and "01 Dec 2026 10:00" in html and "import #" not in html

    def test_detail_fails_softly_when_the_transaction_is_missing(self, client, mock_api):
        _route(mock_api, {"/finance/transactions/9": None})
        response = client.get("/travel/transactions/9/detail")
        assert response.status_code == 502 and "Could not load" in response.text

    def test_unlinked_page_rows_have_a_details_link_and_the_modal(self, client, mock_api):
        charges = [{"id": 9, "date": "2026-12-18", "merchant": "Some Shop", "amount": "5.00", "currency": "EUR", "type": "expense"}]
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/trips/1/unlinked-transactions": charges})
        html = client.get("/travel/1/unlinked").text
        assert 'class="text-xs text-[#378ADD] hover:underline tx-detail" data-id="9"' in html and 'id="tx-detail-dialog"' in html


class TestTransactionEdit:
    _tx = TestTransactionDetail._tx

    def test_detail_partial_offers_an_edit_button(self, client, mock_api):
        _route(mock_api, {"/finance/transactions/9": self._tx, "/finance/accounts": [], "/finance/categories": []})
        assert 'class="btn btn-xs btn-outline tx-edit" data-id="9"' in client.get("/travel/transactions/9/detail").text

    def test_edit_form_is_prefilled_and_offers_accounts_categories_and_known_tags(self, client, mock_api):
        _route(mock_api, {
            "/finance/transactions/9": self._tx,
            "/finance/accounts": [{"id": 2, "name": "Test Account"}, {"id": 3, "name": "Other"}],
            "/finance/categories": [{"id": 4, "name": "Shopping"}],
            "/finance/tags": [{"name": "travel"}, {"name": "work"}],
        })
        html = client.get("/travel/transactions/9/edit").text
        assert 'value="42.50"' in html and 'value="2026-12-18"' in html and 'data-original-date="2026-12-18"' in html
        assert 'value="Some Shop"' in html and 'value="Travel"' in html
        assert '<option value="2" selected>' in html and '<option value="4" selected>' in html
        assert "Other" in html and "work" in html

    def test_edit_form_hints_the_bank_description_in_the_description_box(self, client, mock_api):
        _route(mock_api, {"/finance/transactions/9": self._tx, "/finance/accounts": [], "/finance/categories": [], "/finance/tags": []})
        html = client.get("/travel/transactions/9/edit").text
        assert 'placeholder="SOME SHOP 123"' in html

    def test_edit_form_fails_softly_when_the_transaction_is_missing(self, client, mock_api):
        _route(mock_api, {"/finance/transactions/9": None})
        response = client.get("/travel/transactions/9/edit")
        assert response.status_code == 502 and "Could not load" in response.text

    def test_save_forwards_only_the_editable_fields(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 9}
        response = client.patch("/travel/transactions/9", json={"merchant": "Shop", "tags": ["travel"], "amount_eur": "1", "id": 5})
        assert response.status_code == 200
        mock_api["patch"].assert_awaited_once_with("/finance/transactions/9", json={"merchant": "Shop", "tags": ["travel"]})

    def test_save_sends_a_changed_date_as_midnight(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 9}
        client.patch("/travel/transactions/9", json={"date": "2026-12-19"})
        mock_api["patch"].assert_awaited_once_with("/finance/transactions/9", json={"date": "2026-12-19T00:00:00"})

    def test_save_relays_the_backend_error(self, client, mock_api):
        mock_api["patch"].side_effect = _status_error(422, "Unknown account")
        response = client.patch("/travel/transactions/9", json={"account_id": 99})
        assert response.status_code == 422 and response.json() == {"error": "Unknown account"}


class TestWarnedRows:
    def test_legs_stays_and_visits_with_warnings_are_marked_with_their_messages(self, client, mock_api):
        detail = _detail(warnings=[
            {"kind": "leg_not_paid", "message": "Leg problem text", "leg_id": 1},
            {"kind": "stay_not_paid", "message": "Stay problem text", "stay_id": 7},
        ])
        _route(mock_api, {"/travel/trips/1": detail, "/travel/places": [], "/travel/trips/1/costs": None})
        html = client.get("/travel/1").text
        leg_row = html[html.index('id="leg-1"') - 200:html.index('id="leg-1"') + 400]
        assert "data-warning-row" in leg_row and "Leg problem text" in html
        stay_row = html[html.index('id="stay-7"') - 200:html.index('id="stay-7"') + 400]
        assert "data-warning-row" in stay_row and "Stay problem text" in html


class TestOtherEvents:
    def _events(self, snoozed):
        return [{"event_id": 5, "title": "Gym", "start_datetime": "2026-12-18T07:00:00+00:00",
                 "end_datetime": "2026-12-18T08:00:00+00:00", "all_day": False, "recurring": True, "snoozed": snoozed}]

    def test_trip_card_is_a_title_and_the_warnings_page_lists_the_events_and_snooze_state(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/other-events": self._events(True)})
        trip_html = client.get("/travel/1").text
        assert "1 other calendar event during the trip" in trip_html and "Gym" not in trip_html
        html = client.get("/travel/1/warnings").text
        assert "Gym" in html and "snoozed" in html

    def test_card_hints_at_the_setting_when_nothing_is_snoozed(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/other-events": self._events(False)})
        assert "Turn on snoozing" in client.get("/travel/1/warnings").text

    def test_recurring_events_get_a_checkbox_skip_button_and_bulk_bar_but_one_offs_do_not(self, client, mock_api):
        events = self._events(False) + [{"event_id": 6, "title": "Dentist", "start_datetime": "2026-12-19T09:00:00",
                                         "end_datetime": "2026-12-19T10:00:00", "all_day": False, "recurring": False, "snoozed": False}]
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/other-events": events})
        html = client.get("/travel/1/warnings").text
        gym = html[html.index('data-other-event="5"'):html.index('data-other-event="6"')]
        dentist = html[html.index('data-other-event="6"'):]
        assert 'data-date="2026-12-18"' in gym and "other-event-pick" in gym and "other-event-skip" in gym
        assert "other-event-pick" not in dentist.split("</div>")[0] and "other-event-skip" not in dentist.split("</div>")[0]
        assert 'id="other-skip-selected"' in html and 'id="other-select-all"' in html

    def test_no_bulk_bar_when_nothing_is_recurring(self, client, mock_api):
        events = [dict(self._events(False)[0], recurring=False)]
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/other-events": events})
        assert 'id="other-skip-selected"' not in client.get("/travel/1/warnings").text

    def test_no_card_without_events_or_when_the_endpoint_fails(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/other-events": _status_error(500, "x")})
        assert "other calendar event" not in client.get("/travel/1").text


class TestForecast:
    def _forecast(self, **kw):
        base = {"trip_id": 1, "mode": "forecast", "available": True, "message": None, "cities": [{
            "city": "Beta", "days": [
                {"date": "2026-12-17", "min_c": 1.2, "max_c": 5.6, "precip_mm": 0.0, "rain": False},
                {"date": "2026-12-18", "min_c": 0.0, "max_c": 3.0, "precip_mm": 4.2, "rain": True}]}]}
        base.update(kw)
        return base

    def test_card_shows_days_and_marks_rain(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast()})
        html = client.get("/travel/1/cards/weather").text
        assert 'data-weather-day="2026-12-18"' in html and "4.2 mm" in html and "6°" in html

    def test_a_day_shows_its_label_probability_wind_and_day_parts(self, client, mock_api):
        day = {"date": "2026-12-17", "min_c": 1.0, "max_c": 9.0, "precip_mm": 0.0, "rain": False, "status": "ok",
               "feels_max_c": 6.4, "precip_prob_max": 70, "precip_prob_am": 20, "precip_prob_pm": None, "precip_prob_eve": 70,
               "wind_max_kmh": 52.0, "sunrise": "07:52:00", "sunset": "17:01:00", "label": "wet", "label_basis": "probability",
               "windy": True, "part_labels": {"am": "good", "eve": "wet"}}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast(cities=[{"city": "Beta", "days": [day]}])})
        html = client.get("/travel/1/cards/weather").text
        assert 'data-weather-label="wet"' in html and "70%" in html and "52 km/h" in html
        assert "Evening 70% (wet)" in html and "Morning 20% (good)" in html and "Afternoon" not in html

    def test_a_climate_day_explains_that_it_has_no_probability(self, client, mock_api):
        day = {"date": "2026-12-17", "min_c": 1.0, "max_c": 9.0, "precip_mm": 3.0, "rain": True, "status": "ok",
               "precip_prob_max": None, "label": "wet", "label_basis": "precip_mm", "windy": False, "part_labels": {}}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast(mode="climate", cities=[{"city": "Beta", "days": [day]}])})
        assert "no rain probability for last year" in client.get("/travel/1/cards/weather").text

    def test_days_without_data_or_out_of_range_are_labelled_with_a_legend(self, client, mock_api):
        days = [{"date": "2026-12-17", "min_c": 1.2, "max_c": 5.6, "precip_mm": 0.0, "rain": False, "status": "ok"},
                {"date": "2026-12-18", "min_c": None, "max_c": None, "precip_mm": None, "rain": False, "status": "no_data"},
                {"date": "2026-12-26", "min_c": None, "max_c": None, "precip_mm": None, "rain": False, "status": "out_of_range"}]
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast(cities=[{"city": "Beta", "days": days}])})
        html = client.get("/travel/1/cards/weather").text
        assert "no data" in html and "too far" in html and 'id="forecast-gaps"' in html

    def test_no_legend_when_every_day_has_values(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast()})
        assert 'id="forecast-gaps"' not in client.get("/travel/1/cards/weather").text

    def test_unavailable_weather_says_so_and_the_page_still_renders(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast(available=False, cities=[], message="The weather service is not available")})
        assert "The weather service is not available" in client.get("/travel/1/cards/weather").text

    def test_no_card_for_a_finished_trip(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/forecast": self._forecast(mode="none", available=False)})
        assert 'id="forecast"' not in client.get("/travel/1/cards/weather").text


class TestWhileAway:
    def test_card_lists_the_three_kinds(self, client, mock_api):
        away = {"trip_id": 1, "birthdays": [{"contact_id": 1, "name": "Some Person", "date": "2026-12-20"}],
                "tasks": [{"task_id": 2, "title": "Renew insurance", "due": "2026-12-22"}],
                "charges": [{"recurring_id": 3, "merchant": "Streaming", "amount": "9.99", "currency": "EUR", "date": "2026-12-25"}]}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/while-away": away})
        html = client.get("/travel/1/cards/more").text
        assert "While you are away" in html and "Some Person" in html and "Renew insurance" in html and "9.99 EUR" in html

    def test_empty_state_when_nothing_happens(self, client, mock_api):
        away = {"trip_id": 1, "birthdays": [], "tasks": [], "charges": []}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/while-away": away})
        assert "No birthdays, tasks or recurring charges" in client.get("/travel/1/cards/more").text


class TestPrintPage:
    def test_day_by_day_with_flight_numbers_bookings_addresses_and_visits(self, client, mock_api):
        detail = _detail()
        detail["timeline"][0]["booking_ref"] = "ABC123"
        detail["timeline"][1].update(address="Rua Exemplo 1", booking_ref="HTL789")
        detail["timeline"].append(_visit_row(11, subtitle="Corner table"))
        detail["timeline"].append(_visit_row(12, "2026-12-18T23:59:59", title="Park Example", timed=False))
        _route(mock_api, {"/travel/trips/1": detail})
        html = client.get("/travel/1/print").text
        assert "XX 12" in html and "Booking ABC123" in html
        assert "Rua Exemplo 1" in html and "Booking HTL789" in html
        assert "Cafe Example" in html and "Corner table" in html and "20:00" in html
        assert "Park Example" in html and "23:59" not in html
        assert "Save as PDF" in html

    def test_leave_home_is_not_printed_and_unknown_trip_redirects(self, client, mock_api):
        detail = _detail()
        detail["timeline"].append({**detail["timeline"][0], "kind": "leave_home", "title": "Leave home for the airport"})
        _route(mock_api, {"/travel/trips/1": detail})
        assert "Leave home" not in client.get("/travel/1/print").text
        _route(mock_api, {"/travel/trips/1": _status_error(404, "x")})
        assert client.get("/travel/1/print", follow_redirects=False).status_code == 302


class TestUnlinkedCharges:
    def test_lists_charges_with_the_trips_items_as_link_targets(self, client, mock_api):
        unlinked = [{"id": 31, "date": "2026-12-18T12:00:00", "merchant": "Some Shop", "description": None,
                     "type": "expense", "amount": "12.50", "currency": "EUR", "amount_eur": "12.50"}]
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
                          "/travel/trips/1/unlinked-transactions": unlinked})
        html = client.get("/travel/1/cards/more").text
        assert "Untagged charges during the trip" in html and "Some Shop" in html and "12.50 EUR" in html
        assert 'value="legs:' in html and 'value="stays:' in html

    def test_no_card_when_everything_is_linked(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None})
        assert "Charges not linked" not in client.get("/travel/1/cards/more").text


class TestMoveVisitsPortal:
    def test_proxy_relays_the_move(self, client, mock_api):
        mock_api["post"].return_value = {"moved": [11], "failed": []}
        body = {"from_date": "2026-12-18", "to_date": "2026-12-20"}
        assert client.post("/travel/trips/1/visits/move", json=body).json() == {"moved": [11], "failed": []}
        mock_api["post"].assert_awaited_with("/travel/trips/1/visits/move", json=body)

    def test_rainy_day_with_planned_visits_offers_the_move(self, client, mock_api):
        forecast = {"trip_id": 1, "mode": "forecast", "available": True, "message": None, "cities": [{"city": "Beta", "days": [
            {"date": "2026-12-18", "min_c": 1, "max_c": 3, "precip_mm": 5.0, "rain": True},
            {"date": "2026-12-19", "min_c": 1, "max_c": 3, "precip_mm": 6.0, "rain": True}]}]}
        _route(mock_api, {"/travel/trips/1": _detail(visits=[_visit(11, day="2026-12-18")]), "/travel/places": [],
                          "/travel/trips/1/costs": None, "/travel/trips/1/forecast": forecast})
        html = client.get("/travel/1/cards/weather").text
        assert html.count("move-day") == 1 and 'data-from="2026-12-18"' in html and 'data-from="2026-12-19"' not in html
        assert "closest('.move-day')" in client.get("/travel/1").text


class TestEventLinksPortal:
    def _page(self, client, mock_api, visit, warnings=()):
        detail = _detail(visits=[visit], warnings=list(warnings))
        detail["legs"][0]["calendar_event_id"] = 5
        _route(mock_api, {"/travel/trips/1": detail, "/travel/places": [], "/travel/trips/1/costs": None})
        return client.get("/travel/1").text

    def test_unlinked_visit_without_event_offers_create_and_link(self, client, mock_api):
        visit = _visit(11)
        visit["calendar_event_id"] = None
        html = self._page(client, mock_api, visit, [{"kind": "no_calendar_event", "message": "m", "visit_id": 11}])
        assert 'data-action="create"' in html and 'class="link-event" data-kind="visits"' in html

    def test_mismatch_offers_both_directions_and_unlink(self, client, mock_api):
        visit = _visit(11)
        visit["calendar_event_id"] = 77
        html = self._page(client, mock_api, visit, [{"kind": "linked_event_mismatch", "message": "m", "visit_id": 11}])
        assert 'data-action="update_event"' in html and 'data-action="update_visit"' in html and 'unlink-event" data-kind="visits"' in html

    def test_legs_show_unlink_when_linked_and_link_otherwise(self, client, mock_api):
        html = self._page(client, mock_api, _visit(11))
        assert 'unlink-event" data-kind="legs"' in html and 'link-event" data-kind="stays"' in html

class TestPlaceHistoryHint:
    def test_place_options_carry_grade_and_tags_for_the_dialogs(self, client, mock_api):
        place = _place()
        place.update(grade=4.5, grade_count=3, tags=["Would return"])
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [place], "/travel/trips/1/costs": None})
        html = client.get("/travel/1").text
        assert 'data-grade="4.5"' in html and 'data-count="3"' in html and 'data-tags="Would return"' in html
        assert 'id="visit-place-history"' in html and 'id="stay-place-history"' in html
        assert "/static/js/travel-place-history.js" in html


class TestEmptyDays:
    def test_days_without_visits_get_a_hint(self, client, mock_api):
        detail = _detail(visits=[_visit(11, day="2026-12-18")])
        detail.update(start_date="2026-12-17", end_date="2026-12-19", status="upcoming")
        _route(mock_api, {"/travel/trips/1": detail, "/travel/places": [], "/travel/trips/1/costs": None})
        html = client.get("/travel/1").text
        assert 'id="empty-days"' in html and "17 Dec 2026, 19 Dec 2026" in html

    def test_no_hint_for_a_past_trip_or_no_visits(self, client, mock_api):
        past = _detail(visits=[_visit(11)])
        past.update(status="past")
        _route(mock_api, {"/travel/trips/1": past, "/travel/places": [], "/travel/trips/1/costs": None})
        assert 'id="empty-days"' not in client.get("/travel/1").text
        _route(mock_api, {"/travel/trips/1": _detail(visits=[]), "/travel/places": [], "/travel/trips/1/costs": None})
        assert 'id="empty-days"' not in client.get("/travel/1").text


def test_link_dialog_falls_back_to_the_bank_description():
    from pathlib import Path
    script = (Path(__file__).parent.parent / "app/static/js/travel-transactions.js").read_text()
    assert "t.merchant || t.description || t.bank_description" in script


def _web_link(id=5, **kw):
    link = {"id": id, "trip_id": 1, "place_id": None, "url": "https://www.example.com/visit", "kind": "website",
            "title": "Official visit site", "description": "Plan your stay", "image_url": "https://img.example.com/c.jpg",
            "notes": "Best tips are on the second page", "created_at": "2026-11-15T00:00:00Z", "updated_at": "2026-11-15T00:00:00Z"}
    link.update(kw)
    return link


class TestLinks:
    def test_trip_card_shows_title_domain_and_note_but_no_preview(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/links": [_web_link()], "/travel/trips/1/costs": None,
                          "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'id="web-links"' in html and "Official visit site" in html and "example.com" in html
        assert "Best tips are on the second page" in html
        assert 'target="_blank"' in html and "noopener" in html
        assert "img.example.com" not in html and "Plan your stay" not in html

    def test_trip_card_empty_state_and_add_button(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert "No links yet" in html and 'data-owner-kind="trip"' in html and 'data-owner-id="1"' in html

    def test_trip_card_is_capped_with_a_see_all_link(self, client, mock_api):
        links = [_web_link(id=n, title=f"Link {n}", url=f"https://example.com/{n}") for n in range(1, 9)]
        _route(mock_api, {"/travel/trips/1/links": links, "/travel/trips/1/costs": None,
                          "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert "Link 5" in html and "Link 6" not in html
        assert 'href="/travel/1/links"' in html and "See all 8 links" in html

    def test_a_link_without_title_shows_its_domain(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/links": [_web_link(title=None, notes=None)], "/travel/trips/1/costs": None,
                          "/travel/trips/1": _detail(), "/travel/places": []})
        assert ">example.com</a>" in client.get("/travel/1").text

    def test_links_survive_a_backend_failure(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/links": httpx.ConnectError("down"), "/travel/trips/1/costs": None,
                          "/travel/trips/1": _detail(), "/travel/places": []})
        resp = client.get("/travel/1")
        assert resp.status_code == 200 and "No links yet" in resp.text

    def test_trip_links_page_shows_the_preview(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/links": [_web_link()], "/travel/trips/1": _detail()})
        html = client.get("/travel/1/links").text
        assert "Official visit site" in html and "Plan your stay" in html and "img.example.com/c.jpg" in html
        assert 'href="/travel/1"' in html

    def test_links_pages_redirect_for_unknown_parents(self, client, mock_api):
        _route(mock_api, {"/travel/trips/9": None, "/travel/places/9": None})
        assert client.get("/travel/9/links", follow_redirects=False).headers["location"] == "/travel"

    def test_post_is_proxied_for_trips_and_places(self, client, mock_api):
        mock_api["post"].return_value = {"id": 5}
        assert client.post("/travel/trips/1/links", json={"url": "https://example.com"}).json() == {"id": 5}
        mock_api["post"].assert_awaited_with("/travel/trips/1/links", json={"url": "https://example.com"})
        client.post("/travel/places/3/links", json={"url": "https://example.com"})
        mock_api["post"].assert_awaited_with("/travel/places/3/links", json={"url": "https://example.com"})

    def test_patch_and_delete_are_proxied(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 5}
        assert client.patch("/travel/web-links/5", json={"title": "New"}).status_code == 200
        mock_api["patch"].assert_awaited_once_with("/travel/links/5", json={"title": "New"})
        mock_api["delete"].return_value = None
        assert client.delete("/travel/web-links/5").status_code == 200
        mock_api["delete"].assert_awaited_once_with("/travel/links/5")

    def test_place_links_for_the_visit_details_are_proxied(self, client, mock_api):
        mock_api["get"].return_value = [_web_link()]
        resp = client.get("/travel/web-links/place/3")
        assert resp.status_code == 200 and resp.json()[0]["id"] == 5
        mock_api["get"].assert_awaited_once_with("/travel/places/3/links")

    def test_duplicate_message_is_relayed(self, client, mock_api):
        mock_api["post"].side_effect = _status_error(409, "This link is already saved here")
        resp = client.post("/travel/trips/1/links", json={"url": "https://example.com"})
        assert resp.status_code == 409 and resp.json() == {"error": "This link is already saved here"}

    def test_visit_rows_do_not_carry_the_places_links(self, client, mock_api):
        detail = _detail(visits=[_visit()])
        _route(mock_api, {"/travel/trips/1/links": [], "/travel/trips/1/costs": None, "/travel/trips/1": detail, "/travel/places": [_place()]})
        html = client.get("/travel/1").text
        assert 'id="visit-11"' in html
        # Place links reach a visit's details on demand, never through the page.
        assert "/travel/places/3/links" not in [c.args[0] for c in mock_api["get"].await_args_list]


def _country(id=2, name="Examplia", code=None):
    return {"id": id, "name": name, "code": code}


class TestTripCitiesCard:
    def _detail_with(self, **kw):
        return _detail(**kw)

    def test_lists_stayed_cities_passed_through_and_the_unmatched_hint(self, client, mock_api):
        cities = [{"city": {"id": 4, "name": "Alpha", "country": _country()}, "role": "stayed"},
                  {"city": {"id": 5, "name": "Beta", "country": _country()}, "role": "passed"}]
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(cities=cities, unmatched_leg_ends=2), "/travel/places": [],
                          "/travel/cities/4/links": [], "/travel/countries/2/links": []})
        html = client.get("/travel/1").text
        assert 'id="trip-cities"' in html and 'href="/places/cities/4"' in html and "Passed through" in html
        assert "2 leg ends have no city" in html

    def test_no_card_without_cities(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(cities=[], unmatched_leg_ends=0), "/travel/places": []})
        assert 'id="trip-cities"' not in client.get("/travel/1").text


class TestTripHome:
    def test_trip_card_puts_the_home_city_first_with_a_badge(self, client, mock_api):
        cities = [{"city": {"id": 4, "name": "Alpha", "country": _country()}, "role": "stayed"},
                  {"city": {"id": 5, "name": "Home", "country": _country()}, "role": "home"}]
        home = {"city": cities[1]["city"], "address": None, "airport_buffer_min": 120, "home_to_airport_min": 45, "from_trip": True}
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(cities=cities, home=home, home_city_id=5), "/travel/places": [],
                          "/travel/cities/4/links": [], "/travel/cities/5/links": [], "/travel/countries/2/links": []})
        html = client.get("/travel/1").text
        assert html.index('href="/places/cities/5"') < html.index('href="/places/cities/4"')
        assert "ti-home" in html and "set for this trip" in html

    def test_trip_form_offers_the_home_for_this_trip(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/trips/1": _detail(), "/travel/places": []})
        html = client.get("/travel/1").text
        assert 'name="home_city_text"' in html and 'name="home_city_id"' in html and 'id="clear-trip-home-city"' in html
        assert 'Home for this trip: address' in html


def _lk(id, url, title=None):
    return {"id": id, "trip_id": None, "place_id": None, "city_id": None, "country_id": None, "url": url, "kind": "website",
            "title": title, "description": None, "image_url": None, "notes": None}


class TestLinkGroups:
    def _trip_with_cities(self):
        alpha = {"id": 4, "name": "Alpha", "country": _country()}
        beta = {"id": 5, "name": "Beta", "country": _country(3, "Otherland")}
        passed = {"id": 6, "name": "Gamma", "country": _country(9, "Passland")}
        home = {"id": 7, "name": "Home", "country": _country(2)}
        cities = [{"city": home, "role": "home"}, {"city": alpha, "role": "stayed"}, {"city": beta, "role": "stayed"}, {"city": passed, "role": "passed"}]
        return _detail(cities=cities, home={"city": home, "address": None, "airport_buffer_min": 120, "home_to_airport_min": 45, "from_trip": False})

    def test_trip_page_shows_home_then_stayed_cities_then_their_countries_read_only(self, client, mock_api):
        _route(mock_api, {
            "/travel/trips/1/costs": None, "/travel/places": [], "/travel/trips/1": self._trip_with_cities(),
            "/travel/trips/1/links": [_lk(1, "https://own.example/")],
            "/travel/cities/7/links": [_lk(2, "https://home.example/")],
            "/travel/cities/4/links": [_lk(3, "https://own.example/", "Dup"), _lk(4, "https://alpha.example/")],
            "/travel/cities/5/links": [], "/travel/countries/2/links": [_lk(5, "https://country.example/")],
            "/travel/countries/3/links": [_lk(6, "https://other.example/")],
        })
        html = client.get("/travel/1/cards/more").text
        assert html.index("Links · Home") < html.index("Links · Alpha") < html.index("Links · Examplia") < html.index("Links · Otherland")
        assert "Links · Beta" not in html and "Links · Gamma" not in html and "Links · Passland" not in html
        assert "Dup" not in html  # the trip's own link is not repeated in Alpha's group
        assert "https://home.example/" in html and "https://alpha.example/" in html
        assert 'data-id="3"' not in html and 'data-id="4"' not in html  # no edit or delete on another owner's links

    def test_a_group_is_capped_and_links_to_the_full_page(self, client, mock_api):
        many = [_lk(i, f"https://example.com/{i}") for i in range(10, 18)]
        trip = _detail(cities=[{"city": {"id": 4, "name": "Alpha", "country": _country()}, "role": "stayed"}])
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/places": [], "/travel/trips/1": trip,
                          "/travel/cities/4/links": many, "/travel/countries/2/links": []})
        html = client.get("/travel/1/cards/more").text
        assert "See all 8 links" in html and 'href="/travel/cities/4/links"' in html
        assert "https://example.com/14" in html and "https://example.com/15" not in html

    def test_no_groups_when_nothing_is_linked(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/costs": None, "/travel/places": [], "/travel/trips/1": self._trip_with_cities(),
                          "/travel/cities/7/links": [], "/travel/cities/4/links": [], "/travel/cities/5/links": [],
                          "/travel/countries/2/links": [], "/travel/countries/3/links": []})
        assert "Links · " not in client.get("/travel/1/cards/more").text

class TestChargesPage:
    def _charges(self):
        return {"transactions": [
            {"id": 1, "date": "2026-12-18", "merchant": "Shop A", "amount": "10.00", "currency": "EUR", "type": "expense"},
            {"id": 2, "date": "2026-12-19", "merchant": "Shop B", "amount": "4.00", "currency": "EUR", "type": "income"},
        ], "cost": _cost("6.00", 2, 1)}

    def test_trip_cost_figures_link_to_the_charges_behind_them(self, client, mock_api):
        costs = {**_costs(), "tagged": _cost("15.00", 3), "overall": _cost("265.00", 6)}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": costs})
        html = client.get("/travel/1").text
        assert 'href="/travel/charges?scope=trip&id=1&part=overall&name=Example%20trip"' in html
        assert "part=linked&name=" in html and "part=tagged&name=" in html
        assert "part=linked&kind=lodging&name=" in html
        assert "scope=leg&id=1&" in html and "scope=stay&id=7&" in html

    def test_the_page_lists_the_charges_with_the_total_and_marks_refunds(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1/charges": self._charges()})
        html = client.get("/travel/charges?scope=trip&id=1&part=linked&name=Example%20trip").text
        assert "Shop A" in html and "Shop B" in html and "text-green-700" in html
        assert "6.00 € from 2 charges" in html and "1 without an EUR amount" in html
        assert 'href="/travel/1"' in html and "Linked charges" in html

    def test_leg_charges_come_from_the_existing_link_endpoint_and_go_back_where_you_came_from(self, client, mock_api):
        _route(mock_api, {"/travel/legs/4/transactions": self._charges()})
        html = client.get("/travel/charges?scope=leg&id=4&name=Alpha&back=/travel/1").text
        assert "Shop A" in html and 'href="/travel/1"' in html

    def test_an_outside_back_url_is_ignored_and_unknown_scopes_are_404(self, client, mock_api):
        _route(mock_api, {"/travel/legs/4/transactions": self._charges()})
        html = client.get("/travel/charges?scope=leg&id=4&back=//evil.example").text
        assert "evil.example" not in html and 'href="/travel"' in html
        assert client.get("/travel/charges?scope=nope&id=1").status_code == 404
        assert client.get("/travel/charges?scope=trip&id=1&part=nope").status_code == 404


class TestTripFormTagChips:
    def test_trip_form_offers_trip_tags_and_finance_tags(self, client, mock_api):
        _route(mock_api, {
            "/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None,
            "/travel/tags": [{"id": 1, "name": "beach"}], "/finance/tags": [{"id": 2, "name": "Travel"}],
        })
        html = client.get("/travel/1").text
        assert 'data-tag-input data-no-budget-warning data-known=\'["beach"]\'' in html
        assert 'data-tag-input data-known=\'["Travel"]\'' in html


class TestTimelineViews:
    """The full timeline: visits mixed in, day and city filters, city sections and opening at the next step."""

    def _rows(self):
        gamma = {**_city("Gamma"), "id": 2}
        return [
            {**_detail()["timeline"][0], "title": "Alpha → Beta", "local": "2026-12-17T06:00:00", "city": {**_city("Alpha"), "id": 3},
             "to_city": _city("Beta"), "booking_ref": "REF1"},
            _visit_row(11, "2026-12-18T10:00:00", title="Museum Example"),
            _visit_row(12, "2026-12-19T23:59:59", title="Park Example", timed=False, city=gamma),
        ]

    def _get(self, client, mock_api, monkeypatch, query="", today=date(2026, 12, 1), **kw):
        monkeypatch.setattr("app.routes.travel.local_today", lambda: today)
        _route(mock_api, {"/travel/trips/1": _detail(timeline=self._rows(), warnings=[], **kw)})
        return client.get(f"/travel/1/timeline{query}").text

    def test_lists_visits_booking_refs_and_city_sections(self, client, mock_api, monkeypatch):
        html = self._get(client, mock_api, monkeypatch)
        assert "Museum Example" in html and 'data-copy="REF1"' in html and ">any<" in html
        assert html.count("data-city-section") == 3 and "days 1" not in html.split("Gamma")[-1]

    def test_day_filter(self, client, mock_api, monkeypatch):
        html = self._get(client, mock_api, monkeypatch, "?day=2")
        assert "Museum Example" in html and "Park Example" not in html and "Day 2 of 8" in html
        assert 'href="/travel/1/timeline?day=1"' in html and 'href="/travel/1/timeline?day=3"' in html

    def test_city_filter_includes_the_way_in(self, client, mock_api, monkeypatch):
        html = self._get(client, mock_api, monkeypatch, "?city=1")
        assert "Alpha → Beta" in html and "Museum Example" in html and "Park Example" not in html

    @pytest.mark.parametrize("query", ["?day=99", "?day=abc", "?city=99"])
    def test_unknown_filters_show_everything(self, client, mock_api, monkeypatch, query):
        html = self._get(client, mock_api, monkeypatch, query)
        assert "Museum Example" in html and "Park Example" in html

    def test_during_the_trip_past_days_fold_and_the_next_step_is_marked(self, client, mock_api, monkeypatch):
        rows = self._rows()
        rows[1]["at"] = "2099-01-01T00:00:00Z"
        monkeypatch.setattr(self, "_rows", lambda: rows)
        html = self._get(client, mock_api, monkeypatch, today=date(2026, 12, 18))
        assert html.count("data-folded-day") == 1 and html.count(" data-next>") + html.count(" data-next ") == 1
        assert "data-open-at-next" in html and 'href="/travel/1/timeline?day=2"' in html

    def test_counts_unscheduled_visits(self, client, mock_api, monkeypatch):
        html = self._get(client, mock_api, monkeypatch, visits=[_visit(11, day=None)])
        assert "1 visit not scheduled" in html

    def test_today_page_offers_marking_on_planned_visits(self, client, mock_api):
        today = {"trip_id": 1, "trip_name": "Example trip", "date": "2026-12-18", "timezone": "UTC", "next_item": None,
                 "minutes_until_next": None, "visits": [_visit(11)], "items": [_visit_row(11)], "to_mark": 1}
        _route(mock_api, {"/travel/trips/1/today": today, "/travel/trips/1": _detail(timeline=[_visit_row(11)])})
        html = client.get("/travel/1/today").text
        assert 'data-visit="11"' in html and 'data-status="missed"' in html


class TestTripPageDeferredCards:
    """The weather, links, "while you are away" and charge cards load after the page, so it does not wait for them."""

    def test_the_page_asks_for_them_later(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None})

        html = client.get("/travel/1").text

        assert 'hx-get="/travel/1/cards/weather"' in html and 'hx-get="/travel/1/cards/more"' in html
        fetched = {c.args[0] for c in mock_api["get"].await_args_list}
        assert not fetched & {
            "/travel/trips/1/forecast", "/travel/trips/1/while-away", "/travel/trips/1/unlinked-transactions",
            "/travel/trips/1/tagged-transactions",
        }

    def test_the_weather_card_reveals_its_nav_link(self, client, mock_api):
        forecast = {"trip_id": 1, "mode": "forecast", "available": False, "message": "Not available", "cities": []}
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/trips/1/forecast": forecast})

        html = client.get("/travel/1/cards/weather").text

        assert "<html" not in html and 'id="nav-forecast" hx-swap-oob="true"' in html

    def test_showing_all_visits_is_passed_on_to_the_deferred_cards(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": _detail(), "/travel/places": [], "/travel/trips/1/costs": None})

        assert 'hx-get="/travel/1/cards/more?all_visits=1"' in client.get("/travel/1?all_visits=1").text

    def test_a_missing_trip_leaves_the_cards_empty(self, client, mock_api):
        _route(mock_api, {"/travel/trips/1": None})

        for card in ("weather", "more"):
            response = client.get(f"/travel/1/cards/{card}")
            assert response.status_code == 200 and response.text == ""
