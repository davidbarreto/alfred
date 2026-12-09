from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.study.budget.service import item_cost
from app.features.study.plans.schemas import completion_suggested
from app.features.study.scheduling import units as unit_rules
from app.features.study.units.repository import UnitHasLogsError
from app.features.study.units.schemas import StudyUnitCreate, StudyUnitUpdate
from app.features.study.units.service import (
    InvalidUnitActionError,
    StudyUnitService,
    insert_index,
    reorder_positions,
)

_NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def _unit(unit_id, status="locked", position=None, plan_id=1):
    return SimpleNamespace(id=unit_id, plan_id=plan_id, status=status, position=unit_id if position is None else position)


def _item(item_id, unit=None, kind="drill", **kwargs):
    values = dict(
        id=item_id, unit_id=unit.id if unit else None, unit=unit, kind=kind,
        cadence_rule="FREQ=DAILY" if kind == "drill" else None, created_at=_NOW, fsrs_state=None, stability=None,
        difficulty=None, due_at=None, last_review_at=None, repetitions=0, lapses=0, retired_at=None,
        snoozed_until=None, objective_reached_at=None,
    )
    return SimpleNamespace(**(values | kwargs))


class TestUnitRules:
    def test_next_locked_is_the_lowest_position(self):
        units = [_unit(1, "done", 0), _unit(2, "locked", 5), _unit(3, "locked", 2)]
        assert unit_rules.next_locked(units).id == 3

    def test_next_locked_none_when_all_done(self):
        assert unit_rules.next_locked([_unit(1, "done")]) is None

    def test_current_unit(self):
        assert unit_rules.current_unit([_unit(1, "done"), _unit(2, "current")]).id == 2
        assert unit_rules.current_unit([]) is None

    def test_reached_moves_only_the_units_live_drills_to_maintenance(self):
        unit, other = _unit(1, "current"), _unit(2, "locked")
        items = [
            _item(1, unit),
            _item(2, unit, kind="one_shot"),
            _item(3, unit, retired_at=_NOW),
            _item(4, other),
            _item(5, None),
            _item(6, unit, kind="maintenance", cadence_rule=None),
        ]
        changes = unit_rules.reached_item_changes(1, items, _NOW)
        assert [item.id for item, _ in changes] == [1]
        moved = changes[0][1]
        assert moved["kind"] == "maintenance" and moved["cadence_rule"] is None
        assert "objective_reached_at" not in moved  # the unit was passed, not the drill's own objective


class TestCompletionSuggested:
    def test_path_when_every_unit_is_done(self):
        assert completion_suggested("active", [_unit(1, "done"), _unit(2, "done")], [])
        assert not completion_suggested("active", [_unit(1, "done"), _unit(2, "current")], [])

    def test_only_for_active_plans(self):
        assert not completion_suggested("backlog", [_unit(1, "done")], [])

    def test_plain_plan_with_reached_and_done_items(self):
        reached = _item(1, kind="maintenance", objective_reached_at=_NOW)
        logged = _item(2, kind="one_shot", last_review_at=_NOW)
        assert completion_suggested("active", [], [reached, logged])

    def test_plain_plan_with_an_open_drill_or_one_shot(self):
        assert not completion_suggested("active", [], [_item(1, kind="maintenance", objective_reached_at=_NOW), _item(2)])
        assert not completion_suggested("active", [], [_item(1, kind="one_shot")])

    def test_maintenance_only_or_empty_plan_is_not_suggested(self):
        assert not completion_suggested("active", [], [])
        assert not completion_suggested("active", [], [_item(1, kind="maintenance")])


def _plan(units, items=(), status="active"):
    return SimpleNamespace(id=1, status=status, units=list(units), items=list(items))


@pytest.fixture
def service():
    svc = StudyUnitService(session=AsyncMock())
    svc._repo = AsyncMock()
    svc._plans = AsyncMock()
    return svc


class TestStartFirstUnit:
    async def test_activation_unlocks_the_first_unit(self, service):
        first, second = _unit(1, position=0), _unit(2, position=1)
        plan = _plan([second, first])
        await service.start_first_unit(plan)
        service._repo.advance.assert_awaited_once_with(None, first, [])

    async def test_nothing_when_a_unit_is_already_current(self, service):
        plan = _plan([_unit(1, "current"), _unit(2)])
        assert await service.start_first_unit(plan) is plan
        service._repo.advance.assert_not_called()

    async def test_nothing_for_a_plan_without_units_or_not_active(self, service):
        await service.start_first_unit(_plan([]))
        await service.start_first_unit(_plan([_unit(1)], status="backlog"))
        service._repo.advance.assert_not_called()


