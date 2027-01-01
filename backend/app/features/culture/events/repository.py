from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.culture.events.schemas import EventFilters
from app.features.culture.events.tables import Event, EventPerformer
from app.features.location.cities.tables import City
from app.features.travel.visits.tables import Visit

# The day a booking is for, else the last day the show runs.
_LAST_DAY = func.coalesce(Visit.visit_date, Event.ends_on, Event.starts_on)


class EventRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_event(self, event_id: int) -> Event | None:
        return await self._session.get(Event, event_id, populate_existing=True)

    async def get_event_by_key(self, normalized_title: str, city_id: int, starts_on: date) -> Event | None:
        return await self._session.scalar(select(Event).where(
            Event.normalized_title == normalized_title, Event.city_id == city_id, Event.starts_on == starts_on,
        ))

    async def get_events(self, filters: EventFilters, today: date, now: datetime) -> list[Event]:
        stmt = select(Event).outerjoin(Visit, Visit.id == Event.visit_id)
        if filters.status == "active":
            stmt = stmt.where(Event.status != "dismissed")
        elif filters.status != "all":
            stmt = stmt.where(Event.status == filters.status)
        if filters.category:
            stmt = stmt.where(Event.category == filters.category)
        if filters.city_id is not None:
            stmt = stmt.where(Event.city_id == filters.city_id)
        if filters.city:
            stmt = stmt.where(Event.city_id.in_(
                select(City.id).where(func.lower(City.name) == filters.city.strip().lower())
            ))
        if filters.date_from:
            stmt = stmt.where(_LAST_DAY >= filters.date_from)
        if filters.date_to:
            stmt = stmt.where(func.coalesce(Visit.visit_date, Event.starts_on) <= filters.date_to)
        if filters.past is not None:
            stmt = stmt.where(_LAST_DAY < today if filters.past else _LAST_DAY >= today)
        if filters.outcome:
            stmt = stmt.where(Event.status == "booked")
            if filters.outcome == "attended":
                stmt = stmt.where(Visit.status == "visited")
            elif filters.outcome == "missed":
                stmt = stmt.where(Visit.status == "missed")
            else:
                stmt = stmt.where(Visit.status == "planned")
                stmt = stmt.where(Visit.visit_date >= today if filters.outcome == "upcoming" else Visit.visit_date < today)
        if filters.on_sale_soon:
            stmt = stmt.where(Event.on_sale_at > now).order_by(Event.on_sale_at, Event.id)
        else:
            day = func.coalesce(Visit.visit_date, Event.starts_on)
            stmt = stmt.order_by(day.desc() if filters.newest_first else day.asc(), Event.id)
        stmt = stmt.offset(filters.offset).limit(filters.limit)
        return list((await self._session.scalars(stmt)).unique().all())

    async def get_titles_by_visit(self, visit_ids: list[int]) -> dict[int, str]:
        if not visit_ids:
            return {}
        stmt = select(Event.visit_id, Event.title).where(Event.visit_id.in_(visit_ids))
        return {visit_id: title for visit_id, title in (await self._session.execute(stmt)).all()}

    async def get_booked_between(self, start: date, end: date) -> list[Event]:
        """Booked events whose chosen day falls in the range and that were not missed."""
        stmt = (
            select(Event).join(Visit, Visit.id == Event.visit_id)
            .where(Event.status == "booked", Visit.status != "missed", Visit.visit_date.between(start, end))
        )
        return list((await self._session.scalars(stmt)).unique().all())

    async def get_unlogged_attended(self, since: date) -> list[Event]:
        stmt = (
            select(Event).join(Visit, Visit.id == Event.visit_id)
            .where(Visit.status == "visited", Visit.visit_date >= since, Event.activity_log_id.is_(None))
        )
        return list((await self._session.scalars(stmt)).unique().all())

    async def create_event(self, fields: dict[str, Any], performers: list[dict[str, Any]]) -> Event:
        event = Event(**fields, performers=[EventPerformer(**p) for p in performers])
        self._session.add(event)
        await self._session.commit()
        return await self.get_event(event.id)

    async def update_event(
        self, event: Event, changes: dict[str, Any], performers: list[dict[str, Any]] | None = None
    ) -> Event:
        for key, value in changes.items():
            setattr(event, key, value)
        if performers is not None:
            # Flush the removals first: a kept name would otherwise clash with its old row.
            event.performers.clear()
            await self._session.flush()
            event.performers.extend(EventPerformer(**p) for p in performers)
        await self._session.commit()
        return await self.get_event(event.id)

    async def delete_event(self, event: Event) -> None:
        await self._session.delete(event)
        await self._session.commit()
