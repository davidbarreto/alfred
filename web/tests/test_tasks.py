import json
from datetime import date

import httpx
import pytest

from app.shared.task_board import day_label


def _board(today=(), this_week=(), next_30_days=(), later=(), no_date=(), done=()):
    return {"today": list(today), "this_week": list(this_week), "next_30_days": list(next_30_days),
            "later": list(later), "no_date": list(no_date), "done": list(done)}


def _backend(board=None, tags=(), task=None, completions=()):
    """A `GET` stand-in answering each backend path the portal reads."""
    def get(path, params=None, **kwargs):
        if path == "/organizer/tasks/board":
            return board or _board()
        if path == "/organizer/tasks/tags":
            return list(tags)
        if path.endswith("/completions"):
            return list(completions)
        return task
    return get


def _task(id=1, title="Buy milk", status="TODO", priority="LOW", urgency="NORMAL",
          deadline=None, tags=None, recurrence_rule=None, **extra):
    return {
        "id": id, "title": title, "status": status, "priority": priority, "urgency": urgency,
        "deadline": deadline, "tags": tags or [], "recurrence_rule": recurrence_rule,
        "is_done_today": False, "is_done_in_cycle": False,
        "streak": None, "total_completions": None, "missed_count": None,
        "due_on": None, "missed": False, "last_done_on": None, **extra,
    }


def _detail(text, task_id):
    """The opened part of one row."""
    return text.split(f'data-task-detail="{task_id}"')[1].split("data-task-head")[0].split("</details>")[0]


class TestBoardPage:
    def test_draws_the_groups_with_counts_and_today_and_this_week_open(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(
            today=[_task(1, "Pay rent"), _task(2, "Call bank")], this_week=[_task(3, "Gym")],
            next_30_days=[_task(4, "Renew passport")], no_date=[_task(5, "Read book")],
        ))

        text = client.get("/tasks/").text

        groups = [chunk.split("</summary>")[0] for chunk in text.split("<details data-group=")[1:]]
        assert [g.split('"')[1] for g in groups] == ["today", "this_week", "next_30_days", "no_date", "done"]
        assert ["open" in g.split(">")[0] for g in groups] == [True, True, False, False, False]
        assert '<span class="font-normal text-gray-400" data-group-count>2</span>' in groups[0]
        assert text.index("Pay rent") < text.index("Gym") < text.index("Renew passport") < text.index("Read book")

    def test_empty_groups_are_left_out_but_done_keeps_its_link(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(this_week=[_task(3, "Gym")]))

        text = client.get("/tasks/").text

        assert 'data-group="today"' not in text
        assert 'data-group="done"' in text
        assert 'href="/tasks/completed"' in text

    def test_says_when_there_is_nothing_open(self, client, mock_api):
        mock_api["get"].side_effect = _backend()

        assert "No open tasks." in client.get("/tasks/").text

    def test_old_filter_links_still_open_the_page(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(1, "Pay rent")]))

        assert "Pay rent" in client.get("/tasks/?filter=habits").text

    def test_has_the_filter_bar_and_its_script(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(1, "Pay rent")]))

        text = client.get("/tasks/").text

        for name in ("text", "where", "repeats", "tags"):
            assert f'data-filter="{name}"' in text
        assert "data-filter-clear" in text
        assert 'src="/static/js/task-filters.js"' in text

    def test_tag_filter_offers_only_tags_of_open_tasks(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(
            today=[_task(1, tags=["Work", "errand"])],
            done=[_task(2, status="DONE", tags=["finished"]),
                  _task(3, recurrence_rule="FREQ=DAILY", is_done_in_cycle=True, tags=["habit"])],
        ), tags=["finished", "cancelled-only"])

        text = client.get("/tasks/").text

        offered = '["errand", "habit", "Work"]'
        assert f"data-open-tags='{offered}'" in text
        assert f"data-known-only\n             data-known='{offered}'" in text

    def test_backend_failure_is_shown(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")

        text = client.get("/tasks/").text

        assert "Cannot reach backend" in text
        assert "No open tasks." not in text

    def test_list_fragment_is_only_the_groups(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(1, "Pay rent")]))

        text = client.get("/tasks/list").text

        assert "Pay rent" in text and "<html" not in text

    def test_form_tags_use_the_chip_input_with_known_tags(self, client, mock_api):
        mock_api["get"].side_effect = _backend(tags=["personal", "work"])

        text = client.get("/tasks/").text

        assert 'data-tag-input data-no-budget-warning data-known=\'["personal", "work"]\'' in text


