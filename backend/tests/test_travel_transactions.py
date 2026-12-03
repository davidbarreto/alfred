from datetime import date, datetime, time, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.dialects import postgresql

from app.features.finance.tags.names import merge_tag_names
from app.features.finance.transactions.schemas import TransactionCreate
from app.features.travel.settings_schemas import TravelSettingsRead
from app.features.travel.calendar_import.service import CalendarImportService
from app.features.travel.default_tags import (
    TRIP_REVIEW_TAG,
    TripDefaultTagService,
    TripTagWindow,
    TripTagWindows,
    city_tag_groups,
    city_tag_names,
    city_tags,
    country_tag_groups,
    country_tag_names,
    parse_default_tag_names,
    stay_window,
)
from app.features.travel.errors import TravelConflictError, TravelNotFoundError
from app.features.travel.legs.schemas import LegCreate
from app.features.travel.legs.service import LegService
from app.features.travel.stays.schemas import StayCreate
from app.features.travel.stays.service import StayService
from app.features.travel.transaction_links.repository import TransactionLinkRepository
from app.features.travel.transaction_links.schemas import ApplyTripTagsItem
from app.features.travel.transaction_links.service import TransactionLinkService, TransferNotLinkableError


class TestParseDefaultTagNames:
    def test_splits_trims_and_lowercases_and_dedupes(self):
        assert parse_default_tag_names(" Travel, hotel ,, TRAVEL,Hotel") == ["travel", "hotel"]

    def test_empty_and_none(self):
        assert parse_default_tag_names(None) == []
        assert parse_default_tag_names(" , ") == []


class TestMergeTagNames:
    def test_first_spelling_wins_across_groups(self):
        assert merge_tag_names(["Travel"], ["travel", "Rome"], [" Rome ", "Hotel"]) == ["Travel", "Rome", "Hotel"]

    def test_blank_names_are_dropped(self):
        assert merge_tag_names([], ["", "  "]) == []


class TestTripTagWindows:
    windows = TripTagWindows([
        TripTagWindow(date(2026, 12, 17), date(2026, 12, 24), ["Travel", "Hotel"]),
        TripTagWindow(date(2026, 12, 20), date(2026, 12, 22), ["travel", "Rome"]),
    ])

    def test_expense_inside_the_trip_gets_its_tags(self):
        assert self.windows.names_for(date(2026, 12, 18), "expense") == ["Travel", "Hotel"]

    def test_overlapping_trips_merge_without_duplicates(self):
        assert self.windows.names_for(date(2026, 12, 21), "expense") == ["Travel", "Hotel", "Rome"]

    def test_bounds_are_inclusive_and_outside_is_empty(self):
        assert self.windows.names_for(date(2026, 12, 24), "expense") == ["Travel", "Hotel"]
        assert self.windows.names_for(date(2026, 12, 25), "expense") == []
        assert self.windows.names_for(date(2026, 12, 16), "expense") == []

    @pytest.mark.parametrize("kind", ["income", "transfer"])
    def test_only_expenses_are_stamped(self, kind):
        assert self.windows.names_for(date(2026, 12, 18), kind) == []


@pytest.fixture
def tag_service():
    svc = TripDefaultTagService(AsyncMock())
    svc._trip_repo = AsyncMock()
    svc._trip_repo.get_trips_in_window.return_value = []
    svc._stay_repo = AsyncMock()
    svc._stay_repo.get_stays_between.return_value = []
    svc._stay_repo.get_stays.return_value = []
    svc._tag_repo = AsyncMock()
    svc._tag_repo.resolve_tags.side_effect = lambda names: [_tag(n) for n in names]
    svc._link_repo = AsyncMock()
    svc._link_repo.get_linked_cities.return_value = {}
    svc._link_repo.get_expenses_between.return_value = []
    svc._link_repo.get_expenses.return_value = []
    svc._link_repo.get_trip_linked_ids.return_value = set()
    svc._link_repo.get_linked_trip_ids.return_value = set()
    svc._link_repo.count_home_repeats.return_value = {}
    svc._residence_repo = AsyncMock()
    svc._residence_repo.get_all.return_value = []
    svc._place_repo = AsyncMock()
    svc._place_repo.get_home.return_value = SimpleNamespace(city_id=99)
    return svc


SPAIN = SimpleNamespace(name="Spain", default_tag_names=None)
FINLAND = SimpleNamespace(name="Finland", default_tag_names=None)


def _city(id=4, name="Valencia", default_tag_names=None, country=SPAIN):
    return SimpleNamespace(id=id, name=name, default_tag_names=default_tag_names, country=country)


def _stay(id=1, city=None, check_in=datetime(2026, 8, 23, 15, tzinfo=timezone.utc),
          check_out=datetime(2026, 8, 26, 10, tzinfo=timezone.utc), zone="Europe/Madrid"):
    city = city or _city()
    return SimpleNamespace(id=id, check_in_at=check_in, check_out_at=check_out, timezone=zone,
                           place=SimpleNamespace(city_id=city.id, city=city))


def _lived(from_date, to_date=None, city_id=4):
    return SimpleNamespace(city_id=city_id, from_date=from_date, to_date=to_date, born=False)


def _tag(name):
    return SimpleNamespace(name=name)


def _expense(id=1, day=date(2026, 8, 26), tags=(), bank_description=None, currency="EUR"):
    return SimpleNamespace(id=id, date=datetime.combine(day, time(0, 0)), tags=[_tag(n) for n in tags],
                           bank_description=bank_description, description=None, merchant=None,
                           amount=Decimal("4.20"), currency=currency, category=None)


MADRID = _city(5, "Madrid")
LEON = _city(6, "León")


