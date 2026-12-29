from datetime import date, datetime, time, timedelta, timezone
from typing import Any, TypeVar

from fastapi import HTTPException, status
from pydantic import BaseModel, ValidationError

from app.shared.utils.timezone import local_timezone

ModelT = TypeVar("ModelT", bound=BaseModel)


def build_model(model_cls: type[ModelT], **fields: Any) -> ModelT:
    """Build a Pydantic model from command arguments; invalid input becomes a 400 with a readable message."""
    try:
        return model_cls(**fields)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'value'}: {error['msg']}" for error in exc.errors()
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=details) from exc


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_tags(value: str | None) -> list[str]:
    if not value:
        return []
    return [t.strip() for t in value.split(",") if t.strip()]


def require_int(arguments: dict[str, Any], key: str) -> int:
    value = arguments.get(key)
    if value is None or value == "":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{key} is required")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{key} must be an integer, got {value!r}")


def optional_int(arguments: dict[str, Any], key: str, default: int) -> int:
    if arguments.get(key) in (None, ""):
        return default
    return require_int(arguments, key)


_TRUE_VALUES = {"true", "1", "yes", "y"}
_FALSE_VALUES = {"false", "0", "no", "n"}


def parse_bool(raw: Any, name: str) -> bool:
    """A yes/no argument (true/false, yes/no, 1/0); anything else is a 400."""
    value = str(raw).strip().lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{name} must be true or false, got {raw!r}")


def parse_int(value: Any, name: str) -> int | None:
    """Optional whole number argument; empty means unset, anything else non-numeric is a 400."""
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{name} must be a whole number, got {value!r}")


def parse_expiry(arguments: dict[str, Any], *, max_days: int) -> datetime | None:
    """When an item stops counting, from `expires_days` or `expires_at`; None when neither gives a date."""
    days = parse_int(arguments.get("expires_days"), "expires_days")
    raw = str(arguments.get("expires_at") or "").strip()
    if days is not None:
        if raw:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give expires_at or expires_days, not both")
        if not 1 <= days <= max_days:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"expires_days must be between 1 and {max_days}")
        return datetime.now(timezone.utc) + timedelta(days=days)
    if not raw or raw.lower() == "none":
        return None
    try:
        if len(raw) == len("YYYY-MM-DD"):
            next_day = date.fromisoformat(raw) + timedelta(days=1)
            return datetime.combine(next_day, time.min, tzinfo=local_timezone())
        moment = datetime.fromisoformat(raw)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"expires_at must be an ISO date or date-time, got {raw!r}")
    return moment if moment.tzinfo else moment.replace(tzinfo=local_timezone())


def parse_ids(value: str | None) -> list[int]:
    """Comma- or space-separated transaction ids (a leading `#` allowed), each once; 400 when none or not a number."""
    ids: list[int] = []
    for part in (value or "").replace(" ", ",").split(","):
        if not part:
            continue
        try:
            number = int(part.lstrip("#"))
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not a transaction id: {part!r}")
        if number not in ids:
            ids.append(number)
    if not ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give the transaction ids, comma-separated")
    return ids
