from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from travel_city_helpers import city_ref
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.ideas import prices as rules
from app.features.travel.ideas.schemas import IdeaCreate, IdeaFilters, IdeaUpdate, PriceCreate
from app.features.travel.ideas.service import IdeaService, figures_for
from app.features.travel.reminders import build_idea_reminders
from app.features.travel.settings_schemas import TravelSettingsRead

AUTH = {"Authorization": "Bearer test-api-token"}
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
D = Decimal


def _obs(id, total, observed_on=date(2026, 12, 1), depart=date(2027, 3, 10), ret=date(2027, 3, 14), parts=(True, True, False)):
    return rules.Observation(id=id, observed_on=observed_on, depart_date=depart, return_date=ret, city_id=None, total=D(total), parts=parts, source="web")


def _price(id, total, observed_on=date(2026, 12, 1), depart=date(2027, 3, 10), ret=date(2027, 3, 14), flights="100", stay="100", other=None):
    return SimpleNamespace(
        id=id, idea_id=1, observed_on=observed_on, depart_date=depart, return_date=ret, city_id=None,
        flights_eur=None if flights is None else D(flights), stay_eur=None if stay is None else D(stay), other_eur=None if other is None else D(other),
        total_eur=D(total), source="web", url=None, note=None, created_at=NOW, updated_at=NOW,
    )


def _idea(**kw):
    base = dict(
        id=1, title="Seville weekend", status="idea", dropped_reason=None, region=None, cities=[], window_start=date(2027, 3, 10),
        window_end=date(2027, 3, 20), nights_min=3, nights_max=4, season=None, year=None, strategy="plan", target_price_eur=None,
        target_discount_pct=None, travelers="partner, child", budget_eur=None, estimated_cost_eur=None, estimate_breakdown=None,
        estimated_on=None, notes=None, source="advisor", trip_id=None, tags=[], airports=None, max_flight_hours=None, direct_only=None,
        likes=None, dislikes=None, profile_notes=None, created_at=NOW, updated_at=NOW, prices=[],
    )
    base.update(kw)
    return SimpleNamespace(**base)


class TestPriceRules:
    def test_no_observation_is_reported_as_such(self):
        figures = rules.compute_figures([], None, None)
        assert figures.count == 0 and figures.latest is None and figures.target_met is None
        assert rules.compute_figures([], D("300"), None).target_met is False

    def test_lowest_latest_and_a_price_target(self):
        obs = [_obs(1, "400", date(2026, 11, 1)), _obs(2, "300", date(2026, 11, 8)), _obs(3, "350", date(2026, 11, 15))]
        figures = rules.compute_figures(obs, D("320"), None)
        assert figures.lowest.id == 2 and figures.latest.id == 3
        assert figures.target_met is False
        assert rules.compute_figures(obs[:2], D("320"), None).target_met is True

    def test_normal_needs_five_comparable_observations(self):
        four = [_obs(i, "300", date(2026, 11, i)) for i in range(1, 5)]
        figures = rules.compute_figures(four, None, None)
        assert figures.normal is None and not figures.normal_enough and figures.normal_count == 4
        assert any("Not enough data" in note for note in figures.notes)

    def test_normal_is_the_median_and_the_latest_is_compared_with_it(self):
        obs = [_obs(i, str(price), date(2026, 11, i)) for i, price in enumerate([300, 320, 340, 360, 380, 270], start=1)]
        figures = rules.compute_figures(obs, None, None)
        # Median of 300, 320, 340, 360, 380, 270 is 330; the latest (270) is 18.2% under it.
        assert figures.normal == D("330.00") and figures.normal_enough
        assert figures.latest_vs_normal_pct == D("-18.2")

    def test_a_discount_target_is_met_when_the_latest_is_far_enough_below_normal(self):
        obs = [_obs(i, str(price), date(2026, 11, i)) for i, price in enumerate([300, 320, 340, 360, 380, 250], start=1)]
        assert rules.compute_figures(obs, None, 20).target_met is True   # 250 <= 330 * 0.8
        assert rules.compute_figures(obs, None, 30).target_met is False

    def test_a_discount_target_waits_for_a_normal_price(self):
        figures = rules.compute_figures([_obs(1, "100")], None, 20)
        assert figures.target_met is False and any("discount target" in n for n in figures.notes)

    def test_flight_only_prices_are_not_compared_with_whole_trips(self):
        flights_only = [_obs(i, "80", date(2026, 11, i), parts=(True, False, False)) for i in range(1, 6)]
        whole = _obs(9, "400", date(2026, 11, 20))
        figures = rules.compute_figures([*flights_only, whole], None, None)
        assert figures.normal is None and figures.normal_count == 1

    def test_different_nights_or_months_are_other_baselines(self):
        a = [_obs(i, "300", date(2026, 11, i)) for i in range(1, 6)]
        longer = _obs(9, "900", date(2026, 11, 20), ret=date(2027, 3, 20))
        assert rules.compute_figures([*a, longer], None, None).normal is None