def _moving_day_windows(**kw):
    """Valencia 23-26 Aug, then Madrid 26-28 Aug: the 26th is shared."""
    madrid = _stay(2, city=kw.get("second", MADRID), check_in=datetime(2026, 8, 26, 15, tzinfo=timezone.utc),
                   check_out=datetime(2026, 8, 28, 10, tzinfo=timezone.utc))
    return TripTagWindows(
        [TripTagWindow(date(2026, 8, 20), date(2026, 8, 30), ["2026", "travel"])],
        [stay_window(_stay(), [], None), stay_window(madrid, [], None)],
    )


class TestCityTags:
    def test_name_lowercase_without_accents_then_default_tags_without_repeats(self):
        assert city_tag_names(_city(name=" Valencia ", default_tag_names="Spain, valencia")) == ["valencia", "spain"]
        assert city_tag_names(LEON) == ["leon"]

    def test_spend_counts_the_name_tag_only(self):
        assert city_tag_groups(_city(default_tag_names="Spain, Beach")) == [["valencia"]]
        assert city_tag_groups(LEON) == [["leon"]]

    def test_country_tags_are_its_plain_name_then_its_extras(self):
        assert country_tag_names(SimpleNamespace(name="United Kingdom", default_tag_names="UK, united kingdom")) == ["united kingdom", "uk"]
        assert country_tag_names(SimpleNamespace(name="Österreich", default_tag_names=None)) == ["osterreich"]
        assert country_tag_names(None) == []

    def test_country_spend_counts_its_name_or_any_city_name(self):
        country = SimpleNamespace(name="España", default_tag_names="iberia")
        assert country_tag_groups(country, [MADRID, LEON]) == [["espana"], ["madrid"], ["leon"]]

    def test_city_tags_carry_the_country_extras_and_the_old_accented_spelling(self):
        tags = city_tags(_city(6, "León", default_tag_names="mountains", country=SimpleNamespace(name="Spain", default_tag_names="iberia")))
        assert tags.all_names == ["leon", "mountains", "spain", "iberia"]
        assert tags.stale == ("león",)

    def test_stay_window_runs_from_check_in_to_check_out_day_in_the_stay_zone(self):
        # 23:30 UTC on the 25th is already the 26th in Madrid.
        window = stay_window(_stay(check_out=datetime(2026, 8, 25, 23, 30, tzinfo=timezone.utc)), [], None)
        assert (window.start, window.end) == (date(2026, 8, 23), date(2026, 8, 26))
        windows = TripTagWindows([], [window])
        assert windows.where(date(2026, 8, 26)) == ["valencia", "spain"]
        assert windows.names_for(date(2026, 8, 27), "expense") == []
        assert windows.names_for(date(2026, 8, 24), "income") == []

    def test_no_window_for_the_home_city(self):
        assert stay_window(_stay(), [], home_city_id=4) is None

    def test_days_lived_in_the_city_are_left_out(self):
        window = stay_window(_stay(), [_lived(date(2026, 8, 25))], None)
        assert not window.covers(date(2026, 8, 25)) and window.covers(date(2026, 8, 24))
        assert TripTagWindows([], [window]).names_for(date(2026, 8, 25), "expense") == []
        assert stay_window(_stay(), [_lived(None, date(2027, 1, 1))], None) is None


class TestWhere:
    def test_a_day_with_one_stay_city_gets_that_city_and_country(self):
        assert _moving_day_windows().names_for(date(2026, 8, 24), "expense") == ["2026", "travel", "valencia", "spain"]

    def test_a_day_shared_by_two_cities_is_for_review(self):
        assert _moving_day_windows().where(date(2026, 8, 26)) == [TRIP_REVIEW_TAG]
        windows = _moving_day_windows(second=_city(7, "Rovaniemi", country=FINLAND))
        assert windows.where(date(2026, 8, 26)) == [TRIP_REVIEW_TAG]

    def test_a_day_with_no_stay_has_no_place(self):
        assert _moving_day_windows().where(date(2026, 8, 21)) == []
        assert _moving_day_windows().names_for(date(2026, 8, 21), "expense") == ["2026", "travel"]

    def test_outside_every_trip_nothing_is_offered(self):
        assert _moving_day_windows().names_for(date(2026, 9, 2), "expense") == []

    def test_a_link_wins_over_the_day(self):
        rovaniemi = city_tags(_city(7, "Rovaniemi", country=FINLAND))
        assert _moving_day_windows().where(date(2026, 8, 24), linked=[rovaniemi]) == ["rovaniemi", "finland"]
        # A leg back home: no place at all.
        assert _moving_day_windows().where(date(2026, 8, 24), linked=[None]) == []
        # Links to two cities are not certain.
        assert _moving_day_windows().where(date(2026, 8, 24), linked=[rovaniemi, city_tags(MADRID)]) == [TRIP_REVIEW_TAG]

    def test_vocabulary_holds_every_place_tag_old_spelling_and_the_review_tags(self):
        windows = _moving_day_windows(second=LEON)
        assert windows.place_vocabulary() == {TRIP_REVIEW_TAG, "pending-city", "valencia", "leon", "león", "spain"}


def _trip(**kw):
    base = dict(id=1, start_date=date(2026, 12, 17), end_date=date(2026, 12, 24), default_tag_names="Travel, Hotel")
    base.update(kw)
    return SimpleNamespace(**base)


def _summer_trip(**kw):
    return _trip(start_date=date(2026, 8, 20), end_date=date(2026, 8, 30), default_tag_names="2026, Travel", **kw)


