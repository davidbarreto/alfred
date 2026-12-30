from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import relationship, Mapped, mapped_column, validates
from typing import Optional, List
from datetime import date, datetime, timezone

from app.features.organizer.tags.tables import Tag
from app.db.base import Base
from app.db.types import LocalDateTime
from app.features.organizer.tasks.schemas import TASK_CONTEXTS


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("provider_id", name="uq_tasks_provider_id"),
        CheckConstraint("estimate_minutes > 0", name="ck_tasks_estimate_minutes_positive"),
        CheckConstraint(
            "context IN ({})".format(", ".join(f"'{c}'" for c in TASK_CONTEXTS)),
            name="ck_tasks_context",
        ),
        {"schema": "organizer"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    provider_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(255), nullable=False)
    priority: Mapped[str] = mapped_column(String(255), nullable=False)
    urgency: Mapped[str] = mapped_column(String(255), nullable=False)
    deadline: Mapped[Optional[datetime]] = mapped_column(LocalDateTime, nullable=True)
    recurrence_rule: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Planning fields: Alfred-only, never sent to Notion (see TaskService._ALFRED_ONLY_FIELDS).
    estimate_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    context: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    available_from: Mapped[Optional[datetime]] = mapped_column(LocalDateTime, nullable=True)
    # When the task was closed: done, or not going to be (`status` says which).
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    tags: Mapped[List["Tag"]] = relationship(
        "Tag",
        secondary="organizer.tasks_tags",
        back_populates="tasks",
    )
    completions: Mapped[List["TaskCompletion"]] = relationship(
        "TaskCompletion",
        back_populates="task",
        cascade="all, delete-orphan",
    )

    @validates("status")
    def _sync_completed_at(self, key: str, value: str) -> str:
        # Runs on every status write, not just TaskService.complete_task -- so a task
        # closed via a plain field update (e.g. PATCH or /taskupdate -s DONE) still gets
        # completed_at set, and reopening it clears the stale timestamp.
        if value not in ("DONE", "CANCELLED"):
            self.completed_at = None
        elif value != self.status:
            self.completed_at = datetime.now(timezone.utc)
        return value


class TaskCompletion(Base):
    __tablename__ = "task_completions"
    __table_args__ = (
        CheckConstraint("status IN ('DONE', 'SKIPPED')", name="ck_task_completions_status"),
        {"schema": "organizer"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("organizer.tasks.id", ondelete="CASCADE"), nullable=False)
    occurrence_date: Mapped[date] = mapped_column(Date, nullable=False)
    # SKIPPED: deliberately not done. It closes the cycle but never counts as done.
    status: Mapped[str] = mapped_column(String(16), server_default="DONE", default="DONE", nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    task: Mapped["Task"] = relationship("Task", back_populates="completions")
