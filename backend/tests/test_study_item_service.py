from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.features.study.items.service import InvalidItemActionError, StudyItemService, UnitNotInPlanError
from app.features.study.logs.schemas import StudyLogCreate
from app.features.study.plans.schemas import StudyPlanItemCreate, StudyPlanItemUpdate

_NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def _orm(**kwargs):
    item = MagicMock()
    defaults = dict(
        id=1, plan_id=1, unit_id=None, role=None, kind="drill", description="Spider", url=None, material=None,
        position=0, minutes=15, cadence_rule="FREQ=DAILY", objective=None, target=None, target_unit=None,
        comparator=None, objective_reached_at=None, due_at=None, last_review_at=None, repetitions=0, lapses=0,
        snoozed_until=None, retired_at=None, score_file=None, source_type="manual", source_id=None, reason=None,
        created_at=_NOW, fsrs_state=None, stability=None, difficulty=None,
    )
    for name, value in (defaults | kwargs).items():
        setattr(item, name, value)
    return item


@pytest.fixture
def service():
    svc = StudyItemService(session=AsyncMock())
    svc._repo = AsyncMock()
    svc._logs = AsyncMock()
    svc._repo.update_item.side_effect = lambda orm, changes: orm
    svc._logs.add_log.return_value = MagicMock(
        id=1, item_id=1, done_at=datetime(2026, 12, 9, 9, 0), minutes=None, value=None, rating=3, source="portal",
        note=None,
    )
    return svc


class TestItemSchemas:
    def test_a_drill_needs_a_cadence(self):
        with pytest.raises(ValidationError):
            StudyPlanItemCreate(description="Spider", kind="drill")

    def test_a_one_shot_cannot_have_a_cadence(self):
        with pytest.raises(ValidationError):
            StudyPlanItemCreate(description="Read", cadence_rule="FREQ=DAILY")

    def test_an_invalid_cadence_is_rejected(self):
        with pytest.raises(ValidationError):
            StudyPlanItemCreate(description="Spider", kind="drill", cadence_rule="FREQ=MONTHLY")

    def test_a_target_needs_a_comparator(self):
        with pytest.raises(ValidationError):
            StudyPlanItemCreate(description="Spider", kind="drill", cadence_rule="FREQ=DAILY", target=Decimal(120))

    def test_update_validates_cadence(self):
        with pytest.raises(ValidationError):
            StudyPlanItemUpdate(cadence_rule="nonsense")


class TestCreate:
    async def test_new_drill_is_due_from_its_first_cadence_day(self, service):
        service._repo.add_item.return_value = _orm()
        data = StudyPlanItemCreate(description="Spider", kind="drill", cadence_rule="FREQ=DAILY", minutes=15)

        await service.create_item(1, data)

        fields = service._repo.add_item.call_args.args[1]
        assert fields["kind"] == "drill"
        assert fields["due_at"] is not None

    async def test_maintenance_starts_as_a_new_fsrs_card(self, service):
        service._repo.add_item.return_value = _orm(kind="maintenance", cadence_rule=None)

        await service.create_item(1, StudyPlanItemCreate(description="Song", kind="maintenance"))

        assert service._repo.add_item.call_args.args[1]["fsrs_state"] == "new"

    async def test_one_shot_has_no_due_date(self, service):
        service._repo.add_item.return_value = _orm(kind="one_shot", cadence_rule=None)

        await service.create_item(1, StudyPlanItemCreate(description="Read"))

        assert service._repo.add_item.call_args.args[1]["due_at"] is None


