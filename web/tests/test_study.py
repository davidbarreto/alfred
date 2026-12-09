import httpx
import pytest


def _item(id, description, is_done=False, reason=None, kind="one_shot", **extra):
    return {
        "id": id, "plan_id": 1, "kind": kind, "description": description, "url": None, "done": is_done,
        "position": id, "minutes": 10, "cadence_rule": None, "objective": None, "target": None, "target_unit": None,
        "comparator": None, "due_at": None, "source_type": "cs_tag" if reason else "manual", "source_id": None,
        "reason": reason, **extra,
    }


def _today(items=None, mode="normal", reason=None, review_due=None):
    return {
        "date": "2026-12-09", "mode": mode, "reason": reason, "minutes": sum(i["minutes"] for i in items or []),
        "items": items or [], "review_due": review_due or [], "idle_tracks": [],
        "budget": {
            "week_start": "2026-12-07", "weekly_minutes": 300, "logged": 40, "committed": 120,
            "tracks": [{"track_id": 1, "name": "Guitar", "share": 150, "logged": 40, "committed": 120,
                        "deficit": 110, "paused": False, "idle": True}],
        },
    }


def _today_item(item_id=5, description="Spider"):
    return {"item_id": item_id, "plan_id": 1, "plan_title": "Speed", "track_id": 1, "track_name": "Guitar",
            "description": description, "url": None, "kind": "drill", "role": None, "minutes": 15, "objective": None}


def _serve(mock_api, overview, today=None, tracks=None):
    """Answer the page's three GETs by path (the page calls the overview, today and the tracks)."""
    answers = {
        "/study/plans/overview": overview, "/study/today": today,
        "/study/tracks": tracks if tracks is not None else [{"id": 1, "name": "Guitar"}],
    }

    async def get(path, params=None):
        return answers[path]

    mock_api["get"].side_effect = get


def _plan(id, title, status="active", priority="medium", items=None, tags=None):
    return {
        "id": id, "track_id": 1, "title": title, "goal": f"Goal for {title}", "priority": priority,
        "status": status, "activated_at": "2026-09-27T10:00:00", "completed_at": None,
        "tags": tags or [], "items": items or [],
        "created_at": "2026-09-27T10:00:00", "updated_at": "2026-09-27T10:00:00",
    }


def _overview(active=None, backlog=None):
    return {"active": active or [], "backlog": backlog or []}


def _status_error(method, path, status, detail):
    request = httpx.Request(method, f"http://api{path}")
    response = httpx.Response(status, request=request, json={"detail": detail})
    return httpx.HTTPStatusError("error", request=request, response=response)