class TestSchemas:
    def test_window_needs_both_dates_in_order(self):
        with pytest.raises(ValidationError):
            IdeaCreate(title="x", window_start=date(2027, 3, 1))
        with pytest.raises(ValidationError):
            IdeaCreate(title="x", window_start=date(2027, 3, 5), window_end=date(2027, 3, 1))

    def test_nights_in_order(self):
        with pytest.raises(ValidationError):
            IdeaCreate(title="x", nights_min=5, nights_max=3)

    def test_tags_are_normalised_and_cities_deduplicated(self):
        data = IdeaCreate(title="x", tags=[" Ski ", "ski", "Family"], city_ids=[2, 2, 3])
        assert data.tags == ["ski", "family"] and data.city_ids == [2, 3]

    def test_booking_is_not_a_status_update(self):
        with pytest.raises(ValidationError):
            IdeaUpdate(status="booked")

    def test_a_price_needs_a_part_and_ordered_dates(self):
        with pytest.raises(ValidationError):
            PriceCreate(source="web")
        with pytest.raises(ValidationError):
            PriceCreate(flights_eur=D("10"), depart_date=date(2027, 3, 5), return_date=date(2027, 3, 1))
        with pytest.raises(ValidationError):
            PriceCreate(flights_eur=D("-1"))

    def test_a_price_url_must_be_http(self):
        with pytest.raises(ValidationError):
            PriceCreate(flights_eur=D("10"), url="ftp://x")


def _service(idea=None, **settings):
    service = IdeaService(MagicMock())
    service._repo = AsyncMock()
    service._repo.get_idea.return_value = idea
    service._tags = AsyncMock()
    service._tags.get_or_create_tags.return_value = []
    service._cities = AsyncMock()
    service._trips = AsyncMock()
    service._settings = AsyncMock()
    service._settings.get.return_value = TravelSettingsRead(
        airport_buffer_min=120, home_to_airport_min=45, profile_people="partner 1985\nchild 2019\ngrandparent 1955",
        profile_airports="lis, opo", profile_max_flight_hours_kids=4, profile_max_flight_hours_adults=8, profile_likes="beach\nold towns",
        **settings,
    )
    return service


class TestFigures:
    def test_figures_read_the_stored_prices(self):
        idea = _idea(prices=[_price(1, "300"), _price(2, "250", observed_on=date(2026, 12, 8))], target_price_eur=D("260"))
        figures = figures_for(idea)
        assert figures.count == 2 and figures.latest.id == 2 and figures.lowest.id == 2 and figures.target_met is True
        assert figures.latest.nights == 4


class TestEffectiveProfile:
    async def test_nothing_overridden_uses_the_profile_and_the_kids_limit_when_a_child_goes(self):
        profile = (await _service(_idea()).get_idea(1)).effective_profile
        assert profile.airports.value == ["LIS", "OPO"] and profile.airports.source == "profile"
        assert profile.with_kids is True
        assert profile.max_flight_hours.value == 4 and profile.max_flight_hours.source == "profile"
        assert [(p.relation, p.age) for p in profile.travelers] == [("partner", 42), ("child", 8)]  # ages on the window start (2027)

    async def test_without_a_child_the_adults_limit_applies(self):
        profile = (await _service(_idea(travelers="partner")).get_idea(1)).effective_profile
        assert profile.with_kids is False and profile.max_flight_hours.value == 8

    async def test_unknown_travelers_use_the_stricter_limit(self):
        profile = (await _service(_idea(travelers=None)).get_idea(1)).effective_profile
        assert profile.max_flight_hours.value == 4 and profile.travelers == []

    async def test_an_override_wins_and_says_so(self):
        idea = _idea(airports="opo", max_flight_hours=2, direct_only=True, likes="snow\nsleds")
        profile = (await _service(idea).get_idea(1)).effective_profile
        assert (profile.airports.value, profile.airports.source) == (["OPO"], "idea")
        assert (profile.max_flight_hours.value, profile.max_flight_hours.source) == (2, "idea")
        assert (profile.direct_only.value, profile.direct_only.source) == (True, "idea")
        assert profile.likes.value == ["snow", "sleds"] and profile.likes.source == "idea"
        assert profile.dislikes.source == "profile"

    async def test_an_override_of_zero_hours_means_no_limit_for_this_idea(self):
        profile = (await _service(_idea(max_flight_hours=0)).get_idea(1)).effective_profile
        assert profile.max_flight_hours.value is None and profile.max_flight_hours.source == "idea"

    async def test_a_relation_is_matched_as_a_whole_word(self):
        profile = (await _service(_idea(travelers="grandparents and the kid")).get_idea(1)).effective_profile
        assert profile.travelers == []  # "grandparents" is not the relation "grandparent", and "kid" is not "child"


