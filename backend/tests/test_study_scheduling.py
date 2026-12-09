from datetime import date, datetime, timezone

import pytest

from app.features.study.scheduling import budget, cadence, practice, session
from app.features.study.scheduling.budget import TrackBudget
from app.features.study.scheduling.practice import ItemSchedule
from app.features.study.scheduling.session import SessionItem

TODAY = date(2026, 12, 9)  # a Wednesday


def _schedule(**kwargs) -> ItemSchedule:
    base = dict(
        kind="drill", cadence_rule="FREQ=DAILY", anchor=TODAY, fsrs_state=None, stability=None, difficulty=None,
        due_at=None, last_review_at=None, repetitions=0, lapses=0,
    )
    return ItemSchedule(**(base | kwargs))


class TestCadence:
    @pytest.mark.parametrize(
        ("rule", "expected"),
        [("FREQ=DAILY", 7), ("FREQ=WEEKLY;BYDAY=MO,WE,FR", 3), ("FREQ=WEEKLY", 1), ("RRULE:FREQ=WEEKLY;BYDAY=TU", 1)],
    )
    def test_sessions_per_week(self, rule, expected):
        assert cadence.sessions_per_week(rule) == expected

    def test_next_after_skips_to_the_following_cadence_day(self):
        assert cadence.next_after("FREQ=WEEKLY;BYDAY=MO,WE,FR", TODAY, TODAY) == date(2026, 12, 11)

    def test_first_on_or_after_includes_the_day_itself(self):
        assert cadence.first_on_or_after("FREQ=WEEKLY;BYDAY=WE", TODAY, TODAY) == TODAY

    @pytest.mark.parametrize("rule", ["FREQ=MONTHLY", "garbage", "FREQ=DAILY;COUNT=3", "FREQ=DAILY;UNTIL=20270101"])
    def test_rejects_unusable_rules(self, rule):
        with pytest.raises(cadence.InvalidCadenceError):
            cadence.validate_cadence(rule)

    def test_strips_the_rrule_prefix(self):
        assert cadence.validate_cadence("RRULE:FREQ=DAILY") == "FREQ=DAILY"


