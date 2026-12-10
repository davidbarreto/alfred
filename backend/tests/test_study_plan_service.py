from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.study.plans.schemas import StudyPlanCreate, StudyPlanItemCreate, StudyPlanUpdate
from app.features.study.plans.repository import PlanHasLogsError
from app.features.study.units.schemas import StudyPathCreate, StudyUnitCreate
from app.features.study.plans.service import (
    InvalidPlanTransitionError,
    StudyPlanService,
)

_NOW = datetime(2026, 9, 27, tzinfo=timezone.utc)


def _tag(name: str):
    tag = MagicMock()
    tag.name = name
    return tag


def _item_orm(**kwargs):
    item = MagicMock()
    defaults = dict(
        id=1, plan_id=1, unit_id=None, role=None, kind="one_shot", description="Solve CF 1520E", url=None,
        material=None, position=0, minutes=10, cadence_rule=None, objective=None, target=None, target_unit=None,
        comparator=None, objective_reached_at=None, due_at=None, last_review_at=None, repetitions=0, lapses=0,
        snoozed_until=None, retired_at=None, score_file=None, source_type="manual", source_id=None, reason=None,
    )
    for name, value in (defaults | kwargs).items():
        setattr(item, name, value)
    return item


def _plan_orm(**kwargs):
    orm = MagicMock()
    orm.id = kwargs.get("id", 1)
    orm.track_id = 1
    orm.title = kwargs.get("title", "Dynamic programming")
    orm.goal = "Solve medium DP problems without hints"
    orm.priority = kwargs.get("priority", "medium")
    orm.status = kwargs.get("status", "active")
    orm.activated_at = _NOW
    orm.completed_at = None
    orm.tags = kwargs.get("tags", [_tag("algorithms")])
    orm.items = kwargs.get("items", [])
    orm.units = kwargs.get("units", [])
    orm.fit_note = None
    orm.created_at = _NOW
    orm.updated_at = _NOW
    return orm


def _create_data(**kwargs) -> StudyPlanCreate:
    return StudyPlanCreate(
        track_id=1,
        title=kwargs.get("title", "Dynamic programming"),
        goal="Solve medium DP problems without hints",
        tags=kwargs.get("tags", ["algorithms"]),
        items=kwargs.get("items", [StudyPlanItemCreate(description="Review DP basics")]),
    )


@pytest.fixture
def service():
    svc = StudyPlanService(session=AsyncMock())
    svc._repo = AsyncMock()
    svc._budget = AsyncMock()
    svc._budget.fit_note.return_value = None
    svc._units = AsyncMock()
    svc._units.start_first_unit.side_effect = lambda orm: orm
    return svc


class TestCreatePlan:
    async def test_goes_active_when_it_fits_the_track_share(self, service):
        service._repo.create_plan.return_value = _plan_orm(status="backlog")
        service._repo.set_status.return_value = _plan_orm(status="active")
        data = _create_data()

        result = await service.create_plan(data)

        service._repo.create_plan.assert_awaited_once_with(data, status="backlog")
        assert service._repo.set_status.call_args.args[1] == "active"
        assert result.status == "active"
        assert result.fit_note is None

    async def test_stays_in_the_backlog_with_a_note_when_it_does_not_fit(self, service):
        service._repo.create_plan.return_value = _plan_orm(status="backlog")
        service._budget.fit_note.return_value = "Guitar: 40 min/week over its 150 min share"

        result = await service.create_plan(_create_data())

        service._repo.set_status.assert_not_awaited()
        assert result.status == "backlog"
        assert result.fit_note.startswith("Guitar: 40")

    async def test_read_model_exposes_tag_names_and_item_sources(self, service):
        service._repo.create_plan.return_value = _plan_orm(
            tags=[_tag("algorithms"), _tag("dynamic-programming")],
            items=[_item_orm(source_type="cs_tag", reason="weakest tag")],
        )
        service._repo.set_status.return_value = service._repo.create_plan.return_value

        result = await service.create_plan(_create_data())

        assert result.tags == ["algorithms", "dynamic-programming"]
        assert result.items[0].source_type == "cs_tag"
        assert result.items[0].reason == "weakest tag"


class TestActivatePlan:
    async def test_activates_backlog_plan_that_fits(self, service):
        backlog = _plan_orm(status="backlog")
        service._repo.get_plan.return_value = backlog
        service._repo.set_status.return_value = _plan_orm(status="active")

        result = await service.activate_plan(1)

        service._repo.set_status.assert_awaited_once_with(backlog, "active")
        assert result.status == "active"

    async def test_starts_even_over_the_share_and_reports_by_how_much(self, service):
        backlog = _plan_orm(status="backlog")
        service._repo.get_plan.return_value = backlog
        service._repo.set_status.return_value = _plan_orm(status="active")
        service._budget.fit_note.return_value = "Guitar: 20 min/week over its 150 min share"

        result = await service.activate_plan(1)

        service._repo.set_status.assert_awaited_once_with(backlog, "active")
        assert result.status == "active" and result.fit_note == "Guitar: 20 min/week over its 150 min share"

    async def test_rejects_plan_that_is_not_in_backlog(self, service):
        service._repo.get_plan.return_value = _plan_orm(status="completed")

        with pytest.raises(InvalidPlanTransitionError):
            await service.activate_plan(1)

    async def test_returns_none_when_missing(self, service):
        service._repo.get_plan.return_value = None
        assert await service.activate_plan(99) is None

    async def test_activating_a_path_unlocks_its_first_unit(self, service):
        active = _plan_orm(status="active")
        service._repo.get_plan.return_value = _plan_orm(status="backlog")
        service._repo.set_status.return_value = active

        await service.activate_plan(1)

        service._units.start_first_unit.assert_awaited_once_with(active)

    async def test_a_path_is_priced_with_the_unit_activation_would_unlock(self, service):
        units = [MagicMock(id=7, status="locked", position=1), MagicMock(id=6, status="locked", position=0)]
        service._repo.get_plan.return_value = _plan_orm(status="backlog", units=units)
        service._repo.set_status.return_value = _plan_orm(status="active")

        await service.activate_plan(1)

        assert service._budget.fit_note.await_args.kwargs["unlocked_unit_id"] == 6

    async def test_a_plain_plan_is_priced_without_an_unlocked_unit(self, service):
        service._repo.get_plan.return_value = _plan_orm(status="backlog")
        service._repo.set_status.return_value = _plan_orm(status="active")

        await service.activate_plan(1)

        assert service._budget.fit_note.await_args.kwargs["unlocked_unit_id"] is None