class TestRow:
    def test_details_hold_priority_history_figures_id_and_tags(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(
            56, priority="HIGH", tags=["house"], recurrence_rule="FREQ=WEEKLY",
            total_completions=7, streak=3, missed_count=2, last_done_on="2020-12-20",
        )]))

        detail = _detail(client.get("/tasks/").text, 56)

        for expected in ("Priority: High", "Done 7×", "Last done 20 Dec 2020", "2 missed",
                         'title="Task ID 56">#56</span>', ">house</span>"):
            assert expected in detail

    @pytest.mark.parametrize("urgency,priority,colour", [
        ("URGENT", "LOW", "bg-[#E24B4A]"), ("NORMAL", "HIGH", "bg-[#BA7517]"), ("NORMAL", "MEDIUM", "bg-[#378ADD]"),
    ])
    def test_left_edge_colour(self, client, mock_api, urgency, priority, colour):
        mock_api["get"].side_effect = _backend(_board(today=[_task(urgency=urgency, priority=priority)]))

        assert f"w-[3px] {colour}" in client.get("/tasks/").text

    def test_low_priority_has_no_edge_and_no_word_on_the_closed_row(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(4)]))

        text = client.get("/tasks/").text

        assert "w-[3px]" not in text
        assert "Low" not in text.split('id="task-4"')[1].split("data-task-detail")[0]

    def test_shows_place_and_minutes(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(estimate_minutes=15, context="phone")]))

        assert "phone · 15 min" in client.get("/tasks/").text

    def test_edit_gets_the_task_without_the_row_only_values(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(estimate_minutes=15, deadline="2026-07-20")]))

        text = client.get("/tasks/").text

        edit = text.split("openEditTask(")[1].split(")'")[0]
        assert '"deadline": "2026-07-20"' in edit and '"estimate_minutes": 15' in edit
        assert "edge" not in edit

    def test_open_one_off_actions(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(4)]))

        detail = _detail(client.get("/tasks/").text, 4)

        for present in ('hx-patch="/tasks/4/doing"', "openDoneOnDate(4, false)", 'hx-post="/tasks/4/snooze"',
                        'hx-delete="/tasks/4"'):
            assert present in detail
        for absent in ("/undo", "/history", "/end"):
            assert absent not in detail

    def test_open_recurring_actions(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(4, recurrence_rule="FREQ=DAILY")]))

        detail = _detail(client.get("/tasks/").text, 4)

        assert 'hx-get="/tasks/4/history"' in detail and 'hx-post="/tasks/4/end"' in detail
        assert "openDoneOnDate(4, true)" in detail
        assert "/undo" not in detail and "/doing" not in detail

    def test_done_this_cycle_row_is_ticked_and_can_be_undone(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(
            done=[_task(4, recurrence_rule="FREQ=DAILY", is_done_in_cycle=True)]))

        text = client.get("/tasks/").text

        assert "checked disabled" in text
        assert 'hx-post="/tasks/4/undo"' in text

    def test_finished_one_off_can_be_undone_but_not_done_again(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(done=[_task(4, status="DONE")]))

        detail = _detail(client.get("/tasks/").text, 4)

        assert 'hx-post="/tasks/4/undo"' in detail
        assert "openDoneOnDate" not in detail

    def test_every_action_swaps_the_whole_list(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(4)], done=[_task(5, status="DONE")]))

        text = client.get("/tasks/list").text

        assert text.count('hx-target="#task-list"') == sum(
            text.count(f"hx-{verb}=") for verb in ("post", "patch", "delete"))


class TestRowFilterData:
    def test_row_says_what_the_filters_match_on(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[
            _task(1, 'Fix "that" <door>', context="home", tags=["house"]),
        ]))

        row = client.get("/tasks/").text.split("data-task-row")[1].split(">\n")[0]

        assert 'data-title="Fix &#34;that&#34; &lt;door&gt;"' in row
        assert 'data-where="home"' in row
        assert """data-tags='["house"]'""" in row

    @pytest.mark.parametrize("rule,kind", [
        (None, "one-off"), ("FREQ=DAILY", "daily"), ("FREQ=WEEKLY;BYDAY=MO", "weekly"),
        ("FREQ=WEEKLY;INTERVAL=2", "weekly"), ("FREQ=MONTHLY", "monthly"), ("FREQ=YEARLY", "monthly"),
    ])
    def test_repeats_kind(self, client, mock_api, rule, kind):
        mock_api["get"].side_effect = _backend(_board(today=[_task(recurrence_rule=rule)]))

        assert f'data-repeats="{kind}"' in client.get("/tasks/").text


