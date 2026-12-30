from datetime import timedelta

import httpx

from app.shared.timezone import local_today

def _task(id=1, title="Buy milk", status="TODO", priority="LOW", urgency="NORMAL",
          deadline=None, tags=None, recurrence_rule=None, created_at=None, completed_at=None,
          streak=None, total_completions=None, missed_count=None):
    return {
        "id": id, "title": title, "status": status, "priority": priority, "urgency": urgency,
        "deadline": deadline, "tags": tags or [], "recurrence_rule": recurrence_rule,
        "is_done_today": False, "is_done_in_cycle": False,
        "streak": streak, "total_completions": total_completions, "missed_count": missed_count,
        "created_at": created_at or "2026-07-01T00:00:00+00:00",
        "completed_at": completed_at,
    }


def _completion(task_id, occurrence_date):
    return {"id": task_id * 100, "task_id": task_id, "occurrence_date": occurrence_date, "completed_at": occurrence_date + "T09:00:00"}


def _pause_log(id=1, started_at="2026-09-14T09:00:00+00:00", ended_at="2026-09-14T10:00:00+00:00",
                tasks_urgency_reset=0, tasks_deadline_shifted=0):
    return {
        "id": id, "started_at": started_at, "ended_at": ended_at,
        "tasks_urgency_reset": tasks_urgency_reset, "tasks_deadline_shifted": tasks_deadline_shifted,
    }


def _overload_day(date="2026-10-20", level="elevated", peak_overdue=3, peak_urgent=2, tasks_omitted=0):
    return {
        "date": date, "level": level, "peak_overdue": peak_overdue, "peak_urgent": peak_urgent,
        "peak_active": 15, "reminder_runs": 15, "tasks_listed": 10, "tasks_omitted": tasks_omitted,
        "first_overloaded_at": None,
    }


def _overload_status(level="overloaded", overdue=7, urgent=5):
    return {
        "level": level, "overdue": overdue, "urgent": urgent, "active": 20,
        "overdue_threshold": 5, "urgent_threshold": 4, "streak_days": 2,
    }


def _fake_get(tasks=None, history=None, pause_history=None, overload_status=None, overload_history=None):
    tasks = tasks or []
    history = history or []
    pause_history = pause_history or []
    overload_history = overload_history or []

    async def fake_get(path, params=None):
        if path == "/organizer/tasks":
            return tasks
        if path == "/organizer/tasks/history":
            return history
        if path == "/core/pause/history":
            return pause_history
        if path == "/core/overload/status":
            return overload_status or []
        if path == "/core/overload/history":
            return overload_history
        return []

    return fake_get


class TestSkips:
    def test_skips_are_not_done_and_not_expected(self, client, mock_api):
        today = local_today()
        tasks = [_task(id=1, title="Water plants", recurrence_rule="FREQ=WEEKLY")]
        history = [_completion(1, (today - timedelta(weeks=w)).isoformat()) for w in (1, 2, 3)]
        history.append({**_completion(1, today.isoformat()), "status": "SKIPPED"})
        mock_api["get"].side_effect = _fake_get(tasks=tasks, history=history)

        text = client.get("/tasks/insights").text

        assert "100%" in text
        assert "1 skipped" in text


class TestHabitStats:
    def test_computes_streak_and_heatmap(self, client, mock_api):
        tasks = [_task(id=1, title="Water plants", recurrence_rule="FREQ=DAILY", streak=5, missed_count=0)]
        mock_api["get"].side_effect = _fake_get(tasks=tasks, history=[_completion(1, "2026-08-01")])

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "Water plants" in resp.text
        assert "🔥 5" in resp.text

    def test_needs_attention_counts_missed_habits(self, client, mock_api):
        tasks = [
            _task(id=1, title="Water plants", recurrence_rule="FREQ=DAILY", missed_count=2),
            _task(id=2, title="Stretch", recurrence_rule="FREQ=DAILY", missed_count=0),
        ]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "Behind" in resp.text


class TestMissedOneOffTasks:
    def test_past_deadline_not_done_is_missed(self, client, mock_api):
        tasks = [_task(id=1, title="Pay rent", deadline="2020-01-01T00:00:00", status="TODO")]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "Pay rent" in resp.text
        assert "No overdue one-off tasks." not in resp.text

    def test_done_task_past_deadline_is_not_missed(self, client, mock_api):
        tasks = [_task(id=1, title="Pay rent", deadline="2020-01-01T00:00:00", status="DONE")]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "No overdue one-off tasks." in resp.text

    def test_future_deadline_is_not_missed(self, client, mock_api):
        tasks = [_task(id=1, title="Future task", deadline="2099-01-01T00:00:00", status="TODO")]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "No overdue one-off tasks." in resp.text

    def test_recurring_task_excluded_from_one_off_missed(self, client, mock_api):
        tasks = [_task(
            id=1, title="Water plants", deadline="2020-01-01T00:00:00",
            status="TODO", recurrence_rule="FREQ=DAILY",
        )]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "No overdue one-off tasks." in resp.text


