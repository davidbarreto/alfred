import datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StudyTrack(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        CheckConstraint("level_scale IN ('cefr', 'grade', 'rating')", name="ck_study_tracks_level_scale"),
        {"schema": "study"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    weekly_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    review_every_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    level_scale: Mapped[str | None] = mapped_column(String(10), nullable=True)
    paused_until: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class StudyTrackSkill(Base):
    """A skill area of a track with its level on the track's scale, set by the advisor at reviews."""

    __tablename__ = "track_skills"
    __table_args__ = (
        UniqueConstraint("track_id", "name", name="uq_study_track_skills_track_name"),
        {"schema": "study"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("study.tracks.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    level: Mapped[str] = mapped_column(String(10), nullable=False)
    assessed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class StudyReviewNote(Base):
    """What an advisor review decided and why; the latest row per track gives "review due". Append-only."""

    __tablename__ = "review_notes"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    track_id: Mapped[int] = mapped_column(
        ForeignKey("study.tracks.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    reviewed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    note: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
