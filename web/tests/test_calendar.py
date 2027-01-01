import pytest
import re

import httpx

from app.routes.calendar import _add_display_times


def _event(id=1, title="Marriage Anniversary", start="2026-07-14T00:00:00", end="2026-07-14T23:59:59", all_day=False, location=None, tags=None, timezone=None):
    return {
        "id": id, "title": title, "description": None, "location": location,
        "start_datetime": start, "end_datetime": end, "all_day": all_day,
        "host": None, "invitees": [], "tags": tags or [], "recurrence_rule": None,
        "timezone": timezone,
    }


def _get_by_path(events=(), holidays=(), holidays_error=None):
    """api.get side effect: the events for the events path, the holidays for the holidays path."""
    async def _get(path, params=None, **kwargs):
        if path == "/organizer/holidays":
            if holidays_error is not None:
                raise holidays_error
            return list(holidays)
        if path == "/organizer/calendar-events":
            return list(events)
        if path == "/organizer/calendar-events/tags":
            return ["office", "work"]
        return []
    return _get


def _cell_tag(html, day):
    """The opening tag of a month-grid day cell (its classes come before its hx-get)."""
    return html.split(f'hx-get="/calendar/day/{day}"')[0].rsplit("<div", 1)[1]


class TestEditFormWallTimes:
    """The edit form posts wall times together with the event's timezone, so the times it
    is prefilled with must be wall times in that timezone, not in the app's local zone."""

    def test_times_are_expressed_in_the_events_own_timezone(self):
        ev = _event(start="2026-07-14T14:00:00+01:00", end="2026-07-14T15:30:00+01:00", timezone="America/Chicago")

        _add_display_times([ev], "Europe/Lisbon")

        assert (ev["form_start_date"], ev["form_start_time"], ev["form_end_time"]) == ("2026-07-14", "08:00", "09:30")

    def test_date_follows_the_event_timezone_across_midnight(self):
        ev = _event(start="2026-07-14T01:00:00+01:00", end="2026-07-14T02:00:00+01:00", timezone="America/Chicago")

        _add_display_times([ev], "Europe/Lisbon")

        assert (ev["form_start_date"], ev["form_start_time"]) == ("2026-07-13", "19:00")

    def test_event_without_timezone_keeps_app_local_times(self):
        ev = _event(start="2026-07-14T14:00:00+01:00", end="2026-07-14T15:00:00+01:00", timezone=None)

        _add_display_times([ev], "Europe/Lisbon")

        assert (ev["form_start_date"], ev["form_start_time"], ev["form_end_time"]) == ("2026-07-14", "14:00", "15:00")

    def test_unknown_timezone_name_falls_back_to_app_local_times(self):
        ev = _event(start="2026-07-14T14:00:00+01:00", end="2026-07-14T15:00:00+01:00", timezone="Not/AZone")

        _add_display_times([ev], "Europe/Lisbon")

        assert ev["form_start_time"] == "14:00"