class TestProductivityByWeekday:
    def test_buckets_completions_by_weekday_in_calendar_order(self, client, mock_api):
        # 2026-08-03 is a Monday, 2026-08-05 is a Wednesday
        tasks = [
            _task(id=1, title="A", status="DONE", completed_at="2026-08-05T10:00:00+00:00"),
            _task(id=2, title="B", status="DONE", completed_at="2026-08-03T10:00:00+00:00"),
        ]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        mon_pos = resp.text.index('"Mon"')
        wed_pos = resp.text.index('"Wed"')
        assert mon_pos < wed_pos


class TestCompletionRateByPriority:
    def test_computes_rate_per_priority_excluding_recurring(self, client, mock_api):
        tasks = [
            _task(id=1, priority="HIGH", status="DONE"),
            _task(id=2, priority="HIGH", status="TODO"),
            _task(id=3, priority="LOW", status="DONE"),
            _task(id=4, priority="LOW", status="DONE", recurrence_rule="FREQ=DAILY"),
        ]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "Completion rate by priority" in resp.text
        assert "50" in resp.text  # HIGH: 1/2 done


class TestPauseHistory:
    def test_no_pauses_shows_empty_state(self, client, mock_api):
        mock_api["get"].side_effect = _fake_get()

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "No pauses yet." in resp.text

    def test_aggregates_counts_and_duration(self, client, mock_api):
        pause_history = [
            _pause_log(id=1, started_at="2026-09-14T09:00:00+00:00", ended_at="2026-09-14T11:30:00+00:00",
                       tasks_urgency_reset=3, tasks_deadline_shifted=2),
            _pause_log(id=2, started_at="2026-09-10T08:00:00+00:00", ended_at="2026-09-10T09:00:00+00:00",
                       tasks_urgency_reset=1, tasks_deadline_shifted=0),
        ]
        mock_api["get"].side_effect = _fake_get(pause_history=pause_history)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "No pauses yet." not in resp.text
        assert ">2<" in resp.text  # times paused
        assert "3h 30m" in resp.text  # total duration (2h30m + 1h)
        assert ">4<" in resp.text  # total urgency resets (3+1)
        assert ">2<" in resp.text  # total deadlines postponed


class TestTimeToComplete:
    def test_buckets_by_created_to_completed_delta(self, client, mock_api):
        tasks = [
            _task(id=1, status="DONE", created_at="2026-08-01T00:00:00+00:00", completed_at="2026-08-01T00:30:00+00:00"),
            _task(id=2, status="DONE", created_at="2026-08-01T00:00:00+00:00", completed_at="2026-08-10T00:00:00+00:00"),
        ]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        # tojson HTML-escapes "<"/">" for safe embedding inside <script>
        assert "\\u003c1h" in resp.text
        assert "\\u003e1wk" in resp.text

    def test_recurring_tasks_excluded(self, client, mock_api):
        tasks = [
            _task(id=1, created_at="2026-08-01T00:00:00+00:00", completed_at="2026-08-01T00:30:00+00:00",
                  recurrence_rule="FREQ=DAILY"),
        ]
        mock_api["get"].side_effect = _fake_get(tasks=tasks)

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "No data" in resp.text


class TestOverloadSection:
    def test_shows_current_level_and_history_totals(self, client, mock_api):
        mock_api["get"].side_effect = _fake_get(
            overload_status=_overload_status(),
            overload_history=[
                _overload_day("2026-10-20", level="overloaded", peak_overdue=9, tasks_omitted=4),
                _overload_day("2026-10-21", level="overloaded", peak_overdue=6, tasks_omitted=3),
                _overload_day("2026-10-22", level="ok", peak_overdue=1, tasks_omitted=0),
            ],
        )

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "Overloaded" in resp.text
        assert "7 overdue · 5 urgent" in resp.text
        assert 'id="chart-overload"' in resp.text
        assert '"Oct 20", "Oct 21", "Oct 22"' in resp.text
        assert "[9, 6, 1]" in resp.text

    def test_requests_the_last_30_days(self, client, mock_api):
        mock_api["get"].side_effect = _fake_get()

        client.get("/tasks/insights")

        mock_api["get"].assert_any_await("/core/overload/history", params={"days": 30})
        mock_api["get"].assert_any_await("/core/overload/status", params=None)

    def test_no_history_shows_an_empty_state_and_no_chart(self, client, mock_api):
        mock_api["get"].side_effect = _fake_get(overload_status=_overload_status(level="ok", overdue=0, urgent=0))

        resp = client.get("/tasks/insights")

        assert "A row is recorded on each reminder run" in resp.text
        assert 'id="chart-overload"' not in resp.text

    def test_page_still_renders_when_the_overload_endpoints_fail(self, client, mock_api):
        base = _fake_get()

        async def fake_get(path, params=None):
            if path.startswith("/core/overload"):
                raise httpx.ConnectError("down")
            return await base(path, params)

        mock_api["get"].side_effect = fake_get

        resp = client.get("/tasks/insights")

        assert resp.status_code == 200
        assert "Overload" in resp.text

    def test_links_to_the_reminder_settings(self, client, mock_api):
        mock_api["get"].side_effect = _fake_get()

        resp = client.get("/tasks/insights")

        assert 'href="/settings#reminders"' in resp.text
        assert "/overload/settings" not in resp.text