class TestIdeaService:
    async def test_create_resolves_cities_and_tags(self):
        service = _service()
        service._cities.get_city.return_value = SimpleNamespace(id=3)
        service._repo.create_idea.return_value = _idea()
        await service.create_idea(IdeaCreate(title="Seville weekend", city_ids=[3], tags=["city break"]))
        fields, cities, _ = service._repo.create_idea.await_args.args
        assert fields["title"] == "Seville weekend" and "tags" not in fields and cities == [SimpleNamespace(id=3)]
        service._tags.get_or_create_tags.assert_awaited_once_with(["city break"])

    async def test_an_unknown_city_is_not_found(self):
        service = _service()
        service._cities.get_city.return_value = None
        with pytest.raises(TravelNotFoundError):
            await service.create_idea(IdeaCreate(title="x", city_ids=[99]))
        service._repo.create_idea.assert_not_awaited()

    async def test_update_of_an_unknown_idea_is_none(self):
        assert await _service(None).update_idea(1, IdeaUpdate(notes="x")) is None

    async def test_required_fields_cannot_be_cleared(self):
        with pytest.raises(ValueError):
            await _service(_idea()).update_idea(1, IdeaUpdate(title=None))

    async def test_a_window_half_set_on_update_is_refused(self):
        with pytest.raises(ValueError, match="go together"):
            await _service(_idea(window_start=None, window_end=None)).update_idea(1, IdeaUpdate(window_start=date(2027, 3, 1)))

    async def test_dropping_keeps_a_reason_and_other_statuses_clear_it(self):
        service = _service(_idea())
        service._repo.update_idea.return_value = _idea(status="dropped")
        await service.update_idea(1, IdeaUpdate(status="dropped", dropped_reason="too expensive"))
        assert service._repo.update_idea.await_args.args[1] == {"status": "dropped", "dropped_reason": "too expensive"}
        await service.update_idea(1, IdeaUpdate(status="shortlisted"))
        assert service._repo.update_idea.await_args.args[1]["dropped_reason"] is None

    async def test_reopening_a_booked_idea_forgets_its_trip(self):
        service = _service(_idea(status="booked", trip_id=5))
        service._repo.update_idea.return_value = _idea()
        await service.update_idea(1, IdeaUpdate(status="idea"))
        assert service._repo.update_idea.await_args.args[1]["trip_id"] is None

    async def test_booking_needs_an_existing_trip(self):
        service = _service(_idea())
        service._trips.get_trip.return_value = None
        with pytest.raises(TravelNotFoundError):
            await service.book_idea(1, 9)
        service._trips.get_trip.return_value = SimpleNamespace(id=9)
        service._repo.update_idea.return_value = _idea(status="booked", trip_id=9)
        await service.book_idea(1, 9)
        assert service._repo.update_idea.await_args.args[1] == {"status": "booked", "trip_id": 9, "dropped_reason": None}

    async def test_a_logged_price_sums_its_parts_and_defaults_to_today(self):
        service = _service(_idea())
        service._repo.create_price.return_value = _price(4, "412.50")
        with patch("app.features.travel.ideas.service.local_today", return_value=date(2026, 12, 15)):
            await service.add_price(1, PriceCreate(flights_eur=D("120.25"), stay_eur=D("200"), other_eur=D("92.25"), source="booking"))
        fields = service._repo.create_price.await_args.args[0]
        assert fields["total_eur"] == D("412.50") and fields["observed_on"] == date(2026, 12, 15) and fields["idea_id"] == 1

    async def test_a_flight_only_price_is_a_price(self):
        service = _service(_idea())
        service._repo.create_price.return_value = _price(4, "80", stay=None)
        await service.add_price(1, PriceCreate(flights_eur=D("80"), source="google_flights_alert"))
        assert service._repo.create_price.await_args.args[0]["total_eur"] == D("80.00")

    async def test_price_of_an_unknown_idea_or_city_is_not_found(self):
        with pytest.raises(TravelNotFoundError):
            await _service(None).add_price(1, PriceCreate(flights_eur=D("1")))
        service = _service(_idea())
        service._cities.get_city.return_value = None
        with pytest.raises(TravelNotFoundError):
            await service.add_price(1, PriceCreate(flights_eur=D("1"), city_id=9))

    async def test_a_price_of_another_idea_is_not_deleted(self):
        service = _service(_idea())
        service._repo.get_price.return_value = _price(4, "80")  # idea_id 1
        assert await service.delete_price(2, 4) is False
        assert await service.delete_price(1, 4) is True

    async def test_the_target_met_filter_and_paging_are_applied_after_the_figures(self):
        met = _idea(id=1, target_price_eur=D("300"), prices=[_price(1, "250")])
        not_met = _idea(id=2, target_price_eur=D("200"), prices=[_price(2, "250")])
        no_target = _idea(id=3)
        service = _service()
        service._repo.get_ideas.return_value = [met, not_met, no_target]
        found = await service.get_ideas(IdeaFilters(status="active", target_met=True))
        assert [i.id for i in found] == [1]
        found = await service.get_ideas(IdeaFilters(status="active", limit=2, offset=1))
        assert [i.id for i in found] == [2, 3]


