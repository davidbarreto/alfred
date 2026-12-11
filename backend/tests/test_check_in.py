from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.features.planning.saved_plans.check_in import (
    MAX_BUTTONS,
    CheckInService,
    build_keyboard,
    parse_callback,
)
import app.features.organizer.notes.tables  # noqa: F401 — registers Note with SQLAlchemy mapper
import app.features.organizer.calendar_events.tables  # noqa: F401 — registers CalendarEvent with SQLAlchemy mapper
from app.features.planning.saved_plans.schemas import PlanBlockRead, SavedDayPlanRead
from app.features.planning.saved_plans.service import SavedPlanNotFoundError, SavedPlanValidationError

AUTH = {"Authorization": "Bearer test-api-token"}
_DAY = date(2026, 12, 11)
_NOW = datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)  # Lisbon is UTC+0 in December


def _block(hour, kind="task", title="Block", **kw):
    return PlanBlockRead(
        start=f"2026-12-11T{hour:02d}:00:00+00:00", end=f"2026-12-11T{hour:02d}:45:00+00:00", kind=kind, title=title, **kw
    )


def _plan(items, plan_id=7, archived=False):
    return SavedDayPlanRead(
        id=plan_id, plan_date=_DAY, version=1, items=items, source="mcp", created_at=_NOW, updated_at=_NOW,
        archived_at=_NOW if archived else None,
    )


@pytest.fixture(autouse=True)
def _frozen_now():
    with patch("app.features.planning.saved_plans.check_in.local_now", return_value=_NOW):
        yield


@pytest.fixture
def plans():
    return AsyncMock()


@pytest.fixture
def service(plans):
    return CheckInService(plans)


class TestKeyboard:
    def test_one_button_per_block_then_rest_and_skip(self):
        keyboard = build_keyboard(7, [(2, _block(9, title="Write")), (5, _block(10, title="Run", done=True))])
        rows = keyboard["inline_keyboard"]
        assert rows[0] == [{"text": "09:00 Write", "callback_data": "pc;7;2"}]
        assert rows[1][0]["text"] == "✅ 10:00 Run"
        assert [b["callback_data"] for b in rows[2]] == ["pc;7;rest", "pc;7;skip"]

    def test_missed_block_is_marked(self):
        rows = build_keyboard(1, [(0, _block(9, missed=True))])["inline_keyboard"]
        assert rows[0][0]["text"] == "❌ 09:00 Block"

    def test_long_titles_are_cut_and_callbacks_fit_telegram(self):
        rows = build_keyboard(123456, [(29, _block(9, title="x" * 100))])["inline_keyboard"]
        assert len(rows[0][0]["text"]) <= 40 and rows[0][0]["text"].endswith("…")
        assert len(rows[0][0]["callback_data"].encode()) <= 64

    def test_block_buttons_are_capped(self):
        rows = build_keyboard(1, [(i, _block(9)) for i in range(MAX_BUTTONS + 5)])["inline_keyboard"]
        assert len(rows) == MAX_BUTTONS + 1


class TestParseCallback:
    def test_parses_index_rest_and_skip(self):
        assert parse_callback("pc;7;3") == (7, "3")
        assert parse_callback("pc;7;rest") == (7, "rest")
        assert parse_callback("pc;7;skip") == (7, "skip")

    @pytest.mark.parametrize("data", ["st;7;3", "pc;x;3", "pc;7", "pc;7;nope", "pc;7;3;4"])
    def test_rejects_anything_else(self, data):
        with pytest.raises(SavedPlanValidationError):
            parse_callback(data)


class TestGet:
    async def test_no_plan_is_empty(self, service, plans):
        plans.get_saved.return_value = []
        message = await service.get(_DAY)
        assert message.empty and message.reply_markup is None and message.plan_id is None

    async def test_only_check_in_kinds_that_started(self, service, plans):
        plans.get_saved.return_value = [_plan([
            _block(8, "event", "Standup"), _block(9, "task", "Write"), _block(10, "meal", "Lunch"),
            _block(11, "activity", "Run", done=True), _block(23, "task", "Later"), _block(12, "work", "Deep work"),
        ])]
        message = await service.get(_DAY)
        assert not message.empty and message.plan_id == 7
        labels = [row[0]["text"] for row in message.reply_markup["inline_keyboard"][:-1]]
        assert labels == ["09:00 Write", "✅ 11:00 Run", "12:00 Deep work", "23:00 Later"]
        assert "4 blocks, 1 already done" in message.text
        assert message.text.startswith("Plan check-in for Fri 11 Dec")

    async def test_only_events_is_empty(self, service, plans):
        plans.get_saved.return_value = [_plan([_block(9, "event"), _block(10, "break")])]
        assert (await service.get(_DAY)).empty

    async def test_blocks_past_the_cap_are_mentioned(self, service, plans):
        plans.get_saved.return_value = [_plan([_block(1) for _ in range(MAX_BUTTONS + 2)])]
        message = await service.get(_DAY)
        assert "+2 more on /plan" in message.text

    async def test_defaults_to_local_today(self, service, plans):
        plans.get_saved.return_value = []
        with patch("app.features.planning.saved_plans.check_in.local_today", return_value=_DAY):
            await service.get()
        plans.get_saved.assert_awaited_once_with(_DAY, _DAY)


