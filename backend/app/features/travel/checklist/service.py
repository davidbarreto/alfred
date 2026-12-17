import logging
from datetime import date, datetime, time

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.settings.service import SettingService
from app.features.organizer.tasks.schemas import TaskCreate, TaskFilters
from app.features.organizer.tasks.repository import TaskRepository
from app.features.organizer.tasks.service import TaskService
from app.features.travel.checklist import template
from app.features.travel.checklist.schemas import (
    ChecklistGenerated,
    ChecklistItemRead,
    ChecklistItemWrite,
    ChecklistTemplateRead,
)
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.legs.repository import LegRepository
from app.features.travel.legs.tables import Leg
from app.features.travel.stays.repository import StayRepository
from app.features.travel.trips.repository import TripRepository
from app.features.travel.visits.repository import VisitRepository
from app.features.travel.visits.schemas import VisitFilters
from app.shared.utils.timezone import local_naive_now, local_timezone

logger = logging.getLogger(__name__)

_DUE_TIME = time(23, 59)


def _home_naive(moment: datetime) -> datetime:
    return moment.astimezone(local_timezone()).replace(tzinfo=None)


def _flight_title(item: template.ChecklistItem, leg: Leg, trip_name: str) -> str:
    flight = leg.number or leg.carrier
    parts = (_capitalized(item.title), flight, f"{leg.origin} → {leg.destination}", f"({trip_name})")
    return " ".join(p for p in parts if p)


def _place_title(item: template.ChecklistItem, place_name: str, trip_name: str) -> str:
    return f"{_capitalized(item.title)} {place_name} ({trip_name})"


