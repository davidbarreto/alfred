from datetime import date, datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.study import StudyServices, handle_study
from app.features.study.items.service import InvalidItemActionError
from app.features.study.logs.schemas import StudyItemProgressRead
from app.features.study.plans.service import PlanDoesNotFitError
from app.features.study.today.schemas import StudyBudgetRead, StudyTodayItem, StudyTodayRead
from app.features.study.tracks.schemas import StudyTrackRead
from app.features.study.plans.schemas import StudyPlanItemRead, StudyPlanRead, StudyPlansOverview, StudyPlanUnitRead
from app.features.study.units.schemas import StudyUnitWithItemsRead
from app.features.study.units.service import InvalidUnitActionError

_NOW = datetime(2026, 9, 27, tzinfo=timezone.utc)


def _item(id: int, description: str, is_done: bool = False) -> StudyPlanItemRead:
    return StudyPlanItemRead(
        id=id, plan_id=1, unit_id=None, role=None, kind="one_shot", description=description, url=None,
        material=None, position=id, minutes=10, cadence_rule=None, objective=None, target=None, target_unit=None,
        comparator=None, objective_reached_at=None, due_at=None, last_review_at=None, repetitions=0, lapses=0,
        snoozed_until=None, retired_at=None, source_type="manual", source_id=None, reason=None, done=is_done,
    )


def _plan(id: int, title: str, status: str = "active", priority: str = "medium", items=None) -> StudyPlanRead:
    return StudyPlanRead(
        id=id, track_id=1, title=title, goal="goal", priority=priority, status=status,
        activated_at=_NOW, completed_at=None, tags=[], items=items or [],
        created_at=_NOW, updated_at=_NOW,
    )


def _track(track_id=1, name="Guitar") -> StudyTrackRead:
    return StudyTrackRead(
        id=track_id, name=name, description=None, is_active=True, weekly_minutes=None, review_every_days=7,
        level_scale=None, paused_until=None, created_at=_NOW, updated_at=_NOW,
    )


def _budget() -> StudyBudgetRead:
    return StudyBudgetRead(week_start=date(2026, 12, 7), weekly_minutes=300, logged=40, committed=120, tracks=[])


@pytest.fixture
def services():
    svc = StudyServices(plans=AsyncMock(), items=AsyncMock(), today=AsyncMock(), tracks=AsyncMock(), units=AsyncMock())
    svc.items.get_item.return_value = _item(5, "Spider")
    svc.items.find_open_items.return_value = [_item(5, "Spider")]
    svc.tracks.get_tracks.return_value = [_track()]
    return svc