class TestDayLabel:
    TODAY = date(2026, 12, 30)  # a Wednesday

    @pytest.mark.parametrize("fields,expected", [
        ({"due_on": None}, None),
        ({"due_on": "2026-12-28"}, ("Overdue · 28 Dec", "late")),
        ({"due_on": "2026-12-27", "missed": True, "recurrence_rule": "FREQ=WEEKLY;BYDAY=SU"}, ("Missed Sunday", "late")),
        ({"due_on": "2026-12-30"}, ("Today", "late")),
        ({"due_on": "2026-12-31"}, ("Tomorrow", "soon")),
        ({"due_on": "2027-01-02"}, ("Saturday", "plain")),
        ({"due_on": "2027-01-04"}, ("4 Jan 2027", "plain")),
        ({"due_on": "2026-12-30", "recurrence_rule": "FREQ=DAILY"}, None),
        ({"due_on": "2027-01-03", "recurrence_rule": "FREQ=WEEKLY"}, None),
        ({"due_on": "2026-12-31", "recurrence_rule": "FREQ=MONTHLY"}, None),
        ({"due_on": "2026-12-31", "recurrence_rule": "FREQ=MONTHLY", "deadline": "2026-12-31"}, ("Tomorrow", "soon")),
    ])
    def test_label(self, fields, expected):
        assert day_label(_task(**fields), self.TODAY) == expected


class TestRecurrenceLabels:
    @pytest.mark.parametrize("rule,label", [
        ("FREQ=DAILY", "daily"),
        ("FREQ=WEEKLY;BYDAY=MO", "weekly"),
        ("FREQ=YEARLY", "yearly"),
        ("FREQ=YEARLY;INTERVAL=2", "every 2 years"),
        ("FREQ=MONTHLY;INTERVAL=4", "every 4 months"),
        ("FREQ=MONTHLY", "monthly"),
    ])
    def test_row_names_the_cadence(self, client, mock_api, rule, label):
        mock_api["get"].side_effect = _backend(_board(today=[_task(7, "Road tax", recurrence_rule=rule)]))

        assert f"ti-repeat\"></i> {label}</span>" in client.get("/tasks/").text


