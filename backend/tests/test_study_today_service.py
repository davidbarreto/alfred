from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.study.scheduling.budget import TrackBudget
from app.features.study.settings.schemas import StudySettingsRead
from app.features.study.today.service import StudyTodayService
from app.shared.utils.timezone import local_timezone

TODAY = date(2026, 12, 9)  # Wednesday
_CREATED = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _item(item_id, track_id, kind="drill", minutes=15, due=TODAY, units=(), **kwargs):
    due_at = datetime.combine(due, datetime.min.time(), tzinfo=local_timezone()) if due else None
    plan = SimpleNamespace(track_id=track_id, title=f"Plan {track_id}", units=list(units))
    values = dict(
        id=item_id, plan_id=10 + track_id, plan=plan, unit_id=None, unit=None,
        description=f"Item {item_id}", url=None, kind=kind, role=None, minutes=minutes, objective=None,
        cadence_rule="FREQ=DAILY" if kind == "drill" else None, anchor=TODAY, due_at=due_at, created_at=_CREATED,
        fsrs_state=None, stability=None, difficulty=None, last_review_at=None, repetitions=0, lapses=0,
        retired_at=None, snoozed_until=None, position=0, target=None, target_unit=None, material=None, score_file=None,
    )
    return SimpleNamespace(**(values | kwargs))


def _event(start_hour, end_hour, availability=None):
    day = datetime(2026, 12, 9)
    return SimpleNamespace(
        all_day=False, availability=availability, start_datetime=day.replace(hour=start_hour),
        end_datetime=day.replace(hour=end_hour), tags=[],
    )


@pytest.fixture
def service():
    svc = StudyTodayService(AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock())
    svc._budget = AsyncMock()
    svc._items = AsyncMock()
    svc._logs = AsyncMock()
    svc._settings = AsyncMock()
    svc._tracks = AsyncMock()
    svc._events = AsyncMock()
    svc._overload = AsyncMock()
    svc._pause = AsyncMock()
    svc._settings.get.return_value = StudySettingsRead()
    svc._budget.track_budgets.return_value = [
        TrackBudget(1, "Software Engineering", 150, 0, 60, False), TrackBudget(2, "Guitar", 150, 100, 90, False),
    ]
    svc._items.get_open_items.return_value = [_item(1, 1), _item(2, 2)]
    svc._logs.minutes_by_track.return_value = {1: 30, 2: 30}
    svc._tracks.get_review_due.return_value = []
    svc._events.get_events.return_value = []
    svc._pause.is_paused.return_value = False
    svc._overload.snapshot.return_value = SimpleNamespace(level="ok")
    return svc


class TestToday:
    async def test_normal_day_lists_due_items_by_track_deficit(self, service):
        today = await service.get_today(TODAY)

        assert today.mode == "normal"
        assert [i.item_id for i in today.items] == [1, 2]  # SE has the larger deficit (150 vs 50)
        assert today.minutes == 30

    async def test_items_not_due_yet_are_left_out(self, service):
        service._items.get_open_items.return_value = [_item(1, 1, due=TODAY + timedelta(days=2)), _item(2, 2)]
        assert [i.item_id for i in (await service.get_today(TODAY)).items] == [2]

    async def test_a_missed_drill_is_still_due(self, service):
        service._items.get_open_items.return_value = [_item(1, 1, due=TODAY - timedelta(days=3))]
        assert [i.item_id for i in (await service.get_today(TODAY)).items] == [1]

    async def test_global_pause_means_no_session(self, service):
        service._pause.is_paused.return_value = True
        today = await service.get_today(TODAY)
        assert today.mode == "none" and today.items == []

    async def test_rest_day_means_no_session(self, service):
        service._settings.get.return_value = StudySettingsRead(rest_days=["wed"])
        assert (await service.get_today(TODAY)).mode == "none"

    async def test_overload_shrinks_the_session_to_one_short_item(self, service):
        service._overload.snapshot.return_value = SimpleNamespace(level="overloaded")
        today = await service.get_today(TODAY)
        assert today.mode == "short" and [(i.item_id, i.minutes) for i in today.items] == [(1, 10)]

    async def test_a_busy_day_shrinks_the_session(self, service):
        service._events.get_events.return_value = [_event(8, 18)]  # 10 hours
        assert (await service.get_today(TODAY)).mode == "short"

    async def test_free_events_do_not_make_a_day_busy(self, service):
        service._events.get_events.return_value = [_event(8, 18, availability="free")]
        assert (await service.get_today(TODAY)).mode == "normal"

    async def test_overlapping_events_count_once(self, service):
        service._events.get_events.return_value = [_event(9, 15), _event(10, 16)]  # 7 hours merged
        assert (await service.get_today(TODAY)).mode == "normal"

    async def test_paused_track_is_skipped(self, service):
        service._budget.track_budgets.return_value = [
            TrackBudget(1, "Software Engineering", 150, 0, 60, True), TrackBudget(2, "Guitar", 150, 100, 90, False),
        ]
        assert [i.track_id for i in (await service.get_today(TODAY)).items] == [2]

    async def test_a_track_with_open_items_and_no_recent_minutes_is_idle(self, service):
        service._logs.minutes_by_track.return_value = {2: 40}
        today = await service.get_today(TODAY)
        assert today.idle_tracks == ["Software Engineering"]


