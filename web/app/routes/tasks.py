import json
from datetime import date, datetime

import httpx
from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, Response
from typing import Annotated, Optional

import app.client as api
from app.templates_config import templates
from app.shared.task_board import board_groups, open_tags
from app.shared.timezone import local_today

router = APIRouter(prefix="/tasks")

_PAGE_SIZE = 50


async def _board_context() -> dict:
    today = local_today()
    try:
        board = await api.get("/organizer/tasks/board")
    except httpx.HTTPStatusError as e:
        return {"groups": [], "open_tags": [], "api_error": f"API error {e.response.status_code}: {e.response.text[:200]}"}
    except httpx.HTTPError as e:
        return {"groups": [], "open_tags": [], "api_error": f"Cannot reach backend: {e}"}
    return {"groups": board_groups(board, today), "open_tags": open_tags(board), "api_error": None}


async def _list_response(request: Request, toast: dict | None = None, headers: dict | None = None) -> HTMLResponse:
    """The whole grouped list: an action can move a task to another group and change the counts."""
    headers = dict(headers or {})
    if toast:
        headers["HX-Trigger"] = json.dumps({"task-toast": toast})
    return templates.TemplateResponse(request, "_tasks_list.html", await _board_context(), headers=headers)


@router.get("/", response_class=HTMLResponse)
async def tasks_page(request: Request):
    try:
        known_tags = await api.get("/organizer/tasks/tags")
    except httpx.HTTPError:
        known_tags = []

    return templates.TemplateResponse(request, "tasks.html", {
        **await _board_context(),
        "known_tags": known_tags,
        "today": local_today().isoformat(),
    })


@router.get("/list", response_class=HTMLResponse)
async def tasks_list_fragment(request: Request):
    return await _list_response(request)


@router.get("/completed", response_class=HTMLResponse)
async def completed_tasks_page(request: Request, offset: int = Query(0, ge=0)):
    api_error = None
    try:
        tasks = await api.get("/organizer/tasks/completed", params={"limit": _PAGE_SIZE + 1, "offset": offset})
    except httpx.HTTPError:
        tasks, api_error = [], "Could not load the completed tasks."
    return templates.TemplateResponse(request, "tasks_completed.html", {
        "tasks": tasks[:_PAGE_SIZE],
        "api_error": api_error,
        "offset": offset,
        "page_size": _PAGE_SIZE,
        "has_prev": offset > 0,
        "has_next": len(tasks) > _PAGE_SIZE,
    })


def _planning_payload(estimate_minutes: str, context: str, available_from: str) -> dict:
    """Alfred-only planning fields from the task form; empty values mean unset (null)."""
    minutes = estimate_minutes.strip()
    if minutes and (not minutes.isdigit() or int(minutes) < 1):
        raise ValueError("Estimate must be a whole number of minutes.")
    return {
        "estimate_minutes": int(minutes) if minutes else None,
        "context": context or None,
        "available_from": available_from or None,
    }


@router.post("/", response_class=HTMLResponse)
async def create_task(
    request: Request,
    title: Annotated[str, Form()],
    priority: Annotated[str, Form()] = "LOW",
    urgency: Annotated[str, Form()] = "NORMAL",
    deadline: Annotated[Optional[str], Form()] = None,
    tags: Annotated[str, Form()] = "",
    recurrence_rule: Annotated[Optional[str], Form()] = None,
    estimate_minutes: Annotated[str, Form()] = "",
    context: Annotated[str, Form()] = "",
    available_from: Annotated[str, Form()] = "",
):
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    payload: dict = {"title": title, "priority": priority, "urgency": urgency, "tags": tag_list}
    if deadline:
        payload["deadline"] = deadline
    if recurrence_rule:
        payload["recurrence_rule"] = recurrence_rule
    try:
        payload.update({k: v for k, v in _planning_payload(estimate_minutes, context, available_from).items() if v is not None})
    except ValueError as exc:
        return Response(str(exc), status_code=422, media_type="text/plain")
    try:
        await api.post("/organizer/tasks", json=payload)
    except httpx.HTTPStatusError as exc:
        detail = "Failed to save task."
        try:
            detail = exc.response.json().get("detail", detail)
        except Exception:
            pass
        return Response(detail, status_code=422, media_type="text/plain")
    except httpx.HTTPError:
        return Response("Failed to save task.", status_code=422, media_type="text/plain")

    return await _list_response(request)


