"""Grouping of tasks by when they need doing: each task once, in the first group that fits."""
from datetime import date, datetime, timedelta, timezone

from app.features.organizer.tasks.recurrence import is_long_cycle, parse_byday
from app.features.organizer.tasks.schemas import BoardTaskRead, TaskBoardRead, TaskRead
from app.shared.utils.timezone import local_timezone

_PRIORITY_RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
_NEVER = datetime.min.replace(tzinfo=timezone.utc)


def _local_date(value: datetime) -> date:
    return (value.astimezone(local_timezone()) if value.tzinfo else value).date()


def _end_of_week(today: date) -> date:
    return today + timedelta(days=6 - today.weekday())


def _end_of_month(today: date) -> date:
    return (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _scheduled_day(byday: list[int], created: date, today: date) -> date:
    """The most recent scheduled weekday, or the next one when that day predates the task."""
    latest = next(d for offset in range(7) if (d := today - timedelta(days=offset)).weekday() in byday)
    if latest >= created:
        return latest
    return next(d for offset in range(1, 8) if (d := today + timedelta(days=offset)).weekday() in byday)


def _due(task: TaskRead, today: date) -> tuple[date | None, bool]:
    """The day an open task is due, and whether it is a scheduled weekday that was missed."""
    rule = task.recurrence_rule
    deadline = _local_date(task.deadline) if task.deadline else None
    if rule is None:
        return deadline, False
    if "FREQ=WEEKLY" in rule:
        byday = parse_byday(rule)
        if byday is None:
            return _end_of_week(today), False
        due = _scheduled_day(byday, _local_date(task.created_at), today)
        return due, due < today
    if "FREQ=MONTHLY" in rule or is_long_cycle(rule):
        return deadline or _end_of_month(today), False
    return today, False


def _group(task: TaskRead, due_on: date | None, today: date) -> str:
    if (due_on is not None and due_on <= today) or task.urgency == "URGENT" or task.status == "DOING":
        return "today"
    if due_on is not None:
        return "this_week" if due_on <= _end_of_week(today) else "upcoming"
    if task.available_from is not None and _local_date(task.available_from) > today:
        return "upcoming"
    return "no_date"


def _open_order(item: BoardTaskRead) -> tuple:
    return item.urgency != "URGENT", item.due_on or date.max, _PRIORITY_RANK[item.priority]


def build_board(
    tasks: list[TaskRead],
    last_done_on: dict[int, date],
    last_done_at: dict[int, datetime],
    today: date,
) -> TaskBoardRead:
    """Group open tasks and the ones done in their current cycle.

    `tasks` holds the open tasks and the one-offs completed today, with `is_done_in_cycle` set for
    recurring ones. `last_done_on` and `last_done_at` describe the completions of recurring tasks.
    """
    board = TaskBoardRead()
    done_at: dict[int, datetime] = {}
    for task in sorted(tasks, key=lambda t: t.id, reverse=True):
        last_on = last_done_on.get(task.id)
        due_on, missed = None, False
        if task.status == "DONE":
            last_on = _local_date(task.completed_at) if task.completed_at else last_on
            done_at[task.id] = task.completed_at or _NEVER
            group = "done"
        elif task.is_done_in_cycle:
            done_at[task.id] = last_done_at.get(task.id, _NEVER)
            group = "done"
            # A long cycle would otherwise sit in Done for months.
            if task.deadline and is_long_cycle(task.recurrence_rule) and last_on < today:
                due_on, group = _local_date(task.deadline), "upcoming"
        else:
            due_on, missed = _due(task, today)
            group = _group(task, due_on, today)
        item = BoardTaskRead(**task.model_dump(), due_on=due_on, missed=missed, last_done_on=last_on)
        getattr(board, group).append(item)
    for group in (board.today, board.this_week, board.upcoming, board.no_date):
        group.sort(key=_open_order)
    board.done.sort(key=lambda t: (t.last_done_on or date.min, done_at[t.id]), reverse=True)
    return board