class TestReachUnit:
    async def test_unknown_unit(self, service):
        service._repo.get_unit.return_value = None
        assert await service.reach_unit(9) is None

    async def test_only_the_current_unit(self, service):
        service._repo.get_unit.return_value = _unit(2, "locked")
        with pytest.raises(InvalidUnitActionError):
            await service.reach_unit(2)

    async def test_plan_must_be_active(self, service):
        current = _unit(1, "current")
        service._repo.get_unit.return_value = current
        service._plans.get_plan.return_value = _plan([current], status="completed")
        with pytest.raises(InvalidUnitActionError):
            await service.reach_unit(1)

    async def test_unlocks_the_next_unit_and_moves_drills(self, service):
        current, nxt, later = _unit(1, "current", 0), _unit(2, "locked", 1), _unit(3, "locked", 2)
        drill = _item(10, current)
        plan = _plan([current, nxt, later], [drill, _item(11, nxt)])
        service._repo.get_unit.return_value = current
        service._plans.get_plan.return_value = plan
        service._plans.get_plan.side_effect = [plan, MagicMock()]
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.features.study.units.service.StudyPlanRead.model_validate", lambda orm: orm)
            await service.reach_unit(1)
        done, started, moved = service._repo.advance.await_args.args
        assert done is current and started is nxt
        assert [item.id for item, _ in moved] == [10]

    async def test_last_unit_leaves_nothing_to_unlock(self, service):
        current = _unit(1, "current")
        plan = _plan([_unit(0, "done", 0), current])
        service._repo.get_unit.return_value = current
        service._plans.get_plan.return_value = plan
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.features.study.units.service.StudyPlanRead.model_validate", lambda orm: orm)
            await service.reach_unit(1)
        assert service._repo.advance.await_args.args[1] is None


class TestItemCost:
    def test_locked_unit_item_costs_nothing_unless_priced_as_unlocked(self):
        locked = _unit(4, "locked")
        item = _item(1, locked, minutes=10)
        assert item_cost(item, _NOW.date()) == 0
        assert item_cost(item, _NOW.date(), unlocked_unit_id=4) == 70
        assert item_cost(item, _NOW.date(), unlocked_unit_id=5) == 0


class TestInsertIndex:
    def test_defaults_to_the_end(self):
        assert insert_index([_unit(1, "current"), _unit(2)], None) == 2

    def test_after_the_current_unit(self):
        assert insert_index([_unit(1, "done"), _unit(2, "current"), _unit(3)], 2) == 2

    def test_before_the_current_unit_is_refused(self):
        with pytest.raises(InvalidUnitActionError):
            insert_index([_unit(1, "done"), _unit(2, "current"), _unit(3)], 1)

    def test_a_large_position_is_the_end(self):
        assert insert_index([_unit(1)], 9) == 1

    def test_backlog_path_accepts_any_position(self):
        assert insert_index([_unit(1), _unit(2)], 0) == 0


class TestReorderPositions:
    def test_locked_units_follow_the_current_one(self):
        units = [_unit(1, "done", 0), _unit(2, "current", 1), _unit(3, "locked", 2), _unit(4, "locked", 3)]
        assert [(u.id, p) for u, p in reorder_positions(units, [4, 3])] == [(4, 2), (3, 3)]

    def test_every_locked_unit_exactly_once(self):
        units = [_unit(2, "current", 0), _unit(3, "locked", 1), _unit(4, "locked", 2)]
        for ids in ([3], [3, 4, 4], [2, 3, 4]):
            with pytest.raises(InvalidUnitActionError):
                reorder_positions(units, ids)


def _plan_orm(units, items=(), status="active"):
    return SimpleNamespace(id=1, status=status, units=list(units), items=list(items))


class TestUnitWrites:
    async def test_add_unit_to_a_finished_path_starts_it(self, service):
        done = _unit(1, "done", 0)
        before, after = _plan_orm([done]), _plan_orm([done, _unit(2, "locked", 1)])
        service._plans.get_plan.side_effect = [before, after, after]
        service._repo.add_unit.return_value = 2
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.features.study.units.service.units_with_items", lambda plan: [])
            await service.add_unit(1, StudyUnitCreate(title="Drop 2", objective="clean"))
        assert service._repo.add_unit.await_args.args[3] == 1
        assert service._repo.advance.await_args.args[1].id == 2

    async def test_add_unit_to_a_closed_plan_is_refused(self, service):
        service._plans.get_plan.return_value = _plan_orm([], status="completed")
        with pytest.raises(InvalidUnitActionError):
            await service.add_unit(1, StudyUnitCreate(title="x", objective="y"))

    async def test_add_unit_missing_plan(self, service):
        service._plans.get_plan.return_value = None
        assert await service.add_unit(1, StudyUnitCreate(title="x", objective="y")) is None

    async def test_delete_only_a_locked_unit(self, service):
        service._repo.get_unit.return_value = _unit(2, "current")
        with pytest.raises(InvalidUnitActionError):
            await service.delete_unit(2)
        service._repo.delete_unit.assert_not_called()

    async def test_delete_with_logs_is_a_conflict(self, service):
        service._repo.get_unit.return_value = _unit(3, "locked")
        service._repo.delete_unit.side_effect = UnitHasLogsError()
        with pytest.raises(InvalidUnitActionError):
            await service.delete_unit(3)

    async def test_update_never_clears_title_or_objective(self, service):
        service._repo.get_unit.return_value = _unit(3)
        service._plans.get_plan.return_value = _plan_orm([])
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.features.study.units.service.units_with_items", lambda plan: [SimpleNamespace(id=3)])
            await service.update_unit(3, StudyUnitUpdate(title=None, concept=None, objective="clean at 90"))
        assert service._repo.update_unit.await_args.args[1] == {"concept": None, "objective": "clean at 90"}

    async def test_reorder(self, service):
        units = [_unit(2, "current", 0), _unit(3, "locked", 1), _unit(4, "locked", 2)]
        service._plans.get_plan.return_value = _plan_orm(units)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.features.study.units.service.units_with_items", lambda plan: [])
            await service.reorder_units(1, [4, 3])
        assert [(u.id, p) for u, p in service._repo.set_positions.await_args.args[0]] == [(4, 1), (3, 2)]
