import httpx


def _health(**kwargs):
    health = {
        "period_from": "2026-01-01", "period_to": "2026-12-14", "score": 68, "confidence": "ok",
        "components": [
            {"code": "savings_rate", "label": "Savings rate", "value": "12.0%", "sub_score": 66, "weight": 60},
            {"code": "buffer", "label": "Emergency buffer", "value": "10.0% of target", "sub_score": 10, "weight": 40},
        ],
        "metrics": {},
        "warnings": [
            {"code": "no_emergency_fund", "severity": "critical", "title": "No emergency fund yet", "evidence": "The fund holds €120.00.", "suggestion": "Aim for one month first.", "goal_id": None, "loan_id": None},
            {"code": "goal_off_pace", "severity": "warning", "title": "Trip will miss its date", "evidence": "Needs €200.00/month.", "suggestion": "Raise it.", "goal_id": 7, "loan_id": None},
        ],
        "tips": [
            {"code": "prepay_debt", "title": "Prepay 'Car' (7.5% a year)", "evidence": "Saves months.", "suggestion": "Compare first.", "estimated_gain": "640.00", "gain_note": "interest saved", "loan_id": 4, "category": None},
        ],
        "notes": ["Ratios use the planning net income setting, not the observed income."],
    }
    health.update(kwargs)
    return health


def _snapshot(i=1, **kwargs):
    snap = {
        "id": i, "taken_at": "2026-12-01T10:00:00", "period_from": "2026-01-01", "period_to": "2026-12-01", "score": 61,
        "confidence": "ok", "components": [], "metrics": {}, "warnings": [{}], "tips": [], "notes": "Suggested a buffer top-up",
    }
    snap.update(kwargs)
    return snap


def _routes(mock_api, **by_path):
    async def get(path, params=None, **_):
        value = by_path.get(path, [])
        if isinstance(value, Exception):
            raise value
        return value
    mock_api["get"].side_effect = get


class TestHealthPage:
    def test_shows_score_parts_warnings_and_tips_with_links_to_their_source(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health(), "/finance/health/snapshots": [_snapshot()]})

        html = client.get("/finance/health").text

        assert ">68<" in html and "Savings rate" in html and "12.0%" in html
        assert "No emergency fund yet" in html and "Trip will miss its date" in html
        assert 'href="/finance/goals/7"' in html and 'href="/finance/loans/4"' in html
        assert "€640.00" in html and "Ratios use the planning net income" in html
        assert "Suggested a buffer top-up" in html and "Save this checkup" in html

    def test_low_confidence_and_no_score_are_said_plainly(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health(score=None, confidence="low", components=[], warnings=[], tips=[], notes=[])})

        html = client.get("/finance/health").text

        assert "No score yet" in html and "low confidence" in html

    def test_backend_down(self, client, mock_api):
        mock_api["get"].side_effect = httpx.ConnectError("down")

        assert "The checkup could not be computed" in client.get("/finance/health").text

    def test_only_five_snapshots_with_a_link_to_the_rest(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health(), "/finance/health/snapshots": [_snapshot(i) for i in range(1, 7)]})

        html = client.get("/finance/health").text

        assert html.count("Suggested a buffer top-up") == 5
        assert 'href="/finance/health/history"' in html
        assert mock_api["get"].await_args_list[-1].kwargs["params"] == {"limit": 6}

    def test_history_page_lists_every_snapshot(self, client, mock_api):
        _routes(mock_api, **{"/finance/health/snapshots": [_snapshot(i) for i in range(1, 8)]})

        html = client.get("/finance/health/history").text

        assert html.count("Suggested a buffer top-up") == 7
        assert mock_api["get"].await_args_list[-1].kwargs["params"] == {"limit": 100}


class TestSaveSnapshot:
    def test_forwards_the_notes(self, client, mock_api):
        mock_api["post"].return_value = {"id": 3}

        response = client.post("/finance/health/snapshots", json={"notes": "n"})

        assert response.status_code == 200 and response.json() == {"id": 3}
        mock_api["post"].assert_awaited_once_with("/finance/health/snapshots", json={"notes": "n"})


class TestFinanceCard:
    def test_finance_page_loads_the_card_afterwards_without_waiting_for_the_checkup(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health()})

        html = client.get("/finance/").text

        assert 'hx-get="/finance/health/card"' in html and 'hx-trigger="load"' in html
        assert "/finance/health" not in [c.args[0] for c in mock_api["get"].await_args_list]

    def test_critical_warning_banner_and_card(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health()})

        html = client.get("/finance/health/card").text

        assert "<html" not in html
        assert "Financial health" in html and "No emergency fund yet" in html
        assert "1 warning" not in html and "2 warnings, 1 tip" in html
        assert 'href="/finance/health"' in html

    def test_no_card_when_the_checkup_is_unavailable(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": httpx.ConnectError("down")})

        response = client.get("/finance/health/card")

        assert response.status_code == 200
        assert response.text.strip() == ""


class TestProjectionOnHealthPage:
    def _projection(self):
        return {
            "as_of": "2026-12-14", "horizon_months": 120, "assumptions": {}, "series": [], "notes": [],
            "milestones": [
                {"code": "buffer_1", "label": "Emergency fund: 1 month of expenses", "goal_id": None, "loan_id": None, "target_date": None, "already_reached": False, "plan": "2027-06", "current": "2027-03", "cautious": None, "needed_monthly": None, "note": None},
                {"code": "goal:7", "label": "Goal reached: Trip", "goal_id": 7, "loan_id": None, "target_date": "2027-04-14", "already_reached": False, "plan": "2029-06", "current": None, "cautious": None, "needed_monthly": "750.00", "note": "The plan misses the target date: this is the monthly amount that would reach it."},
                {"code": "loan:4", "label": "Loan paid off: Car", "goal_id": None, "loan_id": 4, "target_date": None, "already_reached": True, "plan": None, "current": None, "cautious": None, "needed_monthly": None, "note": None},
            ],
        }

    def test_shows_the_range_and_what_would_reach_a_missed_date(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health(), "/finance/projection": self._projection()})

        html = client.get("/finance/health").text

        assert "When will I get there?" in html
        assert "plan: Jun 2027" in html and "current: Mar 2027" in html and "cautious: not within 10 years" in html
        assert 'href="/finance/goals/7"' in html and "€750.00 a month" in html
        assert 'href="/finance/loans/4"' in html and "reached" in html

    def test_hidden_when_there_is_nothing_to_project(self, client, mock_api):
        _routes(mock_api, **{"/finance/health": _health(), "/finance/projection": {**self._projection(), "milestones": []}})

        assert "When will I get there?" not in client.get("/finance/health").text