class TestIdeaReminders:
    TODAY = date(2026, 12, 15)

    def _met(self, **kw):
        return _idea(target_price_eur=D("300"), prices=[_price(7, "250", observed_on=date(2026, 12, 14))], **kw)

    def test_a_fresh_price_meeting_the_target_is_announced_once_per_price(self):
        [reminder] = build_idea_reminders([self._met()], self.TODAY)
        assert (reminder.kind, reminder.entity_id) == ("travel_idea_target_met", 7)
        assert "250 EUR" in reminder.text and "Seville weekend" in reminder.text and reminder.dedup_days > 1

    def test_a_stale_price_a_dropped_idea_or_no_target_is_silent(self):
        stale = _idea(target_price_eur=D("300"), prices=[_price(7, "250", observed_on=date(2026, 12, 1))])
        assert build_idea_reminders([stale], self.TODAY) == []
        assert build_idea_reminders([self._met(status="dropped")], self.TODAY) == []
        assert build_idea_reminders([self._met(status="booked")], self.TODAY) == []
        assert build_idea_reminders([_idea(prices=[_price(7, "250", observed_on=date(2026, 12, 14))])], self.TODAY) == []

    def test_a_price_over_the_target_is_silent(self):
        assert build_idea_reminders([_idea(target_price_eur=D("200"), prices=[_price(7, "250", observed_on=date(2026, 12, 14))])], self.TODAY) == []


@pytest.fixture
def ideas_api():
    import app.dependencies as deps
    from app.main import app

    service = AsyncMock()
    app.dependency_overrides[deps.get_idea_service] = lambda: service
    yield TestClient(app), service
    app.dependency_overrides.clear()