class TestTripDefaultTagService:
    async def test_windows_skip_trips_without_default_tags(self, tag_service):
        tag_service._trip_repo.get_trips_in_window.return_value = [_summer_trip(), _trip(id=2, default_tag_names=None)]
        windows = await tag_service.windows_for(date(2026, 8, 1), date(2026, 8, 31))
        assert windows.names_for(date(2026, 8, 21), "expense") == ["2026", "travel"]

    async def test_names_for_one_day_queries_that_day(self, tag_service):
        _two_cities(tag_service)
        assert await tag_service.names_for(date(2026, 8, 26), "expense") == ["2026", "travel", TRIP_REVIEW_TAG]
        assert tag_service._trip_repo.get_trips_in_window.await_args.args == (date(2026, 8, 26), date(2026, 8, 26))

    async def test_windows_leave_out_the_home_city(self, tag_service):
        tag_service._trip_repo.get_trips_in_window.return_value = [_summer_trip()]
        tag_service._stay_repo.get_stays_between.return_value = [_stay(), _stay(2, city=_city(99, "Hometown"))]
        windows = await tag_service.windows_for(date(2026, 8, 1), date(2026, 8, 31))
        assert windows.names_for(date(2026, 8, 24), "expense") == ["2026", "travel", "valencia", "spain"]
        start, end = tag_service._stay_repo.get_stays_between.await_args.args
        assert (start, end) == (datetime(2026, 7, 31, tzinfo=timezone.utc), datetime(2026, 9, 2, tzinfo=timezone.utc))

    async def test_suggest_offers_each_trip_day_expense_its_tags(self, tag_service):
        _two_cities(tag_service)
        found = await tag_service.suggest([
            (date(2026, 8, 24), "expense"), (date(2026, 8, 26), "expense"), (date(2026, 8, 24), "income"),
            (date(2026, 9, 9), "expense"),
        ])
        assert found == [["2026", "travel", "valencia", "spain"], ["2026", "travel", TRIP_REVIEW_TAG], [], []]

    async def test_suggest_without_expenses_asks_nothing(self, tag_service):
        assert await tag_service.suggest([(date(2026, 8, 24), "transfer")]) == [[]]
        tag_service._trip_repo.get_trips_in_window.assert_not_awaited()

    async def test_preview_lists_every_expense_of_the_widened_dates_with_its_starting_place(self, tag_service):
        _two_cities(tag_service)
        valencia_day = _expense(1, day=date(2026, 8, 24))
        moving_day = _expense(2)
        picked = _expense(3, tags=["madrid", "food"])
        review = _expense(4, day=date(2026, 8, 18), tags=["pending-city"])
        linked = _expense(5, day=date(2026, 8, 21))
        tag_service._link_repo.get_expenses_between.return_value = [review, linked, valencia_day, moving_day, picked]
        tag_service._link_repo.get_linked_cities.return_value = {5: [_city(7, "Rovaniemi", country=FINLAND)]}

        preview = await tag_service.preview(1, before=2, after=1)

        places = {c.transaction_id: c.place for c in preview.candidates}
        assert places == {1: "4", 2: "review", 3: "5", 4: "review", 5: "7"}
        assert {c.id: c.tags for c in preview.cities} == {
            4: ["valencia", "spain"], 5: ["madrid", "spain"], 7: ["rovaniemi", "finland"],
        }
        assert (preview.first, preview.last, preview.tags) == (date(2026, 8, 18), date(2026, 8, 31), ["2026", "travel"])
        start, end = tag_service._link_repo.get_expenses_between.await_args.args
        assert (start, end) == (datetime(2026, 8, 18), datetime(2026, 9, 1))

    async def test_preview_refuses_a_window_too_wide(self, tag_service):
        _two_cities(tag_service)
        with pytest.raises(ValueError):
            await tag_service.preview(1, before=32)

    async def test_apply_tags_the_marked_with_their_place_and_leaves_unmarked_alone(self, tag_service):
        _two_cities(tag_service)
        moving_day = _expense(1, tags=["pending-city", "food"])
        chosen = _expense(2, tags=["valencia", "spain"])
        gym = _expense(3, day=date(2026, 8, 24), tags=["2026", "travel", "valencia", "spain", "sport"])
        other_trip = _expense(4, day=date(2026, 8, 24), tags=["2026", "prague"])
        tag_service._link_repo.get_expenses_between.return_value = [moving_day, chosen, gym, other_trip]

        result = await tag_service.apply(1, [
            ApplyTripTagsItem(transaction_id=1), ApplyTripTagsItem(transaction_id=2, place="5"),
            ApplyTripTagsItem(transaction_id=3, marked=False), ApplyTripTagsItem(transaction_id=4, marked=False),
        ])

        assert {t.name for t in moving_day.tags} == {"food", "2026", "travel", TRIP_REVIEW_TAG}
        assert {t.name for t in chosen.tags} == {"spain", "2026", "travel", "madrid"}
        assert [t.name for t in gym.tags] == ["2026", "travel", "valencia", "spain", "sport"]
        assert [t.name for t in other_trip.tags] == ["2026", "prague"]
        assert (result.tagged, result.tags) == (2, ["2026", "travel"])

    async def test_apply_no_place_takes_the_place_tags_off(self, tag_service):
        _two_cities(tag_service)
        txn = _expense(1, day=date(2026, 8, 24), tags=["valencia", "spain"])
        tag_service._link_repo.get_expenses_between.return_value = [txn]
        await tag_service.apply(1, [ApplyTripTagsItem(transaction_id=1, place="none")])
        assert {t.name for t in txn.tags} == {"2026", "travel"}

    async def test_apply_refuses_charges_outside_the_dates_and_unknown_cities(self, tag_service):
        _two_cities(tag_service)
        tag_service._link_repo.get_expenses_between.return_value = [_expense(1)]
        with pytest.raises(ValueError, match="9"):
            await tag_service.apply(1, [ApplyTripTagsItem(transaction_id=9)])
        with pytest.raises(ValueError, match="City 77"):
            await tag_service.apply(1, [ApplyTripTagsItem(transaction_id=1, place="77")])

    async def test_apply_unknown_trip(self, tag_service):
        tag_service._trip_repo.get_trip.return_value = None
        with pytest.raises(TravelNotFoundError):
            await tag_service.apply(9, [])
        with pytest.raises(TravelNotFoundError):
            await tag_service.preview(9)

    async def test_linking_gives_the_trip_tags_and_the_link_city_whatever_the_date(self, tag_service):
        txn = _expense(day=date(2026, 5, 2), tags=["valencia", "food"])
        tag_service._link_repo.get_expense.return_value = txn
        tag_service._link_repo.get_linked_trip_ids.return_value = {1}
        tag_service._trip_repo.get_trip.return_value = _summer_trip()
        tag_service._link_repo.get_linked_cities.return_value = {1: [MADRID]}

        await tag_service.retag_transaction(1)

        assert {t.name for t in txn.tags} == {"food", "valencia", "2026", "travel", "madrid", "spain"}

    async def test_links_to_two_cities_are_for_review(self, tag_service):
        _two_cities(tag_service)
        txn = _expense(day=date(2026, 8, 24), tags=["valencia", "spain"])
        tag_service._link_repo.get_expense.return_value = txn
        tag_service._link_repo.get_linked_trip_ids.return_value = {1}
        tag_service._link_repo.get_linked_cities.return_value = {1: [MADRID, _city()]}

        await tag_service.retag_transaction(1)

        assert {t.name for t in txn.tags} == {"2026", "travel", TRIP_REVIEW_TAG}

    async def test_a_charge_linked_to_the_leg_home_has_no_place(self, tag_service):
        _two_cities(tag_service)
        txn = _expense(day=date(2026, 8, 24), tags=["valencia", "spain"])
        tag_service._link_repo.get_expense.return_value = txn
        tag_service._link_repo.get_linked_trip_ids.return_value = {1}
        tag_service._link_repo.get_linked_cities.return_value = {1: [_city(99, "Hometown")]}

        await tag_service.retag_transaction(1)

        assert {t.name for t in txn.tags} == {"2026", "travel"}

    async def test_unlinked_or_missing_charges_are_left_alone(self, tag_service):
        txn = _expense(day=date(2026, 8, 24), tags=["2026", "travel", "valencia"])
        tag_service._link_repo.get_expense.return_value = txn
        await tag_service.retag_transaction(1)
        assert [t.name for t in txn.tags] == ["2026", "travel", "valencia"]
        tag_service._link_repo.get_expense.return_value = None
        await tag_service.retag_transaction(1)
        tag_service._tag_repo.resolve_tags.assert_not_awaited()