class TestCompletedPage:
    def test_lists_a_page_of_finished_one_offs(self, client, mock_api):
        mock_api["get"].return_value = [_task(9, "Old chore", status="DONE", completed_at="2026-09-01T10:00:00+00:00")]

        text = client.get("/tasks/completed").text

        assert "Old chore" in text and "01 Sep 2026" in text
        assert 'hx-post="/tasks/9/undo"' in text and 'hx-delete="/tasks/9"' in text
        assert "Older" not in text and "Newer" not in text
        mock_api["get"].assert_awaited_once_with("/organizer/tasks/completed", params={"limit": 51, "offset": 0})

    def test_pages_both_ways(self, client, mock_api):
        mock_api["get"].return_value = [_task(i, f"Chore {i}", status="DONE") for i in range(51)]

        text = client.get("/tasks/completed?offset=50").text

        assert 'href="/tasks/completed?offset=100"' in text
        assert 'href="/tasks/completed?offset=0"' in text
        assert "Chore 50" not in text

    def test_backend_failure_is_shown(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")

        assert "Could not load the completed tasks." in client.get("/tasks/completed").text


class TestUpdateTask:
    def test_updates_task_and_renders_the_board(self, client, mock_api):
        mock_api["patch"].return_value = _task(id=3, title="Buy oat milk", priority="HIGH")
        mock_api["get"].side_effect = _backend(_board(today=[_task(3, "Buy oat milk", priority="HIGH")]))

        resp = client.patch("/tasks/3", data={
            "title": "Buy oat milk",
            "priority": "HIGH",
            "urgency": "NORMAL",
            "deadline": "2026-07-20",
            "tags": "groceries, urgent",
            "recurrence_rule": "",
        })

        assert resp.status_code == 200
        assert "Buy oat milk" in resp.text
        mock_api["patch"].assert_any_await("/organizer/tasks/3", json={
            "title": "Buy oat milk",
            "priority": "HIGH",
            "urgency": "NORMAL",
            "tags": ["groceries", "urgent"],
            "deadline": "2026-07-20",
            "recurrence_rule": None,
            "estimate_minutes": None,
            "context": None,
            "available_from": None,
        })

    def test_clearing_deadline_and_recurrence_sends_null(self, client, mock_api):
        mock_api["patch"].return_value = _task(id=3)
        mock_api["get"].side_effect = _backend(_board(today=[_task(3)]))

        resp = client.patch("/tasks/3", data={
            "title": "Buy milk",
            "priority": "LOW",
            "urgency": "NORMAL",
            "tags": "",
        })

        assert resp.status_code == 200
        mock_api["patch"].assert_any_await("/organizer/tasks/3", json={
            "title": "Buy milk",
            "priority": "LOW",
            "urgency": "NORMAL",
            "tags": [],
            "deadline": None,
            "recurrence_rule": None,
            "estimate_minutes": None,
            "context": None,
            "available_from": None,
        })

    def test_update_sends_planning_fields(self, client, mock_api):
        mock_api["patch"].return_value = _task(id=3)
        mock_api["get"].side_effect = _backend(_board(today=[_task(3)]))

        resp = client.patch("/tasks/3", data={
            "title": "Buy tickets", "tags": "", "estimate_minutes": "10", "context": "phone",
            "available_from": "2026-10-24",
        })

        assert resp.status_code == 200
        payload = mock_api["patch"].await_args.kwargs["json"]
        assert (payload["estimate_minutes"], payload["context"], payload["available_from"]) == (10, "phone", "2026-10-24")

    def test_update_can_clear_planning_fields(self, client, mock_api):
        mock_api["patch"].return_value = _task(id=3)
        mock_api["get"].side_effect = _backend(_board(today=[_task(3)]))

        client.patch("/tasks/3", data={"title": "x", "tags": "", "estimate_minutes": "", "context": ""})

        payload = mock_api["patch"].await_args.kwargs["json"]
        assert (payload["estimate_minutes"], payload["context"]) == (None, None)

    @pytest.mark.parametrize("estimate", ["abc", "0", "-5", "1.5"])
    def test_invalid_estimate_is_rejected_before_calling_the_backend(self, client, mock_api, estimate):
        resp = client.patch("/tasks/3", data={"title": "x", "tags": "", "estimate_minutes": estimate})

        assert resp.status_code == 422
        assert "whole number of minutes" in resp.text
        mock_api["patch"].assert_not_called()

    def test_returns_422_when_backend_update_fails(self, client, mock_api):
        request = httpx.Request("PATCH", "http://api/organizer/tasks/3")
        response = httpx.Response(404, json={"detail": "Task not found"}, request=request)
        mock_api["patch"].side_effect = httpx.HTTPStatusError("not found", request=request, response=response)

        resp = client.patch("/tasks/3", data={"title": "Buy milk"})

        assert resp.status_code == 422
        assert "Task not found" in resp.text

    def test_requires_authentication(self, anon_client):
        resp = anon_client.patch("/tasks/3", data={"title": "Buy milk"}, follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestSnoozeTask:
    def test_snoozes_and_says_so(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(3, "Learn guitar")]))

        resp = client.post("/tasks/3/snooze")

        assert resp.status_code == 200
        assert "Learn guitar" in resp.text
        assert json.loads(resp.headers["HX-Trigger"]) == {"task-toast": {"message": "Snoozed"}}
        mock_api["post"].assert_awaited_once_with("/organizer/tasks/3/snooze")

    def test_returns_422_when_backend_snooze_fails(self, client, mock_api):
        request = httpx.Request("POST", "http://api/organizer/tasks/3/snooze")
        response = httpx.Response(404, json={"detail": "Task not found"}, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("not found", request=request, response=response)

        resp = client.post("/tasks/3/snooze")

        assert resp.status_code == 422

    def test_requires_authentication(self, anon_client):
        resp = anon_client.post("/tasks/3/snooze", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestResetUrgency:
    _RESULT = {"days": 7, "tasks_urgency_reset": 5, "tasks_deadline_moved": 3, "tasks_snoozed": 1}

    def test_resets_and_renders_refreshed_list_with_summary(self, client, mock_api):
        mock_api["post"].return_value = self._RESULT
        mock_api["get"].side_effect = _backend(_board(today=[_task(3, "Learn guitar")]))

        resp = client.post("/tasks/reset-urgency")

        assert resp.status_code == 200
        assert "Learn guitar" in resp.text
        assert resp.headers["X-Urgency-Reset-Summary"] == (
            "Reset 5 urgent task(s), moved 3 deadline(s), snoozed 1 undated task(s) for 7 days."
        )
        mock_api["post"].assert_awaited_once_with("/core/urgency-reset")

    def test_returns_422_when_backend_fails(self, client, mock_api):
        request = httpx.Request("POST", "http://api/core/urgency-reset")
        response = httpx.Response(500, request=request)
        mock_api["post"].side_effect = httpx.HTTPStatusError("boom", request=request, response=response)

        resp = client.post("/tasks/reset-urgency")

        assert resp.status_code == 422

    def test_requires_authentication(self, anon_client):
        resp = anon_client.post("/tasks/reset-urgency", follow_redirects=False)

        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login")


class TestMarkTaskDone:
    def test_passes_occurrence_date_to_backend(self, client, mock_api):
        mock_api["get"].side_effect = _backend()

        resp = client.post("/tasks/3/done?occurrence_date=2026-10-04")

        assert resp.status_code == 200
        mock_api["post"].assert_called_once_with("/organizer/tasks/3/complete?occurrence_date=2026-10-04")

    def test_backdate_flag_is_forwarded(self, client, mock_api):
        mock_api["get"].side_effect = _backend()

        client.post("/tasks/3/done?occurrence_date=2026-10-04&backdate=true")

        mock_api["post"].assert_called_once_with(
            "/organizer/tasks/3/complete?occurrence_date=2026-10-04&backdate=true"
        )

    def test_tick_returns_the_board_and_offers_undo(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(done=[_task(3, "Water plants", status="DONE")]))

        resp = client.post("/tasks/3/done")

        mock_api["post"].assert_called_once_with("/organizer/tasks/3/complete")
        assert "Water plants" in resp.text
        assert json.loads(resp.headers["HX-Trigger"]) == {"task-toast": {"message": "Done", "undo": 3}}

    def test_done_on_a_date_offers_no_undo(self, client, mock_api):
        mock_api["get"].side_effect = _backend()

        assert "HX-Trigger" not in client.post("/tasks/3/done?occurrence_date=2026-10-04").headers

    @pytest.mark.parametrize("query", ["", "?occurrence_date=2026-10-04"])
    def test_failure_returns_an_error_status(self, client, mock_api, query):
        mock_api["post"].side_effect = httpx.HTTPError("boom")

        assert client.post(f"/tasks/3/done{query}").status_code == 502

    def test_saved_but_not_reloaded_says_so(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")

        resp = client.post("/tasks/3/done")

        assert resp.status_code == 200
        assert "Cannot reach backend" in resp.text


class TestMarkTaskDoing:
    def test_sets_doing_and_returns_the_board(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(3, "Taxes", status="DOING")]))

        resp = client.patch("/tasks/3/doing")

        mock_api["patch"].assert_awaited_once_with("/organizer/tasks/3", json={"status": "DOING"})
        assert "In progress" in resp.text

    def test_backend_failure_returns_502(self, client, mock_api):
        mock_api["patch"].side_effect = httpx.HTTPError("boom")

        assert client.patch("/tasks/3/doing").status_code == 502


class TestEndRecurringTask:
    def test_cancels_via_backend_and_returns_the_board(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(6, "Still here")]))

        resp = client.post("/tasks/5/end")

        assert "Still here" in resp.text
        mock_api["post"].assert_called_once_with("/organizer/tasks/5/cancel")

    def test_backend_failure_returns_502(self, client, mock_api):
        mock_api["post"].side_effect = httpx.HTTPError("boom")

        assert client.post("/tasks/5/end").status_code == 502


