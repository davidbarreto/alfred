import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import build_model, parse_tags
from app.features.music.theory.generator import render as render_theory
from app.features.music.theory.notes import TheorySpecError
from app.features.study.items.service import InvalidItemActionError, StudyItemService, UnitNotInPlanError
from app.features.study.logs.schemas import StudyLogCreate
from app.features.study.plans.repository import PlanHasLogsError
from app.features.study.plans.schemas import (
    StudyPlanCreate,
    StudyPlanItemCreate,
    StudyPlanItemRead,
    StudyPlanItemUpdate,
    StudyPlanRead,
    StudyPlanUpdate,
)
from app.features.study.plans.service import InvalidPlanTransitionError, StudyPlanService
from app.features.study.today.schemas import StudyBudgetRead, StudyTodayRead
from app.features.study.today.service import StudyTodayService
from app.features.study.tracks.schemas import (
    StudyTrackCreate,
    StudyTrackRead,
    StudyTrackSkillWrite,
    StudyTrackUpdate,
)
from app.features.study.tracks.service import StudyTrackService, TrackNameTakenError
from app.shared.utils.timezone import local_today
from app.features.study.units.schemas import (
    StudyPathCreate,
    StudyUnitCreate,
    StudyUnitUpdate,
    StudyUnitWithItemsRead,
)
from app.features.study.units.service import InvalidUnitActionError, StudyUnitService

logger = logging.getLogger(__name__)