def _two_cities(tag_service):
    """The summer trip (20-30 Aug) with Valencia 23-26 Aug then Madrid 26-28 Aug."""
    madrid = _stay(2, city=MADRID, check_in=datetime(2026, 8, 26, 15, tzinfo=timezone.utc),
                   check_out=datetime(2026, 8, 28, 10, tzinfo=timezone.utc))
    tag_service._trip_repo.get_trip.return_value = _summer_trip()
    tag_service._trip_repo.get_trips_in_window.return_value = [_summer_trip()]
    tag_service._stay_repo.get_stays.return_value = [_stay(), madrid]
    tag_service._stay_repo.get_stays_between.return_value = [_stay(), madrid]


class TestLinkRepositorySql:
    async def test_linked_trip_ids_sql(self):
        sql = await _sql(lambda repo: repo.get_linked_trip_ids(9))
        assert "travel.legs.trip_id" in sql and "travel.stays.trip_id" in sql and "travel.visits.trip_id" in sql


class TestManualTransactionHook:
    @staticmethod
    def _service():
        from app.features.finance.transactions.service import TransactionService

        svc = TransactionService.__new__(TransactionService)
        svc._repo = AsyncMock()
        svc._account_repo = AsyncMock()
        svc._fx = AsyncMock()
        svc._fx.convert_to_eur.return_value = None
        svc._trip_tags = AsyncMock()
        svc._trip_tags.names_for.return_value = ["Travel", "Hotel"]
        svc._repo.create.return_value = SimpleNamespace(
            id=1, account_id=1, date=datetime(2026, 12, 18), amount=Decimal("10"), currency="EUR", amount_eur=None,
            type="expense", category_id=None, description=None, bank_description=None, note=None, merchant="M",
            source=None, counterpart_account_id=None, counterpart_transaction_id=None, balance_after=None,
            import_batch_id=None, installment_plan_id=None, tags=[], created_at=datetime(2026, 12, 18),
        )
        return svc

    async def test_expense_in_a_trip_picks_up_the_trip_tags(self):
        svc = self._service()
        await svc.create(TransactionCreate(
            account_id=1, date=datetime(2026, 12, 18), amount=Decimal("10"), currency="EUR", type="expense", tags=["travel", "Rome"],
        ))
        created = svc._repo.create.await_args.args[0]
        assert created.tags == ["travel", "Rome", "Hotel"]
        svc._trip_tags.names_for.assert_awaited_once_with(date(2026, 12, 18), "expense")

    async def test_unticked_trip_tags_are_not_added(self):
        svc = self._service()
        await svc.create(TransactionCreate(
            account_id=1, date=datetime(2026, 12, 18), amount=Decimal("10"), currency="EUR", type="expense",
            tags=["food"], trip_tags=False,
        ))
        assert svc._repo.create.await_args.args[0].tags == ["food"]
        svc._trip_tags.names_for.assert_not_awaited()


@pytest.fixture
def links():
    svc = TransactionLinkService(AsyncMock())
    for name in ("_repo", "_trip_repo", "_place_repo", "_leg_repo", "_stay_repo", "_visit_repo", "_settings", "_trip_tags"):
        setattr(svc, name, AsyncMock())
    svc._settings.get.return_value = TravelSettingsRead(airport_buffer_min=120, home_to_airport_min=45)
    svc._repo.entity_exists.return_value = True
    return svc