@router.post("/reset-urgency", response_class=HTMLResponse)
async def reset_urgency(request: Request):
    try:
        result = await api.post("/core/urgency-reset")
    except httpx.HTTPError:
        return Response("Failed to reset urgency.", status_code=422, media_type="text/plain")

    summary = (
        f"Reset {result['tasks_urgency_reset']} urgent task(s), "
        f"moved {result['tasks_deadline_moved']} deadline(s), "
        f"snoozed {result['tasks_snoozed']} undated task(s) for {result['days']} days."
    )
    return await _list_response(request, headers={"X-Urgency-Reset-Summary": summary})


@router.patch("/{task_id}", response_class=HTMLResponse)
async def update_task(
    task_id: int,
    request: Request,
    title: Annotated[str, Form()],
    priority: Annotated[str, Form()] = "LOW",
    urgency: Annotated[str, Form()] = "NORMAL",
    deadline: Annotated[Optional[str], Form()] = None,
    tags: Annotated[str, Form()] = "",
    recurrence_rule: Annotated[Optional[str], Form()] = None,
    estimate_minutes: Annotated[str, Form()] = "",
    context: Annotated[str, Form()] = "",
    available_from: Annotated[str, Form()] = "",
):
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    payload: dict = {
        "title": title,
        "priority": priority,
        "urgency": urgency,
        "tags": tag_list,
        "deadline": deadline or None,
        "recurrence_rule": recurrence_rule or None,
    }
    try:
        payload.update(_planning_payload(estimate_minutes, context, available_from))
    except ValueError as exc:
        return Response(str(exc), status_code=422, media_type="text/plain")
    try:
        await api.patch(f"/organizer/tasks/{task_id}", json=payload)
    except httpx.HTTPStatusError as exc:
        detail = "Failed to update task."
        try:
            detail = exc.response.json().get("detail", detail)
        except Exception:
            pass
        return Response(detail, status_code=422, media_type="text/plain")
    except httpx.HTTPError:
        return Response("Failed to update task.", status_code=422, media_type="text/plain")

    return await _list_response(request)


@router.post("/{task_id}/done", response_class=HTMLResponse)
async def mark_task_done(
    task_id: int, request: Request, occurrence_date: date | None = None, backdate: bool = False
):
    suffix = f"?occurrence_date={occurrence_date.isoformat()}" if occurrence_date else ""
    if occurrence_date and backdate:
        suffix += "&backdate=true"
    try:
        await api.post(f"/organizer/tasks/{task_id}/complete{suffix}")
    except httpx.HTTPError:
        return HTMLResponse("Could not save completion.", status_code=502)
    # Only a tick for today offers Undo: undo removes the latest completion, which a backdated one may not be.
    return await _list_response(request, toast=None if occurrence_date else {"message": "Done", "undo": task_id})


@router.post("/{task_id}/skip", response_class=HTMLResponse)
async def skip_task(task_id: int, request: Request):
    try:
        task = await api.post(f"/organizer/tasks/{task_id}/skip")
    except httpx.HTTPError:
        return HTMLResponse("Could not skip task.", status_code=502)
    message = "Skipped" if task.get("recurrence_rule") else "Marked won't do"
    return await _list_response(request, toast={"message": message, "undo": task_id})


@router.post("/{task_id}/undo", response_class=HTMLResponse)
async def undo_task_done(task_id: int, request: Request):
    try:
        task = await api.get(f"/organizer/tasks/{task_id}")
        if task.get("recurrence_rule"):
            # The API lists completions newest first.
            completions = await api.get(f"/organizer/tasks/{task_id}/completions")
            if not completions:
                return HTMLResponse("Nothing to undo.", status_code=409)
            await api.delete(f"/organizer/tasks/{task_id}/completions/{completions[0]['id']}")
        elif task.get("status") in ("DONE", "CANCELLED"):
            await api.patch(f"/organizer/tasks/{task_id}", json={"status": "TODO"})
        else:
            return HTMLResponse("Nothing to undo.", status_code=409)
    except httpx.HTTPError:
        return HTMLResponse("Could not undo completion.", status_code=502)
    return await _list_response(request)


@router.post("/{task_id}/end", response_class=HTMLResponse)
async def end_recurring_task(task_id: int, request: Request):
    try:
        await api.post(f"/organizer/tasks/{task_id}/cancel")
    except httpx.HTTPError:
        return HTMLResponse("Could not end task.", status_code=502)
    return await _list_response(request)