def _completion(id=7, occurrence_date="2026-09-01", completed_at="2026-09-03T12:00:00+00:00"):
    return {"id": id, "task_id": 1, "occurrence_date": occurrence_date, "completed_at": completed_at}


class TestTaskHistoryEditing:
    def test_edit_form_shown_for_selected_completion(self, client, mock_api):
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), [_completion()]]

        resp = client.get("/tasks/1/completions/7/edit")

        assert resp.status_code == 200
        assert 'name="occurrence_date"' in resp.text
        assert 'value="2026-09-01"' in resp.text

    def test_plain_history_has_edit_button_and_no_form(self, client, mock_api):
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), [_completion()]]

        resp = client.get("/tasks/1/history")

        assert "/tasks/1/completions/7/edit" in resp.text
        assert 'name="occurrence_date"' not in resp.text

    def test_save_patches_backend_and_returns_history(self, client, mock_api):
        mock_api["patch"].return_value = _completion()
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), [_completion()]]

        resp = client.patch("/tasks/1/completions/7", data={"occurrence_date": "2026-08-01", "completed_on": "2026-09-02"})

        assert resp.status_code == 200
        mock_api["patch"].assert_called_once_with(
            "/organizer/tasks/1/completions/7",
            json={"occurrence_date": "2026-08-01", "completed_on": "2026-09-02"},
        )

    def test_backend_conflict_rerenders_edit_form_with_reason(self, client, mock_api):
        request = httpx.Request("PATCH", "http://api/x")
        response = httpx.Response(409, json={"detail": "A completion already exists for 2026-08-01."}, request=request)
        mock_api["patch"].side_effect = httpx.HTTPStatusError("conflict", request=request, response=response)
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), [_completion()]]

        resp = client.patch("/tasks/1/completions/7", data={"occurrence_date": "2026-08-01", "completed_on": "2026-09-02"})

        assert resp.status_code == 200
        assert "already exists" in resp.text
        assert 'name="occurrence_date"' in resp.text


