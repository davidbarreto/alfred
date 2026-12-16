from zoneinfo import ZoneInfo

from datetime import date, datetime, time, timezone

from travel_city_helpers import city_ref
from app.features.travel.legs.schemas import LegRead
from app.features.travel.places.schemas import PlaceRead
from app.features.travel.stays.schemas import StayRead
from app.features.travel.trips.timeline import TripWarning, build_timeline, find_warnings
from app.features.travel.visits.schemas import VisitPlace, VisitRead

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _dt(day, hour, minute=0):
    return datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc)


def _leg(id, origin, destination, departs, arrives, **kw):
    base = dict(
        id=id, trip_id=1, mode="flight", origin=origin, destination=destination, origin_code=None,
        destination_code=None, departs_at=departs, arrives_at=arrives, departs_tz="UTC", arrives_tz="Europe/Lisbon",
        carrier=None, number=None, booking_ref=None, booking_url=None, seat=None, notes=None,
        created_at=NOW, updated_at=NOW,
    )
    base.update(kw)
    return LegRead(**base)


def _place(name="Hotel Example", city="Lisbon"):
    return PlaceRead(
        id=1, kind="hotel", name=name, city=city_ref(city), maps_url=None, latitude=None, longitude=None,
        address=None, notes=None, created_at=NOW, updated_at=NOW,
    )


def _stay(id, check_in, check_out, city="Lisbon"):
    return StayRead(
        id=id, trip_id=1, place_id=1, place=_place(city=city), check_in_at=check_in, check_out_at=check_out,
        timezone="Europe/Lisbon", booking_ref=None, booking_url=None, notes=None, grade=None,
        created_at=NOW, updated_at=NOW,
    )