class TestStudyPage:
    def test_renders_active_and_backlog(self, client, mock_api):
        _serve(mock_api, _overview(
            active=[_plan(1, "Dynamic programming", tags=["algorithms"], items=[
                _item(1, "Review DP basics", is_done=True), _item(2, "Solve CF 1520E", reason="weakest tag"),
            ])],
            backlog=[_plan(2, "CAP theorem", status="backlog", priority="high")],
        ), _today())

        resp = client.get("/study")

        assert resp.status_code == 200
        assert "Study — Alfred Portal" in resp.text
        assert "Active plans" in resp.text and "(1)" in resp.text
        assert "Dynamic programming" in resp.text
        assert "algorithms" in resp.text
        assert "Why: weakest tag" in resp.text
        assert "1/2 done" in resp.text
        assert "CAP theorem" in resp.text
        assert 'hx-get="/study/history-section"' in resp.text

    def test_today_lists_the_session_with_one_tap_buttons(self, client, mock_api):
        _serve(mock_api, _overview(), _today(items=[_today_item()], review_due=["Guitar"]))

        resp = client.get("/study")

        assert "Practice today" in resp.text and "~15 min" in resp.text
        assert "Spider" in resp.text
        assert "logToday(5, 3)" in resp.text and "logToday(5, 2)" in resp.text and "logToday(5, 4)" in resp.text
        assert "skipToday(5)" in resp.text
        assert "Review due: Guitar" in resp.text

    def test_today_explains_why_there_is_no_session(self, client, mock_api):
        _serve(mock_api, _overview(), _today(mode="none", reason="Rest day"))
        assert "No practice today: Rest day." in client.get("/study").text

    def test_short_session_shows_its_reason(self, client, mock_api):
        _serve(mock_api, _overview(), _today(items=[_today_item()], mode="short", reason="Busy day: a short session"))
        assert "Busy day: a short session" in client.get("/study").text

    def test_budget_links_the_logged_minutes_to_the_practice_log(self, client, mock_api):
        _serve(mock_api, _overview(), _today())

        resp = client.get("/study")

        assert 'href="/study/log"' in resp.text and "40 min logged" in resp.text
        assert "40 / 150 min logged" in resp.text and "nothing this week" in resp.text

    def test_page_survives_an_unavailable_today(self, client, mock_api):
        _serve(mock_api, _overview(), None)
        assert "Today's session is unavailable" in client.get("/study").text

    def test_suggests_next_backlog_plan_when_it_fits(self, client, mock_api):
        _serve(mock_api, _overview(backlog=[_plan(2, "CAP theorem", status="backlog")]), _today())

        assert "Next up from the backlog" in client.get("/study").text

    def test_backlog_plan_that_does_not_fit_shows_why_and_is_not_suggested(self, client, mock_api):
        plan = _plan(2, "CAP theorem", status="backlog")
        plan["fit_note"] = "Guitar needs 40 more min/week: lower another share or wait"
        _serve(mock_api, _overview(active=[_plan(1, "Dynamic programming")], backlog=[plan]), _today())

        resp = client.get("/study")

        assert "Next up from the backlog" not in resp.text
        assert "Guitar needs 40 more min/week" in resp.text

    def test_items_are_capped_at_five_with_a_link_to_the_plan_page(self, client, mock_api):
        items = [_item(i, f"Item number {i}") for i in range(1, 8)]
        _serve(mock_api, _overview(active=[_plan(1, "Big plan", items=items)]), _today())

        resp = client.get("/study")

        assert "Item number 5" in resp.text and "Item number 6" not in resp.text
        assert "See all 7 items" in resp.text and 'href="/study/plans/1"' in resp.text

    def test_drill_row_shows_cadence_goal_and_log_button(self, client, mock_api):
        drill = _item(
            3, "Spider", kind="drill", cadence_rule="FREQ=DAILY", objective="clean at 120", target=120,
            comparator=">=", target_unit="bpm", due_at="2026-12-10T00:00:00+00:00", minutes=15,
        )
        _serve(mock_api, _overview(active=[_plan(1, "Speed", items=[drill])]), _today())

        resp = client.get("/study")

        assert "Every day" in resp.text and "Goal: clean at 120" in resp.text and "&gt;= 120 bpm" in resp.text
        assert "next 2026-12-10" in resp.text
        assert "openLog(3," in resp.text and "objective-reached" in resp.text

    def test_nudges_to_close_plan_when_all_items_done(self, client, mock_api):
        _serve(mock_api, _overview(
            active=[_plan(1, "Dynamic programming", items=[_item(1, "Review DP basics", is_done=True)])],
        ), _today())

        assert "Does this gap look closed?" in client.get("/study").text

    def test_backend_unreachable(self, client, mock_api):
        request = httpx.Request("GET", "http://api/study/plans/overview")
        mock_api["get"].side_effect = httpx.ConnectError("refused", request=request)

        resp = client.get("/study")

        assert resp.status_code == 200


class TestPlanPage:
    def test_lists_every_item(self, client, mock_api):
        plan = _plan(1, "Big plan", items=[_item(i, f"Item number {i}") for i in range(1, 8)])

        async def get(path, params=None):
            return plan if path == "/study/plans/1" else []

        mock_api["get"].side_effect = get

        resp = client.get("/study/plans/1")

        assert resp.status_code == 200 and "Item number 7" in resp.text

    def test_missing_plan_is_404(self, client, mock_api):
        mock_api["get"].side_effect = _status_error("GET", "/study/plans/9", 404, "Study plan not found")
        assert client.get("/study/plans/9").status_code == 404


class TestPracticeLogPage:
    def _log(self, i):
        return {"id": i, "item_id": 5, "item_description": f"Spider {i}", "plan_id": 1, "plan_title": "Speed",
                "track_id": 1, "track_name": "Guitar", "done_at": "2026-12-09T09:30:00", "minutes": 15,
                "value": 95, "rating": 3, "source": "portal", "note": None}

    def test_paginates(self, client, mock_api):
        mock_api["get"].return_value = [self._log(i) for i in range(26)]

        resp = client.get("/study/log?offset=0")

        mock_api["get"].assert_awaited_once_with("/study/logs", params={"limit": 26, "offset": 0})
        assert "Spider 24" in resp.text and "Spider 25" not in resp.text
        assert "offset=25" in resp.text and "2026-12-09 09:30" in resp.text and "good" in resp.text

    def test_empty(self, client, mock_api):
        mock_api["get"].return_value = []
        assert "Nothing logged yet." in client.get("/study/log").text


