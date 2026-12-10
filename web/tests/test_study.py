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

    def test_today_previews_the_session_and_links_each_item_to_its_practice_card(self, client, mock_api):
        _serve(mock_api, _overview(), _today(items=[_today_item()], review_due=["Guitar"]))

        resp = client.get("/study")

        assert "Practice today" in resp.text and "~15 min" in resp.text
        assert "Spider" in resp.text
        assert 'id="start-practice"' in resp.text
        assert 'href="/study/session#session-item-5"' in resp.text
        assert "logToday" not in resp.text and "skipToday" not in resp.text  # logging happens on the practice page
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

    def test_backlog_plans_link_to_their_page_and_count_a_path_steps(self, client, mock_api):
        path = _plan(2, "Arpeggios", status="backlog") | {"units": [{"id": 5}, {"id": 6}, {"id": 7}]}
        _serve(mock_api, _overview(backlog=[path]), _today())

        text = client.get("/study").text

        assert '<a href="/study/plans/2">Arpeggios</a>' in text and "3 step(s)" in text

    def test_suggests_next_backlog_plan_when_it_fits(self, client, mock_api):
        _serve(mock_api, _overview(backlog=[_plan(2, "CAP theorem", status="backlog")]), _today())

        assert "Next up from the backlog" in client.get("/study").text

    def test_backlog_plan_that_does_not_fit_shows_why_and_is_not_suggested(self, client, mock_api):
        plan = _plan(2, "CAP theorem", status="backlog")
        plan["fit_note"] = "Guitar: 40 min/week over its 150 min share"
        _serve(mock_api, _overview(active=[_plan(1, "Dynamic programming")], backlog=[plan]), _today())

        resp = client.get("/study")

        assert "Next up from the backlog" not in resp.text
        assert "Guitar: 40 min/week over its 150 min share" in resp.text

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
            active=[_plan(1, "Dynamic programming", items=[_item(1, "Review DP basics", is_done=True)])
                    | {"completion_suggested": True}],
        ), _today())

        assert "Does this gap look closed?" in client.get("/study").text

    def test_backend_unreachable(self, client, mock_api):
        request = httpx.Request("GET", "http://api/study/plans/overview")
        mock_api["get"].side_effect = httpx.ConnectError("refused", request=request)

        resp = client.get("/study")

        assert resp.status_code == 200