class TestTap:
    async def test_unflagged_becomes_missed_and_keyboard_is_rerendered(self, service, plans):
        items = [_block(9, title="Write"), _block(10, title="Run")]
        plans.get_plan.return_value = _plan(items)
        plans.set_block_missed.return_value = _plan([_block(9, title="Write", missed=True), items[1]])
        result = await service.tap("pc;7;0")
        plans.set_block_missed.assert_awaited_once_with(7, 0, True)
        assert not result.closed and result.toast == "Marked missed"
        assert result.reply_markup["inline_keyboard"][0][0]["text"] == "❌ 09:00 Write"

    async def test_missed_flips_back_to_unflagged(self, service, plans):
        plans.get_plan.return_value = _plan([_block(9, missed=True)])
        plans.set_block_missed.return_value = _plan([_block(9)])
        result = await service.tap("pc;7;0")
        plans.set_block_missed.assert_awaited_once_with(7, 0, False)
        assert result.toast == "Unmarked"

    async def test_done_flips_to_missed(self, service, plans):
        plans.get_plan.return_value = _plan([_block(9, done=True)])
        plans.set_block_missed.return_value = _plan([_block(9, missed=True)])
        await service.tap("pc;7;0")
        plans.set_block_missed.assert_awaited_once_with(7, 0, True)

    async def test_rest_marks_unflagged_done_keeps_missed_and_closes(self, service, plans):
        items = [_block(9, title="A", missed=True), _block(10, title="B"), _block(11, "event", "Standup"), _block(12, title="C")]
        plans.get_plan.return_value = _plan(items)
        plans.set_block_done.return_value = _plan([
            items[0], _block(10, title="B", done=True), items[2], _block(12, title="C", done=True),
        ])
        result = await service.tap("pc;7;rest")
        assert [c.args for c in plans.set_block_done.await_args_list] == [(7, 1, True), (7, 3, True)]
        plans.set_block_missed.assert_not_awaited()
        assert result.closed and result.reply_markup is None
        assert result.text == "Fri 11 Dec: ✅ 2 done · ❌ 1 missed"

    async def test_rest_ignores_blocks_that_have_not_started(self, service, plans):
        plans.get_plan.return_value = _plan([_block(9), _block(23, title="Later")])
        plans.get_plan.return_value.items[1].start = "2026-12-12T01:00:00+00:00"
        plans.set_block_done.return_value = plans.get_plan.return_value
        await service.tap("pc;7;rest")
        assert [c.args for c in plans.set_block_done.await_args_list] == [(7, 0, True)]

    async def test_skip_changes_nothing(self, service, plans):
        plans.get_plan.return_value = _plan([_block(9)])
        result = await service.tap("pc;7;skip")
        assert result.closed and result.text == "Check-in skipped"
        plans.set_block_missed.assert_not_awaited()
        plans.set_block_done.assert_not_awaited()

    async def test_stale_plan_is_not_applied_and_the_active_one_is_shown(self, service, plans):
        plans.get_plan.return_value = _plan([_block(9)], plan_id=7, archived=True)
        plans.get_saved.return_value = [_plan([_block(8, title="New"), _block(9)], plan_id=8)]
        result = await service.tap("pc;7;0")
        plans.set_block_missed.assert_not_awaited()
        assert result.toast == "Plan changed, list refreshed" and not result.closed
        assert result.reply_markup["inline_keyboard"][0][0]["callback_data"] == "pc;8;0"

    async def test_stale_plan_with_nothing_active_closes(self, service, plans):
        plans.get_plan.return_value = _plan([_block(9)], archived=True)
        plans.get_saved.return_value = []
        assert (await service.tap("pc;7;0")).closed

    async def test_unknown_plan_closes_with_a_toast(self, service, plans):
        plans.get_plan.side_effect = SavedPlanNotFoundError("nope")
        result = await service.tap("pc;99;0")
        assert result.toast == "Plan not found" and result.closed

    @pytest.mark.parametrize("data", ["pc;7;9", "pc;7;1"])
    async def test_index_outside_the_check_in_blocks_is_rejected(self, service, plans, data):
        plans.get_plan.return_value = _plan([_block(9), _block(10, "event")])
        with pytest.raises(SavedPlanNotFoundError):
            await service.tap(data)


@pytest.fixture
def client(service):
    from app.dependencies import get_check_in_service
    from app.main import app

    app.dependency_overrides[get_check_in_service] = lambda: service
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestRoutes:
    def test_get_check_in(self, client, plans):
        plans.get_saved.return_value = [_plan([_block(9, title="Write")])]
        body = client.get("/planning/check-in?date=2026-12-11", headers=AUTH).json()
        assert body["empty"] is False and body["plan_id"] == 7
        assert body["reply_markup"]["inline_keyboard"][-1][1]["callback_data"] == "pc;7;skip"

    def test_get_check_in_empty(self, client, plans):
        plans.get_saved.return_value = []
        body = client.get("/planning/check-in", headers=AUTH).json()
        assert body["empty"] is True and body["reply_markup"] is None

    def test_tap(self, client, plans):
        plans.get_plan.return_value = _plan([_block(9)])
        body = client.post("/planning/check-in/tap", json={"data": "pc;7;skip"}, headers=AUTH).json()
        assert body["closed"] is True and body["text"] == "Check-in skipped"

    def test_tap_with_bad_data_is_422(self, client):
        assert client.post("/planning/check-in/tap", json={"data": "xx"}, headers=AUTH).status_code == 422

    def test_tap_on_a_missing_block_is_404(self, client, plans):
        plans.get_plan.return_value = _plan([_block(9)])
        assert client.post("/planning/check-in/tap", json={"data": "pc;7;5"}, headers=AUTH).status_code == 404

    def test_requires_auth(self, client):
        assert client.get("/planning/check-in").status_code == 403