class TestBuildTimeline:
    def test_orders_legs_and_stay_events_chronologically(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        stay = _stay(5, _dt(2, 14), _dt(4, 10))
        items = build_timeline([leg], [stay])
        assert [i.kind for i in items] == ["leg", "arrival", "check_in", "check_out"]

    def test_arrival_item_uses_arrival_time_and_zone(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        arrival = next(i for i in build_timeline([leg], []) if i.kind == "arrival")
        assert arrival.at == _dt(2, 9)
        assert arrival.timezone == "Europe/Lisbon"
        assert arrival.title == "Arrive: Lisbon"

    def test_flight_has_flight_lookup(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), carrier="XX", number="123")
        assert "XX+123" in build_timeline([leg], [])[0].links["check_flight"]

    def test_non_flight_non_train_directions_run_between_its_ends_in_three_modes(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), mode="bus")
        links = build_timeline([leg], [])[0].links
        assert "travelmode=transit" in links["directions"] and "origin=Porto" in links["directions"]
        assert "travelmode=driving" in links["drive"] and "travelmode=walking" in links["walk"]

    def test_train_directions_go_from_the_hotel_to_the_departure_station_by_name(self):
        leg = _leg(1, "Lisbon Santa Apolonia", "Porto Campanha", _dt(5, 18), _dt(5, 21), mode="train")
        item = next(i for i in build_timeline([leg], [_stay(5, _dt(2, 14), _dt(5, 10))]) if i.kind == "leg")
        assert "destination=Lisbon+Santa+Apolonia+train+station" in item.links["directions"]
        assert item.transfer_label == "Hotel Example \u2192 Lisbon Santa Apolonia train station"

    def test_train_arrival_maps_the_station_and_a_name_already_saying_station_is_kept(self):
        leg = _leg(1, "Porto", "Lisbon Central Station", _dt(5, 18), _dt(5, 21), mode="train")
        arrival = next(i for i in build_timeline([leg], []) if i.kind == "arrival")
        assert "Lisbon+Central+Station" in arrival.links["map"] and "train+station" not in arrival.links["map"]
        other = _leg(2, "Porto", "Lisbon", _dt(6, 18), _dt(6, 21), mode="train")
        assert "Lisbon+train+station" in next(i for i in build_timeline([other], []) if i.kind == "arrival").links["map"]

    def test_first_flight_directions_go_from_home_to_the_origin_airport(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), origin_code="OPO")
        item = build_timeline([leg], [], home_address="Rua Exemplo 1, Porto")[0]
        assert "origin=Rua+Exemplo+1%2C+Porto" in item.links["directions"]
        assert "destination=OPO+airport" in item.links["directions"]
        assert item.transfer_label == "Home \u2192 OPO airport"

    def test_first_flight_without_home_address_has_no_directions(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        item = build_timeline([leg], [])[0]
        assert "directions" not in item.links and item.transfer_label is None

    def test_later_flight_without_a_stay_has_no_directions(self):
        first = _leg(1, "Porto", "Madrid", _dt(2, 8), _dt(2, 9))
        second = _leg(2, "Madrid", "Lisbon", _dt(2, 12), _dt(2, 13))
        item = next(i for i in build_timeline([first, second], [], home_address="Home") if i.kind == "leg" and i.ref_id == 2)
        assert "directions" not in item.links

    def test_flight_leaving_a_hotel_directions_start_at_the_hotel(self):
        leg = _leg(1, "Lisbon", "Porto", _dt(5, 18), _dt(5, 19), origin_code="LIS")
        item = next(i for i in build_timeline([leg], [_stay(5, _dt(2, 14), _dt(5, 10))]) if i.kind == "leg")
        assert "origin=Hotel+Example+Lisbon" in item.links["directions"]
        assert "destination=LIS+airport" in item.links["directions"]
        assert item.transfer_label == "Hotel Example \u2192 LIS airport"

    def test_arrival_directions_go_from_the_airport_to_the_hotel(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), destination_code="LIS")
        arrival = next(i for i in build_timeline([leg], [_stay(5, _dt(2, 14), _dt(4, 10))]) if i.kind == "arrival")
        assert "origin=LIS+airport" in arrival.links["directions"]
        assert "destination=Hotel+Example+Lisbon" in arrival.links["directions"]
        assert arrival.transfer_label == "LIS airport \u2192 Hotel Example"

    def test_arrival_directions_still_found_when_check_in_is_days_later(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), destination_code="LIS")
        arrival = next(i for i in build_timeline([leg], [_stay(5, _dt(5, 14), _dt(7, 10))]) if i.kind == "arrival")
        assert "origin=LIS+airport" in arrival.links["directions"]

    def test_flight_arrival_map_shows_the_airport_not_the_city(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), destination_code="LIS")
        arrival = next(i for i in build_timeline([leg], []) if i.kind == "arrival")
        assert "query=LIS+airport" in arrival.links["map"]
        train = _leg(2, "Porto", "Lisbon", _dt(3, 8), _dt(3, 9), mode="train")
        assert "query=Lisbon" in next(i for i in build_timeline([train], []) if i.kind == "arrival").links["map"]

    def test_arrival_without_a_stay_has_no_transfer(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        arrival = next(i for i in build_timeline([leg], []) if i.kind == "arrival")
        assert arrival.transfer_label is None and "directions" not in arrival.links

    def test_hotel_coordinates_win_over_the_name(self):
        stay = _stay(5, _dt(2, 14), _dt(4, 10))
        stay.place.latitude, stay.place.longitude = 38.7, -9.1
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        arrival = next(i for i in build_timeline([leg], [stay]) if i.kind == "arrival")
        assert "destination=38.7%2C-9.1" in arrival.links["directions"]

    def test_warning_rows_are_flagged(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        stay = _stay(5, _dt(2, 20), _dt(4, 10))
        warnings = find_warnings([leg], [stay])
        items = build_timeline([leg], [stay], warnings=warnings)
        flagged = {i.kind for i in items if i.warnings}
        assert flagged == {"arrival", "check_in"}
        assert next(i for i in items if i.kind == "arrival").warnings == [warnings[0].message]

    def test_tight_connection_flags_the_departing_leg(self):
        first = _leg(1, "Porto", "Madrid", _dt(2, 8), _dt(2, 9))
        second = _leg(2, "Madrid", "Lisbon", _dt(2, 9, 30), _dt(2, 11))
        items = build_timeline([first, second], [], warnings=find_warnings([first, second], []))
        assert [(i.kind, i.ref_id) for i in items if i.warnings] == [("leg", 2)]

    def test_tight_connection_threshold_is_a_parameter(self):
        first = _leg(1, "Porto", "Madrid", _dt(2, 8), _dt(2, 9))
        second = _leg(2, "Madrid", "Lisbon", _dt(2, 9, 30), _dt(2, 11))
        assert find_warnings([first, second], [], tight_connection_min=20) == []

    def test_long_wait_threshold_is_a_parameter(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 6), _dt(2, 8))
        stay = _stay(5, _dt(2, 15), _dt(4, 10))
        assert find_warnings([leg], [stay], long_wait_hours=8) == []

    def test_non_flight_has_no_flight_lookup(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), mode="train", carrier="XX", number="123")
        assert "check_flight" not in build_timeline([leg], [])[0].links

    def test_stay_links_cover_map_food_and_luggage(self):
        item = build_timeline([], [_stay(5, _dt(2, 14), _dt(4, 10))])[0]
        assert set(item.links) == {"map", "cafes", "restaurants", "luggage", "pharmacy", "supermarket", "atm"}
        assert "restaurants+near" in item.links["restaurants"]

    def test_flight_airports_and_train_stations_get_cafes_and_restaurants_but_other_modes_do_not(self):
        flight = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), origin_code="OPO", destination_code="LIS")
        items = build_timeline([flight], [])
        departure = next(i for i in items if i.kind == "leg")
        arrival = next(i for i in items if i.kind == "arrival")
        assert "cafe+near+OPO+airport" in departure.links["cafes"] and "restaurants+near+OPO+airport" in departure.links["restaurants"]
        assert "restaurants+near+LIS+airport" in arrival.links["restaurants"]
        train = _leg(2, "Porto", "Lisbon", _dt(3, 8), _dt(3, 9), mode="train")
        assert "restaurants+near+Lisbon+train+station" in next(i for i in build_timeline([train], []) if i.kind == "arrival").links["restaurants"]
        bus = _leg(3, "Porto", "Lisbon", _dt(4, 8), _dt(4, 9), mode="bus")
        assert all("restaurants" not in i.links for i in build_timeline([bus], []))

    def test_local_time_uses_the_item_zone(self):
        leg = _leg(1, "Porto", "Lisbon", datetime(2026, 7, 1, 10, tzinfo=timezone.utc), _dt(2, 9), departs_tz="Europe/Stockholm")
        assert next(i for i in build_timeline([leg], []) if i.kind == "leg").local.hour == 12