class TestIsDue:
    def test_one_shot_is_due_until_logged(self):
        assert practice.is_due(_schedule(kind="one_shot", cadence_rule=None), TODAY)
        logged = _schedule(kind="one_shot", cadence_rule=None, last_review_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
        assert not practice.is_due(logged, TODAY)

    def test_new_drill_without_due_date_is_due(self):
        assert practice.is_due(_schedule(), TODAY)

    def test_drill_not_due_before_its_next_cadence_day(self):
        tomorrow = practice.local_midnight_utc(date(2026, 12, 10))
        assert not practice.is_due(_schedule(due_at=tomorrow), TODAY)

    def test_missed_drill_stays_due_the_next_day(self):
        yesterday = practice.local_midnight_utc(date(2026, 12, 8))
        assert practice.is_due(_schedule(due_at=yesterday), TODAY)

    def test_snoozed_item_is_hidden_until_its_date(self):
        assert not practice.is_due(_schedule(snoozed_until=date(2026, 12, 10)), TODAY)
        assert practice.is_due(_schedule(snoozed_until=TODAY), TODAY)

    def test_retired_item_is_never_due(self):
        assert not practice.is_due(_schedule(retired_at=datetime(2026, 12, 1, tzinfo=timezone.utc)), TODAY)

    def test_item_of_a_locked_unit_is_never_due(self):
        assert not practice.is_due(_schedule(unit_locked=True), TODAY)
        assert not practice.is_due(_schedule(kind="one_shot", cadence_rule=None, unit_locked=True), TODAY)


class TestScheduleOf:
    def _item(self, unit_status):
        unit = None if unit_status is None else type("Unit", (), {"status": unit_status})()
        return type("Item", (), {
            "kind": "drill", "cadence_rule": "FREQ=DAILY", "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
            "fsrs_state": None, "stability": None, "difficulty": None, "due_at": None, "last_review_at": None,
            "repetitions": 0, "lapses": 0, "retired_at": None, "snoozed_until": None,
            "unit_id": None if unit is None else 7, "unit": unit,
        })()

    @pytest.mark.parametrize(("status", "locked"), [(None, False), ("locked", True), ("current", False), ("done", False)])
    def test_reads_the_unit_status(self, status, locked):
        assert practice.schedule_of(self._item(status)).unit_locked is locked

    def test_override_prices_a_locked_unit_as_unlocked(self):
        assert practice.schedule_of(self._item("locked"), locked=False).unit_locked is False


class TestAfterLog:
    def test_drill_log_moves_due_to_the_next_cadence_day(self):
        changes = practice.after_log(
            _schedule(cadence_rule="FREQ=WEEKLY;BYDAY=MO,WE,FR"), datetime(2026, 12, 9, 18, 0), rating=3
        )
        assert practice.to_local_date(changes["due_at"]) == date(2026, 12, 11)
        assert changes["repetitions"] == 1

    def test_backdated_log_keeps_the_latest_review(self):
        latest = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
        changes = practice.after_log(_schedule(last_review_at=latest), datetime(2026, 12, 1, 8, 0), rating=None)
        assert changes["last_review_at"] == latest

    def test_maintenance_good_pushes_the_due_date_out_more_than_hard(self):
        new = _schedule(kind="maintenance", cadence_rule=None)
        good = practice.after_log(new, datetime(2026, 12, 9, 9, 0), rating=3)
        again = practice.after_log(new, datetime(2026, 12, 9, 9, 0), rating=1)
        assert good["due_at"] > again["due_at"]
        assert good["fsrs_state"] and good["stability"] > 0

    def test_maintenance_without_rating_counts_as_good(self):
        new = _schedule(kind="maintenance", cadence_rule=None)
        at = datetime(2026, 12, 9, 9, 0)
        assert practice.after_log(new, at, None)["due_at"] == practice.after_log(new, at, 3)["due_at"]

    def test_bad_rating_in_maintenance_brings_the_item_back_to_short_intervals(self):
        settled = practice.after_log(_schedule(kind="maintenance", cadence_rule=None), datetime(2026, 12, 9, 9, 0), 4)
        schedule = _schedule(
            kind="maintenance", cadence_rule=None, fsrs_state=settled["fsrs_state"], stability=settled["stability"],
            difficulty=settled["difficulty"], due_at=settled["due_at"], last_review_at=settled["last_review_at"],
            repetitions=settled["repetitions"], lapses=settled["lapses"],
        )
        lapsed = practice.after_log(schedule, datetime(2026, 12, 20, 9, 0), 1)
        assert lapsed["lapses"] == 1
        assert (lapsed["due_at"] - practice.local_to_utc(datetime(2026, 12, 20, 9, 0))).days <= 1

    def test_one_shot_log_only_records_the_review(self):
        changes = practice.after_log(_schedule(kind="one_shot", cadence_rule=None), datetime(2026, 12, 9, 9, 0), None)
        assert set(changes) == {"last_review_at", "repetitions"}


class TestToMaintenance:
    def test_moves_a_reached_drill_to_spaced_maintenance(self):
        now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
        changes = practice.to_maintenance(_schedule(), now)
        assert changes["kind"] == "maintenance"
        assert changes["cadence_rule"] is None
        assert changes["objective_reached_at"] == now
        assert changes["due_at"] > now


class TestInitialDueAt:
    def test_drill_is_due_on_its_first_cadence_day(self):
        due = practice.initial_due_at("drill", "FREQ=WEEKLY;BYDAY=FR", TODAY)
        assert practice.to_local_date(due) == date(2026, 12, 11)

    def test_maintenance_is_due_today(self):
        assert practice.to_local_date(practice.initial_due_at("maintenance", None, TODAY)) == TODAY

    def test_one_shot_has_no_due_date(self):
        assert practice.initial_due_at("one_shot", None, TODAY) is None


class TestWeeklyCost:
    def test_drill_costs_minutes_times_sessions(self):
        assert budget.weekly_cost(_schedule(cadence_rule="FREQ=WEEKLY;BYDAY=MO,WE,FR"), 15, TODAY) == 45

    def test_one_shot_costs_once_while_open(self):
        open_item = _schedule(kind="one_shot", cadence_rule=None)
        assert budget.weekly_cost(open_item, 20, TODAY) == 20
        done = _schedule(kind="one_shot", cadence_rule=None, last_review_at=datetime(2026, 12, 8, tzinfo=timezone.utc))
        assert budget.weekly_cost(done, 20, TODAY) == 0

    def test_retired_costs_nothing(self):
        assert budget.weekly_cost(_schedule(retired_at=datetime(2026, 12, 1, tzinfo=timezone.utc)), 15, TODAY) == 0

    def test_locked_unit_items_cost_nothing(self):
        assert budget.weekly_cost(_schedule(unit_locked=True), 15, TODAY) == 0
        assert budget.weekly_cost(_schedule(kind="one_shot", cadence_rule=None, unit_locked=True), 15, TODAY) == 0

    def test_maintenance_gets_cheaper_as_the_interval_grows(self):
        def maintenance(stability):
            return _schedule(
                kind="maintenance", cadence_rule=None, stability=stability, due_at=practice.local_midnight_utc(TODAY)
            )

        assert budget.weekly_cost(maintenance(2), 10, TODAY) > budget.weekly_cost(maintenance(14), 10, TODAY)

    def test_maintenance_due_next_week_costs_nothing_this_week(self):
        far = _schedule(
            kind="maintenance", cadence_rule=None, stability=30, due_at=practice.local_midnight_utc(date(2027, 1, 20))
        )
        assert budget.weekly_cost(far, 10, TODAY) == 0

    def test_week_starts_on_monday(self):
        assert budget.week_start(TODAY) == date(2026, 12, 7)


class TestTrackShares:
    def test_budget_splits_evenly_between_tracks_without_a_share(self):
        assert budget.track_shares({1: None, 2: None}, 300) == {1: 150, 2: 150}

    def test_explicit_share_comes_off_the_split(self):
        assert budget.track_shares({1: 100, 2: None, 3: None}, 300) == {1: 100, 2: 100, 3: 100}

    def test_explicit_shares_are_scaled_down_to_the_budget(self):
        shares = budget.track_shares({1: 300, 2: 300}, 300)
        assert sum(shares.values()) <= 300

    def test_reserved_minutes_come_off_first(self):
        assert budget.track_shares({1: None}, 300, reserved=100) == {1: 200}

    def test_fit_message(self):
        assert budget.fit_message("Guitar", 40, 100, 150) is None
        assert budget.fit_message("Guitar", 40, 130, 150) == (
            "Guitar needs 20 more min/week: lower another share or wait"
        )


def _track(track_id, share=100, logged=0, paused=False):
    return TrackBudget(track_id, f"T{track_id}", share, logged, 0, paused)


class TestSessionMode:
    def _mode(self, **kwargs):
        base = dict(paused=False, rest_day=False, busy_hours=4, busy_day_hours=9, overloaded=False)
        return session.session_mode(**(base | kwargs))

    def test_normal_day(self):
        assert self._mode() == ("normal", None)

    def test_pause_and_rest_day_mean_no_session(self):
        assert self._mode(paused=True)[0] == "none"
        assert self._mode(rest_day=True)[0] == "none"

    def test_busy_day_and_overload_shrink_the_session(self):
        assert self._mode(busy_hours=9.5)[0] == "short"
        assert self._mode(overloaded=True)[0] == "short"

    def test_exactly_the_threshold_is_not_busy(self):
        assert self._mode(busy_hours=9)[0] == "normal"


class TestBuildSession:
    def test_none_mode_is_empty(self):
        assert session.build_session("none", [SessionItem(1, 1, "drill", 10)], [_track(1)], 45) == []

    def test_largest_deficit_track_comes_first(self):
        items = [SessionItem(1, 1, "drill", 20), SessionItem(2, 2, "drill", 20)]
        tracks = [_track(1, share=100, logged=90), _track(2, share=100, logged=0)]
        assert [p.item_id for p in session.build_session("normal", items, tracks, 45)] == [2, 1]

    def test_fills_but_never_exceeds_the_daily_maximum(self):
        items = [SessionItem(i, 1, "drill", 20) for i in range(1, 5)]
        picks = session.build_session("normal", items, [_track(1)], 45)
        assert sum(p.minutes for p in picks) == 40

    def test_skips_an_item_that_does_not_fit_and_takes_a_smaller_one(self):
        items = [SessionItem(1, 1, "drill", 30, overdue_days=5), SessionItem(2, 1, "drill", 30, overdue_days=1),
                 SessionItem(3, 1, "drill", 10)]
        picks = session.build_session("normal", items, [_track(1)], 45)
        assert [p.item_id for p in picks] == [1, 3]

    def test_order_inside_a_track_without_a_path_is_drill_then_one_shot_then_maintenance(self):
        items = [
            SessionItem(1, 1, "maintenance", 5), SessionItem(2, 1, "one_shot", 5), SessionItem(3, 1, "drill", 5),
            SessionItem(4, 1, "maintenance", 5),
        ]
        assert [p.item_id for p in session.build_session("normal", items, [_track(1)], 45)] == [3, 2, 1, 4]

    def test_path_track_order_is_warmup_unit_application_drills_one_shots_one_maintenance(self):
        items = [
            SessionItem(1, 1, "maintenance", 5, overdue_days=2),
            SessionItem(2, 1, "maintenance", 5, overdue_days=8),
            SessionItem(3, 1, "one_shot", 5),
            SessionItem(4, 1, "drill", 5),
            SessionItem(5, 1, "drill", 5, in_current_unit=True, role="application"),
            SessionItem(6, 1, "drill", 5, in_current_unit=True, role="exercise"),
            SessionItem(7, 1, "one_shot", 5, in_current_unit=True),
            SessionItem(8, 1, "drill", 5, in_current_unit=True, role="warmup"),
        ]
        picks = session.build_session("normal", items, [_track(1)], 45, path_track_ids=frozenset({1}))
        assert [p.item_id for p in picks] == [8, 6, 7, 5, 4, 3, 2]

    def test_path_cap_on_maintenance_is_per_track(self):
        items = [
            SessionItem(1, 1, "maintenance", 5), SessionItem(2, 1, "maintenance", 5),
            SessionItem(3, 2, "maintenance", 5), SessionItem(4, 2, "maintenance", 5),
        ]
        picks = session.build_session("normal", items, [_track(1), _track(2)], 45, path_track_ids=frozenset({1}))
        assert [p.item_id for p in picks] == [1, 3, 4]

    def test_in_current_unit_has_no_effect_outside_a_path_track(self):
        items = [SessionItem(1, 1, "maintenance", 5, in_current_unit=True, role="warmup"), SessionItem(2, 1, "drill", 5)]
        assert [p.item_id for p in session.build_session("normal", items, [_track(1)], 45)] == [2, 1]

    def test_most_overdue_maintenance_first(self):
        items = [SessionItem(1, 1, "maintenance", 5, overdue_days=1), SessionItem(2, 1, "maintenance", 5, overdue_days=9)]
        assert session.build_session("normal", items, [_track(1)], 45)[0].item_id == 2

    def test_paused_track_is_skipped(self):
        items = [SessionItem(1, 1, "drill", 10), SessionItem(2, 2, "drill", 10)]
        picks = session.build_session("normal", items, [_track(1, paused=True), _track(2)], 45)
        assert [p.item_id for p in picks] == [2]

    def test_short_mode_is_one_item_by_deficit_cut_to_ten_minutes(self):
        items = [SessionItem(1, 1, "drill", 30), SessionItem(2, 2, "drill", 30)]
        tracks = [_track(1, logged=100), _track(2, logged=0)]
        picks = session.build_session("short", items, tracks, 45)
        assert [(p.item_id, p.minutes) for p in picks] == [(2, 10)]

    def test_a_track_ignored_all_week_beats_the_favourite(self):
        items = [SessionItem(1, 1, "drill", 15), SessionItem(2, 2, "drill", 15)]
        tracks = [_track(1, share=150, logged=200), _track(2, share=150, logged=0)]
        assert session.build_session("short", items, tracks, 45)[0].track_id == 2


class TestTrackSession:
    def test_fills_the_slot_in_practice_order_and_returns_the_rest(self):
        items = [SessionItem(1, 1, "drill", 10), SessionItem(2, 1, "drill", 15, in_current_unit=True, role="warmup"),
                 SessionItem(3, 1, "one_shot", 10)]
        picks, extras = session.track_session(items, True, 30)
        assert [p.item_id for p in picks] == [2, 1] and [e.item_id for e in extras] == [3]

    def test_a_slot_smaller_than_the_first_item_still_gets_it(self):
        picks, extras = session.track_session([SessionItem(1, 1, "drill", 40)], False, 30)
        assert [p.item_id for p in picks] == [1] and extras == []

    def test_path_track_keeps_one_maintenance_item(self):
        items = [SessionItem(1, 1, "maintenance", 5), SessionItem(2, 1, "maintenance", 5)]
        picks, extras = session.track_session(items, True, 30)
        assert [p.item_id for p in picks] == [1] and extras == []