def _unit(unit_id, status, position=0):
    return SimpleNamespace(id=unit_id, status=status, position=position, title=f"Unit {unit_id}", concept=None)


class TestPaths:
    async def test_locked_unit_items_are_never_in_the_session(self, service):
        current, locked = _unit(1, "current"), _unit(2, "locked", 1)
        units = [current, locked]
        service._items.get_open_items.return_value = [
            _item(1, 1, units=units, unit_id=1, unit=current),
            _item(2, 1, units=units, unit_id=2, unit=locked),
        ]
        assert [i.item_id for i in (await service.get_today(TODAY)).items] == [1]

    async def test_path_track_follows_role_order_and_one_maintenance(self, service):
        current = _unit(1, "current")
        units = [current]
        maintenance = dict(kind="maintenance", minutes=5, cadence_rule=None)
        service._items.get_open_items.return_value = [
            _item(1, 1, **maintenance),
            _item(2, 1, **maintenance),
            _item(3, 1, minutes=5, units=units, unit_id=None, role="application"),
            _item(4, 1, minutes=5, units=units, unit_id=1, unit=current, role="exercise"),
            _item(5, 1, minutes=5, units=units, unit_id=None, role="warmup"),
        ]
        today = await service.get_today(TODAY)
        assert [i.item_id for i in today.items] == [5, 4, 3, 1]
        assert today.items[0].role == "warmup"


class TestTrackTab:
    async def test_track_session_fills_the_daily_slot_and_lists_the_rest_as_extra(self, service):
        # Guitar share 150 -> slot 21 min: two 10-minute items fit, the third is extra.
        service._items.get_open_items.return_value = [
            _item(1, 2, minutes=10), _item(2, 2, minutes=10), _item(3, 2, minutes=10), _item(4, 1, minutes=10),
        ]
        today = await service.get_today(TODAY, track_id=2)
        assert (today.track_id, today.slot_minutes, today.minutes) == (2, 21, 20)
        assert [(i.item_id, i.extra) for i in today.items] == [(1, False), (2, False), (3, True)]

    async def test_track_session_ignores_the_day_mode(self, service):
        service._pause.is_paused.return_value = True
        service._items.get_open_items.return_value = [_item(1, 2)]
        today = await service.get_today(TODAY, track_id=2)
        assert today.mode == "normal" and [i.item_id for i in today.items] == [1]

    async def test_current_unit_items_already_done_today_are_offered_as_extra(self, service):
        current = _unit(1, "current")
        tomorrow = TODAY + timedelta(days=1)
        service._items.get_open_items.return_value = [
            _item(1, 2, units=[current], unit_id=1, unit=SimpleNamespace(
                id=1, status="current", title="Sevenths", concept="Four notes", position=0), due=tomorrow),
        ]
        today = await service.get_today(TODAY, track_id=2)
        item = today.items[0]
        assert (item.item_id, item.extra, item.unit_title, item.unit_concept) == (1, True, "Sevenths", "Four notes")

    async def test_unknown_or_inactive_track(self, service):
        assert await service.get_today(TODAY, track_id=9) is None

    async def test_items_carry_their_score_source(self, service):
        service._items.get_open_items.return_value = [_item(1, 2, material="```theory\nkind: scale\n```")]
        assert (await service.get_today(TODAY, track_id=2)).items[0].score == "theory"


class TestBudget:
    async def test_history_counts_the_weeks_over_the_share(self, service):
        service._budget.weekly_minutes.return_value = (
            [date(2026, 11, 30), date(2026, 12, 7)],
            [{"track_id": 2, "name": "Guitar", "share": 150, "minutes": [180, 150]}],
        )
        history = await service.get_budget_history(2, TODAY)
        assert history.weeks == [date(2026, 11, 30), date(2026, 12, 7)]
        assert history.tracks[0].minutes == [180, 150] and history.tracks[0].weeks_over == 1  # 150 is not over

    async def test_totals_across_tracks(self, service):
        budget = await service.get_budget(TODAY)
        assert (budget.weekly_minutes, budget.logged, budget.committed) == (300, 100, 150)
        assert budget.week_start == date(2026, 12, 7)
        assert [t.deficit for t in budget.tracks] == [150, 50]