class TestPlans:
    async def test_lists_active_and_backlog(self, services):
        services.plans.get_overview.return_value = StudyPlansOverview(
            active=[_plan(1, "Dynamic programming", items=[_item(1, "Review DP", is_done=True), _item(2, "Solve 1520E")])],
            backlog=[_plan(2, "CAP theorem", status="backlog", priority="high")],
        )

        result = await handle_study("plans", {}, services)

        assert result["active"][0]["pending_items"] == ["Solve 1520E"]
        assert result["active"][0]["done"] == 1
        assert result["backlog"][0]["title"] == "CAP theorem"
        assert "Active study plans (1):" in result["message"]
        assert "#1 Dynamic programming (1/2 done)" in result["message"]
        assert "#2 CAP theorem [high]" in result["message"]

    async def test_empty_message_when_no_plans(self, services):
        services.plans.get_overview.return_value = StudyPlansOverview(active=[], backlog=[])
        assert (await handle_study("plans", {}, services))["message"] == "No study plans yet."

    async def test_unknown_command_is_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("gaps", {}, services)
        assert exc.value.status_code == 400

    async def test_plan_add_creates_in_the_named_track(self, services):
        services.plans.create_plan.return_value = _plan(7, "Spider speed", status="backlog").model_copy(
            update={"fit_note": "Guitar needs 20 more min/week: lower another share or wait"}
        )

        result = await handle_study(
            "plan_add", {"title": "Spider speed", "track": "guitar", "goal": "120 BPM", "tags": "picking"}, services
        )

        data = services.plans.create_plan.call_args.args[0]
        assert (data.track_id, data.tags, data.priority) == (1, ["picking"], "medium")
        assert "Waiting in the backlog: Guitar needs 20 more" in result["message"]

    async def test_plan_add_needs_a_goal(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("plan_add", {"title": "x", "track": "Guitar"}, services)
        assert exc.value.status_code == 400

    async def test_plan_action_that_does_not_fit_is_409(self, services):
        services.plans.activate_plan.side_effect = PlanDoesNotFitError("Guitar needs 20 more min/week")
        with pytest.raises(HTTPException) as exc:
            await handle_study("plan_action", {"plan": "3", "verb": "activate"}, services)
        assert exc.value.status_code == 409 and "20 more" in exc.value.detail

    async def test_plan_action_rejects_unknown_actions(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("plan_action", {"plan": "3", "verb": "explode"}, services)
        assert exc.value.status_code == 400


class TestToday:
    async def test_today_message_lists_the_session(self, services):
        services.today.get_today.return_value = StudyTodayRead(
            date=date(2026, 12, 9), mode="normal", reason=None, minutes=25,
            items=[StudyTodayItem(
                item_id=5, plan_id=1, plan_title="P", track_id=1, track_name="Guitar", description="Spider", url=None,
                kind="drill", role=None, minutes=15, objective=None,
            )],
            budget=_budget(), review_due=["Guitar"], idle_tracks=["CS"],
        )

        message = (await handle_study("today", {}, services))["message"]

        assert "Practice today (~25 min):" in message and "#5 Spider (15 min, Guitar)" in message
        assert "Review due: Guitar" in message and "Nothing logged this week: CS" in message

    async def test_today_explains_an_empty_day(self, services):
        services.today.get_today.return_value = StudyTodayRead(
            date=date(2026, 12, 9), mode="none", reason="Rest day", minutes=0, items=[], budget=_budget(),
            review_due=[], idle_tracks=[],
        )
        assert "No practice today: Rest day." in (await handle_study("today", {}, services))["message"]

    async def test_budget_message(self, services):
        services.today.get_budget.return_value = _budget()
        assert "40/300 min logged" in (await handle_study("budget", {}, services))["message"]


class TestLog:
    async def test_logs_by_id_with_rating_word_and_the_mcp_source(self, services):
        services.items.log_item.return_value = AsyncMock(id=9)

        await handle_study("log", {"item": "5", "minutes": "15", "value": "95", "rating": "Hard"}, services, "mcp")

        item_id, data, source = services.items.log_item.call_args.args
        assert (item_id, data.minutes, int(data.value), data.rating, source) == (5, 15, 95, 2, "mcp")

    async def test_other_sources_count_as_telegram(self, services):
        services.items.log_item.return_value = AsyncMock(id=9)
        await handle_study("log", {"item": "5"}, services, "n8n")
        assert services.items.log_item.call_args.args[2] == "telegram"

    async def test_names_an_item_by_a_description_fragment(self, services):
        services.items.log_item.return_value = AsyncMock(id=9)
        await handle_study("log", {"item": "spid"}, services)
        assert services.items.log_item.call_args.args[0] == 5

    async def test_ambiguous_name_is_409_listing_the_matches(self, services):
        services.items.find_open_items.return_value = [_item(5, "Spider"), _item(6, "Spider arpeggios")]
        with pytest.raises(HTTPException) as exc:
            await handle_study("log", {"item": "spi"}, services)
        assert exc.value.status_code == 409 and "#6 Spider arpeggios" in exc.value.detail

    async def test_exact_name_wins_over_longer_matches(self, services):
        services.items.find_open_items.return_value = [_item(5, "Spider"), _item(6, "Spider arpeggios")]
        services.items.log_item.return_value = AsyncMock(id=9)
        await handle_study("log", {"item": "spider"}, services)
        assert services.items.log_item.call_args.args[0] == 5

    async def test_unknown_name_is_404(self, services):
        services.items.find_open_items.return_value = []
        with pytest.raises(HTTPException) as exc:
            await handle_study("log", {"item": "nothing"}, services)
        assert exc.value.status_code == 404

    @pytest.mark.parametrize("arguments", [{"item": "5", "rating": "meh"}, {"item": "5", "minutes": "x"},
                                            {"item": "5", "done_at": "yesterday"}, {}])
    async def test_bad_input_is_400(self, services, arguments):
        with pytest.raises(HTTPException) as exc:
            await handle_study("log", arguments, services)
        assert exc.value.status_code == 400

    async def test_a_retired_item_is_409(self, services):
        services.items.log_item.side_effect = InvalidItemActionError("This item is retired")
        with pytest.raises(HTTPException) as exc:
            await handle_study("log", {"item": "5"}, services)
        assert exc.value.status_code == 409

    async def test_skip(self, services):
        await handle_study("skip", {"item": "5"}, services)
        services.items.skip_item.assert_awaited_once_with(5)


class TestItems:
    async def test_item_add_builds_a_drill_with_its_target(self, services):
        services.plans.get_plan.return_value = _plan(3, "P")
        services.items.create_item.return_value = _item(8, "Spider")

        await handle_study(
            "item_add",
            {"plan": "3", "description": "Spider", "kind": "drill", "cadence": "FREQ=DAILY", "minutes": "15",
             "target": "120", "comparator": ">=", "target_unit": "bpm"},
            services,
        )

        plan_id, data = services.items.create_item.call_args.args
        assert (plan_id, data.kind, data.cadence_rule, int(data.target), data.comparator) == (
            3, "drill", "FREQ=DAILY", 120, ">=")

    async def test_item_add_to_an_unknown_plan_is_404(self, services):
        services.plans.get_plan.return_value = None
        with pytest.raises(HTTPException) as exc:
            await handle_study("item_add", {"plan": "99", "description": "x"}, services)
        assert exc.value.status_code == 404

    async def test_a_drill_without_cadence_is_400(self, services):
        services.plans.get_plan.return_value = _plan(3, "P")
        with pytest.raises(HTTPException) as exc:
            await handle_study("item_add", {"plan": "3", "description": "x", "kind": "drill"}, services)
        assert exc.value.status_code == 400

    async def test_item_update_needs_a_field(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("item_update", {"item": "5"}, services)
        assert exc.value.status_code == 400

    async def test_item_update_passes_only_given_fields(self, services):
        services.items.update_item.return_value = _item(5, "Spider")
        await handle_study("item_update", {"item": "5", "minutes": "20"}, services)
        assert services.items.update_item.call_args.args[1].model_dump(exclude_unset=True) == {"minutes": 20}

    async def test_reached_and_retire(self, services):
        services.items.mark_objective_reached.return_value = _item(5, "Spider")
        await handle_study("item_reached", {"item": "5"}, services)
        await handle_study("item_retire", {"item": "5"}, services)
        services.items.mark_objective_reached.assert_awaited_once_with(5)
        services.items.retire_item.assert_awaited_once_with(5)


class TestTracks:
    async def test_track_update_none_clears_the_share_and_pause(self, services):
        services.tracks.update_track.return_value = _track()
        await handle_study("track_update", {"track": "Guitar", "minutes": "none", "pause_until": "none"}, services)
        changes = services.tracks.update_track.call_args.args[1].model_dump(exclude_unset=True)
        assert changes == {"weekly_minutes": None, "paused_until": None}

    async def test_track_update_sets_a_pause_date(self, services):
        services.tracks.update_track.return_value = _track()
        await handle_study("track_update", {"track": "1", "pause_until": "2027-01-15"}, services)
        changes = services.tracks.update_track.call_args.args[1].model_dump(exclude_unset=True)
        assert changes == {"paused_until": date(2027, 1, 15)}

    async def test_unknown_track_is_404(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("track_update", {"track": "Chess", "minutes": "30"}, services)
        assert exc.value.status_code == 404

    async def test_skill_set(self, services):
        services.tracks.set_skill.return_value = AsyncMock(id=1, level="5")
        services.tracks.set_skill.return_value.name = "Picking"
        await handle_study("skill_set", {"track": "Guitar", "skill": "Picking", "level": "5"}, services)
        assert services.tracks.set_skill.call_args.args[1].name == "Picking"

    async def test_review_needs_a_note(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("review_add", {"track": "Guitar"}, services)
        assert exc.value.status_code == 400

    async def test_review_add(self, services):
        await handle_study("review_add", {"track": "Guitar", "note": "Spider flat, slow it down"}, services)
        services.tracks.add_review_note.assert_awaited_once_with(1, "Spider flat, slow it down")

    async def test_tracks_listing_marks_review_due(self, services):
        services.tracks.get_review_due.return_value = ["Guitar"]
        services.tracks.get_skills.return_value = []
        result = await handle_study("tracks", {}, services)
        assert result["tracks"][0]["review_due"] is True and "review due" in result["message"]


def _unit(unit_id, status="locked", position=0, items=()) -> StudyUnitWithItemsRead:
    return StudyUnitWithItemsRead(
        id=unit_id, plan_id=1, position=position, title=f"Unit {unit_id}", concept=None, material=None,
        objective="clean at 100", status=status, started_at=None, done_at=None, items=list(items),
    )


def _path(units, status="active", fit_note=None) -> StudyPlanRead:
    plan = _plan(3, "Arpeggios", status=status).model_dump() | {
        "units": [StudyPlanUnitRead(**u.model_dump(exclude={"items"})) for u in units], "fit_note": fit_note,
    }
    return StudyPlanRead(**plan)


class TestPaths:
    async def test_track_add(self, services):
        services.tracks.create_track.return_value = _track(4, "Guitar")
        result = await handle_study("track_add", {"name": "Guitar", "minutes": "210", "scale": "grade"}, services)
        data = services.tracks.create_track.await_args.args[0]
        assert (data.name, data.weekly_minutes, data.level_scale, data.review_every_days) == ("Guitar", 210, "grade", 7)
        assert result["id"] == 4

    async def test_path_add_parses_json_and_resolves_the_track_by_name(self, services):
        services.plans.create_path.return_value = _path([_unit(7, "current"), _unit(8)])
        payload = (
            '{"track": "guitar", "title": "Arpeggios", "goal": "Connect arpeggios", '
            '"items": [{"description": "Warm-up", "role": "warmup", "kind": "drill", "cadence_rule": "FREQ=DAILY"}], '
            '"units": [{"title": "Triads", "objective": "clean at 100", "items": [{"description": "Sweep"}]}, '
            '{"title": "Sevenths", "objective": "clean at 90"}]}'
        )
        result = await handle_study("path_add", {"path": payload}, services)
        data = services.plans.create_path.await_args.args[0]
        assert data.track_id == 1 and [u.title for u in data.units] == ["Triads", "Sevenths"]
        assert data.items[0].role == "warmup" and data.units[0].items[0].description == "Sweep"
        assert result["units"] == [7, 8] and "2 units" in result["message"]

    async def test_path_add_rejects_bad_json(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("path_add", {"path": "{not json"}, services)
        assert exc.value.status_code == 400

    async def test_path_add_needs_units(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("path_add", {"path": '{"track": "Guitar", "title": "T", "goal": "G", "units": []}'}, services)
        assert exc.value.status_code == 400

    async def test_units_lists_with_marks(self, services):
        services.units.get_units.return_value = [_unit(7, "done"), _unit(8, "current", 1, [_item(5, "Spider")])]
        result = await handle_study("units", {"plan": "3"}, services)
        assert "✓ unit #7" in result["message"] and "▶ unit #8" in result["message"] and "#5 Spider" in result["message"]

    async def test_unit_add(self, services):
        services.units.add_unit.return_value = [_unit(9)]
        await handle_study("unit_add", {"plan": "3", "unit": '{"title": "Drop 2", "objective": "x", "position": 2}'}, services)
        plan_id, data = services.units.add_unit.await_args.args
        assert plan_id == 3 and data.position == 2

    async def test_unit_reached_reports_the_next_unit(self, services):
        services.units.reach_unit.return_value = _path([_unit(7, "done"), _unit(8, "current", 1)])
        result = await handle_study("unit_reached", {"unit": "7"}, services)
        assert result["current_unit"] == 8 and "Now on unit #8" in result["message"]

    async def test_unit_reached_last_unit_suggests_completion(self, services):
        services.units.reach_unit.return_value = _path([_unit(7, "done")])
        result = await handle_study("unit_reached", {"unit": "7"}, services)
        assert result["completion_suggested"] is True and "complete the plan" in result["message"]

    async def test_unit_reached_conflict_is_409(self, services):
        services.units.reach_unit.side_effect = InvalidUnitActionError("Only the current unit can be reached")
        with pytest.raises(HTTPException) as exc:
            await handle_study("unit_reached", {"unit": "8"}, services)
        assert exc.value.status_code == 409

    async def test_unit_reorder_parses_ids(self, services):
        services.units.reorder_units.return_value = []
        await handle_study("unit_reorder", {"plan": "3", "units": "12, 14,13"}, services)
        assert services.units.reorder_units.await_args.args == (3, [12, 14, 13])

    async def test_plan_update_changes_goal_and_tags(self, services):
        services.plans.update_plan.return_value = _plan(3, "Glasgow Kiss")
        result = await handle_study("plan_update", {"plan": "3", "goal": "Song at 80%", "tags": "guitar, songs"}, services)
        plan_id, data = services.plans.update_plan.await_args.args
        assert plan_id == 3 and data.goal == "Song at 80%" and data.tags == ["guitar", "songs"] and data.title is None
        assert "Glasgow Kiss" in result["message"]

    async def test_plan_update_needs_a_change_and_a_known_plan(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("plan_update", {"plan": "3"}, services)
        assert exc.value.status_code == 400
        services.plans.update_plan.return_value = None
        with pytest.raises(HTTPException) as exc:
            await handle_study("plan_update", {"plan": "3", "title": "x"}, services)
        assert exc.value.status_code == 404

    async def test_unit_update_and_delete(self, services):
        services.units.update_unit.return_value = _unit(7)
        await handle_study("unit_update", {"unit": "7", "objective": "clean at 110"}, services)
        assert services.units.update_unit.await_args.args[1].objective == "clean at 110"
        services.units.delete_unit.return_value = False
        with pytest.raises(HTTPException) as exc:
            await handle_study("unit_delete", {"unit": "7"}, services)
        assert exc.value.status_code == 404

    async def test_item_add_with_a_path_unit(self, services):
        services.plans.get_plan.return_value = _plan(3, "Arpeggios")
        services.items.create_item.return_value = _item(6, "Sweep")
        await handle_study("item_add", {"plan": "3", "description": "Sweep", "unit": "8"}, services)
        assert services.items.create_item.await_args.args[1].unit_id == 8

    async def test_item_update_path_unit_none_makes_it_path_wide(self, services):
        services.items.update_item.return_value = _item(5, "Spider")
        await handle_study("item_update", {"item": "5", "unit": "none"}, services)
        data = services.items.update_item.await_args.args[1]
        assert data.unit_id is None and "unit_id" in data.model_fields_set


class TestTheory:
    async def test_preview_returns_a_tab(self, services):
        result = await handle_study("theory", {"spec": "kind: arpeggio; key: A; chord: min; strings: 3-1; position: 5"}, services)
        assert result["notes"] == 3 and "e|-" in result["message"] and result["alphatex"].startswith("\\title")

    async def test_bad_spec_is_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await handle_study("theory", {"spec": "kind: song"}, services)
        assert exc.value.status_code == 400 and "Bad theory spec" in exc.value.detail


class TestProgress:
    def _row(self):
        return StudyItemProgressRead(
            item_id=5, item_description="Spider", plan_id=1, plan_title="Speed", track_name="Guitar", sessions=4,
            minutes=60, first_at=datetime(2026, 12, 2, 9), last_at=datetime(2026, 12, 8, 9), first_value=92,
            last_value=104, target=120, target_unit="bpm",
        )

    async def test_since_defaults_to_the_last_review(self, services):
        services.tracks.get_review_notes.return_value = [
            type("Note", (), {"reviewed_at": datetime(2026, 12, 2, 20, tzinfo=timezone.utc)})()
        ]
        services.items.get_progress.return_value = [self._row()]
        result = await handle_study("progress", {"track": "Guitar"}, services)
        assert services.items.get_progress.await_args.args == (date(2026, 12, 2), 1)
        assert "#5 Spider: 4 sessions, 60 min, 92 → 104 (target 120 bpm)" in result["message"]

    async def test_explicit_since_and_bad_date(self, services):
        services.items.get_progress.return_value = []
        await handle_study("progress", {"track": "Guitar", "since": "2026-11-20"}, services)
        assert services.items.get_progress.await_args.args == (date(2026, 11, 20), 1)
        with pytest.raises(HTTPException) as exc:
            await handle_study("progress", {"track": "Guitar", "since": "last week"}, services)
        assert exc.value.status_code == 400
