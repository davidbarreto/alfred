import logging
import re
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.location.cities.repository import CityRepository
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.ideas import prices as price_rules
from app.features.travel.ideas.repository import IdeaRepository
from app.features.travel.ideas.schemas import (
    EffectiveProfile, IdeaCreate, IdeaDetail, IdeaFilters, IdeaRead, IdeaUpdate, PriceCreate, PriceFigures, PriceRead,
    ProfileValue,
)
from app.features.travel.ideas.tables import TripIdea, TripIdeaPrice
from app.features.travel.profile.service import parse_people
from app.features.travel.settings_service import TravelSettingsService
from app.features.travel.tags.repository import TravelTagRepository
from app.features.travel.trips.repository import TripRepository
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

# A traveller this young or younger on the window's first day counts as a child for the flight-time limit.
KID_MAX_AGE = 13
_NOT_NULL = ("title", "status", "strategy")
_CENT = Decimal("0.01")


def _lines(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def _observation(price: TripIdeaPrice) -> price_rules.Observation:
    return price_rules.Observation(
        id=price.id, observed_on=price.observed_on, depart_date=price.depart_date, return_date=price.return_date,
        city_id=price.city_id, total=price.total_eur,
        parts=(price.flights_eur is not None, price.stay_eur is not None, price.other_eur is not None), source=price.source,
    )


def figures_for(idea: TripIdea) -> PriceFigures:
    """The idea's price figures (lowest, latest, normal, target) from its stored observations."""
    figures = price_rules.compute_figures([_observation(p) for p in idea.prices], idea.target_price_eur, idea.target_discount_pct)
    by_id = {p.id: p for p in idea.prices}

    def read(obs: price_rules.Observation | None) -> PriceRead | None:
        return PriceRead.model_validate(by_id[obs.id]) if obs else None

    return PriceFigures(
        count=figures.count, lowest=read(figures.lowest), latest=read(figures.latest), normal_eur=figures.normal,
        normal_basis_count=figures.normal_count, normal_enough=figures.normal_enough,
        latest_vs_normal_pct=figures.latest_vs_normal_pct, target_met=figures.target_met, notes=figures.notes,
    )


def idea_read(idea: TripIdea) -> IdeaRead:
    read = IdeaRead.model_validate(idea)
    read.figures = figures_for(idea)
    return read


class IdeaService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = IdeaRepository(session)
        self._tags = TravelTagRepository(session)
        self._cities = CityRepository(session)
        self._trips = TripRepository(session)
        self._settings = TravelSettingsService(session)

    # ---- ideas -------------------------------------------------------------------

    async def get_ideas(self, filters: IdeaFilters) -> list[IdeaRead]:
        ideas = [idea_read(i) for i in await self._repo.get_ideas(filters)]
        if filters.target_met is not None:
            ideas = [i for i in ideas if i.figures and i.figures.target_met is filters.target_met]
        return ideas[filters.offset: filters.offset + filters.limit]

    async def get_ideas_for_city(self, city_id: int) -> list[IdeaRead]:
        return [idea_read(i) for i in await self._repo.get_ideas_for_city(city_id)]

    async def get_idea(self, idea_id: int) -> IdeaDetail | None:
        idea = await self._repo.get_idea(idea_id)
        if idea is None:
            logger.debug("Idea read: id=%d not found", idea_id)
            return None
        return await self._detail(idea)

    async def _detail(self, idea: TripIdea) -> IdeaDetail:
        detail = IdeaDetail.model_validate(idea)
        detail.figures = figures_for(idea)
        detail.prices = [PriceRead.model_validate(p) for p in idea.prices]
        detail.effective_profile = await self._effective_profile(idea)
        return detail

    async def _cities_for(self, ids: list[int]) -> list:
        cities = []
        for city_id in ids:
            city = await self._cities.get_city(city_id)
            if city is None:
                raise TravelNotFoundError(f"City {city_id} not found")
            cities.append(city)
        return cities

    async def create_idea(self, data: IdeaCreate) -> IdeaDetail:
        fields = data.model_dump(exclude={"tags", "city_ids"})
        cities = await self._cities_for(data.city_ids)
        tags = await self._tags.get_or_create_tags(data.tags)
        idea = await self._repo.create_idea(fields, cities, tags)
        logger.info("Idea created: id=%d title=%r strategy=%s", idea.id, idea.title, idea.strategy)
        return await self._detail(idea)

    async def update_idea(self, idea_id: int, data: IdeaUpdate) -> IdeaDetail | None:
        idea = await self._repo.get_idea(idea_id)
        if idea is None:
            logger.debug("Idea update: id=%d not found", idea_id)
            return None
        changes = data.model_dump(exclude_unset=True, exclude={"tags", "city_ids"})
        for field in _NOT_NULL:
            if field in changes and changes[field] is None:
                raise ValueError(f"{field} cannot be null")
        self._check_consistent(idea, changes)
        if "status" in changes:
            if changes["status"] != "dropped":
                changes.setdefault("dropped_reason", None)
            if idea.status == "booked" and changes["status"] != "booked":
                # Reopening a booked idea: it no longer points at a trip.
                changes["trip_id"] = None
        cities = await self._cities_for(data.city_ids) if data.city_ids is not None else None
        tags = await self._tags.get_or_create_tags(data.tags) if data.tags is not None else None
        idea = await self._repo.update_idea(idea, changes, cities, tags)
        fields = list(changes.keys()) + (["cities"] if cities is not None else []) + (["tags"] if tags is not None else [])
        logger.info("Idea updated: id=%d fields=%s", idea_id, fields)
        return await self._detail(idea)

    @staticmethod
    def _check_consistent(idea: TripIdea, changes: dict) -> None:
        start = changes.get("window_start", idea.window_start)
        end = changes.get("window_end", idea.window_end)
        if (start is None) != (end is None):
            raise ValueError("window_start and window_end go together")
        if start is not None and end < start:
            raise ValueError("window_end cannot be before window_start")
        low = changes.get("nights_min", idea.nights_min)
        high = changes.get("nights_max", idea.nights_max)
        if low is not None and high is not None and high < low:
            raise ValueError("nights_max cannot be below nights_min")

    async def book_idea(self, idea_id: int, trip_id: int) -> IdeaDetail | None:
        """Mark the idea booked and remember the trip it became. The trip itself is created by the user or `alfred-trips`."""
        idea = await self._repo.get_idea(idea_id)
        if idea is None:
            return None
        if await self._trips.get_trip(trip_id) is None:
            raise TravelNotFoundError(f"Trip {trip_id} not found")
        idea = await self._repo.update_idea(idea, {"status": "booked", "trip_id": trip_id, "dropped_reason": None}, None, None)
        logger.info("Idea booked: id=%d trip_id=%d", idea_id, trip_id)
        return await self._detail(idea)

    async def delete_idea(self, idea_id: int) -> bool:
        idea = await self._repo.get_idea(idea_id)
        if idea is None:
            return False
        await self._repo.delete_idea(idea)
        logger.info("Idea deleted: id=%d", idea_id)
        return True

    # ---- prices ------------------------------------------------------------------

    async def add_price(self, idea_id: int, data: PriceCreate) -> PriceRead:
        idea = await self._repo.get_idea(idea_id)
        if idea is None:
            raise TravelNotFoundError(f"Idea {idea_id} not found")
        if data.city_id is not None and await self._cities.get_city(data.city_id) is None:
            raise TravelNotFoundError(f"City {data.city_id} not found")
        fields = data.model_dump()
        fields["observed_on"] = data.observed_on or local_today()
        fields["idea_id"] = idea_id
        fields["total_eur"] = sum((v for v in (data.flights_eur, data.stay_eur, data.other_eur) if v is not None), Decimal(0)).quantize(_CENT)
        price = await self._repo.create_price(fields)
        logger.info("Idea price logged: id=%d idea_id=%d source=%s", price.id, idea_id, price.source)
        return PriceRead.model_validate(price)

    async def get_prices(self, idea_id: int) -> tuple[list[PriceRead], PriceFigures] | None:
        idea = await self._repo.get_idea(idea_id)
        if idea is None:
            return None
        return [PriceRead.model_validate(p) for p in idea.prices], figures_for(idea)

    async def delete_price(self, idea_id: int, price_id: int) -> bool:
        price = await self._repo.get_price(price_id)
        if price is None or price.idea_id != idea_id:
            return False
        await self._repo.delete_price(price)
        logger.info("Idea price deleted: id=%d idea_id=%d", price_id, idea_id)
        return True

    # ---- the profile as this idea sees it ------------------------------------------

    async def _effective_profile(self, idea: TripIdea) -> EffectiveProfile:
        profile = await self._settings.get()
        reference = idea.window_start or local_today()
        people = [
            p.model_copy(update={"age": max(reference.year - p.birth_year, 0)}) for p in parse_people(profile.profile_people, reference)
            if idea.travelers and re.search(rf"\b{re.escape(p.relation)}\b", idea.travelers, re.IGNORECASE)
        ]
        with_kids = any(p.age <= KID_MAX_AGE for p in people)

        def pick(own, default):
            return ProfileValue(value=own if own is not None else default, source="idea" if own is not None else "profile")

        kids, adults = profile.profile_max_flight_hours_kids or None, profile.profile_max_flight_hours_adults or None
        if people:
            default_hours = kids if with_kids else adults
        else:
            limits = [h for h in (kids, adults) if h]
            default_hours = min(limits) if limits else None
        return EffectiveProfile(
            airports=pick(
                [a.strip().upper() for a in idea.airports.split(",") if a.strip()] if idea.airports is not None else None,
                [a.strip().upper() for a in profile.profile_airports.split(",") if a.strip()],
            ),
            # An override of 0 means "no limit for this idea".
            max_flight_hours=(
                ProfileValue(value=idea.max_flight_hours or None, source="idea") if idea.max_flight_hours is not None
                else ProfileValue(value=default_hours, source="profile")
            ),
            direct_only=pick(idea.direct_only, profile.profile_direct_only),
            likes=pick(_lines(idea.likes) if idea.likes is not None else None, _lines(profile.profile_likes)),
            dislikes=pick(_lines(idea.dislikes) if idea.dislikes is not None else None, _lines(profile.profile_dislikes)),
            notes=pick(idea.profile_notes, profile.profile_notes),
            travelers=people, with_kids=with_kids,
        )
