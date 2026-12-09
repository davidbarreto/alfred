import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.features.study.tags.tables import StudyTag, plans_tags


class StudyPlan(Base):
    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("status IN ('backlog', 'active', 'completed', 'abandoned')", name="ck_study_plans_status"),
        CheckConstraint("priority IN ('low', 'medium', 'high')", name="ck_study_plans_priority"),
        {"schema": "study"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    track_id: Mapped[int] = mapped_column(
        ForeignKey("study.tracks.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    activated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    items: Mapped[list["StudyPlanItem"]] = relationship(
        "StudyPlanItem", back_populates="plan", order_by="StudyPlanItem.position", cascade="all, delete-orphan"
    )
    tags: Mapped[list[StudyTag]] = relationship(StudyTag, secondary=plans_tags, order_by=StudyTag.name)
    # A plan with units is a path. Loaded with the plan: the read model and the completion suggestion need them.
    units: Mapped[list["StudyPlanUnit"]] = relationship(
        "StudyPlanUnit", order_by="StudyPlanUnit.position", lazy="selectin", viewonly=True
    )


class StudyPlanUnit(Base):
    """One step of a path: a concept, its exercises and an objective. Only the `current` unit's items are practised;
    `locked` ones wait their turn (never due, no budget cost), `done` ones keep their maintenance items."""

    __tablename__ = "plan_units"
    __table_args__ = (
        CheckConstraint("status IN ('locked', 'current', 'done')", name="ck_study_plan_units_status"),
        Index("ix_study_plan_units_plan_position", "plan_id", "position"),
        Index(
            "uq_study_plan_units_one_current", "plan_id", unique=True, postgresql_where=text("status = 'current'")
        ),
        {"schema": "study"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("study.plans.id", ondelete="RESTRICT"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    concept: Mapped[str | None] = mapped_column(Text, nullable=True)
    material: Mapped[str | None] = mapped_column(Text, nullable=True)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="locked")
    started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class StudyPlanItem(Base):
    """A practice item. Done is derived: a one-shot with a log, a drill whose objective was reached, a retired item."""

    __tablename__ = "plan_items"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('cs_tag', 'interview_stage', 'interview_process', 'story_gap', 'music_item', "
            "'language_tag', 'teacher', 'manual')",
            name="ck_study_plan_items_source_type",
        ),
        CheckConstraint("kind IN ('one_shot', 'drill', 'maintenance')", name="ck_study_plan_items_kind"),
        CheckConstraint("role IN ('warmup', 'exercise', 'application')", name="ck_study_plan_items_role"),
        CheckConstraint(
            "kind <> 'drill' OR cadence_rule IS NOT NULL", name="ck_study_plan_items_drill_cadence"
        ),
        CheckConstraint("comparator IN ('>=', '<=')", name="ck_study_plan_items_comparator"),
        CheckConstraint(
            "fsrs_state IN ('new', 'learning', 'review', 'relearning')", name="ck_study_plan_items_fsrs_state"
        ),
        CheckConstraint("minutes > 0", name="ck_study_plan_items_minutes"),
        {"schema": "study"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("study.plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit_id: Mapped[int | None] = mapped_column(
        ForeignKey("study.plan_units.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    role: Mapped[str | None] = mapped_column(String(12), nullable=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False, default="one_shot")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    material: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10)
    cadence_rule: Mapped[str | None] = mapped_column(String(255), nullable=True)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    target: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    target_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    comparator: Mapped[str | None] = mapped_column(String(2), nullable=True)
    objective_reached_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fsrs_state: Mapped[str | None] = mapped_column(String(12), nullable=True)
    stability: Mapped[float | None] = mapped_column(Float, nullable=True)
    difficulty: Mapped[float | None] = mapped_column(Float, nullable=True)
    due_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_review_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    repetitions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lapses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snoozed_until: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    retired_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # An uploaded score (Guitar Pro, MusicXML, alphaTex) under MEDIA_STORAGE_DIR: study/scores/<id>.<ext>.
    score_file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Why the item exists: source_id points at a row of the source_type's table (no FK, it's polymorphic).
    source_type: Mapped[str] = mapped_column(String(30), nullable=False, default="manual")
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    plan: Mapped["StudyPlan"] = relationship("StudyPlan", back_populates="items")
    # Always loaded with the item: scheduling reads the unit's status (a locked unit's items are never due).
    unit: Mapped["StudyPlanUnit | None"] = relationship("StudyPlanUnit", lazy="selectin", viewonly=True)