def _capitalized(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"


def _read(item: template.ChecklistItem) -> ChecklistItemRead:
    return ChecklistItemRead(
        anchor=item.anchor, name=item.slug, title=item.title, offset_days=item.offset_days,
        kinds=list(item.kinds),
    )


class ChecklistService:
    def __init__(self, session: AsyncSession, task_service: TaskService | None = None):
        self._settings = SettingService(session)
        self._trips = TripRepository(session)
        self._legs = LegRepository(session)
        self._stays = StayRepository(session)
        self._visits = VisitRepository(session)
        self._tasks = task_service
        self._task_repo = TaskRepository(session)

    async def _items(self) -> list[template.ChecklistItem]:
        """The template, writing the defaults the first time so that emptying the list later sticks."""
        if await self._settings.get_value(template.SEEDED_KEY) is None:
            for item in template.DEFAULT_ITEMS:
                await self._settings.set_value(item.key, item.value)
            await self._settings.set_value(template.SEEDED_KEY, "1")
            logger.info("Checklist template seeded: items=%d", len(template.DEFAULT_ITEMS))
        return template.parse_items(await self._settings.list_values(template.KEY_PREFIX))

    async def is_pending(self, trip_name: str, has_flights: bool, has_stays: bool, visit_kinds: set[str]) -> bool:
        """Some template item applies to this trip but none of its tasks exists yet."""
        applies = {"start": True, "end": True, "flight": has_flights, "stay": has_stays}
        if not any(
            applies.get(item.anchor, bool(visit_kinds.intersection(item.kinds))) for item in await self._items()
        ):
            return False
        suffix = f"({trip_name})".lower()
        found = await self._task_repo.get_tasks(TaskFilters(
            limit=50, status="ALL", priority="ALL", urgency="ALL", tags=None, deadline_from=None, deadline_to=None,
            include_recurring=True, due_today=False, context=None, available=False, q=suffix,
        ))
        return not any(t.title.lower().endswith(suffix) for t in found)

    async def get_template(self) -> ChecklistTemplateRead:
        return ChecklistTemplateRead(items=[_read(i) for i in await self._items()])

    async def replace_template(self, items: list[ChecklistItemWrite]) -> ChecklistTemplateRead:
        """Store exactly `items` (validated by the schema): new and changed ones are written, missing ones deleted."""
        current = {i.key: i.value for i in await self._items()}
        new = [template.ChecklistItem(i.anchor, i.name, i.offset_days, tuple(i.kinds)) for i in items]
        wanted = {i.key: i.value for i in new}
        for key in current.keys() - wanted.keys():
            await self._settings.delete_value(key)
        changed = [key for key, value in wanted.items() if current.get(key) != value]
        for key in changed:
            await self._settings.set_value(key, wanted[key])
        logger.info(
            "Checklist template replaced: items=%d written=%d deleted=%d",
            len(wanted), len(changed), len(current.keys() - wanted.keys()),
        )
        return await self.get_template()

    async def generate(self, trip_id: int) -> ChecklistGenerated:
        """One task per trip item, plus one per flight still to depart, stay still to check in and matching planned
        visit still to come for the other items; an item whose task already exists is skipped."""
        if self._tasks is None:
            raise RuntimeError("ChecklistService needs a TaskService to generate tasks")
        trip = await self._trips.get_trip(trip_id)
        if trip is None:
            raise TravelNotFoundError(f"Trip {trip_id} not found")
        created: list[str] = []
        skipped: list[str] = []
        for title, due in await self._wanted_tasks(trip_id, trip.name, trip.start_date, trip.end_date):
            existing = await self._tasks.get_tasks(TaskFilters(
                limit=50, status="ALL", priority="ALL", urgency="ALL", tags=None, deadline_from=None, deadline_to=None,
                include_recurring=True, due_today=False, context=None, available=False, q=title,
            ))
            if any(t.title.lower() == title.lower() for t in existing):
                skipped.append(title)
                continue
            await self._tasks.create_task(TaskCreate(title=title, priority="MEDIUM", deadline=due))
            created.append(title)
        logger.info("Checklist generated: trip_id=%d created=%d skipped=%d", trip_id, len(created), len(skipped))
        return ChecklistGenerated(created=created, skipped=skipped)

    async def _wanted_tasks(self, trip_id: int, trip_name: str, start: date, end: date) -> list[tuple[str, datetime]]:
        """(title, due) for every task the template asks of this trip."""
        now = local_naive_now()
        items = await self._items()
        wanted = [
            (f"{_capitalized(i.title)} ({trip_name})",
             datetime.combine(template.due_date(i, start, end, now.date()), _DUE_TIME))
            for i in items if i.anchor in template.TRIP_ANCHORS
        ]
        wanted += await self._flight_tasks([i for i in items if i.anchor == "flight"], trip_id, trip_name, now)
        wanted += await self._stay_tasks([i for i in items if i.anchor == "stay"], trip_id, trip_name, now)
        wanted += await self._visit_tasks([i for i in items if i.anchor == "visit"], trip_id, trip_name, now)
        return wanted

    async def _flight_tasks(
        self, items: list[template.ChecklistItem], trip_id: int, trip_name: str, now: datetime
    ) -> list[tuple[str, datetime]]:
        if not items:
            return []
        wanted = []
        for leg in sorted(await self._legs.get_legs(trip_id), key=lambda leg: leg.departs_at):
            if leg.mode != "flight":
                continue
            departs = _home_naive(leg.departs_at)
            if departs > now:
                wanted += [(_flight_title(i, leg, trip_name), template.timed_due(i, departs, now)) for i in items]
        return wanted

    async def _stay_tasks(
        self, items: list[template.ChecklistItem], trip_id: int, trip_name: str, now: datetime
    ) -> list[tuple[str, datetime]]:
        if not items:
            return []
        wanted = []
        for stay in await self._stays.get_stays(trip_id):
            check_in = _home_naive(stay.check_in_at)
            if check_in > now:
                wanted += [
                    (_place_title(i, stay.place.name, trip_name), template.timed_due(i, check_in, now)) for i in items
                ]
        return wanted

    async def _visit_tasks(
        self, items: list[template.ChecklistItem], trip_id: int, trip_name: str, now: datetime
    ) -> list[tuple[str, datetime]]:
        """A visit with no day yet is only an idea, so it gets no task. One with no time counts as the end of its day."""
        if not items:
            return []
        wanted = []
        visits = await self._visits.get_visits(VisitFilters(
            trip_id=trip_id, place_id=None, status="planned", date_from=now.date(), date_to=None, no_trip=False,
            limit=500, offset=0,
        ))
        for visit in visits:
            moment = datetime.combine(visit.visit_date, visit.visit_time or _DUE_TIME)
            if moment <= now:
                continue
            wanted += [
                (_place_title(i, visit.place.name, trip_name), template.timed_due(i, moment, now))
                for i in items if visit.place.kind in i.kinds
            ]
        return wanted