def _txn(**kw):
    base = dict(id=9, date=datetime(2026, 12, 18), merchant="M", description=None, type="expense",
                amount=Decimal("10.00"), currency="EUR", amount_eur=Decimal("10.00"))
    base.update(kw)
    return SimpleNamespace(**base)


class TestTransactionLinkService:
    async def test_link_returns_the_updated_list_and_cost(self, links):
        links._repo.get_transaction.return_value = _txn()
        links._repo.get_linked.return_value = [_txn()]
        links._repo.get_entity_costs.return_value = {4: (Decimal("10.00"), 1, 0)}
        result = await links.link("legs", 4, 9)
        links._repo.link.assert_awaited_once_with("legs", 4, 9)
        assert result.cost.total_eur == Decimal("10.00") and result.cost.unconverted_count == 0
        assert result.transactions[0].id == 9
        links._trip_tags.retag_transaction.assert_awaited_once_with(9)

    async def test_transfers_are_refused(self, links):
        links._repo.get_transaction.return_value = _txn(type="transfer")
        with pytest.raises(TransferNotLinkableError):
            await links.link("stays", 4, 9)
        links._repo.link.assert_not_awaited()

    async def test_unknown_transaction_and_entity(self, links):
        links._repo.get_transaction.return_value = None
        with pytest.raises(TravelNotFoundError, match="Transaction"):
            await links.link("visits", 4, 9)
        links._repo.entity_exists.return_value = False
        with pytest.raises(TravelNotFoundError, match="Visit"):
            await links.get_linked("visits", 4)

    async def test_no_links_means_zero_cost_not_missing(self, links):
        links._repo.get_linked.return_value = []
        links._repo.get_entity_costs.return_value = {}
        result = await links.get_linked("legs", 4)
        assert result.cost.total_eur == Decimal("0.00") and result.cost.transaction_count == 0

    async def test_unconverted_transactions_are_reported(self, links):
        links._repo.get_linked.return_value = [_txn(amount_eur=None)]
        links._repo.get_entity_costs.return_value = {4: (Decimal("0.00"), 1, 1)}
        assert (await links.get_linked("legs", 4)).cost.unconverted_count == 1

    async def test_unlink(self, links):
        links._repo.unlink.return_value = False
        assert await links.unlink("legs", 4, 9) is False
        links._trip_tags.retag_transaction.assert_not_awaited()

    async def test_unlink_places_the_charge_by_its_day_again(self, links):
        links._repo.unlink.return_value = True
        assert await links.unlink("legs", 4, 9) is True
        links._trip_tags.retag_transaction.assert_awaited_once_with(9)

    async def test_trip_costs_combine_total_kinds_and_items(self, links):
        links._trip_repo.get_trip.return_value = _trip()
        links._repo.get_tagged.return_value = []
        links._leg_repo.get_legs.return_value = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
        links._stay_repo.get_stays.return_value = [SimpleNamespace(id=3)]
        links._visit_repo.get_trip_visits.return_value = []
        links._repo.get_trip_total.return_value = (Decimal("250.00"), 3, 1)
        links._repo.get_trip_costs_by_kind.return_value = {
            "flight": (Decimal("120.00"), 1, 0), "lodging": (Decimal("130.00"), 2, 1),
        }
        costs_by_kind = {"legs": {1: (Decimal("120.00"), 1, 0)}, "stays": {3: (Decimal("130.00"), 2, 1)}, "visits": {}}
        links._repo.get_entity_costs.side_effect = lambda kind, ids: costs_by_kind[kind]
        costs = await links.get_trip_costs(1)
        assert costs.total.total_eur == Decimal("250.00") and costs.total.unconverted_count == 1
        assert [k.kind for k in costs.by_kind] == ["flight", "lodging"]
        assert [e.id for e in costs.legs] == [1] and [e.id for e in costs.stays] == [3] and costs.visits == []

    async def test_tagged_charges_not_linked_are_a_separate_part_added_to_the_overall(self, links):
        links._trip_repo.get_trip.return_value = SimpleNamespace(
            start_date=date(2026, 12, 17), end_date=date(2026, 12, 29), default_tag_names="Travel")
        links._leg_repo.get_legs.return_value = []
        links._stay_repo.get_stays.return_value = []
        links._visit_repo.get_trip_visits.return_value = []
        links._repo.get_trip_total.return_value = (Decimal("100.00"), 1, 0)
        links._repo.get_trip_costs_by_kind.return_value = {}
        links._repo.get_entity_costs.return_value = {}
        links._repo.get_tagged.return_value = [
            (_txn(id=1, amount_eur=Decimal("-100.00")), True),
            (_txn(id=2, amount_eur=Decimal("-30.00")), False),
            (_txn(id=3, type="income", amount_eur=Decimal("5.00")), False),
            (_txn(id=4, amount_eur=None), False),
        ]
        costs = await links.get_trip_costs(1)
        assert costs.total.total_eur == Decimal("100.00")
        assert (costs.tagged.total_eur, costs.tagged.transaction_count, costs.tagged.unconverted_count) == (Decimal("25.00"), 3, 1)
        assert (costs.overall.total_eur, costs.overall.transaction_count, costs.overall.unconverted_count) == (Decimal("125.00"), 4, 1)

    async def test_trip_spends_batch_linked_parts_and_add_each_trips_tagged_part(self, links):
        tagged_trip = SimpleNamespace(id=1, start_date=date(2026, 12, 17), end_date=date(2026, 12, 29), default_tag_names="Travel")
        plain_trip = SimpleNamespace(id=2, start_date=date(2025, 5, 1), end_date=date(2025, 5, 3), default_tag_names=None)
        links._repo.get_trips_totals.return_value = {1: (Decimal("100.00"), 1, 0)}
        links._repo.get_trips_costs_by_kind.return_value = {1: {"flight": (Decimal("100.00"), 1, 0)}}
        links._repo.get_tagged.return_value = [
            (_txn(id=1, amount_eur=Decimal("-100.00")), True),
            (_txn(id=2, amount_eur=Decimal("-30.00")), False),
            (_txn(id=4, amount_eur=None), False),
        ]
        spends = await links.get_trip_spends([tagged_trip, plain_trip])
        assert links._repo.get_trips_totals.await_args.args[0] == [1, 2]
        assert links._repo.get_tagged.await_count == 1  # a trip without default tags never queries tagged charges
        assert links._settings.get.await_count == 1
        one = spends[1]
        assert (one.overall.total_eur, one.overall.transaction_count, one.overall.unconverted_count) == (Decimal("130.00"), 3, 1)
        assert [(k.kind, k.total_eur) for k in one.by_kind] == [("flight", Decimal("100.00"))]
        two = spends[2]
        assert (two.overall.total_eur, two.overall.transaction_count, two.by_kind) == (Decimal("0.00"), 0, [])

    async def test_trip_spends_of_no_trips_query_nothing(self, links):
        assert await links.get_trip_spends([]) == {}
        links._repo.get_trips_totals.assert_not_awaited()

    async def test_trip_costs_unknown_trip(self, links):
        links._trip_repo.get_trip.return_value = None
        assert await links.get_trip_costs(9) is None

    async def test_place_costs(self, links):
        links._place_repo.get_place.return_value = SimpleNamespace(id=3)
        links._repo.get_place_total.return_value = (Decimal("80.00"), 2, 0)
        links._visit_repo.get_place_visits.return_value = [SimpleNamespace(id=10), SimpleNamespace(id=11)]
        links._repo.get_entity_costs.return_value = {10: (Decimal("80.00"), 2, 0)}
        costs = await links.get_place_costs(3)
        assert costs.total.total_eur == Decimal("80.00")
        assert [(v.id, v.total_eur) for v in costs.visits] == [(10, Decimal("80.00"))]
        links._place_repo.get_place.return_value = None
        assert await links.get_place_costs(3) is None