class TestLog:
    async def test_logs_and_moves_the_drill_to_its_next_cadence_day(self, service):
        service._repo.get_item.return_value = _orm()

        result = await service.log_item(1, StudyLogCreate(rating=3), "portal")

        assert result.item_id == 1
        log_fields = service._logs.add_log.call_args.args[0]
        assert log_fields["source"] == "portal" and log_fields["rating"] == 3
        changes = service._repo.update_item.call_args.args[1]
        assert changes["due_at"] is not None and changes["repetitions"] == 1

    async def test_missing_item_returns_none(self, service):
        service._repo.get_item.return_value = None
        assert await service.log_item(9, StudyLogCreate(), "mcp") is None

    async def test_retired_item_cannot_be_logged(self, service):
        service._repo.get_item.return_value = _orm(retired_at=_NOW)
        with pytest.raises(InvalidItemActionError):
            await service.log_item(1, StudyLogCreate(), "mcp")

    async def test_a_log_in_the_future_is_rejected(self, service):
        service._repo.get_item.return_value = _orm()
        with pytest.raises(InvalidItemActionError):
            await service.log_item(1, StudyLogCreate(done_at=datetime(2999, 1, 1)), "mcp")
        service._logs.add_log.assert_not_awaited()

    async def test_a_backdated_log_is_accepted(self, service):
        service._repo.get_item.return_value = _orm()
        await service.log_item(1, StudyLogCreate(done_at=datetime(2026, 12, 1, 9, 0)), "mcp")
        assert service._logs.add_log.call_args.args[0]["done_at"] == datetime(2026, 12, 1, 9, 0)

    async def test_a_log_marks_the_plan_block_of_its_own_day(self, service):
        service._repo.get_item.return_value = _orm()
        service._saved_plans = AsyncMock()

        await service.log_item(1, StudyLogCreate(done_at=datetime(2026, 12, 1, 9, 0)), "mcp")

        kind, ref_id, on_date, at = service._saved_plans.mark_done_by_ref.call_args.args
        assert (kind, ref_id, on_date) == ("study_item", 1, date(2026, 12, 1))
        assert at == datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

    async def test_skipping_marks_no_block(self, service):
        service._repo.get_item.return_value = _orm()
        service._saved_plans = AsyncMock()
        await service.skip_item(1)
        service._saved_plans.mark_done_by_ref.assert_not_awaited()

    async def test_maintenance_log_updates_the_fsrs_state(self, service):
        service._repo.get_item.return_value = _orm(kind="maintenance", cadence_rule=None, fsrs_state="new")

        await service.log_item(1, StudyLogCreate(rating=4), "telegram")

        changes = service._repo.update_item.call_args.args[1]
        assert changes["fsrs_state"] in {"learning", "review"} and changes["stability"] > 0


class TestActions:
    async def test_skip_hides_the_item_until_tomorrow_without_a_log(self, service):
        service._repo.get_item.return_value = _orm()

        await service.skip_item(1)

        assert service._repo.update_item.call_args.args[1]["snoozed_until"] > date.today().replace(year=2000)
        service._logs.add_log.assert_not_awaited()

    async def test_objective_reached_moves_a_drill_to_maintenance(self, service):
        service._repo.get_item.return_value = _orm()

        await service.mark_objective_reached(1)

        changes = service._repo.update_item.call_args.args[1]
        assert changes["kind"] == "maintenance" and changes["objective_reached_at"] is not None

    @pytest.mark.parametrize("kind", ["one_shot", "maintenance"])
    async def test_objective_reached_only_applies_to_drills(self, service, kind):
        service._repo.get_item.return_value = _orm(kind=kind, cadence_rule=None)
        with pytest.raises(InvalidItemActionError):
            await service.mark_objective_reached(1)

    async def test_retire_sets_retired_at_once(self, service):
        service._repo.get_item.return_value = _orm()
        await service.retire_item(1)
        assert service._repo.update_item.call_args.args[1]["retired_at"] is not None

    async def test_retiring_a_retired_item_changes_nothing(self, service):
        service._repo.get_item.return_value = _orm(retired_at=_NOW)
        await service.retire_item(1)
        service._repo.update_item.assert_not_awaited()

    async def test_update_rejects_a_cadence_on_a_non_drill(self, service):
        service._repo.get_item.return_value = _orm(kind="one_shot", cadence_rule=None)
        with pytest.raises(InvalidItemActionError):
            await service.update_item(1, StudyPlanItemUpdate(cadence_rule="FREQ=DAILY"))

    async def test_update_of_a_drill_cadence_reschedules_it(self, service):
        service._repo.get_item.return_value = _orm()
        await service.update_item(1, StudyPlanItemUpdate(cadence_rule="FREQ=WEEKLY;BYDAY=MO"))
        assert service._repo.update_item.call_args.args[1]["due_at"] is not None