class TestCompleteAndAbandon:
    async def test_completes_active_plan(self, service):
        active = _plan_orm(status="active")
        service._repo.get_plan.return_value = active
        service._repo.set_status.return_value = _plan_orm(status="completed")

        result = await service.complete_plan(1)

        service._repo.set_status.assert_awaited_once_with(active, "completed")
        assert result.status == "completed"

    async def test_cannot_complete_backlog_plan(self, service):
        service._repo.get_plan.return_value = _plan_orm(status="backlog")

        with pytest.raises(InvalidPlanTransitionError):
            await service.complete_plan(1)

    @pytest.mark.parametrize("status", ["active", "backlog"])
    async def test_abandons_open_plan(self, service, status):
        plan = _plan_orm(status=status)
        service._repo.get_plan.return_value = plan
        service._repo.set_status.return_value = _plan_orm(status="abandoned")

        await service.abandon_plan(1)

        service._repo.set_status.assert_awaited_once_with(plan, "abandoned")

    async def test_cannot_abandon_closed_plan(self, service):
        service._repo.get_plan.return_value = _plan_orm(status="completed")

        with pytest.raises(InvalidPlanTransitionError):
            await service.abandon_plan(1)


class TestUpdatePlan:
    async def test_changes_only_the_fields_sent_and_never_clears_the_goal(self, service):
        plan = _plan_orm()
        service._repo.get_plan.return_value = plan
        service._repo.update_plan.return_value = _plan_orm(title="Glasgow Kiss")

        result = await service.update_plan(1, StudyPlanUpdate(title="Glasgow Kiss", goal=None, tags=["guitar"]))

        service._repo.update_plan.assert_awaited_once_with(plan, {"title": "Glasgow Kiss", "tags": ["guitar"]})
        assert result.title == "Glasgow Kiss"

    async def test_unknown_plan_is_none(self, service):
        service._repo.get_plan.return_value = None
        assert await service.update_plan(9, StudyPlanUpdate(title="x")) is None
        service._repo.update_plan.assert_not_awaited()


class TestOverview:
    async def test_returns_active_and_backlog(self, service):
        service._repo.get_active_plans.return_value = [_plan_orm(id=1)]
        service._repo.get_backlog_plans.return_value = [_plan_orm(id=2, status="backlog")]

        overview = await service.get_overview()

        assert [p.id for p in overview.active] == [1]
        assert [p.id for p in overview.backlog] == [2]


class TestDelete:
    async def test_delete_returns_repo_result(self, service):
        service._repo.delete_plan.return_value = False
        assert await service.delete_plan(99) is False

    async def test_a_plan_with_logs_cannot_be_deleted(self, service):
        service._repo.delete_plan.side_effect = PlanHasLogsError()
        with pytest.raises(PlanHasLogsError):
            await service.delete_plan(1)


class TestItemDone:
    def test_one_shot_is_done_after_its_first_log(self):
        from app.features.study.plans.schemas import StudyPlanItemRead

        logged = StudyPlanItemRead.model_validate(_item_orm(last_review_at=_NOW))
        assert logged.done is True
        assert StudyPlanItemRead.model_validate(_item_orm()).done is False

    def test_drill_is_never_done_by_logging_but_is_when_retired(self):
        from app.features.study.plans.schemas import StudyPlanItemRead

        drill = _item_orm(kind="drill", cadence_rule="FREQ=DAILY", last_review_at=_NOW)
        assert StudyPlanItemRead.model_validate(drill).done is False
        assert StudyPlanItemRead.model_validate(_item_orm(kind="drill", retired_at=_NOW)).done is True


class TestCreatePath:
    async def test_creates_units_and_goes_live_unlocking_the_first(self, service):
        units = [SimpleNamespace(
            id=6, plan_id=1, status="locked", position=0, title="Triads", concept=None, material=None,
            objective="clean", started_at=None, done_at=None,
        )]
        created = _plan_orm(status="backlog", units=units)
        service._repo.create_plan.return_value = created
        service._repo.set_status.return_value = _plan_orm(status="active", units=units)
        data = StudyPathCreate(
            track_id=1, title="Arpeggios", goal="Connect", units=[StudyUnitCreate(title="Triads", objective="clean")]
        )

        result = await service.create_path(data)

        assert service._repo.create_plan.await_args.kwargs["units"] == data.units
        assert service._budget.fit_note.await_args.kwargs["unlocked_unit_id"] == 6
        service._units.start_first_unit.assert_awaited_once()
        assert result.status == "active"