@router.patch("/{task_id}/doing", response_class=HTMLResponse)
async def mark_task_doing(task_id: int, request: Request):
    try:
        await api.patch(f"/organizer/tasks/{task_id}", json={"status": "DOING"})
    except httpx.HTTPError:
        return HTMLResponse("Could not update task.", status_code=502)
    return await _list_response(request)


@router.post("/{task_id}/snooze", response_class=HTMLResponse)
async def snooze_task(task_id: int, request: Request):
    try:
        await api.post(f"/organizer/tasks/{task_id}/snooze")
    except httpx.HTTPError:
        return Response("Failed to snooze task.", status_code=422, media_type="text/plain")
    return await _list_response(request, toast={"message": "Snoozed"})


@router.delete("/{task_id}", response_class=HTMLResponse)
async def delete_task(task_id: int, request: Request):
    try:
        await api.delete(f"/organizer/tasks/{task_id}")
    except httpx.HTTPError:
        return HTMLResponse("Could not delete task.", status_code=502)
    return await _list_response(request)


async def _render_history(
    request: Request, task_id: int, editing_id: int | None = None, error: str | None = None, changed: bool = False
) -> HTMLResponse:
    try:
        task = await api.get(f"/organizer/tasks/{task_id}")
        raw_completions = await api.get(f"/organizer/tasks/{task_id}/completions")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-sm text-gray-400 p-4">Could not load history.</p>')

    completions = [
        {
            "id": c["id"],
            "date": c["occurrence_date"],
            "day": date.fromisoformat(c["occurrence_date"]).strftime("%a"),
            "completed_on": datetime.fromisoformat(c["completed_at"]).astimezone().date().isoformat(),
            "skipped": c.get("status") == "SKIPPED",
        }
        for c in raw_completions
    ]
    headers = {"HX-Trigger": "tasks-changed"} if changed else None
    return templates.TemplateResponse(request, "_task_history.html", {
        "task": task,
        "completions": completions,
        "editing_id": editing_id,
        "error": error,
        "today": local_today().isoformat(),
    }, headers=headers)


@router.get("/{task_id}/history", response_class=HTMLResponse)
async def task_history(task_id: int, request: Request):
    return await _render_history(request, task_id)


@router.get("/{task_id}/completions/{completion_id}/edit", response_class=HTMLResponse)
async def edit_task_completion(task_id: int, completion_id: int, request: Request):
    return await _render_history(request, task_id, editing_id=completion_id)


@router.patch("/{task_id}/completions/{completion_id}", response_class=HTMLResponse)
async def update_task_completion(
    task_id: int,
    completion_id: int,
    request: Request,
    occurrence_date: Annotated[date, Form()],
    completed_on: Annotated[date, Form()],
):
    payload = {"occurrence_date": occurrence_date.isoformat(), "completed_on": completed_on.isoformat()}
    try:
        await api.patch(f"/organizer/tasks/{task_id}/completions/{completion_id}", json=payload)
    except httpx.HTTPStatusError as exc:
        # Re-render the row in edit mode with the backend's reason (future date, duplicate day).
        detail = exc.response.json().get("detail", "Could not save changes.")
        return await _render_history(request, task_id, editing_id=completion_id, error=str(detail))
    except httpx.HTTPError:
        return await _render_history(request, task_id, editing_id=completion_id, error="Could not save changes.")
    return await _render_history(request, task_id, changed=True)


@router.post("/{task_id}/completions/{completion_id}/status", response_class=HTMLResponse)
async def set_task_completion_status(
    task_id: int, completion_id: int, request: Request, status: Annotated[str, Form()]
):
    try:
        await api.patch(f"/organizer/tasks/{task_id}/completions/{completion_id}", json={"status": status})
    except httpx.HTTPError:
        return await _render_history(request, task_id, error="Could not save changes.")
    return await _render_history(request, task_id, changed=True)


@router.delete("/{task_id}/completions/{completion_id}", response_class=HTMLResponse)
async def delete_task_completion(task_id: int, completion_id: int, request: Request):
    try:
        await api.delete(f"/organizer/tasks/{task_id}/completions/{completion_id}")
    except httpx.HTTPError:
        return await _render_history(request, task_id, error="Could not remove the completion.")
    return await _render_history(request, task_id, changed=True)