class TestIdeasApi:
    def test_list_passes_the_filters(self, ideas_api):
        client, service = ideas_api
        service.get_ideas.return_value = []
        assert client.get("/travel/ideas?status=all&strategy=price_target&season=winter&year=2027&city=3&tag=ski&target_met=true", headers=AUTH).json() == []
        filters = service.get_ideas.await_args.args[0]
        assert (filters.status, filters.strategy, filters.season, filters.year, filters.city, filters.tag, filters.target_met) == (
            "all", "price_target", "winter", 2027, 3, ["ski"], True)

    def test_list_defaults_to_the_active_ideas(self, ideas_api):
        client, service = ideas_api
        service.get_ideas.return_value = []
        client.get("/travel/ideas", headers=AUTH)
        assert service.get_ideas.await_args.args[0].status == "active"

    def test_bad_filter_values_are_422(self, ideas_api):
        client, _ = ideas_api
        assert client.get("/travel/ideas?status=bogus", headers=AUTH).status_code == 422
        assert client.get("/travel/ideas?strategy=bogus", headers=AUTH).status_code == 422

    def test_create_validates_the_body(self, ideas_api):
        client, service = ideas_api
        assert client.post("/travel/ideas", headers=AUTH, json={"title": "x", "window_start": "2027-03-01"}).status_code == 422
        assert client.post("/travel/ideas", headers=AUTH, json={"title": "x", "strategy": "bogus"}).status_code == 422
        service.create_idea.assert_not_awaited()

    def test_create_with_an_unknown_city_is_404(self, ideas_api):
        client, service = ideas_api
        service.create_idea.side_effect = TravelNotFoundError("City 9 not found")
        assert client.post("/travel/ideas", headers=AUTH, json={"title": "x", "city_ids": [9]}).status_code == 404

    def test_unknown_idea_is_404_everywhere(self, ideas_api):
        client, service = ideas_api
        service.get_idea.return_value = None
        service.update_idea.return_value = None
        service.book_idea.return_value = None
        service.delete_idea.return_value = False
        service.get_prices.return_value = None
        service.delete_price.return_value = False
        assert client.get("/travel/ideas/9", headers=AUTH).status_code == 404
        assert client.patch("/travel/ideas/9", headers=AUTH, json={"notes": "x"}).status_code == 404
        assert client.post("/travel/ideas/9/book", headers=AUTH, json={"trip_id": 1}).status_code == 404
        assert client.delete("/travel/ideas/9", headers=AUTH).status_code == 404
        assert client.get("/travel/ideas/9/prices", headers=AUTH).status_code == 404
        assert client.delete("/travel/ideas/9/prices/1", headers=AUTH).status_code == 404

    def test_update_with_an_inconsistent_window_is_422(self, ideas_api):
        client, service = ideas_api
        service.update_idea.side_effect = ValueError("window_start and window_end go together")
        assert client.patch("/travel/ideas/1", headers=AUTH, json={"window_start": "2027-03-01"}).status_code == 422

    def test_booking_status_is_refused_on_update(self, ideas_api):
        client, service = ideas_api
        assert client.patch("/travel/ideas/1", headers=AUTH, json={"status": "booked"}).status_code == 422
        service.update_idea.assert_not_awaited()

    def test_a_price_without_a_part_is_422(self, ideas_api):
        client, service = ideas_api
        assert client.post("/travel/ideas/1/prices", headers=AUTH, json={"source": "web"}).status_code == 422
        service.add_price.assert_not_awaited()

    def test_requires_auth(self, ideas_api):
        client, _ = ideas_api
        assert client.get("/travel/ideas").status_code == 403


