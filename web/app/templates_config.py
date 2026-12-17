from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.shared.flags import country_flag, country_flag_of
from app.shared.location_kinds import KINDS, location_icon

_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_DIR))
# tojson sorts dict keys by default, which reorders every chart built from a dict
# (biggest-first breakdowns came out alphabetical): keep the order the route built.
templates.env.policies["json.dumps_kwargs"] = {"sort_keys": False}
templates.env.globals["is_dev"] = get_settings().env.lower() not in ("production", "prod")
templates.env.globals["checklist_kinds"] = KINDS
# Cache-buster for the portal's stylesheets and scripts: browsers keep them across deploys unless the URL changes.
# It is the newest mtime of any of them.
templates.env.globals["static_version"] = int(
    max(f.stat().st_mtime for pattern in ("css/*.css", "js/*.js") for f in (_DIR.parent / "static").glob(pattern))
)


def _timeago(dt_str: str | None) -> str:
    if not dt_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(tz=timezone.utc)
        diff = now - dt
        s = int(diff.total_seconds())
        if s < 60:
            return "just now"
        if s < 3600:
            return f"{s // 60}m ago"
        if s < 86400:
            return f"{s // 3600}h ago"
        d = s // 86400
        if d < 7:
            return f"{d}d ago"
        return str(dt_str)[:10]
    except Exception:
        return str(dt_str)[:10] if dt_str else ""


def _compact_number(value: int | float | None) -> str:
    if value is None:
        return ""
    n = float(value)
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n < 1000:
        return f"{sign}{int(n)}"
    for suffix, divisor in (("B", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if n >= divisor:
            return f"{sign}{n / divisor:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{sign}{int(n)}"


def _money(value: int | float | None, decimals: int = 2) -> str:
    if value is None:
        return ""
    return f"{float(value):,.{decimals}f}"


def _duration(seconds: int | float | None) -> str:
    """Seconds as '45 s', '34 min', '1 h 05 min'; mirrors the backend's /mstop reply."""
    if seconds is None:
        return ""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if rest else f"{hours} h"


def _local_dt(dt_str: str | None) -> str:
    """An ISO timestamp rendered like '21 Oct 08:02' in the portal's configured timezone."""
    if not dt_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(get_settings().timezone)).strftime("%d %b %H:%M")
    except Exception:
        return str(dt_str)[:16]


def _local_date_time(dt_str: str | None) -> str:
    """An ISO timestamp rendered like '19 Jul 2026 23:22' in the portal's configured
    timezone; a timestamp without an offset is taken as UTC."""
    if not dt_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(get_settings().timezone)).strftime("%d %b %Y %H:%M")
    except Exception:
        return str(dt_str)[:16].replace("T", " ")


def _number(value: int | float | None) -> str:
    """Up to 3 significant decimals, no trailing zeros (7.5, 12, 0.25)."""
    if value is None:
        return ""
    return f"{float(value):.3f}".rstrip("0").rstrip(".")


def _month_year(value: str | None) -> str:
    """An ISO date rendered like 'Mar 2026'."""
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value)[:10]).strftime("%b %Y")
    except ValueError:
        return str(value)[:7]


def _short_date(value: str | None) -> str:
    """An ISO date or datetime rendered like '17 Dec 2026' (no timezone conversion: dates are local already)."""
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(value)[:10]


def _warnings_for(warnings: list | None, field: str, ref_id: int) -> list[str]:
    """Messages of the trip warnings that point at one leg, stay or visit (field: leg_id, stay_id or visit_id)."""
    return [w["message"] for w in warnings or [] if w.get(field) == ref_id]


templates.env.globals["warnings_for"] = _warnings_for
templates.env.filters["timeago"] = _timeago
templates.env.filters["duration"] = _duration
templates.env.filters["local_dt"] = _local_dt
templates.env.filters["local_date_time"] = _local_date_time
templates.env.filters["number"] = _number
templates.env.filters["short_date"] = _short_date
templates.env.filters["month_year"] = _month_year
templates.env.filters["compact_number"] = _compact_number
templates.env.filters["money"] = _money
templates.env.filters["location_icon"] = location_icon
templates.env.filters["country_flag"] = country_flag
templates.env.filters["country_flag_of"] = country_flag_of


_LINK_ICONS = {
    "website": "ti-world", "instagram": "ti-brand-instagram", "tiktok": "ti-brand-tiktok", "video": "ti-brand-youtube",
    "map": "ti-map-2", "article": "ti-news", "booking": "ti-ticket", "other": "ti-link",
}


def _url_domain(url: str | None) -> str:
    host = (urlsplit(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _link_icon(kind: str | None) -> str:
    return _LINK_ICONS.get(kind or "", "ti-link")


templates.env.filters["url_domain"] = _url_domain
templates.env.filters["link_icon"] = _link_icon