class TestRecentLogs:
    async def test_rows_carry_item_plan_and_track_and_default_the_minutes(self, service):
        log = MagicMock(id=1, done_at=datetime(2026, 12, 9, 9, 0), minutes=None, value=None, rating=3, source="portal", note=None)
        item = MagicMock(id=5, description="Spider", minutes=15)
        plan = MagicMock(id=1, title="Speed")
        track = MagicMock(id=2)
        track.name = "Guitar"
        service._logs.get_recent_logs.return_value = [(log, item, plan, track)]

        rows = await service.get_recent_logs(20, 0)

        assert (rows[0].item_description, rows[0].track_name, rows[0].minutes) == ("Spider", "Guitar", 15)

    async def test_since_becomes_local_midnight(self, service):
        service._logs.get_recent_logs.return_value = []
        await service.get_recent_logs(20, 0, track_id=2, since=date(2026, 12, 1))
        assert service._logs.get_recent_logs.await_args.args == (20, 0, 2, datetime(2026, 12, 1, 0, 0))


class TestProgress:
    def _row(self, item_id, value, minutes=None, day=1):
        log = MagicMock(done_at=datetime(2026, 12, day, 9), minutes=minutes, value=value)
        item = MagicMock(id=item_id, description=f"Item {item_id}", minutes=15, target=Decimal(120), target_unit="bpm")
        plan = MagicMock(id=1, title="Speed")
        track = MagicMock()
        track.name = "Guitar"
        return (log, item, plan, track)

    async def test_first_and_last_value_per_item(self, service):
        service._logs.get_logs_since.return_value = [
            self._row(1, Decimal(90), day=1), self._row(2, None, minutes=10, day=2), self._row(1, None, day=3),
            self._row(1, Decimal(104), day=5),
        ]
        progress = await service.get_progress(date(2026, 12, 1), track_id=2)
        assert service._logs.get_logs_since.await_args.args == (datetime(2026, 12, 1), 2)
        first = progress[0]
        assert (first.item_id, first.sessions, first.minutes, first.first_value, first.last_value) == (1, 3, 45, 90, 104)
        assert first.last_at == datetime(2026, 12, 5, 9)
        assert (progress[1].item_id, progress[1].first_value, progress[1].minutes) == (2, None, 10)


class TestItemUnit:
    async def test_create_rejects_a_unit_of_another_plan(self, service):
        service._units = AsyncMock()
        service._units.get_unit.return_value = MagicMock(plan_id=2)
        with pytest.raises(UnitNotInPlanError):
            await service.create_item(1, StudyPlanItemCreate(description="Spider", unit_id=5))
        service._repo.add_item.assert_not_called()

    async def test_create_rejects_an_unknown_unit(self, service):
        service._units = AsyncMock()
        service._units.get_unit.return_value = None
        with pytest.raises(UnitNotInPlanError):
            await service.create_item(1, StudyPlanItemCreate(description="Spider", unit_id=5))

    async def test_create_in_a_unit_of_the_same_plan(self, service):
        service._units = AsyncMock()
        service._units.get_unit.return_value = MagicMock(plan_id=1)
        service._repo.add_item.return_value = _orm(unit_id=5, kind="one_shot", cadence_rule=None)
        result = await service.create_item(1, StudyPlanItemCreate(description="Spider", unit_id=5))
        assert result.unit_id == 5
        assert service._repo.add_item.call_args.args[1]["unit_id"] == 5

    async def test_update_can_make_an_item_path_wide(self, service):
        service._units = AsyncMock()
        service._repo.get_item.return_value = _orm(unit_id=5)
        await service.update_item(1, StudyPlanItemUpdate(unit_id=None))
        service._units.get_unit.assert_not_called()
        assert service._repo.update_item.call_args.args[1] == {"unit_id": None}

    async def test_update_rejects_a_unit_of_another_plan(self, service):
        service._units = AsyncMock()
        service._units.get_unit.return_value = MagicMock(plan_id=9)
        service._repo.get_item.return_value = _orm()
        with pytest.raises(UnitNotInPlanError):
            await service.update_item(1, StudyPlanItemUpdate(unit_id=5))