_PENDING_ITEMS_SHOWN = 5
_PROGRESS_DEFAULT_DAYS = 14
_RATINGS = {"again": 1, "hard": 2, "good": 3, "easy": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_PLAN_ACTIONS = ("activate", "complete", "abandon")
_PATH_COMMANDS = (
    "progress", "theory", "track_add", "path_add", "units", "unit_add", "unit_update", "unit_reached", "unit_reorder", "unit_delete",
)


@dataclass(frozen=True)
class StudyServices:
    plans: StudyPlanService
    items: StudyItemService
    today: StudyTodayService
    tracks: StudyTrackService
    units: StudyUnitService


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _text(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _int(arguments: dict[str, Any], key: str) -> int | None:
    value = _text(arguments, key)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise _bad_request(f"{key} must be a whole number") from exc


def _decimal(arguments: dict[str, Any], key: str) -> Decimal | None:
    value = _text(arguments, key)
    if value is None:
        return None
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise _bad_request(f"{key} must be a number") from exc


def _json_object(arguments: dict[str, Any], key: str, example: str) -> dict[str, Any]:
    """A JSON-object argument (MCP params are strings)."""
    raw = arguments.get(key)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise _bad_request(f"{key} must be valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from exc
    if not isinstance(raw, dict):
        raise _bad_request(f"{key} must be a JSON object like {example}")
    return raw


def _rating(arguments: dict[str, Any]) -> int | None:
    value = _text(arguments, "rating")
    if value is None:
        return None
    rating = _RATINGS.get(value.lower())
    if rating is None:
        raise _bad_request("rating must be again, hard, good or easy (or 1-4)")
    return rating


# ---- formatting -------------------------------------------------------------

def _plan_summary(plan: StudyPlanRead) -> dict[str, Any]:
    pending = [item.description for item in plan.items if not item.done]
    return {
        "id": plan.id,
        "title": plan.title,
        "goal": plan.goal,
        "priority": plan.priority,
        "done": len(plan.items) - len(pending),
        "total": len(plan.items),
        "pending_items": pending[:_PENDING_ITEMS_SHOWN],
    }


def _format_overview(active: list[StudyPlanRead], backlog: list[StudyPlanRead]) -> str:
    if not active and not backlog:
        return "No study plans yet."
    lines = [f"Active study plans ({len(active)}):"]
    for plan in active:
        done = sum(1 for item in plan.items if item.done)
        lines.append(f"- #{plan.id} {plan.title} ({done}/{len(plan.items)} done)")
    if backlog:
        lines.append(f"Backlog ({len(backlog)}):")
        lines.extend(f"- #{plan.id} {plan.title} [{plan.priority}]" for plan in backlog)
    return "\n".join(lines)


def _item_line(item: StudyPlanItemRead) -> str:
    cadence = f", {item.cadence_rule}" if item.cadence_rule else ""
    return f"#{item.id} {item.description} ({item.kind}, {item.minutes} min{cadence})"


def _format_today(today: StudyTodayRead) -> str:
    lines = []
    if today.mode == "none":
        lines.append(f"No practice today: {today.reason}.")
    elif not today.items:
        lines.append("Nothing due to practise today.")
    else:
        header = f"Practice today (~{today.minutes} min)"
        lines.append(f"{header}: {today.reason}" if today.reason else f"{header}:")
        lines.extend(f"- #{i.item_id} {i.description} ({i.minutes} min, {i.track_name})" for i in today.items)
    if today.review_due:
        lines.append("Review due: " + ", ".join(today.review_due))
    if today.idle_tracks:
        lines.append("Nothing logged this week: " + ", ".join(today.idle_tracks))
    return "\n".join(lines)


def _format_budget(budget: StudyBudgetRead) -> str:
    lines = [f"Week of {budget.week_start}: {budget.logged}/{budget.weekly_minutes} min logged, "
             f"{budget.committed} min committed"]
    for track in budget.tracks:
        flag = " (paused)" if track.paused else ""
        lines.append(f"- {track.name}{flag}: {track.logged}/{track.share} min logged, {track.committed} committed")
    return "\n".join(lines)


_UNIT_MARK = {"current": "▶", "done": "✓", "locked": "·"}


def _format_units(units: list[StudyUnitWithItemsRead]) -> str:
    if not units:
        return "This plan has no units."
    lines = []
    for unit in units:
        lines.append(f"{_UNIT_MARK[unit.status]} unit #{unit.id} [{unit.position}] {unit.title} ({unit.status}): {unit.objective}")
        lines.extend(f"    {_item_line(item)}" for item in unit.items)
    return "\n".join(lines)


def _track_summary(track: StudyTrackRead, skills: list, review_due: bool) -> dict[str, Any]:
    return {
        "id": track.id, "name": track.name, "active": track.is_active, "weekly_minutes": track.weekly_minutes,
        "review_every_days": track.review_every_days, "level_scale": track.level_scale,
        "paused_until": track.paused_until.isoformat() if track.paused_until else None, "review_due": review_due,
        "skills": [{"name": s.name, "level": s.level, "note": s.note} for s in skills],
    }


# ---- resolving references ---------------------------------------------------

async def _item(arguments: dict[str, Any], services: StudyServices) -> StudyPlanItemRead:
    """The item a command names: an id, or a fragment of its description (it must match exactly one open item)."""
    ref = _text(arguments, "item")
    if ref is None:
        raise _bad_request("item is required (an id or part of its description)")
    if ref.isdigit():
        item = await services.items.get_item(int(ref))
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Study item {ref} not found")
        return item
    matches = await services.items.find_open_items(ref)
    if not matches:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No open study item matches {ref!r}")
    exact = [m for m in matches if m.description.lower() == ref.lower()]
    if len(exact) == 1:
        return exact[0]
    if len(matches) > 1:
        raise _conflict("Several items match: " + "; ".join(f"#{m.id} {m.description}" for m in matches))
    return matches[0]


async def _track(arguments: dict[str, Any], services: StudyServices) -> StudyTrackRead:
    ref = _text(arguments, "track")
    if ref is None:
        raise _bad_request("track is required (an id or a name)")
    tracks = await services.tracks.get_tracks()
    if ref.isdigit():
        matches = [t for t in tracks if t.id == int(ref)]
    else:
        matches = [t for t in tracks if t.name.lower() == ref.lower()]
    if not matches:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Study track {ref!r} not found")
    return matches[0]


def _item_fields(arguments: dict[str, Any]) -> dict[str, Any]:
    """Item fields shared by item_add and item_update; only the ones given."""
    fields: dict[str, Any] = {}
    for key in ("description", "url", "material", "role", "objective", "target_unit", "comparator", "reason"):
        if (value := _text(arguments, key)) is not None:
            fields[key] = value
    if (unit := _text(arguments, "unit")) is not None:
        fields["unit_id"] = None if unit.lower() == "none" else _int(arguments, "unit")
    if (minutes := _int(arguments, "minutes")) is not None:
        fields["minutes"] = minutes
    if (cadence := _text(arguments, "cadence")) is not None:
        fields["cadence_rule"] = cadence
    if (target := _decimal(arguments, "target")) is not None:
        fields["target"] = target
    return fields


# ---- handler ----------------------------------------------------------------

async def handle_study(
    command: str, arguments: dict[str, Any], services: StudyServices, source: str | None = None
) -> Any:
    logger.debug("handle_study: command=%s args_keys=%s", command, list(arguments.keys()))
    try:
        return await _dispatch(command, arguments, services, "mcp" if source == "mcp" else "telegram")
    except (
        InvalidItemActionError, InvalidPlanTransitionError, PlanHasLogsError,
        InvalidUnitActionError, TrackNameTakenError,
    ) as exc:
        raise _conflict(getattr(exc, "note", None) or str(exc)) from exc
    except UnitNotInPlanError as exc:
        raise _bad_request(str(exc)) from exc


async def _dispatch(command: str, arguments: dict[str, Any], services: StudyServices, log_source: str) -> Any:
    if command == "plans":
        overview = await services.plans.get_overview()
        return {
            "active": [_plan_summary(plan) for plan in overview.active],
            "backlog": [_plan_summary(plan) for plan in overview.backlog],
            "message": _format_overview(overview.active, overview.backlog),
        }

    if command == "today":
        today = await services.today.get_today()
        return {**today.model_dump(mode="json"), "message": _format_today(today)}

    if command == "budget":
        budget = await services.today.get_budget()
        return {**budget.model_dump(mode="json"), "message": _format_budget(budget)}

    if command == "log":
        item = await _item(arguments, services)
        done_at = None
        if (raw := _text(arguments, "done_at")) is not None:
            try:
                done_at = datetime.fromisoformat(raw)
            except ValueError as exc:
                raise _bad_request("done_at must be an ISO date/time, e.g. 2026-12-09T18:30") from exc
        data = build_model(
            StudyLogCreate, done_at=done_at, minutes=_int(arguments, "minutes"), value=_decimal(arguments, "value"),
            rating=_rating(arguments), note=_text(arguments, "note"),
        )
        log = await services.items.log_item(item.id, data, log_source)
        return {"id": log.id, "item_id": item.id, "message": f"Logged: {item.description}"}

    if command == "skip":
        item = await _item(arguments, services)
        await services.items.skip_item(item.id)
        return {"item_id": item.id, "message": f"Skipped until tomorrow: {item.description}"}

    if command == "item_add":
        plan_id = _int(arguments, "plan")
        if plan_id is None or await services.plans.get_plan(plan_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study plan not found: give its id")
        fields = _item_fields({**arguments, "description": arguments.get("description")})
        if (kind := _text(arguments, "kind")) is not None:
            fields["kind"] = kind
        data = build_model(StudyPlanItemCreate, **fields)
        item = await services.items.create_item(plan_id, data)
        return {"id": item.id, "message": f"Added {_item_line(item)} to plan #{plan_id}"}

    if command == "item_update":
        item = await _item(arguments, services)
        fields = _item_fields(arguments)
        if not fields:
            raise _bad_request("Nothing to change: give at least one field")
        updated = await services.items.update_item(item.id, build_model(StudyPlanItemUpdate, **fields))
        return {"id": item.id, "message": f"Updated {_item_line(updated)}"}

    if command == "item_reached":
        item = await _item(arguments, services)
        updated = await services.items.mark_objective_reached(item.id)
        return {"id": item.id, "message": f"Objective reached, now in maintenance: {updated.description}"}

    if command == "item_retire":
        item = await _item(arguments, services)
        await services.items.retire_item(item.id)
        return {"id": item.id, "message": f"Retired: {item.description}"}

    if command == "plan_add":
        title = _text(arguments, "title")
        track = await _track(arguments, services)
        goal = _text(arguments, "goal")
        if title is None or goal is None:
            raise _bad_request("title and --goal are required")
        data = build_model(
            StudyPlanCreate, track_id=track.id, title=title, goal=goal,
            priority=_text(arguments, "priority") or "medium", tags=parse_tags(_text(arguments, "tags")),
        )
        plan = await services.plans.create_plan(data)
        note = f" Waiting in the backlog ({plan.fit_note}): start it whenever you like." if plan.status == "backlog" and plan.fit_note else ""
        return {"id": plan.id, "status": plan.status, "message": f"Plan #{plan.id} {plan.title} is {plan.status}.{note}"}

    if command == "plan_update":
        plan_id = _plan_id(arguments)
        fields = {key: value for key in ("title", "goal", "priority") if (value := _text(arguments, key)) is not None}
        if (tags := _text(arguments, "tags")) is not None:
            fields["tags"] = parse_tags(tags)
        if not fields:
            raise _bad_request("Nothing to change: give --title, --goal, --priority or --tags")
        plan = await services.plans.update_plan(plan_id, build_model(StudyPlanUpdate, **fields))
        if plan is None:
            raise _plan_not_found(plan_id)
        return {"id": plan.id, "message": f"Updated plan #{plan.id} {plan.title}"}

    if command == "plan_action":
        plan_id = _int(arguments, "plan")
        action = (_text(arguments, "verb") or "").lower()
        if plan_id is None or action not in _PLAN_ACTIONS:
            raise _bad_request(f"give a plan id and an action: {', '.join(_PLAN_ACTIONS)}")
        plan = await getattr(services.plans, f"{action}_plan")(plan_id)
        if plan is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study plan not found")
        note = f" Note: {plan.fit_note}." if plan.fit_note else ""
        return {"id": plan.id, "status": plan.status, "message": f"Plan #{plan.id} {plan.title} is now {plan.status}.{note}"}

    if command == "tracks":
        due = set(await services.tracks.get_review_due())
        tracks = await services.tracks.get_tracks()
        summaries = [
            _track_summary(t, await services.tracks.get_skills(t.id), t.name in due) for t in tracks
        ]
        lines = [
            f"- #{s['id']} {s['name']}: " + (f"{s['weekly_minutes']} min/week" if s["weekly_minutes"] else "even share")
            + (", review due" if s["review_due"] else "")
            + (f", paused until {s['paused_until']}" if s["paused_until"] else "")
            for s in summaries
        ]
        return {"tracks": summaries, "message": "\n".join(lines) or "No study tracks."}

    if command == "track_update":
        track = await _track(arguments, services)
        changes: dict[str, Any] = {}
        if (value := _text(arguments, "minutes")) is not None:
            changes["weekly_minutes"] = None if value.lower() == "none" else _int(arguments, "minutes")
        if (value := _text(arguments, "pause_until")) is not None:
            try:
                changes["paused_until"] = None if value.lower() == "none" else date.fromisoformat(value)
            except ValueError as exc:
                raise _bad_request("pause_until must be YYYY-MM-DD or none") from exc
        if (review_days := _int(arguments, "review_days")) is not None:
            changes["review_every_days"] = review_days
        if (scale := _text(arguments, "scale")) is not None:
            changes["level_scale"] = scale
        if not changes:
            raise _bad_request("Nothing to change: give --minutes, --pause-until, --review-days or --scale")
        updated = await services.tracks.update_track(track.id, build_model(StudyTrackUpdate, **changes))
        return {"id": updated.id, "message": f"Updated track {updated.name}"}

    if command == "skill_set":
        track = await _track(arguments, services)
        data = build_model(
            StudyTrackSkillWrite, name=_text(arguments, "skill") or "", level=_text(arguments, "level") or "",
            note=_text(arguments, "note"),
        )
        skill = await services.tracks.set_skill(track.id, data)
        return {"id": skill.id, "message": f"{track.name}: {skill.name} is level {skill.level}"}

    if command == "review_add":
        track = await _track(arguments, services)
        note = _text(arguments, "note")
        if note is None:
            raise _bad_request("note is required: what the review decided and why")
        await services.tracks.add_review_note(track.id, note)
        return {"track_id": track.id, "message": f"Review noted for {track.name}"}

    if command == "reviews":
        track = await _track(arguments, services)
        notes = await services.tracks.get_review_notes(track.id)
        return {
            "reviews": [n.model_dump(mode="json") for n in notes],
            "message": "\n".join(f"- {n.reviewed_at:%Y-%m-%d}: {n.note}" for n in notes) or "No reviews yet.",
        }

    if command in _PATH_COMMANDS:
        return await _dispatch_paths(command, arguments, services)

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown study command: {command}")


def _unit_id(arguments: dict[str, Any]) -> int:
    unit_id = _int(arguments, "unit")
    if unit_id is None:
        raise _bad_request("unit is required (its id)")
    return unit_id


def _plan_id(arguments: dict[str, Any]) -> int:
    plan_id = _int(arguments, "plan")
    if plan_id is None:
        raise _bad_request("plan is required (its id)")
    return plan_id


def _unit_not_found(unit_id: int) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Study unit {unit_id} not found")


def _plan_not_found(plan_id: int) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Study plan {plan_id} not found")


async def _dispatch_paths(command: str, arguments: dict[str, Any], services: StudyServices) -> Any:
    """Track and path writes used by the advisor skills, the progress read and the theory preview."""
    if command == "progress":
        track = await _track(arguments, services)
        if (raw := _text(arguments, "since")) is not None:
            try:
                since = date.fromisoformat(raw)
            except ValueError as exc:
                raise _bad_request("since must be YYYY-MM-DD") from exc
        else:
            notes = await services.tracks.get_review_notes(track.id, 1)
            since = notes[0].reviewed_at.date() if notes else local_today() - timedelta(days=_PROGRESS_DEFAULT_DAYS)
        rows = await services.items.get_progress(since, track.id)
        lines = [f"{track.name} since {since}: {len(rows)} item(s) practised"]
        for r in rows:
            values = f", {r.first_value:g} → {r.last_value:g}" if r.first_value is not None else ""
            target = f" (target {r.target:g}{' ' + r.target_unit if r.target_unit else ''})" if r.target is not None else ""
            lines.append(f"- #{r.item_id} {r.item_description}: {r.sessions} sessions, {r.minutes} min{values}{target}")
        return {"since": since.isoformat(), "items": [r.model_dump(mode="json") for r in rows], "message": "\n".join(lines)}

    if command == "theory":
        spec = _text(arguments, "spec")
        if spec is None:
            raise _bad_request("spec is required: key: value lines, e.g. kind: scale / key: A / scale: dorian ...")
        try:
            rendered = render_theory(spec.replace("\\n", "\n"))
        except TheorySpecError as exc:
            raise _bad_request(f"Bad theory spec: {exc}") from exc
        return {
            "bars": rendered.bars, "notes": len(rendered.notes), "alphatex": rendered.alphatex,
            "message": f"{rendered.bars} bars, {len(rendered.notes)} notes\n{rendered.text_tab}",
        }

    if command == "track_add":
        data = build_model(
            StudyTrackCreate, name=_text(arguments, "name") or "", description=_text(arguments, "description"),
            weekly_minutes=_int(arguments, "minutes"), review_every_days=_int(arguments, "review_days") or 7,
            level_scale=_text(arguments, "scale"),
        )
        track = await services.tracks.create_track(data)
        return {"id": track.id, "message": f"Track #{track.id} {track.name} created"}

    if command == "path_add":
        payload = _json_object(arguments, "path", '{"track": "Guitar", "title": ..., "goal": ..., "units": [...]}')
        track = await _track({"track": payload.pop("track", None)}, services)
        plan = await services.plans.create_path(build_model(StudyPathCreate, track_id=track.id, **payload))
        note = f" Waiting in the backlog ({plan.fit_note}): start it whenever you like." if plan.status == "backlog" and plan.fit_note else ""
        return {
            "id": plan.id, "status": plan.status, "units": [u.id for u in plan.units],
            "message": f"Path #{plan.id} {plan.title} ({len(plan.units)} units) is {plan.status}.{note}",
        }

    if command == "units":
        plan_id = _plan_id(arguments)
        units = await services.units.get_units(plan_id)
        if units is None:
            raise _plan_not_found(plan_id)
        return {"units": [u.model_dump(mode="json") for u in units], "message": _format_units(units)}

    if command == "unit_add":
        plan_id = _plan_id(arguments)
        payload = _json_object(arguments, "unit", '{"title": ..., "objective": ..., "items": [...]}')
        units = await services.units.add_unit(plan_id, build_model(StudyUnitCreate, **payload))
        if units is None:
            raise _plan_not_found(plan_id)
        return {"units": [u.model_dump(mode="json") for u in units], "message": _format_units(units)}

    if command == "unit_update":
        unit_id = _unit_id(arguments)
        fields = {key: value for key in ("title", "concept", "material", "objective")
                  if (value := _text(arguments, key)) is not None}
        if not fields:
            raise _bad_request("Nothing to change: give --title, --concept, --material or --objective")
        unit = await services.units.update_unit(unit_id, build_model(StudyUnitUpdate, **fields))
        if unit is None:
            raise _unit_not_found(unit_id)
        return {"id": unit.id, "message": f"Updated unit #{unit.id} {unit.title}"}

    if command == "unit_reached":
        unit_id = _unit_id(arguments)
        plan = await services.units.reach_unit(unit_id)
        if plan is None:
            raise _unit_not_found(unit_id)
        current = next((u for u in plan.units if u.status == "current"), None)
        message = f"Unit #{unit_id} done. " + (
            f"Now on unit #{current.id} {current.title}." if current
            else "That was the last unit: the goal looks reached, complete the plan?"
        )
        return {"plan_id": plan.id, "current_unit": current.id if current else None,
                "completion_suggested": plan.completion_suggested, "message": message}

    if command == "unit_reorder":
        plan_id = _plan_id(arguments)
        raw = _text(arguments, "units") or ""
        try:
            unit_ids = [int(part) for part in raw.replace(" ", ",").split(",") if part]
        except ValueError as exc:
            raise _bad_request("units must be unit ids separated by commas, e.g. 12,14,13") from exc
        if not unit_ids:
            raise _bad_request("units is required: every locked unit id in the new order")
        units = await services.units.reorder_units(plan_id, unit_ids)
        if units is None:
            raise _plan_not_found(plan_id)
        return {"units": [u.model_dump(mode="json") for u in units], "message": _format_units(units)}

    # unit_delete
    unit_id = _unit_id(arguments)
    if not await services.units.delete_unit(unit_id):
        raise _unit_not_found(unit_id)
    return {"id": unit_id, "message": f"Deleted unit #{unit_id}"}