class TestUndo:
    def test_recurring_deletes_the_latest_completion(self, client, mock_api):
        mock_api["get"].side_effect = _backend(
            _board(today=[_task(4, "Water plants", recurrence_rule="FREQ=DAILY")]),
            task=_task(4, recurrence_rule="FREQ=DAILY"),
            completions=[_completion(id=9, occurrence_date="2026-09-02"), _completion(id=7)],
        )

        resp = client.post("/tasks/4/undo")

        assert "Water plants" in resp.text
        mock_api["delete"].assert_called_once_with("/organizer/tasks/4/completions/9")
        mock_api["patch"].assert_not_called()

    def test_one_off_goes_back_to_todo(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(4)]), task=_task(4, status="DONE"))

        assert client.post("/tasks/4/undo").status_code == 200

        mock_api["patch"].assert_awaited_once_with("/organizer/tasks/4", json={"status": "TODO"})
        mock_api["delete"].assert_not_called()

    @pytest.mark.parametrize("task", [_task(4), _task(4, recurrence_rule="FREQ=DAILY")])
    def test_nothing_to_undo_is_a_conflict(self, client, mock_api, task):
        mock_api["get"].side_effect = _backend(task=task)

        assert client.post("/tasks/4/undo").status_code == 409
        mock_api["delete"].assert_not_called()
        mock_api["patch"].assert_not_called()

    def test_backend_failure_returns_502(self, client, mock_api):
        mock_api["get"].side_effect = _backend(task=_task(4, status="DONE"))
        mock_api["patch"].side_effect = httpx.HTTPError("boom")

        assert client.post("/tasks/4/undo").status_code == 502

    def test_history_delete_removes_the_completion_and_returns_history(self, client, mock_api):
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), []]

        resp = client.delete("/tasks/1/completions/7")

        assert resp.status_code == 200
        mock_api["delete"].assert_called_once_with("/organizer/tasks/1/completions/7")
        assert "Nothing recorded yet." in resp.text

    def test_history_delete_failure_shows_the_error(self, client, mock_api):
        mock_api["delete"].side_effect = httpx.HTTPError("boom")
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), [_completion()]]

        resp = client.delete("/tasks/1/completions/7")

        assert "Could not remove the completion." in resp.text

    def test_history_rows_offer_removal(self, client, mock_api):
        mock_api["get"].side_effect = [_task(id=1, recurrence_rule="FREQ=MONTHLY"), [_completion()]]

        assert 'hx-delete="/tasks/1/completions/7"' in client.get("/tasks/1/history").text

    def test_history_changes_ask_the_page_to_reload_the_list(self, client, mock_api):
        mock_api["get"].side_effect = _backend(task=_task(1, recurrence_rule="FREQ=MONTHLY"))

        assert client.delete("/tasks/1/completions/7").headers["HX-Trigger"] == "tasks-changed"
        assert "HX-Trigger" not in client.get("/tasks/1/history").headers