class TestIdeaCommand:
    @pytest.fixture
    def services(self):
        from app.assistant.commands.handlers.travel import TravelServices

        s = TravelServices(
            trips=AsyncMock(), legs=AsyncMock(), stays=AsyncMock(), travelers=AsyncMock(), places=AsyncMock(), visits=AsyncMock(),
            links=AsyncMock(), default_tags=AsyncMock(), recap=AsyncMock(), forecast=AsyncMock(), cities=AsyncMock(),
            ideas=AsyncMock(), web_links=AsyncMock(),
        )
        s.cities.get_cities.return_value = [SimpleNamespace(id=3, name="Seville", country=SimpleNamespace(name="Spain"))]
        return s

    async def _run(self, command, args, services):
        from app.assistant.commands.handlers.travel import handle_travel

        return await handle_travel("travel_idea", command, args, services)

    async def test_add_builds_the_idea_from_the_flags(self, services):
        services.ideas.create_idea.return_value = SimpleNamespace(id=5, title="Seville weekend")
        await self._run("add", {
            "title": "Seville weekend", "cities": "Seville, 8", "from": "2027-03-10", "to": "2027-03-20", "nights_min": "3",
            "strategy": "price_target", "target_price": "400", "budget": "900", "tags": "city break, family", "direct_only": "true",
        }, services)
        data = services.ideas.create_idea.await_args.args[0]
        assert data.title == "Seville weekend" and data.city_ids == [3, 8] and data.window_start == date(2027, 3, 10)
        assert data.nights_min == 3 and data.strategy == "price_target" and data.target_price_eur == D("400")
        assert data.budget_eur == D("900") and data.tags == ["city break", "family"] and data.direct_only is True

    async def test_update_clears_a_field_with_an_empty_value(self, services):
        services.ideas.update_idea.return_value = SimpleNamespace(id=5)
        await self._run("update", {"id": "5", "target_price": "", "airports": "", "max_flight_hours": "3"}, services)
        update = services.ideas.update_idea.await_args.args[1]
        assert update.model_dump(exclude_unset=True) == {"target_price_eur": None, "airports": None, "max_flight_hours": 3}

    async def test_update_with_nothing_is_a_400(self, services):
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as err:
            await self._run("update", {"id": "5"}, services)
        assert err.value.status_code == 400

    async def test_shortlist_and_drop_set_the_status(self, services):
        services.ideas.update_idea.return_value = SimpleNamespace(id=5, status="dropped")
        await self._run("drop", {"id": "5", "reason": "too far"}, services)
        assert services.ideas.update_idea.await_args.args[1].model_dump(exclude_unset=True) == {"status": "dropped", "dropped_reason": "too far"}
        await self._run("shortlist", {"id": "5"}, services)
        assert services.ideas.update_idea.await_args.args[1].model_dump(exclude_unset=True) == {"status": "shortlisted"}

    async def test_book_resolves_the_trip(self, services):
        services.trips.get_trip.return_value = SimpleNamespace(id=9)
        services.ideas.book_idea.return_value = SimpleNamespace(id=5)
        await self._run("book", {"id": "5", "trip": "9"}, services)
        services.ideas.book_idea.assert_awaited_once_with(5, 9)

    async def test_price_logs_the_parts(self, services):
        services.ideas.add_price.return_value = SimpleNamespace(id=1, total_eur=D("300"))
        await self._run("price", {"id": "5", "flights": "120", "stay": "180", "depart": "2027-03-10", "return": "2027-03-14", "source": "booking", "city": "Seville"}, services)
        data = services.ideas.add_price.await_args.args[1]
        assert (data.flights_eur, data.stay_eur, data.depart_date, data.source, data.city_id) == (D("120"), D("180"), date(2027, 3, 10), "booking", 3)

    async def test_an_unknown_idea_is_a_404(self, services):
        from fastapi import HTTPException

        services.ideas.get_idea.return_value = None
        with pytest.raises(HTTPException) as err:
            await self._run("get", {"id": "9"}, services)
        assert err.value.status_code == 404

    async def test_list_returns_a_summary_with_the_latest_price_and_target(self, services):
        from app.features.travel.ideas.schemas import IdeaRead

        idea = IdeaRead.model_validate(_idea(cities=[SimpleNamespace(id=3, name="Seville", country=SimpleNamespace(id=1, name="Spain", code=None))], target_price_eur=D("300"), prices=[_price(1, "250")]))
        idea.figures = figures_for(_idea(target_price_eur=D("300"), prices=[_price(1, "250")]))
        services.ideas.get_ideas.return_value = [idea]
        result = await self._run("list", {"status": "all"}, services)
        assert result["count"] == 1
        row = result["ideas"][0]
        assert row["latest_price_eur"] == D("250") and row["target_met"] is True and row["cities"] == ["Seville (Spain)"]
        assert services.ideas.get_ideas.await_args.args[0].status == "all"

    async def test_a_link_can_belong_to_an_idea(self, services):
        from app.features.travel.links.schemas import WebLinkRead

        services.web_links.create_idea_link.return_value = WebLinkRead(
            id=1, trip_id=None, place_id=None, idea_id=5, url="https://example.com/deal", kind="website", title=None,
            description=None, image_url=None, notes=None, created_at=NOW, updated_at=NOW,
        )
        from app.assistant.commands.handlers.travel import handle_travel

        await handle_travel("travel_link", "add", {"idea": "5", "url": "https://example.com/deal"}, services)
        assert services.web_links.create_idea_link.await_args.args[0] == 5


class TestIdeaLinksApi:
    @pytest.fixture
    def links_api(self):
        import app.dependencies as deps
        from app.main import app

        service = AsyncMock()
        app.dependency_overrides[deps.get_web_link_service] = lambda: service
        yield TestClient(app), service
        app.dependency_overrides.clear()

    def test_list_and_create_on_an_idea(self, links_api):
        client, service = links_api
        service.get_idea_links.return_value = []
        assert client.get("/travel/ideas/5/links", headers=AUTH).json() == []
        service.create_idea_link.side_effect = TravelNotFoundError("Idea 9 not found")
        assert client.post("/travel/ideas/9/links", headers=AUTH, json={"url": "https://example.com/a"}).status_code == 404
        service.get_idea_links.side_effect = TravelNotFoundError("Idea 9 not found")
        assert client.get("/travel/ideas/9/links", headers=AUTH).status_code == 404

    def test_a_duplicate_is_409(self, links_api):
        from app.features.travel.errors import TravelConflictError

        client, service = links_api
        service.create_idea_link.side_effect = TravelConflictError("This link is already saved here")
        assert client.post("/travel/ideas/5/links", headers=AUTH, json={"url": "https://example.com/a"}).status_code == 409
