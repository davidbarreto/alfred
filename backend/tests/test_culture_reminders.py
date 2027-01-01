from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.features.core.reminders.service import ReminderService
from app.features.culture.reminders import CultureReminder, build_culture_reminders
from app.features.culture.settings.schemas import CultureSettingsRead

NOW = datetime(2027, 3, 1, 10, 0)


def _event(**kw):
    base = dict(
        id=1, title="The Examples live", city=SimpleNamespace(name="Exampleville"), starts_on=date(2027, 5, 1),
        status="interested", on_sale_at=None, book_by=None, visit=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _kinds(events, asking=()):
    return [r.kind for r in build_culture_reminders(list(events), list(asking), NOW, CultureSettingsRead())]


class TestRules:
    def test_on_sale_soon_and_today(self):
        assert _kinds([_event(on_sale_at=datetime(2027, 3, 3, 10))]) == ["culture_on_sale_soon"]
        assert _kinds([_event(on_sale_at=datetime(2027, 3, 1, 9))]) == ["culture_on_sale_today"]
        assert _kinds([_event(on_sale_at=datetime(2027, 3, 4, 10))]) == []
        assert _kinds([_event(on_sale_at=datetime(2027, 2, 28, 10))]) == []

    def test_book_by_within_the_window(self):
        assert _kinds([_event(book_by=date(2027, 3, 8))]) == ["culture_book_by"]
        assert _kinds([_event(book_by=date(2027, 3, 9))]) == []
        assert _kinds([_event(book_by=date(2027, 2, 28))]) == []

    def test_booked_and_dismissed_shows_are_not_chased(self):
        for status in ("booked", "dismissed"):
            assert _kinds([_event(status=status, book_by=date(2027, 3, 2))]) == []

    def test_did_you_go_stops_after_two_weeks(self):
        recent = _event(visit=SimpleNamespace(visit_date=date(2027, 2, 27)))
        old = _event(id=2, visit=SimpleNamespace(visit_date=date(2027, 2, 1)))
        assert _kinds([], [recent, old]) == ["culture_did_you_go"]


class TestDelivery:
    async def test_the_marker_lives_as_long_as_its_window(self):
        service = ReminderService(AsyncMock(), AsyncMock(), culture=AsyncMock())
        service._culture_reminder_service.get_reminders.return_value = [
            CultureReminder("culture_book_by", 1, "Book it", dedup_days=8),
        ]
        service._already_reminded = AsyncMock(return_value=False)
        service._mark_reminded = AsyncMock()
        today = date(2027, 3, 1)
        assert await service._collect_culture_lines(today) == ["\U0001f3ad Book it"]
        assert service._mark_reminded.await_args.args[3] == timedelta(days=8)
        assert service._already_reminded.await_count == 8

    async def test_already_sent_is_skipped(self):
        service = ReminderService(AsyncMock(), AsyncMock(), culture=AsyncMock())
        service._culture_reminder_service.get_reminders.return_value = [CultureReminder("culture_book_by", 1, "x")]
        service._already_reminded = AsyncMock(return_value=True)
        assert await service._collect_culture_lines(date(2027, 3, 1)) == []