class TestCalendarPage:
    def test_event_form_tags_use_the_chip_input_with_known_tags(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path()

        resp = client.get("/calendar?year=2026&month=7")

        assert 'data-tag-input data-no-budget-warning data-known=\'["office", "work"]\'' in resp.text

    def test_renders_all_day_event_without_time_prefix(self, client, mock_api):
        mock_api["get"].return_value = [_event(all_day=True)]

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        assert "Marriage Anniversary" in resp.text
        assert "00:00 Marriage Anniversary" not in resp.text

    def test_renders_overflow_indicator_for_many_events(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(id=i, title=f"Event {i}", start=f"2026-07-14T0{i}:00:00", end=f"2026-07-14T0{i}:30:00")
            for i in range(5)
        ]

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        assert "+2 more" in resp.text

    def test_multi_day_all_day_event_renders_on_every_spanned_day(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(title="Vacation", start="2026-07-14T00:00:00", end="2026-07-16T23:59:59", all_day=True),
        ]

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        grid_html = resp.text.split('<!-- Upcoming events list -->')[0]
        assert len(re.findall("Vacation", grid_html)) == 3

    def test_day_cells_are_clickable_to_open_day_view(self, client, mock_api):
        mock_api["get"].return_value = [_event()]

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        assert 'hx-get="/calendar/day/2026-07-14"' in resp.text
        assert 'id="calendar-day-modal"' in resp.text

    def test_holiday_day_is_tinted_and_named(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path(holidays=[{"date": "2026-12-25", "name": "Christmas Day", "country": "PT"}])

        resp = client.get("/calendar?year=2026&month=12")

        assert resp.status_code == 200
        christmas_tag = _cell_tag(resp.text, "2026-12-25")
        assert "cal-holiday" in christmas_tag and 'title="Public holiday: Christmas Day"' in christmas_tag
        assert "cal-holiday" not in _cell_tag(resp.text, "2026-12-24")
        christmas_cell = resp.text.split('hx-get="/calendar/day/2026-12-25"')[1].split('hx-get="/calendar/day/')[0]
        assert "Christmas Day" in christmas_cell
        mock_api["get"].assert_any_await("/organizer/holidays", params={"from": "2026-12-01", "to": "2026-12-31"})

    def test_cells_use_the_themed_calendar_classes(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path(holidays=[{"date": "2026-12-25", "name": "Christmas Day", "country": "PT"}])

        resp = client.get("/calendar?year=2026&month=12")

        grid_html = resp.text.split('<!-- Upcoming events list -->')[0]
        # December 2026 starts on a Tuesday: Monday is a padding cell.
        assert "cal-empty" in grid_html
        assert "cal-day" in _cell_tag(resp.text, "2026-12-24") and "cal-empty" not in _cell_tag(resp.text, "2026-12-24")
        christmas_cell = resp.text.split('hx-get="/calendar/day/2026-12-25"')[1].split('hx-get="/calendar/day/')[0]
        assert "cal-holiday-text" in christmas_cell
        # No Tailwind opacity variants: their dark overrides are easy to miss.
        assert not re.search(r"bg-(gray-50|\[#E6F1FB\])/\d+", grid_html)
        assert "text-[#BA7517]" not in grid_html

    def test_today_cell_is_marked(self, client, mock_api, monkeypatch):
        from datetime import date
        import app.routes.calendar as calendar_route
        monkeypatch.setattr(calendar_route, "local_today", lambda: date(2026, 7, 14))
        mock_api["get"].side_effect = _get_by_path()

        resp = client.get("/calendar?year=2026&month=7")

        assert "cal-today" in _cell_tag(resp.text, "2026-07-14")
        assert "cal-today" not in _cell_tag(resp.text, "2026-07-15")

    def test_holiday_banner_in_day_view_uses_the_holiday_text_colour(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path(holidays=[{"date": "2026-12-25", "name": "Christmas Day", "country": "PT"}])

        resp = client.get("/calendar/day/2026-12-25")

        assert resp.status_code == 200
        assert "cal-holiday cal-holiday-text" in resp.text and "text-[#BA7517]" not in resp.text

    def test_page_renders_without_holidays_when_the_lookup_fails(self, client, mock_api):
        request = httpx.Request("GET", "http://api/organizer/holidays")
        mock_api["get"].side_effect = _get_by_path(
            events=[_event()], holidays_error=httpx.ConnectError("connection refused", request=request),
        )

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        assert "Marriage Anniversary" in resp.text
        assert 'class="min-h-[56px]' in resp.text and "Public holiday:" not in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.get("/calendar/", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestCalendarDay:
    def test_occurrences_silenced_by_time_off_are_listed_apart(self, client, mock_api):
        mock_api["get"].return_value = [{
            "id": 1, "title": "Standup", "start_datetime": "2026-07-14T10:00:00+01:00",
            "end_datetime": "2026-07-14T10:30:00+01:00", "all_day": False, "location": None,
            "recurrence_rule": None, "time_off": "My leave",
        }]

        text = client.get("/calendar/day/2026-07-14").text

        assert "Standup" in text and "My leave" in text and "line-through" in text
        params = next(c.kwargs["params"] for c in mock_api["get"].await_args_list if c.args[0] == "/organizer/calendar-events")
        assert params["include_time_off"] == "true"

    def test_first_three_tags_show_under_the_title_and_the_rest_in_a_hint(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(id=2, title="A very long meeting title", start="2026-07-14T09:00:00", end="2026-07-14T09:30:00", tags=["a", "b", "c", "d"]),
        ]

        text = client.get("/calendar/day/2026-07-14").text

        assert "A very long meeting title" in text
        assert all(f">{tag}</span>" in text for tag in "abc")
        assert ">d</span>" not in text and ">+1</span>" in text
        assert 'title="a, b, c, d"' in text
        assert "text-sm text-gray-800 break-words" in text

    def test_day_modal_is_wide(self, client, mock_api):
        mock_api["get"].return_value = []
        assert "max-w-2xl" in client.get("/calendar").text.split('id="calendar-day-modal"')[1].split("</dialog>")[0]

    def test_edit_form_has_a_slot_for_the_event_id(self, client, mock_api):
        mock_api["get"].return_value = []
        text = client.get("/calendar").text
        assert 'id="event-id-label" class="text-xs text-gray-500' in text and "`#${ev.id}`" in text

    def test_renders_all_day_and_timed_events_for_day(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(id=1, title="Marriage Anniversary", all_day=True),
            _event(id=2, title="Team sync", start="2026-07-14T09:00:00", end="2026-07-14T09:30:00"),
        ]

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "Marriage Anniversary" in resp.text
        assert "Team sync" in resp.text
        assert "09:00" in resp.text
        mock_api["get"].assert_any_await("/organizer/calendar-events", params={
            "start_from": "2026-07-13T00:00:00",
            "start_to": "2026-07-15T23:59:59",
            "limit": 200, "include_time_off": "true",
        })

    def test_renders_multi_day_all_day_event_on_middle_and_last_day(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(id=1, title="Vacation", start="2026-07-14T00:00:00", end="2026-07-16T23:59:59", all_day=True),
        ]

        resp_middle = client.get("/calendar/day/2026-07-15")
        resp_last = client.get("/calendar/day/2026-07-16")

        assert "Vacation" in resp_middle.text
        assert "Vacation" in resp_last.text

    def test_renders_empty_state_when_no_events(self, client, mock_api):
        mock_api["get"].return_value = []

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "No events this day." in resp.text

    def test_shows_a_holiday_banner(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path(holidays=[{"date": "2026-12-25", "name": "Christmas Day", "country": "PT"}])

        resp = client.get("/calendar/day/2026-12-25")

        assert "Public holiday: Christmas Day" in resp.text
        assert "No events this day." in resp.text
        mock_api["get"].assert_any_await("/organizer/holidays", params={"from": "2026-12-25", "to": "2026-12-25"})

    def test_no_banner_on_an_ordinary_day(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path(events=[_event()])

        assert "Public holiday:" not in client.get("/calendar/day/2026-07-14").text

    def test_rejects_invalid_date(self, client, mock_api):
        resp = client.get("/calendar/day/not-a-date")

        assert resp.status_code == 200
        assert "Invalid date." in resp.text

    def test_renders_error_when_backend_unreachable(self, client, mock_api):
        request = httpx.Request("GET", "http://api/organizer/calendar-events")
        mock_api["get"].side_effect = httpx.ConnectError("connection refused", request=request)

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "Could not load events." in resp.text

    def test_renders_edit_button_per_event(self, client, mock_api):
        mock_api["get"].return_value = [_event(id=7, title="Marriage Anniversary", all_day=True)]

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "openEditEvent(" in resp.text
        assert '&#34;id&#34;: 7' in resp.text or '"id": 7' in resp.text

    def test_renders_delete_button_per_event(self, client, mock_api):
        mock_api["get"].return_value = [_event(id=7, title="Marriage Anniversary", all_day=True)]

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "deleteEventFromDay(7)" in resp.text


class TestCreateEvent:
    def test_sends_comma_separated_tags_as_list(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="Standup")

        resp = client.post("/calendar/", data={
            "title": "Standup",
            "start_date": "2026-07-14",
            "tags": "work, office,,",
        })

        assert resp.status_code == 204
        assert mock_api["post"].await_args.kwargs["json"]["tags"] == ["work", "office"]

    def test_creates_event_without_recurrence(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="Team sync")

        resp = client.post("/calendar/", data={
            "title": "Team sync",
            "start_date": "2026-07-14",
            "start_time": "09:00",
            "end_time": "09:30",
        })

        assert resp.status_code == 204
        mock_api["post"].assert_any_await("/organizer/calendar-events", json={
            "title": "Team sync",
            "start_datetime": "2026-07-14T09:00:00",
            "end_datetime": "2026-07-14T09:30:00",
            "all_day": False,
            "location": None,
            "recurrence_rule": None,
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_creates_recurring_event(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="Standup")

        resp = client.post("/calendar/", data={
            "title": "Standup",
            "start_date": "2026-07-14",
            "start_time": "09:00",
            "end_time": "09:15",
            "recurrence_rule": "FREQ=DAILY",
        })

        assert resp.status_code == 204
        mock_api["post"].assert_any_await("/organizer/calendar-events", json={
            "title": "Standup",
            "start_datetime": "2026-07-14T09:00:00",
            "end_datetime": "2026-07-14T09:15:00",
            "all_day": False,
            "location": None,
            "recurrence_rule": "FREQ=DAILY",
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_creates_event_with_custom_recurrence_rule(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="Standup")

        resp = client.post("/calendar/", data={
            "title": "Standup",
            "start_date": "2026-07-14",
            "start_time": "09:00",
            "end_time": "09:15",
            "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=10",
        })

        assert resp.status_code == 204
        mock_api["post"].assert_any_await("/organizer/calendar-events", json={
            "title": "Standup",
            "start_datetime": "2026-07-14T09:00:00",
            "end_datetime": "2026-07-14T09:15:00",
            "all_day": False,
            "location": None,
            "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=10",
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_creates_event_with_timezone(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="CT Standup", timezone="America/Chicago")

        resp = client.post("/calendar/", data={
            "title": "CT Standup",
            "start_date": "2026-03-15",
            "start_time": "09:00",
            "end_time": "09:30",
            "timezone": "America/Chicago",
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

        assert resp.status_code == 204
        mock_api["post"].assert_any_await("/organizer/calendar-events", json={
            "title": "CT Standup",
            "start_datetime": "2026-03-15T09:00:00",
            "end_datetime": "2026-03-15T09:30:00",
            "all_day": False,
            "location": None,
            "recurrence_rule": None,
            "timezone": "America/Chicago",
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_creates_multi_day_all_day_event(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="Vacation", all_day=True)

        resp = client.post("/calendar/", data={
            "title": "Vacation",
            "start_date": "2026-07-14",
            "end_date": "2026-07-16",
            "all_day": "1",
        })

        assert resp.status_code == 204
        mock_api["post"].assert_any_await("/organizer/calendar-events", json={
            "title": "Vacation",
            "start_datetime": "2026-07-14T00:00:00",
            "end_datetime": "2026-07-16T23:59:59",
            "all_day": True,
            "location": None,
            "recurrence_rule": None,
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_creates_all_day_event_defaults_end_date_to_start_date(self, client, mock_api):
        mock_api["post"].return_value = _event(id=5, title="Holiday", all_day=True)

        resp = client.post("/calendar/", data={
            "title": "Holiday",
            "start_date": "2026-07-14",
            "all_day": "1",
        })

        assert resp.status_code == 204
        mock_api["post"].assert_any_await("/organizer/calendar-events", json={
            "title": "Holiday",
            "start_datetime": "2026-07-14T00:00:00",
            "end_datetime": "2026-07-14T23:59:59",
            "all_day": True,
            "location": None,
            "recurrence_rule": None,
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_returns_422_when_backend_create_fails(self, client, mock_api):
        request = httpx.Request("POST", "http://api/organizer/calendar-events")
        response = httpx.Response(422, json={"detail": "Invalid event"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("invalid", request=request, response=response)

        resp = client.post("/calendar/", data={
            "title": "Standup",
            "start_date": "2026-07-14",
        })

        assert resp.status_code == 422
        assert "Invalid event" in resp.text


class TestUpdateEvent:
    def test_update_sends_tags_and_empty_clears_them(self, client, mock_api):
        mock_api["patch"].return_value = _event(id=3)
        form = {"title": "Standup", "start_date": "2026-07-14"}

        client.patch("/calendar/3", data={**form, "tags": "work"})
        client.patch("/calendar/3", data={**form, "tags": ""})

        sent = [call.kwargs["json"]["tags"] for call in mock_api["patch"].await_args_list]
        assert sent == [["work"], []]

    def test_updates_timed_event(self, client, mock_api):
        mock_api["patch"].return_value = _event(id=3, title="Team sync")

        resp = client.patch("/calendar/3", data={
            "title": "Team sync",
            "start_date": "2026-07-14",
            "start_time": "09:00",
            "end_time": "09:30",
            "location": "Room 2",
        })

        assert resp.status_code == 204
        mock_api["patch"].assert_any_await("/organizer/calendar-events/3", json={
            "title": "Team sync",
            "start_datetime": "2026-07-14T09:00:00",
            "end_datetime": "2026-07-14T09:30:00",
            "all_day": False,
            "location": "Room 2",
            "recurrence_rule": None,
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_updates_all_day_event(self, client, mock_api):
        mock_api["patch"].return_value = _event(id=1, all_day=True)

        resp = client.patch("/calendar/1", data={
            "title": "Marriage Anniversary",
            "start_date": "2026-07-14",
            "all_day": "1",
        })

        assert resp.status_code == 204
        mock_api["patch"].assert_any_await("/organizer/calendar-events/1", json={
            "title": "Marriage Anniversary",
            "start_datetime": "2026-07-14T00:00:00",
            "end_datetime": "2026-07-14T23:59:59",
            "all_day": True,
            "location": None,
            "recurrence_rule": None,
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_updates_all_day_event_to_span_multiple_days(self, client, mock_api):
        mock_api["patch"].return_value = _event(id=1, all_day=True)

        resp = client.patch("/calendar/1", data={
            "title": "Marriage Anniversary",
            "start_date": "2026-07-14",
            "end_date": "2026-07-16",
            "all_day": "1",
        })

        assert resp.status_code == 204
        mock_api["patch"].assert_any_await("/organizer/calendar-events/1", json={
            "title": "Marriage Anniversary",
            "start_datetime": "2026-07-14T00:00:00",
            "end_datetime": "2026-07-16T23:59:59",
            "all_day": True,
            "location": None,
            "recurrence_rule": None,
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_updates_recurrence_rule(self, client, mock_api):
        mock_api["patch"].return_value = _event(id=3, title="Team sync", tags=["work"])

        resp = client.patch("/calendar/3", data={
            "title": "Team sync",
            "start_date": "2026-07-14",
            "start_time": "09:00",
            "end_time": "09:30",
            "recurrence_rule": "FREQ=WEEKLY",
        })

        assert resp.status_code == 204
        mock_api["patch"].assert_any_await("/organizer/calendar-events/3", json={
            "title": "Team sync",
            "start_datetime": "2026-07-14T09:00:00",
            "end_datetime": "2026-07-14T09:30:00",
            "all_day": False,
            "location": None,
            "recurrence_rule": "FREQ=WEEKLY",
            "timezone": None,
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_updates_timezone(self, client, mock_api):
        mock_api["patch"].return_value = _event(id=3, title="CT Standup", timezone="America/Chicago")

        resp = client.patch("/calendar/3", data={
            "title": "CT Standup",
            "start_date": "2026-03-15",
            "start_time": "09:00",
            "end_time": "09:30",
            "timezone": "America/Chicago",
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

        assert resp.status_code == 204
        mock_api["patch"].assert_any_await("/organizer/calendar-events/3", json={
            "title": "CT Standup",
            "start_datetime": "2026-03-15T09:00:00",
            "end_datetime": "2026-03-15T09:30:00",
            "all_day": False,
            "location": None,
            "recurrence_rule": None,
            "timezone": "America/Chicago",
            "notification_profile": None,
            "availability": None,
            "presence": "in_person",
            "travel_minutes": 0,
            "routine_id": None,
            "place_id": None,
            "tags": [],
        })

    def test_returns_422_when_backend_update_fails(self, client, mock_api):
        request = httpx.Request("PATCH", "http://api/organizer/calendar-events/3")
        response = httpx.Response(404, json={"detail": "Event not found"}, request=request)
        mock_api["patch"].side_effect = httpx.HTTPStatusError("not found", request=request, response=response)

        resp = client.patch("/calendar/3", data={
            "title": "Team sync",
            "start_date": "2026-07-14",
        })

        assert resp.status_code == 422
        assert "Event not found" in resp.text


class TestDeleteEvent:
    def test_deletes_event(self, client, mock_api):
        resp = client.delete("/calendar/3")

        assert resp.status_code == 204
        mock_api["delete"].assert_awaited_once_with("/organizer/calendar-events/3")

    def test_returns_422_when_backend_delete_fails(self, client, mock_api):
        request = httpx.Request("DELETE", "http://api/organizer/calendar-events/3")
        response = httpx.Response(404, json={"detail": "Event not found"}, request=request)
        mock_api["delete"].side_effect = httpx.HTTPStatusError("not found", request=request, response=response)

        resp = client.delete("/calendar/3")

        assert resp.status_code == 422
        assert "Event not found" in resp.text

    def test_returns_422_when_backend_unreachable(self, client, mock_api):
        request = httpx.Request("DELETE", "http://api/organizer/calendar-events/3")
        mock_api["delete"].side_effect = httpx.ConnectError("connection refused", request=request)

        resp = client.delete("/calendar/3")

        assert resp.status_code == 422
        assert "Failed to delete event." in resp.text


def _http_error(status: int, detail: str, method: str = "POST") -> httpx.HTTPStatusError:
    request = httpx.Request(method, "http://api/organizer/calendar-events/3")
    response = httpx.Response(status, json={"detail": detail}, request=request)
    return httpx.HTTPStatusError("error", request=request, response=response)


class TestSkipOccurrence:
    def test_posts_the_occurrence_date_to_the_backend(self, client, mock_api):
        resp = client.post("/calendar/3/skip", data={"occurrence_date": "2026-11-11"})

        assert resp.status_code == 204
        mock_api["post"].assert_awaited_once_with(
            "/organizer/calendar-events/3/skips", json={"occurrence_date": "2026-11-11"}
        )

    def test_relays_the_backend_message(self, client, mock_api):
        mock_api["post"].side_effect = _http_error(400, "The event has no occurrence on 2026-11-12")

        resp = client.post("/calendar/3/skip", data={"occurrence_date": "2026-11-12"})

        assert resp.status_code == 422
        assert "no occurrence on 2026-11-12" in resp.text

    def test_backend_unreachable_is_a_422(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ConnectError("refused")

        resp = client.post("/calendar/3/skip", data={"occurrence_date": "2026-11-11"})

        assert resp.status_code == 422
        assert "Failed to skip this occurrence." in resp.text


class TestRestoreOccurrence:
    def test_deletes_the_skip_on_the_backend(self, client, mock_api):
        resp = client.delete("/calendar/3/skip/2026-11-11")

        assert resp.status_code == 204
        mock_api["delete"].assert_awaited_once_with("/organizer/calendar-events/3/skips/2026-11-11")

    def test_relays_the_backend_message(self, client, mock_api):
        mock_api["delete"].side_effect = _http_error(404, "2026-11-11 is not a skipped date of this event", "DELETE")

        resp = client.delete("/calendar/3/skip/2026-11-11")

        assert resp.status_code == 422
        assert "not a skipped date" in resp.text


class TestEndSeries:
    def test_posts_the_first_excluded_date_to_the_backend(self, client, mock_api):
        resp = client.post("/calendar/3/end-series", data={"from_date": "2026-11-18"})

        assert resp.status_code == 204
        mock_api["post"].assert_awaited_once_with(
            "/organizer/calendar-events/3/end-series", json={"from_date": "2026-11-18"}, timeout=30.0
        )

    def test_relays_the_backend_message(self, client, mock_api):
        mock_api["post"].side_effect = _http_error(400, "The series already ends before that date")

        resp = client.post("/calendar/3/end-series", data={"from_date": "2027-01-06"})

        assert resp.status_code == 422
        assert "already ends" in resp.text


class TestSeriesActionsInTheDayView:
    def test_recurring_events_offer_skip_and_end_series(self, client, mock_api):
        recurring = _event(id=7, title="Touchpoint", start="2026-07-14T09:00:00", end="2026-07-14T09:30:00")
        recurring["recurrence_rule"] = "FREQ=WEEKLY"
        mock_api["get"].return_value = [recurring]

        resp = client.get("/calendar/day/2026-07-14")

        assert 'skipOccurrence(7, "2026-07-14")' in resp.text
        assert 'endSeriesFrom(7, "2026-07-14")' in resp.text

    def test_single_events_do_not(self, client, mock_api):
        mock_api["get"].return_value = [_event(id=8, title="Dentist", start="2026-07-14T09:00:00", end="2026-07-14T09:30:00")]

        resp = client.get("/calendar/day/2026-07-14")

        assert "skipOccurrence(8" not in resp.text
        assert "endSeriesFrom(8" not in resp.text

    def test_edit_form_lists_skipped_dates_for_restoring(self, client, mock_api):
        mock_api["get"].return_value = []

        resp = client.get("/calendar/?year=2026&month=7")

        assert 'id="event-skips-list"' in resp.text


class TestViewerTimezone:
    def test_origin_timezone_metadata_ignored_for_default_display(self, client, mock_api):
        # The backend always normalizes start/end to the app's local timezone
        # (Lisbon) before storing, regardless of the event's own origin timezone --
        # ev["timezone"] is just metadata about where the event came from. The
        # default (Lisbon) viewer must show the stored wall-clock time verbatim,
        # not reinterpret it through the origin zone.
        mock_api["get"].return_value = [
            _event(id=1, title="CT Standup", start="2026-07-14T09:00:00", end="2026-07-14T09:30:00", timezone="America/Chicago"),
        ]

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "09:00" in resp.text
        assert "09:30" in resp.text

    def test_viewer_timezone_conversion_across_mismatched_dst_transition(self, client, mock_api):
        # 2026-03-15 falls between the US DST switch (Sun Mar 8) and the EU DST
        # switch (Sun Mar 29): Chicago is on CDT (UTC-5) while Lisbon (the app's
        # local timezone, and thus the source of every stored datetime) is still
        # on WET (UTC+0) -- a 5-hour gap instead of the usual 6.
        mock_api["get"].return_value = [
            _event(id=1, title="Lisbon Meeting", start="2026-03-15T09:00:00", end="2026-03-15T09:30:00"),
        ]
        client.get("/calendar/timezone?tz=America/Chicago&year=2026&month=3", follow_redirects=False)

        resp = client.get("/calendar/day/2026-03-15")

        assert resp.status_code == 200
        assert "04:00" in resp.text
        assert "04:30" in resp.text

    def test_untimezoned_event_assumes_app_default_lisbon(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(id=1, title="Local Meeting", start="2026-07-14T09:00:00", end="2026-07-14T09:30:00"),
        ]

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "09:00" in resp.text

    def test_viewer_timezone_cookie_changes_display(self, client, mock_api):
        client.get("/calendar/timezone?tz=America/Chicago&year=2026&month=7", follow_redirects=False)
        mock_api["get"].return_value = [
            _event(id=1, title="Lisbon Meeting", start="2026-07-14T15:00:00", end="2026-07-14T15:30:00"),
        ]

        resp = client.get("/calendar/day/2026-07-14")

        assert resp.status_code == 200
        assert "09:00" in resp.text

    def test_viewer_timezone_selector_marks_current_selection(self, client, mock_api):
        client.get("/calendar/timezone?tz=America/Chicago&year=2026&month=7", follow_redirects=False)
        mock_api["get"].return_value = []

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        assert '<option value="America/Chicago" selected>Chicago</option>' in resp.text


class TestOffsetBearingEvents:
    def test_event_times_with_offsets_render_in_app_timezone(self, client, mock_api):
        mock_api["get"].return_value = [
            _event(title="Offset sync", start="2026-07-14T10:00:00+01:00", end="2026-07-14T11:00:00+01:00"),
        ]

        resp = client.get("/calendar?year=2026&month=7")

        assert resp.status_code == 200
        assert "10:00 Offset sync" in resp.text

    def test_viewer_timezone_conversion_uses_the_offset_instant(self):
        from app.routes.calendar import _add_display_times

        events = [_event(start="2026-07-14T10:00:00+01:00", end="2026-07-14T11:00:00+01:00")]
        events[0]["all_day"] = False

        _add_display_times(events, "America/New_York")

        assert events[0]["display_start"].startswith("2026-07-14T05:00:00")


class TestPlanningFields:
    def test_create_sends_planning_fields(self, client, mock_api):
        mock_api["post"].return_value = {"id": 1}

        resp = client.post("/calendar/", data={
            "title": "Class", "start_date": "2026-07-14", "start_time": "20:00", "end_time": "21:00",
            "availability": "blocked", "presence": "remote_home", "travel_minutes": "25", "routine_id": "3",
        })

        assert resp.status_code == 204
        payload = mock_api["post"].await_args.kwargs["json"]
        assert (payload["availability"], payload["presence"], payload["travel_minutes"], payload["routine_id"]) == (
            "blocked", "remote_home", 25, 3,
        )

    def test_update_clears_availability_and_routine_with_empty_values(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 1}

        client.patch("/calendar/1", data={
            "title": "Class", "start_date": "2026-07-14", "availability": "", "presence": "in_person",
            "travel_minutes": "0", "routine_id": "",
        })

        payload = mock_api["patch"].await_args.kwargs["json"]
        assert (payload["availability"], payload["travel_minutes"], payload["routine_id"]) == (None, 0, None)

    def test_missing_planning_values_fall_back_to_defaults(self, client, mock_api):
        mock_api["post"].return_value = {"id": 1}
        client.post("/calendar/", data={"title": "x", "start_date": "2026-07-14"})
        payload = mock_api["post"].await_args.kwargs["json"]
        assert (payload["availability"], payload["presence"], payload["travel_minutes"]) == (None, "in_person", 0)

    @pytest.mark.parametrize("field,value", [("travel_minutes", "far"), ("travel_minutes", "-5"), ("routine_id", "abc")])
    def test_invalid_numbers_are_rejected_before_calling_the_backend(self, client, mock_api, field, value):
        resp = client.post("/calendar/", data={"title": "x", "start_date": "2026-07-14", field: value})
        assert resp.status_code == 422
        assert "whole number" in resp.text
        mock_api["post"].assert_not_called()

    def test_edit_form_offers_only_event_based_routines(self, client, mock_api):
        def fake_get(path, params=None):
            if path == "/organizer/routines":
                return [
                    {"id": 3, "name": "Dinner prep", "recurrence_rule": None},
                    {"id": 4, "name": "Morning", "recurrence_rule": "FREQ=DAILY"},
                ]
            return []

        mock_api["get"].side_effect = fake_get

        resp = client.get("/calendar?year=2026&month=7")

        assert '<option value="3">Dinner prep</option>' in resp.text
        assert "Morning" not in resp.text

    def test_page_still_renders_when_routines_are_unavailable(self, client, mock_api):
        def fake_get(path, params=None):
            if path == "/organizer/routines":
                raise httpx.ConnectError("down")
            return []

        mock_api["get"].side_effect = fake_get

        assert client.get("/calendar?year=2026&month=7").status_code == 200


class TestMoveOccurrence:
    def test_posts_the_original_date_and_new_span_to_the_backend(self, client, mock_api):
        resp = client.post("/calendar/3/move", data={
            "occurrence_date": "2026-11-06", "start_datetime": "2026-11-06T16:00:00", "end_datetime": "2026-11-06T16:30:00",
        })

        assert resp.status_code == 204
        mock_api["post"].assert_awaited_once_with(
            "/organizer/calendar-events/3/overrides",
            json={"occurrence_date": "2026-11-06", "start_datetime": "2026-11-06T16:00:00", "end_datetime": "2026-11-06T16:30:00"},
            timeout=30.0,
        )

    def test_relays_the_backend_message(self, client, mock_api):
        mock_api["post"].side_effect = _http_error(400, "The event has no occurrence on 2026-11-07")

        resp = client.post("/calendar/3/move", data={
            "occurrence_date": "2026-11-07", "start_datetime": "2026-11-07T16:00:00", "end_datetime": "2026-11-07T16:30:00",
        })

        assert resp.status_code == 422
        assert "no occurrence on 2026-11-07" in resp.text

    def test_a_network_failure_gets_a_generic_message(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ConnectError("down")

        resp = client.post("/calendar/3/move", data={
            "occurrence_date": "2026-11-06", "start_datetime": "2026-11-06T16:00:00", "end_datetime": "2026-11-06T16:30:00",
        })

        assert resp.status_code == 422 and "Failed to move this occurrence." in resp.text

    def test_requires_all_fields(self, client, mock_api):
        assert client.post("/calendar/3/move", data={"occurrence_date": "2026-11-06"}).status_code == 422
        mock_api["post"].assert_not_called()

    def test_putting_back_deletes_the_override_on_the_backend(self, client, mock_api):
        resp = client.delete("/calendar/3/move/2026-11-06")

        assert resp.status_code == 204
        mock_api["delete"].assert_awaited_once_with("/organizer/calendar-events/3/overrides/2026-11-06", timeout=30.0)

    def test_putting_back_relays_the_backend_message(self, client, mock_api):
        mock_api["delete"].side_effect = _http_error(404, "2026-11-06 is not a moved date of this event", "DELETE")

        resp = client.delete("/calendar/3/move/2026-11-06")

        assert resp.status_code == 422 and "not a moved date" in resp.text


class TestMoveInTheDayView:
    def _recurring(self, **extra):
        ev = _event(id=7, title="Pickup", start="2026-11-06T16:00:00+00:00", end="2026-11-06T16:30:00+00:00")
        ev["recurrence_rule"] = "FREQ=WEEKLY"
        ev.update(extra)
        return ev

    def test_recurring_timed_events_offer_move_with_the_series_date(self, client, mock_api):
        mock_api["get"].return_value = [self._recurring()]

        text = client.get("/calendar/day/2026-11-06").text

        assert "openMoveOccurrence(" in text and "Move this occurrence" in text
        assert "putOccurrenceBack(7" not in text and ">moved<" not in text

    def test_a_moved_occurrence_is_badged_and_acts_on_its_original_date(self, client, mock_api):
        moved = self._recurring(overrides=[{
            "occurrence_date": "2026-11-13", "start_datetime": "2026-11-06T16:00:00+00:00", "end_datetime": "2026-11-06T16:30:00+00:00",
        }])
        mock_api["get"].return_value = [moved]

        text = client.get("/calendar/day/2026-11-06").text

        assert ">moved<" in text
        assert 'putOccurrenceBack(7, "2026-11-13")' in text
        assert 'skipOccurrence(7, "2026-11-13")' in text
        assert 'endSeriesFrom(7, "2026-11-13")' in text

    def test_single_and_all_day_events_cannot_be_moved(self, client, mock_api):
        all_day = self._recurring(all_day=True, start="2026-11-06T00:00:00+00:00", end="2026-11-06T23:59:59+00:00")
        mock_api["get"].return_value = [_event(id=8, title="Dentist", start="2026-11-06T09:00:00+00:00", end="2026-11-06T09:30:00+00:00"), all_day]

        assert "openMoveOccurrence(" not in client.get("/calendar/day/2026-11-06").text

    def test_edit_form_lists_moved_dates_and_has_the_move_dialog(self, client, mock_api):
        mock_api["get"].return_value = []

        text = client.get("/calendar/?year=2026&month=11").text

        assert 'id="event-moves-list"' in text and 'id="move-occurrence-form"' in text


from app.routes.calendar import parse_minutes_by_mode, suggest_location_id

_LOCS = [
    {"id": 2, "name": "Office", "address": "Rua Nova 10, Lisboa", "active": True, "kind": "work"},
    {"id": 3, "name": "Old gym", "address": None, "active": False, "kind": "gym"},
]


class TestLocationPicker:
    def test_preselects_by_name_or_address_ignoring_case_and_spaces(self):
        assert suggest_location_id({"location": "  office "}, _LOCS) == 2
        assert suggest_location_id({"location": "rua nova  10, lisboa"}, _LOCS) == 2

    def test_no_suggestion_when_linked_unknown_or_archived(self):
        assert suggest_location_id({"location": "Office", "place_id": 9}, _LOCS) is None
        assert suggest_location_id({"location": "Somewhere"}, _LOCS) is None
        assert suggest_location_id({"location": None}, _LOCS) is None
        assert suggest_location_id({"location": "Old gym"}, _LOCS) is None

    def test_minutes_by_mode(self):
        assert parse_minutes_by_mode("metro=20, Foot=35") == [("metro", 20), ("foot", 35)]
        assert parse_minutes_by_mode("") == []
        for bad in ("metro", "metro=x", "=5", "car=0"):
            with pytest.raises(ValueError):
                parse_minutes_by_mode(bad)

    def test_form_lists_active_then_archived_and_a_new_option(self, client, mock_api):
        def fake_get(path, params=None):
            return list(reversed(_LOCS)) if path == "/organizer/places" else []
        mock_api["get"].side_effect = fake_get

        text = client.get("/calendar/").text

        assert text.index('<option value="2">Office</option>') < text.index('<option value="3">Old gym (archived)</option>')
        assert '<option value="new">+ New location…</option>' in text
        assert 'name="new_location_from_home"' in text

    def test_day_view_events_carry_the_suggestion(self, client, mock_api):
        event = _event(id=5, title="Office day", start="2026-07-14T09:00:00", end="2026-07-14T17:00:00", location="Office")

        def fake_get(path, params=None):
            return _LOCS if path == "/organizer/places" else [event]
        mock_api["get"].side_effect = fake_get

        text = client.get("/calendar/day/2026-07-14").text

        assert '"suggested_location_id": 2' in text


class TestEventLocation:
    _FORM = {"title": "Dentist", "start_date": "2026-07-14", "start_time": "10:00", "end_time": "11:00"}

    def test_picked_location_is_sent(self, client, mock_api):
        resp = client.post("/calendar/", data={**self._FORM, "location_id": "4"})
        assert resp.status_code == 204
        assert mock_api["post"].await_args.kwargs["json"]["place_id"] == 4

    def test_empty_choice_clears_it_on_update(self, client, mock_api):
        client.patch("/calendar/7", data={**self._FORM, "location_id": ""})
        assert mock_api["patch"].await_args.kwargs["json"]["place_id"] is None

    def test_new_location_is_created_with_minutes_from_home(self, client, mock_api):
        mock_api["get"].return_value = [{"id": 1, "name": "Home", "kind": "home"}]
        mock_api["post"].side_effect = [{"id": 9, "name": "Dentist"}, {"id": 30}]

        resp = client.post("/calendar/", data={
            **self._FORM, "location_id": "new", "new_location_name": " Dentist ", "new_location_kind": "other",
            "new_location_from_home": "metro=20, foot=35",
        })

        assert resp.status_code == 204
        mock_api["get"].assert_awaited_with("/organizer/places", params={"kind": "home"})
        assert mock_api["post"].await_args_list[0].args == ("/organizer/places",)
        assert mock_api["post"].await_args_list[0].kwargs["json"] == {"name": "Dentist", "kind": "other"}
        assert [c.kwargs["json"] for c in mock_api["put"].await_args_list] == [
            {"destination_id": 9, "mode": "metro", "minutes": 20}, {"destination_id": 9, "mode": "foot", "minutes": 35},
        ]
        assert all(c.args == ("/organizer/places/1/travel-times",) for c in mock_api["put"].await_args_list)
        assert mock_api["post"].await_args_list[1].kwargs["json"]["place_id"] == 9

    def test_new_location_needs_a_name_and_valid_minutes(self, client, mock_api):
        resp = client.post("/calendar/", data={**self._FORM, "location_id": "new"})
        assert resp.status_code == 422 and "name" in resp.text
        resp = client.post("/calendar/", data={
            **self._FORM, "location_id": "new", "new_location_name": "Dentist", "new_location_from_home": "metro",
        })
        assert resp.status_code == 422 and "mode=minutes" in resp.text
        mock_api["post"].assert_not_called()

    def test_minutes_without_a_home_location_are_refused_before_creating(self, client, mock_api):
        mock_api["get"].return_value = []
        resp = client.post("/calendar/", data={
            **self._FORM, "location_id": "new", "new_location_name": "Dentist", "new_location_from_home": "car=10",
        })
        assert resp.status_code == 422 and "no Home place" in resp.text
        mock_api["post"].assert_not_called()

    def test_backend_refusal_is_shown(self, client, mock_api):
        import httpx as _httpx
        response = _httpx.Response(409, json={"detail": "A location named 'Dentist' already exists (id 3)"},
                                   request=_httpx.Request("POST", "http://api/organizer/places"))
        mock_api["post"].side_effect = _httpx.HTTPStatusError("409", request=response.request, response=response)
        resp = client.post("/calendar/", data={**self._FORM, "location_id": "new", "new_location_name": "Dentist"})
        assert resp.status_code == 422 and "already exists" in resp.text


class TestSyncWithGoogle:
    def test_empty_dates_keep_the_backend_defaults(self, client, mock_api):
        mock_api["post"].return_value = {"created": 2, "updated": 5, "start": "2026-12-02", "end": "2027-03-02"}

        resp = client.post("/calendar/sync", data={"start": "", "end": ""})

        assert resp.status_code == 200
        assert resp.json() == {"created": 2, "updated": 5, "start": "2026-12-02", "end": "2027-03-02"}
        mock_api["post"].assert_awaited_once_with("/integration/google-calendar/sync", timeout=55.0)

    def test_passes_the_chosen_range(self, client, mock_api):
        mock_api["post"].return_value = {"created": 0, "updated": 1, "start": "2026-11-01", "end": "2026-11-30"}

        resp = client.post("/calendar/sync", data={"start": "2026-11-01", "end": "2026-11-30"})

        assert resp.status_code == 200
        mock_api["post"].assert_awaited_once_with(
            "/integration/google-calendar/sync?start=2026-11-01&end=2026-11-30", timeout=55.0
        )

    def test_only_a_start_date(self, client, mock_api):
        mock_api["post"].return_value = {"created": 0, "updated": 0, "start": "2027-01-01", "end": "2027-04-01"}

        client.post("/calendar/sync", data={"start": "2027-01-01"})

        mock_api["post"].assert_awaited_once_with("/integration/google-calendar/sync?start=2027-01-01", timeout=55.0)

    def test_rejects_an_end_before_the_start(self, client, mock_api):
        resp = client.post("/calendar/sync", data={"start": "2026-12-10", "end": "2026-12-01"})

        assert resp.status_code == 422
        assert "on or after" in resp.text
        mock_api["post"].assert_not_awaited()

    def test_rejects_a_malformed_date(self, client, mock_api):
        resp = client.post("/calendar/sync", data={"start": "12/10/2026"})

        assert resp.status_code == 422
        mock_api["post"].assert_not_awaited()

    def test_relays_the_backend_message(self, client, mock_api):
        mock_api["post"].side_effect = _http_error(503, "Google Calendar not authorized.")

        resp = client.post("/calendar/sync", data={})

        assert resp.status_code == 422
        assert "not authorized" in resp.text

    def test_backend_unreachable_is_a_422(self, client, mock_api):
        mock_api["post"].side_effect = httpx.ReadTimeout("timed out")

        resp = client.post("/calendar/sync", data={})

        assert resp.status_code == 422
        assert "Sync with Google Calendar failed." in resp.text

    def test_page_has_the_sync_button(self, client, mock_api):
        mock_api["get"].side_effect = _get_by_path()

        resp = client.get("/calendar/")

        assert 'onclick="openSyncGoogle()"' in resp.text
        assert 'id="sync-google-modal"' in resp.text
