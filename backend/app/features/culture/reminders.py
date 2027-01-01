"""Culture reminder candidates: tickets on sale, book by, did you go. Pure rules in `build_culture_reminders`.

The reminder scheduler (core/reminders) owns dedup and delivery: it asks for candidates and skips the ones
it already sent."""
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.features.culture.events.repository import EventRepository
from app.features.culture.events.schemas import EventFilters
from app.features.culture.events.service import EventService
from app.features.culture.events.tables import Event
from app.features.culture.settings.schemas import CultureSettingsRead
from app.features.culture.settings.service import CultureSettingsService
from app.shared.utils.timezone import local_naive_now

logger = logging.getLogger(__name__)

# "Did you go?" is asked this many days apart, and stops after this many days.
ASK_EVERY_DAYS = 3
ASK_FOR_DAYS = 14
_OPEN = ("new", "interested")


@dataclass(frozen=True)
class CultureReminder:
    kind: str
    entity_id: int
    text: str
    # Not sent again within this many days.
    dedup_days: int = 1


def _link(path: str) -> str:
    base = get_settings().portal_url
    return f"\n{base}{path}" if base else ""


def build_culture_reminders(
    events: list[Event], asking: list[Event], now: datetime, settings: CultureSettingsRead
) -> list[CultureReminder]:
    today = now.date()
    reminders: list[CultureReminder] = []
    for event in events:
        if event.status not in _OPEN:
            continue
        where = f"'{event.title}' ({event.city.name}, {event.starts_on:%d %b})"
        link = _link(f"/culture/events/{event.id}")
        if event.on_sale_at is not None and event.on_sale_at >= now.replace(hour=0, minute=0, second=0, microsecond=0):
            days = (event.on_sale_at.date() - today).days
            if days == 0:
                reminders.append(CultureReminder(
                    "culture_on_sale_today", event.id,
                    f"Tickets for {where} go on sale today at {event.on_sale_at:%H:%M}{link}",
                ))
            elif days <= settings.on_sale_reminder_days:
                reminders.append(CultureReminder(
                    "culture_on_sale_soon", event.id,
                    f"Tickets for {where} go on sale on {event.on_sale_at:%d %b %H:%M}{link}",
                    dedup_days=settings.on_sale_reminder_days,
                ))
        if event.book_by is not None and 0 <= (event.book_by - today).days <= settings.book_by_reminder_days:
            reminders.append(CultureReminder(
                "culture_book_by", event.id, f"Book {where} by {event.book_by:%d %b}{link}",
                dedup_days=settings.book_by_reminder_days + 1,
            ))
    for event in asking:
        day = event.visit.visit_date
        if (today - day).days <= ASK_FOR_DAYS:
            reminders.append(CultureReminder(
                "culture_did_you_go", event.id,
                f"Did you go to '{event.title}' on {day:%d %b}?{_link(f'/culture/events/{event.id}')}",
                dedup_days=ASK_EVERY_DAYS,
            ))
    return reminders


class CultureReminderService:
    def __init__(self, session: AsyncSession, events: EventService) -> None:
        self._repo = EventRepository(session)
        self._settings = CultureSettingsService(session)
        self._events = events

    async def get_reminders(self) -> list[CultureReminder]:
        """Candidates for this run; also logs the activity of shows marked visited from travel."""
        await self._events.log_pending_attendance()
        now = local_naive_now()
        today = now.date()
        events = await self._repo.get_events(EventFilters(status="active", past=False, limit=500), today, now)
        asking = await self._repo.get_events(
            EventFilters(outcome="ask", date_from=today - timedelta(days=ASK_FOR_DAYS), limit=50), today, now
        )
        reminders = build_culture_reminders(events, asking, now, await self._settings.get())
        logger.debug("Culture reminders: candidates=%d", len(reminders))
        return reminders