class TestHistorySection:
    def test_renders_closed_plans_with_pagination(self, client, mock_api):
        plans = [_plan(i, f"Plan {i}", status="completed") for i in range(11)]
        mock_api["get"].return_value = plans

        resp = client.get("/study/history-section?offset=0")

        assert resp.status_code == 200
        mock_api["get"].assert_awaited_once_with(
            "/study/plans", params={"closed": "true", "limit": 11, "offset": 0}
        )
        assert "Plan 9" in resp.text
        assert "Plan 10" not in resp.text
        assert "<html" not in resp.text  # partial, not full page

    def test_empty_state(self, client, mock_api):
        mock_api["get"].return_value = []

        resp = client.get("/study/history-section")

        assert "No finished plans yet." in resp.text


class TestGeneratePlan:
    def test_proxies_to_backend(self, client, mock_api):
        mock_api["post"].return_value = _plan(1, "Dynamic programming")

        resp = client.post("/study/plans/generate")

        assert resp.status_code == 200
        mock_api["post"].assert_awaited_once_with("/study/plans/generate", timeout=60.0)

    def test_reports_backend_error(self, client, mock_api):
        mock_api["post"].side_effect = _status_error("POST", "/study/plans/generate", 502, "LLM returned invalid JSON")

        resp = client.post("/study/plans/generate")

        assert resp.status_code == 502
        assert resp.json() == {"error": "LLM returned invalid JSON"}


class TestPlanActions:
    def test_rejects_unknown_action(self, client, mock_api):
        assert client.post("/study/plans/1/pause").status_code == 404
        mock_api["post"].assert_not_awaited()

    def test_activate(self, client, mock_api):
        mock_api["post"].return_value = _plan(2, "CAP theorem")

        resp = client.post("/study/plans/2/activate")

        assert resp.status_code == 200
        mock_api["post"].assert_awaited_once_with("/study/plans/2/activate")

    def test_forwards_cap_conflict(self, client, mock_api):
        mock_api["post"].side_effect = _status_error(
            "POST", "/study/plans/2/activate", 409, "You already have 3 active plan(s). Finish or abandon one first."
        )

        resp = client.post("/study/plans/2/activate")

        assert resp.status_code == 409
        assert "3 active plan" in resp.json()["error"]

    def test_delete(self, client, mock_api):
        resp = client.delete("/study/plans/2")

        assert resp.status_code == 200
        mock_api["delete"].assert_awaited_once_with("/study/plans/2")

    def test_forwards_a_plan_that_does_not_fit(self, client, mock_api):
        mock_api["post"].side_effect = _status_error("POST", "/study/plans/2/activate", 409, "Guitar needs 20 more min/week")
        resp = client.post("/study/plans/2/activate")
        assert resp.status_code == 409 and "20 more" in resp.json()["error"]


class TestItemAndTrackWrites:
    def test_log_forwards_the_body(self, client, mock_api):
        mock_api["post"].return_value = {"id": 1}

        resp = client.post("/study/items/5/log", json={"rating": 3, "minutes": 15})

        assert resp.status_code == 200
        mock_api["post"].assert_awaited_once_with("/study/items/5/log", json={"rating": 3, "minutes": 15})

    @pytest.mark.parametrize("action", ["skip", "retire", "objective-reached"])
    def test_item_actions(self, client, mock_api, action):
        mock_api["post"].return_value = {"id": 5}
        assert client.post(f"/study/items/5/{action}").status_code == 200
        mock_api["post"].assert_awaited_once_with(f"/study/items/5/{action}")

    def test_unknown_item_action(self, client, mock_api):
        assert client.post("/study/items/5/explode").status_code == 404
        mock_api["post"].assert_not_awaited()

    def test_a_conflict_is_relayed(self, client, mock_api):
        mock_api["post"].side_effect = _status_error("POST", "/study/items/5/log", 409, "This item is retired")
        resp = client.post("/study/items/5/log", json={})
        assert resp.status_code == 409 and resp.json() == {"error": "This item is retired"}

    def test_add_plan_and_item(self, client, mock_api):
        mock_api["post"].return_value = {"id": 7}
        client.post("/study/plans", json={"track_id": 1, "title": "t", "goal": "g"})
        client.post("/study/plans/7/items", json={"description": "d"})
        paths = [call.args[0] for call in mock_api["post"].await_args_list]
        assert paths == ["/study/plans", "/study/plans/7/items"]

    def test_update_track(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 1}
        client.patch("/study/tracks/1", json={"weekly_minutes": 120, "paused_until": None})
        mock_api["patch"].assert_awaited_once_with("/study/tracks/1", json={"weekly_minutes": 120, "paused_until": None})
