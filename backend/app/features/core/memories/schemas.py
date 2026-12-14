from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.shared.utils.tags import normalize_tag_name

MemoryCategory = Literal["fact", "preference", "relationship", "skill", "episodic", "goal"]

TOPIC_MAX_LENGTH = 50


def _normalize_topic(value: Optional[str]) -> Optional[str]:
    """Topics are stored like tags; a blank one means no topic."""
    if value is None:
        return None
    topic = normalize_tag_name(value)
    if len(topic) > TOPIC_MAX_LENGTH:
        raise ValueError(f"topic must be at most {TOPIC_MAX_LENGTH} characters")
    return topic or None


MemoryTopic = Annotated[Optional[str], AfterValidator(_normalize_topic)]


class MemoryCreate(BaseModel):
    category: MemoryCategory
    content: str
    topic: MemoryTopic = None
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    active: bool = True
    expires_at: Optional[datetime] = None
    extra_metadata: Optional[dict[str, Any]] = None
    origin_message_id: Optional[int] = None


class MemoryUpdate(BaseModel):
    content: Optional[str] = None
    topic: MemoryTopic = None
    importance: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    active: Optional[bool] = None
    expires_at: Optional[datetime] = None
    extra_metadata: Optional[dict[str, Any]] = None


class MemoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    content: str
    topic: Optional[str] = None
    importance: float
    confidence: float
    active: bool
    expires_at: Optional[datetime] = None
    extra_metadata: Optional[dict[str, Any]] = None
    origin_message_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class MemorySearchResult(MemoryRead):
    similarity: float


class MemoryUpsertResult(BaseModel):
    memory: MemoryRead
    created: bool


MemorySort = Literal["created_at", "importance"]


class MemoryFilters:
    def __init__(
        self,
        category: Annotated[Optional[str], Query()] = None,
        active: Annotated[Optional[bool], Query()] = None,
        q: Annotated[Optional[str], Query()] = None,
        sort: Annotated[MemorySort, Query()] = "created_at",
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        topic: Annotated[Optional[str], Query()] = None,
    ) -> None:
        self.category = category
        self.topic = normalize_tag_name(topic) if topic else None
        self.active = active
        self.q = q
        self.sort = sort
        self.limit = limit
        self.offset = offset

    def __eq__(self, other: object) -> bool:
        return isinstance(other, MemoryFilters) and vars(self) == vars(other)

    def __repr__(self) -> str:
        return (
            f"MemoryFilters(category={self.category!r}, topic={self.topic!r}, active={self.active!r}, "
            f"q={self.q!r}, sort={self.sort!r}, limit={self.limit}, offset={self.offset})"
        )