class TestCreateTaskPlanningFields:
    def test_create_sends_only_the_planning_fields_that_are_set(self, client, mock_api):
        mock_api["post"].return_value = _task(id=9)
        mock_api["get"].side_effect = _backend(_board(today=[_task(9)]))

        client.post("/tasks/", data={"title": "Buy tickets", "estimate_minutes": "10", "context": "phone"})

        payload = mock_api["post"].await_args.kwargs["json"]
        assert payload["estimate_minutes"] == 10 and payload["context"] == "phone"
        assert "available_from" not in payload

    def test_create_without_planning_fields_leaves_them_out(self, client, mock_api):
        mock_api["post"].return_value = _task(id=9)
        mock_api["get"].side_effect = _backend(_board(today=[_task(9)]))

        client.post("/tasks/", data={"title": "Plain"})

        payload = mock_api["post"].await_args.kwargs["json"]
        assert not {"estimate_minutes", "context", "available_from"} & set(payload)

    def test_create_rejects_a_bad_estimate(self, client, mock_api):
        resp = client.post("/tasks/", data={"title": "x", "estimate_minutes": "soon"})
        assert resp.status_code == 422
        mock_api["post"].assert_not_called()


class TestDeleteTask:
    def test_delete_button_reaches_the_backend(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(today=[_task(6, "Still here")]))

        resp = client.delete("/tasks/5")

        assert "Still here" in resp.text
        mock_api["delete"].assert_awaited_once_with("/organizer/tasks/5")

    def test_backend_failure_returns_502(self, client, mock_api):
        mock_api["delete"].side_effect = httpx.HTTPError("boom")

        assert client.delete("/tasks/5").status_code == 502


class TestSkip:
    def test_open_rows_offer_skip_or_wont_do(self, client, mock_api):
        mock_api["get"].side_effect = _backend(_board(
            today=[_task(1, recurrence_rule="FREQ=DAILY"), _task(2)],
        ))

        text = client.get("/tasks/").text

        assert 'hx-post="/tasks/1/skip"' in _detail(text, 1)
        assert "Won&#39;t do" in _detail(text, 2)

    @pytest.mark.parametrize("extra,label", [
        ({"is_done_in_cycle": True, "is_skipped_in_cycle": True}, "Skipped"),
        ({"status": "CANCELLED"}, "Won't do"),
    ])
    def test_a_skipped_row_is_labelled_and_has_no_checkbox(self, client, mock_api, extra, label):
        mock_api["get"].side_effect = _backend(_board(done=[_task(1) | extra]))

        row = client.get("/tasks/").text.split('id="task-1"')[1]

        assert label.replace("'", "&#39;") in row or label in row
        assert 'type="checkbox"' not in row.split("data-task-detail")[0]
        assert 'hx-post="/tasks/1/skip"' not in row

    def test_skip_calls_the_backend_and_offers_undo(self, client, mock_api):
        mock_api["get"].side_effect = _backend()
        mock_api["post"].return_value = _task(4, recurrence_rule="FREQ=DAILY")

        resp = client.post("/tasks/4/skip")

        mock_api["post"].assert_called_once_with("/organizer/tasks/4/skip")
        assert json.loads(resp.headers["HX-Trigger"])["task-toast"] == {"message": "Skipped", "undo": 4}

    def test_undo_reopens_a_wont_do_one_off(self, client, mock_api):
        mock_api["get"].side_effect = _backend(task=_task(4, status="CANCELLED"))

        client.post("/tasks/4/undo")

        mock_api["patch"].assert_called_once_with("/organizer/tasks/4", json={"status": "TODO"})

    def test_history_can_turn_a_done_entry_into_a_skip(self, client, mock_api):
        mock_api["get"].side_effect = _backend(task=_task(1, recurrence_rule="FREQ=DAILY"), completions=[_completion()])

        resp = client.post("/tasks/1/completions/7/status", data={"status": "SKIPPED"})

        assert resp.status_code == 200
        mock_api["patch"].assert_called_once_with("/organizer/tasks/1/completions/7", json={"status": "SKIPPED"})