class TestWarnings:
    def test_no_data_no_warnings(self):
        assert find_warnings([], []) == []

    def test_long_wait_before_check_in(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 6), _dt(2, 8))
        stay = _stay(5, _dt(2, 15), _dt(4, 10))
        warnings = find_warnings([leg], [stay])
        assert [w.kind for w in warnings] == ["long_wait_before_check_in"]
        assert "7 h 00 min" in warnings[0].message

    def test_short_wait_is_fine(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 10), _dt(2, 12))
        assert find_warnings([leg], [_stay(5, _dt(2, 14), _dt(4, 10))]) == []

    def test_stay_in_another_city_is_not_matched(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 6), _dt(2, 8))
        assert find_warnings([leg], [_stay(5, _dt(2, 18), _dt(4, 10), city="Madrid")]) == []

    def test_a_leg_end_with_a_city_is_matched_by_city_not_by_text(self):
        # The terminal text says "Lisboa Airport" but the end is linked to the Lisbon city of the stay.
        leg = _leg(1, "Porto", "Lisboa Airport", _dt(2, 6), _dt(2, 8), destination_city=city_ref("Lisbon"))
        warnings = find_warnings([leg], [_stay(5, _dt(2, 18), _dt(4, 10))])
        assert [w.kind for w in warnings] == ["long_wait_before_check_in"]

    def test_a_leg_end_in_another_city_is_not_matched_even_when_the_text_would_be(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 6), _dt(2, 8), destination_city=city_ref("Lisbon", "Otherland"))
        assert find_warnings([leg], [_stay(5, _dt(2, 18), _dt(4, 10))]) == []

    def test_arrival_after_check_out(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(4, 9), _dt(4, 12))
        warnings = find_warnings([leg], [_stay(5, _dt(2, 14), _dt(4, 10))])
        assert [w.kind for w in warnings] == ["arrives_after_check_out"]

    def test_tight_connection(self):
        a = _leg(1, "Porto", "Stockholm", _dt(2, 6), _dt(2, 9))
        b = _leg(2, "Stockholm", "Helsinki", _dt(2, 10), _dt(2, 12))
        warnings = find_warnings([a, b], [])
        assert [w.kind for w in warnings] == ["tight_connection"]
        assert warnings[0].leg_id == 2

    def test_comfortable_connection_is_fine(self):
        a = _leg(1, "Porto", "Stockholm", _dt(2, 6), _dt(2, 9))
        b = _leg(2, "Stockholm", "Helsinki", _dt(2, 12), _dt(2, 14))
        assert find_warnings([a, b], []) == []

    def test_different_places_are_not_a_connection(self):
        a = _leg(1, "Porto", "Stockholm", _dt(2, 6), _dt(2, 9))
        b = _leg(2, "Oslo", "Helsinki", _dt(2, 9, 30), _dt(2, 12))
        assert find_warnings([a, b], []) == []

    def test_overlapping_legs(self):
        a = _leg(1, "Porto", "Stockholm", _dt(2, 6), _dt(2, 9))
        b = _leg(2, "Stockholm", "Helsinki", _dt(2, 8), _dt(2, 12))
        assert [w.kind for w in find_warnings([a, b], [])] == ["overlapping_legs"]


