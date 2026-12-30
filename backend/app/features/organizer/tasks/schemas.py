from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional, List
from pydantic import BaseModel, Field, field_serializer, field_validator, model_validator
from pydantic_core import PydanticCustomError
from typing import Literal, TypeAlias
from fastapi import Query

from app.shared.utils.timezone import local_timezone

TaskStatus: TypeAlias = Literal["TODO", "DOING", "DONE", "CANCELLED"]
# How one cycle of a recurring task was closed.
CompletionStatus: TypeAlias = Literal["DONE", "SKIPPED"]
TaskPriority: TypeAlias = Literal["LOW", "MEDIUM", "HIGH"]
TaskUrgency: TypeAlias = Literal["NORMAL", "URGENT"]

# Where a task can be done; used for planning only. Defined once: the Literal, the DB CHECK
# constraint and the MCP tool descriptions are all derived from this tuple.
TASK_CONTEXTS = ("computer", "phone", "home", "out", "anywhere")
TaskContext: TypeAlias = Literal["computer", "phone", "home", "out", "anywhere"]

# Types for Filter
# "ACTIVE" excludes terminal states (DONE, CANCELLED) — used to hide finished tasks by default
TaskStatusFilter: TypeAlias = Literal["TODO", "DOING", "DONE", "CANCELLED", "ALL", "ACTIVE"]
TaskPriorityFilter: TypeAlias = Literal["LOW", "MEDIUM", "HIGH", "ALL"]
TaskUrgencyFilter: TypeAlias = Literal["NORMAL", "URGENT", "ALL"]

class TaskBase(BaseModel):
    title: str
    status: TaskStatus = "TODO"
    priority: TaskPriority = "LOW"
    urgency: TaskUrgency = "NORMAL"
    deadline: datetime | None = None
    tags: list[str] = []
    recurrence_rule: str | None = None
    estimate_minutes: int | None = Field(default=None, gt=0)
    context: TaskContext | None = None
    available_from: datetime | None = None

class TaskCreate(TaskBase):
    pass

class TaskUpdate(BaseModel):
    title: str | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    urgency: TaskUrgency | None = None
    deadline: datetime | None = None
    tags: list[str] | None = None
    recurrence_rule: str | None = None
    estimate_minutes: int | None = Field(default=None, gt=0)
    context: TaskContext | None = None
    available_from: datetime | None = None

class TaskRead(TaskBase):
    id: int
    created_at: datetime
    completed_at: datetime | None = None
    is_done_today: bool = False
    # The current cycle is closed, by a completion or a skip.
    is_done_in_cycle: bool = False
    # It was closed by a skip: nothing was done in it.
    is_skipped_in_cycle: bool = False
    streak: int | None = None
    total_completions: int | None = None
    missed_count: int | None = None

    model_config = {"from_attributes": True}

    @field_validator("tags", mode="before")
    @classmethod
    def coerce_tags(cls, v: Any) -> list[str]:
        return [item.name if hasattr(item, "name") else item for item in v]

    @field_serializer("deadline", "available_from", "created_at", "completed_at", when_used="json")
    def serialize_with_offset(self, value: datetime | None) -> str | None:
        # Stored values are naive local time; attaching the zone makes the offset explicit
        # (and DST-correct) for API and MCP consumers, matching events and day_plan.
        if value is None:
            return None
        aware = value.replace(tzinfo=local_timezone()) if value.tzinfo is None else value
        return aware.isoformat()

class BoardTaskRead(TaskRead):
    due_on: date | None = None
    # A weekly task's scheduled weekday passed without a completion.
    missed: bool = False
    last_done_on: date | None = None


class TaskBoardRead(BaseModel):
    today: list[BoardTaskRead] = []
    this_week: list[BoardTaskRead] = []
    next_30_days: list[BoardTaskRead] = []
    later: list[BoardTaskRead] = []
    no_date: list[BoardTaskRead] = []
    done: list[BoardTaskRead] = []


class TaskFilters:
    def __init__(
        self,
        limit: Annotated[int, Query(ge=1)] = 100,
        status: Annotated[TaskStatusFilter, Query()] = "ALL",
        priority: Annotated[TaskPriorityFilter, Query()] = "ALL",
        urgency: Annotated[TaskUrgencyFilter, Query()] = "ALL",
        tags: Annotated[Optional[List[str]], Query()] = None,
        deadline_from: Annotated[Optional[datetime], Query()] = None,
        deadline_to: Annotated[Optional[datetime], Query()] = None,
        include_recurring: Annotated[bool, Query()] = False,
        context: Annotated[Optional[TaskContext], Query()] = None,
        available: Annotated[bool, Query(description="Only tasks whose available_from is unset or already past")] = False,
        q: Annotated[Optional[str], Query(description="Case-insensitive substring match on title")] = None,
    ) -> None:
        self.limit = limit
        self.status = status
        self.priority = priority
        self.urgency = urgency
        self.tags = tags
        self.deadline_from = deadline_from
        self.deadline_to = deadline_to
        self.include_recurring = include_recurring
        self.context = context
        self.available = available
        self.q = q

    def __eq__(self, other: object) -> bool:
        return isinstance(other, TaskFilters) and vars(self) == vars(other)

    def __repr__(self) -> str:
        return (
            f"TaskFilters(limit={self.limit}, status={self.status!r}, "
            f"priority={self.priority!r}, urgency={self.urgency!r}, "
            f"tags={self.tags!r}, deadline_from={self.deadline_from!r}, "
            f"deadline_to={self.deadline_to!r}, include_recurring={self.include_recurring!r}, "
            f"context={self.context!r}, "
            f"available={self.available!r}, q={self.q!r})"
        )


class TaskCompletionRead(BaseModel):
    id: int
    task_id: int
    occurrence_date: date
    completed_at: datetime
    status: CompletionStatus = "DONE"

    model_config = {"from_attributes": True}


class TaskCompletionUpdate(BaseModel):
    occurrence_date: date | None = None
    # Calendar day the task was actually done; stored as noon local time on that day.
    completed_on: date | None = None
    status: CompletionStatus | None = None

    @model_validator(mode="after")
    def _require_a_field(self) -> "TaskCompletionUpdate":
        # PydanticCustomError (not ValueError) keeps the 422 body JSON-serializable.
        if self.occurrence_date is None and self.completed_on is None and self.status is None:
            raise PydanticCustomError("missing_fields", "Provide occurrence_date, completed_on and/or status.")
        return self


class TaskSnoozeRead(BaseModel):
    id: int
    snoozed_until: datetime