class _Capture:
    def __init__(self):
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        raise _Stop

    async def scalars(self, stmt):
        self.statements.append(stmt)
        raise _Stop


class _Stop(Exception):
    pass


async def _sql(call) -> str:
    session = _Capture()
    try:
        await call(TransactionLinkRepository(session))
    except _Stop:
        pass
    return str(session.statements[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


class TestUnlinkedService:
    async def test_uses_the_trip_dates_and_default_tags_to_leave_the_tagged_out(self, links):
        links._trip_repo.get_trip.return_value = SimpleNamespace(
            start_date=date(2026, 12, 17), end_date=date(2026, 12, 29), default_tag_names="Travel, Work")
        links._repo.get_unlinked.return_value = [_txn()]
        result = await links.get_unlinked(1)
        start, end, names = links._repo.get_unlinked.await_args.args
        assert (start, end, names) == (datetime(2026, 12, 17), datetime(2026, 12, 30), ["travel", "work"])
        assert [t.id for t in result] == [9]

    async def test_unknown_trip(self, links):
        links._trip_repo.get_trip.return_value = None
        assert await links.get_unlinked(9) is None


class TestTaggedService:
    async def test_lists_every_tagged_charge_with_its_link_state_and_counts_only_unlinked(self, links):
        links._trip_repo.get_trip.return_value = SimpleNamespace(
            start_date=date(2026, 12, 17), end_date=date(2026, 12, 29), default_tag_names="Travel, Work")
        links._repo.get_tagged.return_value = [
            (_txn(id=1, amount_eur=Decimal("40.00")), True), (_txn(id=2, amount_eur=Decimal("-30.00")), False),
        ]
        result = await links.get_tagged(1)
        names, start, end = links._repo.get_tagged.await_args.args
        assert names == ["travel", "work"] and (start, end) == (datetime(2026, 9, 18), datetime(2027, 1, 29))
        assert [(t.id, t.linked) for t in result.transactions] == [(1, True), (2, False)]
        assert result.cost.total_eur == Decimal("30.00") and result.cost.transaction_count == 1

    async def test_the_window_follows_the_settings(self, links):
        links._settings.get.return_value = TravelSettingsRead(
            airport_buffer_min=120, home_to_airport_min=45, charge_link_lead_days=10, charge_link_tail_days=0)
        links._trip_repo.get_trip.return_value = SimpleNamespace(
            start_date=date(2026, 12, 17), end_date=date(2026, 12, 29), default_tag_names="Travel")
        links._repo.get_tagged.return_value = []
        await links.get_tagged(1)
        _, start, end = links._repo.get_tagged.await_args.args
        assert (start, end) == (datetime(2026, 12, 7), datetime(2026, 12, 30))

    async def test_unknown_trip(self, links):
        links._trip_repo.get_trip.return_value = None
        assert await links.get_tagged(9) is None


class TestCostSql:
    async def test_tagged_query_matches_tags_case_insensitively_and_flags_linked_ones(self):
        sql = await _sql(lambda r: r.get_tagged(["Travel"], datetime(2026, 9, 18), datetime(2027, 1, 30)))
        assert "lower(finance.tags.name) IN ('travel')" in sql and "type IN ('expense', 'income')" in sql
        assert "travel.legs_transactions" in sql and "travel.visits_transactions" in sql and "'transfer'" not in sql

    async def test_tagged_query_requires_every_default_tag_not_just_one(self):
        sql = await _sql(lambda r: r.get_tagged(["Travel", "Christmas", "travel"], datetime(2026, 9, 18), datetime(2027, 1, 30)))
        assert "lower(finance.tags.name) IN ('christmas', 'travel')" in sql
        assert "GROUP BY finance.transactions_tags.transaction_id" in sql
        assert "count(distinct(lower(finance.tags.name))) = 2" in sql

    async def test_unlinked_query_keeps_charges_that_carry_only_some_of_the_tags(self):
        sql = await _sql(lambda r: r.get_unlinked(datetime(2026, 12, 17), datetime(2026, 12, 30), ["Travel", "Christmas"]))
        assert "count(distinct(lower(finance.tags.name))) = 2" in sql

    async def test_tagged_query_without_tags_is_empty_without_touching_the_db(self):
        session = _Capture()
        assert await TransactionLinkRepository(session).get_tagged([], datetime(2026, 9, 18), datetime(2027, 1, 30)) == []
        assert session.statements == []

    async def test_trip_total_counts_each_transaction_once(self):
        sql = await _sql(lambda r: r.get_trip_total(1))
        assert "UNION" in sql and "travel.legs_transactions" in sql and "travel.stays_transactions" in sql
        assert "travel.visits_transactions" in sql and "WHERE finance.transactions.id IN" in sql

    async def test_refunds_count_down(self):
        sql = await _sql(lambda r: r.get_trip_total(1))
        assert "CASE WHEN (finance.transactions.type = 'income') THEN -abs(finance.transactions.amount_eur)" in sql

    async def test_unconverted_are_counted_separately(self):
        assert "FILTER (WHERE finance.transactions.amount_eur IS NULL)" in await _sql(lambda r: r.get_trip_total(1))

    async def test_by_kind_groups_legs_stays_and_visits(self):
        sql = await _sql(lambda r: r.get_trip_costs_by_kind(1))
        assert "'lodging'" in sql and "travel.legs.mode" in sql and "location.places.kind" in sql and "GROUP BY" in sql

    async def test_trips_totals_group_each_trips_distinct_charges(self):
        sql = await _sql(lambda r: r.get_trips_totals([1, 2]))
        assert "travel.legs.trip_id IN (1, 2)" in sql and "travel.stays.trip_id IN (1, 2)" in sql
        assert "travel.visits.trip_id IN (1, 2)" in sql and "UNION" in sql and "GROUP BY anon_1.trip_id" in sql
        assert "FILTER (WHERE finance.transactions.amount_eur IS NULL)" in sql

    async def test_trips_costs_by_kind_group_by_trip_and_kind(self):
        sql = await _sql(lambda r: r.get_trips_costs_by_kind([1, 2]))
        assert "'lodging'" in sql and "travel.legs.mode" in sql and "location.places.kind" in sql
        assert "GROUP BY anon_1.trip_id, anon_1.kind" in sql

    async def test_trips_queries_without_trips_do_not_touch_the_db(self):
        session = _Capture()
        repo = TransactionLinkRepository(session)
        assert await repo.get_trips_totals([]) == {} and await repo.get_trips_costs_by_kind([]) == {}
        assert session.statements == []

    async def test_place_total_covers_visits_and_stays(self):
        sql = await _sql(lambda r: r.get_place_total(3))
        assert "travel.visits.place_id = 3" in sql and "travel.stays.place_id = 3" in sql

    async def test_entity_costs_group_by_the_link_column(self):
        assert "GROUP BY travel.legs_transactions.leg_id" in await _sql(lambda r: r.get_entity_costs("legs", [1, 2]))

    async def test_unlinked_query_keeps_untagged_unlinked_trip_expenses_only(self):
        sql = await _sql(lambda r: r.get_unlinked(datetime(2026, 12, 17), datetime(2026, 12, 30), ["Travel"]))
        assert "travel.visits_transactions" in sql and "UNION" in sql
        assert "NOT IN (SELECT finance.transactions_tags.transaction_id" in sql
        assert "lower(finance.tags.name) IN ('travel')" in sql
        assert "type = 'expense'" in sql and "'income'" not in sql and "'transfer'" not in sql
        assert "finance.transactions.date >= '2026-12-17" in sql and "finance.transactions.date < '2026-12-30" in sql

    async def test_unlinked_query_without_tags_only_matches_dated_expenses(self):
        sql = await _sql(lambda r: r.get_unlinked(datetime(2026, 12, 17), datetime(2026, 12, 30), []))
        assert "finance.tags" not in sql

    async def test_expenses_between_loads_expenses_in_the_range(self):
        sql = await _sql(lambda r: r.get_expenses_between(datetime(2026, 12, 17), datetime(2026, 12, 25)))
        assert "finance.transactions.type = 'expense'" in sql and "finance.transactions.date < '2026-12-25" in sql

    async def test_linked_cities_reads_the_leg_destination(self):
        sql = await _sql(lambda r: r.get_linked_cities([3]))
        assert "travel.legs.destination_city_id" in sql and "travel.legs_transactions.transaction_id IN (3)" in sql


class TestCalendarImport:
    @pytest.fixture
    def calendar(self):
        svc = CalendarImportService(AsyncMock())
        svc._events = AsyncMock()
        svc._trip_repo = AsyncMock()
        svc._leg_repo = AsyncMock()
        svc._stay_repo = AsyncMock()
        svc._leg_repo.get_imported_event_ids.return_value = {}
        svc._stay_repo.get_imported_event_ids.return_value = {}
        return svc

    def _event(self, id, title="Flight XX 12", tz="Europe/Stockholm", rule=None):
        return SimpleNamespace(
            id=id, title=title, location="Airport", description=None, all_day=False, timezone=tz,
            start_datetime=datetime(2026, 12, 17, 6, 0), end_datetime=datetime(2026, 12, 17, 9, 0), recurrence_rule=rule,
        )

    async def test_unknown_trip(self, calendar):
        calendar._trip_repo.get_trip.return_value = None
        assert await calendar.get_candidates(9) is None

    async def test_asks_the_local_copy_for_the_trip_range(self, calendar):
        calendar._trip_repo.get_trip.return_value = _trip()
        calendar._events.get_events.return_value = []
        await calendar.get_candidates(1)
        filters = calendar._events.get_events.await_args.args[0]
        assert filters.start_from == datetime(2026, 12, 17) and filters.start_to == datetime(2026, 12, 25)

    async def test_times_are_shown_in_the_event_zone(self, calendar):
        calendar._trip_repo.get_trip.return_value = _trip()
        # 06:00 in the portal zone (Lisbon, UTC+0 in winter) is 07:00 in Stockholm
        calendar._events.get_events.return_value = [self._event(1)]
        [candidate] = await calendar.get_candidates(1)
        assert candidate.start_local == datetime(2026, 12, 17, 7, 0) and candidate.timezone == "Europe/Stockholm"

    async def test_recurring_events_are_skipped(self, calendar):
        calendar._trip_repo.get_trip.return_value = _trip()
        calendar._events.get_events.return_value = [self._event(1, rule="FREQ=WEEKLY"), self._event(2)]
        assert [c.event_id for c in await calendar.get_candidates(1)] == [2]

    async def test_already_imported_events_are_marked(self, calendar):
        calendar._trip_repo.get_trip.return_value = _trip()
        calendar._events.get_events.return_value = [self._event(1), self._event(2), self._event(3)]
        calendar._leg_repo.get_imported_event_ids.return_value = {1: 40}
        calendar._stay_repo.get_imported_event_ids.return_value = {2: 50}
        candidates = await calendar.get_candidates(1)
        assert [(c.imported_as, c.imported_id) for c in candidates] == [("leg", 40), ("stay", 50), (None, None)]


class TestImportedEventsAreImportedOnce:
    def _leg(self):
        return LegCreate(
            trip_id=1, mode="flight", origin="A", destination="B", departs_at=datetime(2026, 12, 17, 6),
            arrives_at=datetime(2026, 12, 17, 10), departs_tz="UTC", arrives_tz="UTC", calendar_event_id=77,
        )

    async def test_leg_from_an_unknown_event(self):
        svc = LegService(AsyncMock())
        svc._repo, svc._trip_repo, svc._event_links = AsyncMock(), AsyncMock(), AsyncMock()
        svc._event_links.ensure_free.side_effect = TravelNotFoundError("Calendar event 77 not found")
        with pytest.raises(TravelNotFoundError, match="Calendar event"):
            await svc.create_leg(self._leg())

    async def test_leg_from_an_event_already_imported(self):
        svc = LegService(AsyncMock())
        svc._repo, svc._trip_repo, svc._event_links = AsyncMock(), AsyncMock(), AsyncMock()
        svc._event_links.ensure_free.side_effect = TravelConflictError("taken")
        with pytest.raises(TravelConflictError):
            await svc.create_leg(self._leg())
        svc._repo.create_leg.assert_not_awaited()

    async def test_stay_from_an_event_already_imported(self):
        svc = StayService(AsyncMock())
        svc._repo, svc._trip_repo, svc._place_repo, svc._event_links = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
        svc._event_links.ensure_free.side_effect = TravelConflictError("taken")
        data = StayCreate(place_id=3, trip_id=1, check_in_at=datetime(2026, 12, 18, 15), check_out_at=datetime(2026, 12, 19, 11),
                          timezone="UTC", calendar_event_id=77)
        with pytest.raises(TravelConflictError):
            await svc.create_stay(data)
        svc._repo.create_stay.assert_not_awaited()


class TestChargesBehindACost:
    @pytest.fixture
    def trip(self, links):
        links._trip_repo.get_trip.return_value = SimpleNamespace(
            id=1, start_date=date(2026, 12, 17), end_date=date(2026, 12, 24), default_tag_names="Travel",
        )
        links._repo.get_transactions.side_effect = lambda ids: [_txn(id=i) for i in sorted(ids)]
        links._repo.get_cost.side_effect = lambda ids: (Decimal(len(ids)), len(ids), 0)
        return links

    async def test_linked_part_lists_only_linked_charges_of_a_kind(self, trip):
        trip._repo.get_trip_linked_ids.return_value = {4, 5}
        result = await trip.get_trip_charges(1, "linked", "lodging")
        trip._repo.get_trip_linked_ids.assert_awaited_once_with(1, "lodging")
        assert [t.id for t in result.transactions] == [4, 5] and result.cost.transaction_count == 2

    async def test_overall_adds_tagged_charges_nothing_links_and_counts_each_once(self, trip):
        trip._repo.get_trip_linked_ids.return_value = {4, 5}
        trip._repo.get_tagged.return_value = [(_txn(id=5), True), (_txn(id=6), False)]
        result = await trip.get_trip_charges(1, "overall")
        assert [t.id for t in result.transactions] == [4, 5, 6]

    async def test_tagged_part_leaves_out_linked_ones(self, trip):
        trip._repo.get_tagged.return_value = [(_txn(id=5), True), (_txn(id=6), False)]
        result = await trip.get_trip_charges(1, "tagged")
        trip._repo.get_trip_linked_ids.assert_not_awaited()
        assert [t.id for t in result.transactions] == [6]

    async def test_unknown_trip_and_place(self, links):
        links._trip_repo.get_trip.return_value = None
        links._place_repo.get_place.return_value = None
        assert await links.get_trip_charges(9, "overall") is None
        assert await links.get_place_charges(9) is None

    async def test_place_charges_are_its_visits_and_stays(self, links):
        links._place_repo.get_place.return_value = SimpleNamespace(id=3)
        links._repo.get_place_linked_ids.return_value = {7}
        links._repo.get_transactions.return_value = [_txn(id=7)]
        links._repo.get_cost.return_value = (Decimal("10.00"), 1, 0)
        result = await links.get_place_charges(3)
        links._repo.get_place_linked_ids.assert_awaited_once_with([3])
        assert result.cost.total_eur == Decimal("10.00")