class TestHomeOffset:
    HOME = ZoneInfo("Europe/Lisbon")

    def _arrival(self, zone):
        leg = _leg(1, "Alpha", "Beta", _dt(2, 8), _dt(2, 15), arrives_tz=zone)
        return next(i for i in build_timeline([leg], [], home_zone=self.HOME) if i.kind == "arrival")

    def test_same_zone_has_no_offset(self):
        item = self._arrival("Europe/Lisbon")
        assert item.home_offset is None and item.sleep_hint is None

    def test_one_hour_ahead_shows_the_offset_without_a_hint(self):
        item = self._arrival("Europe/Stockholm")
        assert item.home_offset == "+1h" and item.sleep_hint is None

    def test_large_difference_adds_a_sleep_hint_on_arrival(self):
        item = self._arrival("America/Sao_Paulo")
        assert item.home_offset == "-3h" and "behind home" in item.sleep_hint

    def test_departure_rows_get_the_offset_but_no_hint(self):
        leg = _leg(1, "Alpha", "Beta", _dt(2, 8), _dt(2, 15), departs_tz="Asia/Tokyo")
        row = next(i for i in build_timeline([leg], [], home_zone=self.HOME) if i.kind == "leg")
        assert row.home_offset == "+9h" and row.sleep_hint is None

    def test_half_hour_zones_are_shown_exactly(self):
        assert self._arrival("Asia/Kolkata").home_offset == "+5.5h"


class TestStayEssentials:
    def test_check_in_row_links_pharmacy_supermarket_and_atm_near_the_stay(self):
        row = next(i for i in build_timeline([], [_stay(5, _dt(2, 14), _dt(4, 10))]) if i.kind == "check_in")
        for key, word in (("pharmacy", "pharmacy"), ("supermarket", "supermarket"), ("atm", "ATM")):
            assert word in row.links[key] and "Hotel+Example" in row.links[key].replace("%20", "+")


def _visit(id, day, at=None, status="planned", city="Lisbon"):
    place = VisitPlace(id=id, kind="museum", name=f"Museum {id}", city=city_ref(city), maps_url=None, latitude=None, longitude=None)
    return VisitRead(
        id=id, place_id=id, place=place, trip_id=1, trip_name="T", status=status, visit_date=day, visit_time=at,
        notes=None, grade=None, created_at=NOW, updated_at=NOW,
    )


class TestTimelineVisits:
    def test_timed_visits_sit_among_the_travel_rows_and_untimed_ones_close_the_day(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9))
        stay = _stay(5, _dt(2, 14), _dt(4, 10))
        visits = [_visit(1, date(2026, 3, 2)), _visit(2, date(2026, 3, 2), time(11, 0))]
        items = build_timeline([leg], [stay], visits=visits)
        day = [(i.kind, i.ref_id, i.timed) for i in items if i.local.date() == date(2026, 3, 2)]
        assert day == [("leg", 1, True), ("arrival", 1, True), ("visit", 2, True), ("check_in", 5, True), ("visit", 1, False)]

    def test_missed_and_undated_visits_are_left_out(self):
        visits = [_visit(1, None), _visit(2, date(2026, 3, 2), status="missed"), _visit(3, date(2026, 3, 2), status="visited")]
        assert [i.ref_id for i in build_timeline([], [], visits=visits)] == [3]

    def test_visit_time_is_read_in_the_zone_of_the_covering_stay(self):
        stay = _stay(5, _dt(2, 14), _dt(4, 10)).model_copy(update={"timezone": "Asia/Tokyo"})
        item = next(i for i in build_timeline([], [stay], visits=[_visit(1, date(2026, 3, 3), time(9, 0))]) if i.kind == "visit")
        assert item.timezone == "Asia/Tokyo" and item.at.hour == 0

    def test_a_visit_warning_marks_its_row(self):
        warning = TripWarning(kind="visits_overlap", message="Clash", visit_id=1)
        items = build_timeline([], [], warnings=[warning], visits=[_visit(1, date(2026, 3, 2))])
        assert items[0].warnings == ["Clash"]

    def test_rows_carry_their_city_booking_and_address(self):
        leg = _leg(1, "Porto", "Lisbon", _dt(2, 8), _dt(2, 9), origin_city=city_ref("Porto"),
                   destination_city=city_ref("Lisbon"), booking_ref="REF1")
        stay = _stay(5, _dt(2, 14), _dt(4, 10))
        stay.place.address = "1 Example Street"
        items = {i.kind: i for i in build_timeline([leg], [stay])}
        assert (items["leg"].city.name, items["leg"].to_city.name, items["leg"].booking_ref) == ("Porto", "Lisbon", "REF1")
        assert items["arrival"].city.name == "Lisbon" and items["check_in"].address == "1 Example Street"