class TestInsightsPage:
    def test_chart_per_track_with_the_weeks_over_the_share(self, client, mock_api):
        history = {"weeks": ["2026-11-30", "2026-12-07"], "tracks": [
            {"track_id": 2, "name": "Guitar", "share": 150, "minutes": [180, 40], "weeks_over": 1},
            {"track_id": 1, "name": "Software Engineering", "share": 150, "minutes": [0, 0], "weeks_over": 0},
        ]}

        async def get(path, params=None):
            assert path == "/study/budget/history" and params == {"weeks": 12}
            return history

        mock_api["get"].side_effect = get
        text = client.get("/study/insights").text

        assert 'id="chart-track-2"' in text and 'id="chart-track-1"' in text
        assert "over it in 1 of the last 12 weeks" in text and "never over it" in text
        assert '["30 Nov", "7 Dec"]' in text

    def test_history_unavailable(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")
        text = client.get("/study/insights").text
        assert "Could not load the practice history" in text and "chart.umd" not in text

    def test_study_page_links_the_insights(self, client, mock_api):
        _serve(mock_api, _overview(), _today())
        assert 'href="/study/insights"' in client.get("/study").text


class TestPlanPage:
    def test_lists_every_item(self, client, mock_api):
        plan = _plan(1, "Big plan", items=[_item(i, f"Item number {i}") for i in range(1, 8)])

        async def get(path, params=None):
            return plan if path == "/study/plans/1" else []

        mock_api["get"].side_effect = get

        resp = client.get("/study/plans/1")

        assert resp.status_code == 200 and "Item number 7" in resp.text

    def test_path_shows_path_wide_items_and_units_by_status(self, client, mock_api):
        units = [
            {"id": 7, "plan_id": 1, "position": 0, "title": "Triads", "concept": "Three notes", "material": None,
             "objective": "clean at 100", "status": "done", "started_at": None, "done_at": "2026-12-01T10:00:00"},
            {"id": 8, "plan_id": 1, "position": 1, "title": "Sevenths", "concept": "Four notes", "material": None,
             "objective": "clean at 90", "status": "current", "started_at": "2026-12-01T10:00:00", "done_at": None},
            {"id": 9, "plan_id": 1, "position": 2, "title": "Connecting", "concept": None, "material": None,
             "objective": "over changes", "status": "locked", "started_at": None, "done_at": None},
        ]
        items = [
            _item(1, "Warm-up spider", unit_id=None, role="warmup"),
            _item(2, "Seventh sweeps", unit_id=8, material="```theory\nkind: scale\n```", score="theory"),
            _item(3, "Connect over ii-V", unit_id=9),
        ]
        plan = _plan(1, "Arpeggios", items=items) | {"units": units, "completion_suggested": False}

        async def get(path, params=None):
            return plan if path == "/study/plans/1" else []

        mock_api["get"].side_effect = get
        resp = client.get("/study/plans/1")

        text = resp.text
        assert "Whole path" not in text and "step 2 of 3" in text
        assert text.count("-item-1\"") == 3  # a path-wide item is listed in every step
        assert 'id="step-8-item-1"' in text and 'id="step-9-item-1"' in text
        assert "unitReached(8)" in text and "unitReached(7)" not in text and "unitReached(9)" not in text
        assert text.index("Triads") < text.index("Sevenths") < text.index("Connecting")
        assert "openScore(2)" in text and "study-scores.js" in text
        assert '"score": "theory"' in text  # items data for the score dialog
        assert "complete this plan?" not in text

    def test_each_step_lists_warm_ups_then_its_exercises_then_the_application(self, client, mock_api):
        units = [{"id": 8, "plan_id": 1, "position": 0, "title": "Sevenths", "concept": None, "material": None,
                  "objective": "clean at 90", "status": "current", "started_at": None, "done_at": None}]
        items = [
            _item(1, "The goal song", unit_id=None, role="application"),
            _item(2, "Seventh sweeps", unit_id=8, role="exercise"),
            _item(3, "Spider warm-up", unit_id=None, role="warmup"),
        ]
        plan = _plan(1, "Arpeggios", items=items) | {"units": units, "completion_suggested": False}

        async def get(path, params=None):
            return plan if path == "/study/plans/1" else []

        mock_api["get"].side_effect = get
        text = client.get("/study/plans/1").text

        assert text.index("Spider warm-up") < text.index("Seventh sweeps") < text.index("The goal song")
        assert text.count(">every step</span>") == 2

    def test_completion_suggestion_offers_to_complete(self, client, mock_api):
        plan = _plan(1, "Arpeggios", items=[_item(1, "x", is_done=True)]) | {"completion_suggested": True}

        async def get(path, params=None):
            return plan if path == "/study/plans/1" else []

        mock_api["get"].side_effect = get
        assert "complete this plan?" in client.get("/study/plans/1").text

    def test_missing_plan_is_404(self, client, mock_api):
        mock_api["get"].side_effect = _status_error("GET", "/study/plans/9", 404, "Study plan not found")
        assert client.get("/study/plans/9").status_code == 404


class TestPracticeLogPage:
    def _log(self, i):
        return {"id": i, "item_id": 5, "item_description": f"Spider {i}", "plan_id": 1, "plan_title": "Speed",
                "track_id": 1, "track_name": "Guitar", "done_at": "2026-12-09T09:30:00", "minutes": 15,
                "value": 95, "rating": 3, "source": "portal", "note": None}

    def _serve(self, mock_api, logs, progress=None):
        async def get(path, params=None):
            return {"/study/logs": logs, "/study/logs/progress": progress or [],
                    "/study/tracks": [{"id": 1, "name": "Guitar"}]}[path]
        mock_api["get"].side_effect = get

    def test_paginates(self, client, mock_api):
        self._serve(mock_api, [self._log(i) for i in range(26)])

        resp = client.get("/study/log?offset=0")

        assert mock_api["get"].await_args_list[0].args == ("/study/logs",)
        assert mock_api["get"].await_args_list[0].kwargs == {"params": {"limit": 26, "offset": 0}}
        assert "/study/logs/progress" not in [c.args[0] for c in mock_api["get"].await_args_list]
        assert "Spider 24" in resp.text and "Spider 25" not in resp.text
        assert "offset=25" in resp.text and "2026-12-09 09:30" in resp.text and "good" in resp.text

    def test_empty(self, client, mock_api):
        self._serve(mock_api, [])
        assert "Nothing logged yet." in client.get("/study/log").text

    def test_teacher_view_filters_and_shows_first_and_last_value(self, client, mock_api):
        progress = [{"item_id": 5, "item_description": "Spider", "plan_id": 1, "plan_title": "Speed",
                     "track_name": "Guitar", "sessions": 4, "minutes": 60, "first_at": "2026-12-02T09:00:00",
                     "last_at": "2026-12-08T09:00:00", "first_value": "90", "last_value": "104", "target": "120",
                     "target_unit": "bpm"}]
        self._serve(mock_api, [self._log(i) for i in range(26)], progress)

        resp = client.get("/study/log?track=1&since=2026-12-01")

        calls = {c.args[0]: c.kwargs.get("params") for c in mock_api["get"].await_args_list}
        assert calls["/study/logs"] == {"limit": 26, "offset": 0, "track_id": 1, "since": "2026-12-01"}
        assert calls["/study/logs/progress"] == {"since": "2026-12-01", "track_id": 1}
        assert "Since 2026-12-01: 1 item(s) practised" in resp.text
        assert "90 → 104 bpm" in resp.text and "target 120" in resp.text
        assert "offset=25&amp;track=1&amp;since=2026-12-01" in resp.text

    def test_bad_filters_are_dropped(self, client, mock_api):
        self._serve(mock_api, [])
        client.get("/study/log?track=abc&since=yesterday")
        assert mock_api["get"].await_args_list[0].kwargs == {"params": {"limit": 26, "offset": 0}}


class TestHistorySection:
    def test_renders_closed_plans_with_pagination(self, client, mock_api):
        plans = [_plan(i, f"Plan {i}", status="completed") for i in range(11)]
        mock_api["get"].return_value = plans

        resp = client.get("/study/history-section?offset=0")

        assert resp.status_code == 200
        mock_api["get"].assert_awaited_once_with(
            "/study/plans", params={"closed": "true", "limit": 11, "offset": 0}
        )
        assert '<a href="/study/plans/9">Plan 9</a>' in resp.text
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

    def test_forwards_a_conflict(self, client, mock_api):
        mock_api["post"].side_effect = _status_error("POST", "/study/plans/2/activate", 409, "Cannot activate this plan: it is active")
        resp = client.post("/study/plans/2/activate")
        assert resp.status_code == 409 and "it is active" in resp.json()["error"]

    def test_start_over_the_share_passes_the_note_on(self, client, mock_api):
        mock_api["post"].return_value = _plan(2, "Arpeggios") | {"fit_note": "Guitar: 35 min/week over its 150 min share"}
        resp = client.post("/study/plans/2/activate")
        assert resp.status_code == 200 and resp.json()["fit_note"].startswith("Guitar: 35")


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

    def test_update_item_and_unit_reached(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 5}
        mock_api["post"].return_value = {"id": 1, "completion_suggested": False}
        assert client.patch("/study/items/5", json={"material": "x"}).status_code == 200
        mock_api["patch"].assert_awaited_once_with("/study/items/5", json={"material": "x"})
        assert client.post("/study/units/8/reached").status_code == 200
        mock_api["post"].assert_awaited_once_with("/study/units/8/reached")

    def test_score_passes_through_with_its_format(self, client, mock_api):
        request = httpx.Request("GET", "http://api/study/items/5/score")
        mock_api["get_raw"].return_value = httpx.Response(
            200, request=request, content=b":4 5.6", headers={"content-type": "text/plain", "x-score-format": "alphatex"}
        )
        resp = client.get("/study/items/5/score")
        assert resp.status_code == 200 and resp.content == b":4 5.6" and resp.headers["x-score-format"] == "alphatex"

    def test_missing_score_is_404(self, client, mock_api):
        mock_api["get_raw"].side_effect = _status_error("GET", "/study/items/5/score", 404, "This item has no score")
        resp = client.get("/study/items/5/score")
        assert resp.status_code == 404 and resp.json() == {"error": "This item has no score"}

    def test_upload_and_remove_score(self, client, mock_api):
        mock_api["put_multipart"].return_value = {"id": 5, "score": "file"}
        resp = client.put("/study/items/5/score", files={"file": ("lick.alphatex", b":4 5.6", "text/plain")})
        assert resp.status_code == 200
        path = mock_api["put_multipart"].await_args.args[0]
        assert path == "/study/items/5/score"
        assert mock_api["put_multipart"].await_args.kwargs["files"]["file"][:2] == ("lick.alphatex", b":4 5.6")
        assert client.delete("/study/items/5/score").json() == {"ok": True}
        mock_api["delete"].side_effect = _status_error("DELETE", "/study/items/5/score", 404, "Study item not found")
        assert client.delete("/study/items/5/score").status_code == 404

    def test_upload_error_is_relayed(self, client, mock_api):
        mock_api["put_multipart"].side_effect = _status_error("PUT", "/study/items/5/score", 422, "not a score")
        resp = client.put("/study/items/5/score", files={"file": ("x.pdf", b"%PDF", "application/pdf")})
        assert resp.status_code == 422 and resp.json() == {"error": "not a score"}

    def test_update_track(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 1}
        client.patch("/study/tracks/1", json={"weekly_minutes": 120, "paused_until": None})
        mock_api["patch"].assert_awaited_once_with("/study/tracks/1", json={"weekly_minutes": 120, "paused_until": None})


class TestVendoredAlphaTab:
    @pytest.mark.parametrize(("path", "kind"), [
        ("alphaTab.min.mjs", "javascript"), ("alphaTab.core.min.mjs", "javascript"),
        ("alphaTab.worker.min.mjs", "javascript"), ("alphaTab.worklet.min.mjs", "javascript"),
        ("font/Bravura.woff2", "font/woff2"), ("LICENSE", None), ("soundfont/sonivox.sf3", None),
    ])
    def test_served_same_origin_with_a_usable_type(self, client, path, kind):
        resp = client.get(f"/static/vendor/alphatab/1.9.0/{path}")
        assert resp.status_code == 200
        if kind:
            assert kind in resp.headers["content-type"]

    def test_pinned_version_and_licence_kept(self, client):
        assert "v1.9.0" in client.get("/static/vendor/alphatab/1.9.0/alphaTab.min.mjs").text[:200]
        assert "MPL-2.0" in client.get("/static/vendor/alphatab/1.9.0/LICENSE").text

    def test_playback_overlays_are_styled(self, client):
        """alphaTab only adds the cursor, selection and highlight elements: unstyled, they are invisible."""
        css = client.get("/static/css/portal.css").text
        for selector in (".at-cursor-bar", ".at-cursor-beat", ".at-selection div", ".at-highlight *"):
            assert f".study-score {selector} {{" in css, selector


class TestSessionPage:
    def _today(self, track_id=None, mode="normal", reason=None):
        item = _today_item(5, "Spider") | {
            "role": "warmup", "target": "120", "target_unit": "bpm", "material": "Slowly.\n\n```theory\nkind: scale\n```",
            "score": None, "unit_title": "Sevenths", "unit_concept": "Four notes", "extra": False,
        }
        scored = _today_item(6, "Lick") | {"score": "alphatex", "target": "100", "target_unit": "%", "material": None,
                                           "unit_title": None, "unit_concept": None, "extra": bool(track_id)}
        return _today(items=[item, scored], mode=mode, reason=reason) | {"track_id": track_id, "slot_minutes": 30 if track_id else None}

    def _serve(self, mock_api, today):
        async def get(path, params=None):
            assert path == "/study/today"
            return today
        mock_api["get"].side_effect = get

    def test_today_tab(self, client, mock_api):
        self._serve(mock_api, self._today())
        resp = client.get("/study/session")
        text = resp.text
        assert resp.status_code == 200
        assert mock_api["get"].await_args.kwargs == {"params": None}
        assert 'href="/study/session?track=1"' in text  # a tab per active track
        assert 'data-session-item="5"' in text and "data-metronome" in text  # no score: a metronome
        assert 'data-session-item="6"' in text and "data-player" in text  # a score: the player
        assert "Slowly." in text and "kind: scale" not in text  # notes without the notation block
        assert "Four notes" in text and "study-session.js" in text
        assert "Open score" in text and 'id="session-how"' in text

    @pytest.mark.parametrize("unit, label", [("bpm", "Played at"), ("BPM", "Played at"), ("%", "Speed")])
    def test_bpm_and_percent_items_get_an_editable_value_field(self, client, mock_api, unit, label):
        today = self._today()
        today["items"][0]["target_unit"] = unit
        self._serve(mock_api, today)
        card = client.get("/study/session").text.split('data-session-item="5"')[1].split('data-session-item="6"')[0]
        assert "data-value-input" in card and label in card

    def test_items_without_a_unit_have_no_value_field(self, client, mock_api):
        today = self._today()
        today["items"][0]["target_unit"] = None
        today["items"][1]["target_unit"] = None
        self._serve(mock_api, today)
        assert "data-value-input" not in client.get("/study/session").text

    def test_track_tab_lists_the_slot_and_extras(self, client, mock_api):
        self._serve(mock_api, self._today(track_id=1))
        text = client.get("/study/session?track=1").text
        assert mock_api["get"].await_args.kwargs == {"params": {"track_id": 1}}
        assert "30 min a day for this track" in text and "If you have more time" in text
        assert text.index('data-session-item="5"') < text.index("If you have more time") < text.index('data-session-item="6"')

    def test_no_session_today_points_to_the_track_tabs(self, client, mock_api):
        self._serve(mock_api, self._today(mode="none", reason="Rest day") | {"items": []})
        assert "No practice today: Rest day. Pick a track above" in client.get("/study/session").text

    def test_unknown_track_is_404(self, client, mock_api):
        mock_api["get"].side_effect = _status_error("GET", "/study/today", 404, "Not an active study track")
        assert client.get("/study/session?track=9").status_code == 404

    def _plan_with_units(self):
        units = [
            {"id": 10, "plan_id": 1, "position": 0, "title": "Arpeggios", "concept": "Chord tones", "material": None,
             "objective": "Clean", "status": "current"},
            {"id": 11, "plan_id": 1, "position": 1, "title": "Sweeps", "concept": None, "material": None,
             "objective": "Even", "status": "locked"},
        ]
        items = [
            _item(1, "Warm-up", kind="drill", unit_id=None, target_unit="bpm", score="theory"),
            _item(2, "Am7 arpeggio", kind="drill", unit_id=10, score="theory"),
            _item(3, "Sweep evenness", kind="drill", unit_id=11),
            _item(4, "Old drill", kind="drill", unit_id=None, retired_at="2026-12-01T10:00:00"),
        ]
        return _plan(1, "Picking economy", items=items) | {"units": units}

    def _serve_plan(self, mock_api, plan):
        answers = {"/study/today": self._today(), "/study/plans/1": plan, "/study/tracks": [{"id": 1, "name": "Guitar"}]}

        async def get(path, params=None):
            if path not in answers:
                raise _status_error("GET", path, 404, "Study plan not found")
            return answers[path]
        mock_api["get"].side_effect = get

    def test_plan_mode_lists_path_wide_and_current_unit_items(self, client, mock_api):
        self._serve_plan(mock_api, self._plan_with_units())
        text = client.get("/study/session?plan=1").text
        assert "Practising" in text and 'href="/study/plans/1"' in text
        assert 'data-session-item="1"' in text and 'data-session-item="2"' in text
        assert 'data-session-item="3"' not in text  # a locked unit
        assert 'data-session-item="4"' not in text  # retired
        assert "Chord tones" in text and "data-focus" not in text
        assert 'id="practice-bar"' in text

    def test_plan_mode_focuses_the_chosen_item_even_in_a_locked_unit(self, client, mock_api):
        self._serve_plan(mock_api, self._plan_with_units())
        text = client.get("/study/session?plan=1&item=3").text
        assert 'data-session-item="3" data-focus' in text

    def test_unknown_plan_is_404(self, client, mock_api):
        self._serve_plan(mock_api, self._plan_with_units())
        assert client.get("/study/session?plan=9").status_code == 404

    def test_score_cards_use_the_practice_bar(self, client, mock_api):
        self._serve(mock_api, self._today())
        text = client.get("/study/session").text
        for control in ("data-play", "data-tempo-step", "data-loop-a", "data-loop-b", "data-view", "data-track"):
            assert control in text, control
        assert "data-speed" not in text  # the per-card speed slider is gone

    def test_plan_card_and_plan_page_link_the_practice(self, client, mock_api):
        _serve(mock_api, _overview(active=[_plan(1, "Picking", items=[_item(2, "Spider", kind="drill")])]), _today())
        text = client.get("/study").text
        assert 'href="/study/session?plan=1"' in text
        assert 'href="/study/session?plan=1&item=2"' in text

    def test_study_page_links_the_session_page(self, client, mock_api):
        _serve(mock_api, _overview(), _today())
        assert 'href="/study/session"' in client.get("/study").text
