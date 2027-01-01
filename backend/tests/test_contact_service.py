from types import SimpleNamespace
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.organizer.contacts.service import (
    ContactService,
    _has_useful_data,
    _next_birthday,
    _parse_birthday,
    _parse_birthday_text,
    _relationship_from_memberships,
    _to_row,
    to_card,
)
from app.features.organizer.contacts.schemas import ContactCreate, ContactFilters, ContactRead, ContactUpdate


class TestHasUsefulData:
    def test_returns_true_when_name_present(self):
        raw = {"names": [{"displayName": "Alice"}]}
        assert _has_useful_data(raw) is True

    def test_returns_false_when_no_names(self):
        assert _has_useful_data({}) is False
        assert _has_useful_data({"names": []}) is False


class TestToRow:
    def test_basic_contact(self):
        raw = {
            "resourceName": "people/c123",
            "names": [{"displayName": "Alice"}],
            "emailAddresses": [{"value": "alice@example.com"}],
            "phoneNumbers": [{"value": "+351900000000"}],
            "birthdays": [],
        }
        row = _to_row(raw)
        assert row["provider_id"] == "people/c123"
        assert row["name"] == "Alice"
        assert row["email"] == "alice@example.com"
        assert row["phone"] == "+351900000000"
        assert row["birthday"] is None

    def test_missing_optional_fields(self):
        raw = {
            "resourceName": "people/c456",
            "names": [{"displayName": "Bob"}],
        }
        row = _to_row(raw)
        assert row["email"] is None
        assert row["phone"] is None
        assert row["birthday"] is None
        assert row["website"] is None

    def test_website_extracted_from_urls(self):
        raw = {
            "resourceName": "people/c789",
            "names": [{"displayName": "Cara"}],
            "urls": [{"value": "https://linkedin.com/in/cara", "type": "other"}],
        }
        row = _to_row(raw)
        assert row["website"] == "https://linkedin.com/in/cara"

    def test_no_memberships_defaults_relationship_to_other(self):
        raw = {
            "resourceName": "people/c456",
            "names": [{"displayName": "Bob"}],
        }
        row = _to_row(raw)
        assert row["relationship"] == "other"

    def test_relationship_resolved_from_matching_group_label(self):
        raw = {
            "resourceName": "people/c1",
            "names": [{"displayName": "Alice"}],
            "memberships": [
                {"contactGroupMembership": {"contactGroupResourceName": "contactGroups/family123"}}
            ],
        }
        group_names = {"contactGroups/family123": "Family"}
        row = _to_row(raw, group_names)
        assert row["relationship"] == "family"

    def test_birthday_parsed_from_date(self):
        raw = {
            "resourceName": "people/c789",
            "names": [{"displayName": "Carol"}],
            "birthdays": [{"date": {"year": 1990, "month": 3, "day": 15}}],
        }
        row = _to_row(raw)
        assert row["birthday"] == date(1990, 3, 15)

    def test_birthday_parsed_from_text_fallback(self):
        raw = {
            "resourceName": "people/c999",
            "names": [{"displayName": "Dave"}],
            "birthdays": [{"text": "March 15"}],
        }
        row = _to_row(raw)
        assert row["birthday"] is not None
        assert row["birthday"].month == 3
        assert row["birthday"].day == 15


class TestRelationshipFromMemberships:
    def test_family_label_maps_to_family(self):
        memberships = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g1"}}]
        group_names = {"contactGroups/g1": "Family"}
        assert _relationship_from_memberships(memberships, group_names) == "family"

    def test_relatives_label_maps_to_relative(self):
        memberships = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g2"}}]
        group_names = {"contactGroups/g2": "Relatives"}
        assert _relationship_from_memberships(memberships, group_names) == "relative"

    @pytest.mark.parametrize("label,expected", [("Close Friends", "close_friend"), ("Kids", "kid")])
    def test_new_labels_are_mapped(self, label, expected):
        memberships = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g9"}}]
        assert _relationship_from_memberships(memberships, {"contactGroups/g9": label}) == expected

    def test_closest_label_wins_whatever_google_returns_first(self):
        memberships = [
            {"contactGroupMembership": {"contactGroupResourceName": f"contactGroups/{g}"}} for g in ("g1", "g2")
        ]
        group_names = {"contactGroups/g1": "Friends", "contactGroups/g2": "Close Friends"}
        assert _relationship_from_memberships(memberships, group_names) == "close_friend"

    def test_friends_label_maps_to_friend(self):
        memberships = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g3"}}]
        group_names = {"contactGroups/g3": "Friends"}
        assert _relationship_from_memberships(memberships, group_names) == "friend"

    def test_label_matching_is_case_insensitive(self):
        memberships = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g1"}}]
        group_names = {"contactGroups/g1": "family"}
        assert _relationship_from_memberships(memberships, group_names) == "family"

    def test_unrecognised_label_defaults_to_other(self):
        memberships = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g4"}}]
        group_names = {"contactGroups/g4": "Work"}
        assert _relationship_from_memberships(memberships, group_names) == "other"

    def test_no_memberships_defaults_to_other(self):
        assert _relationship_from_memberships([], {}) == "other"

    def test_non_group_membership_entries_are_skipped(self):
        memberships = [{"domainMembership": {"inViewerDomain": True}}]
        assert _relationship_from_memberships(memberships, {}) == "other"

    def test_first_matching_group_wins(self):
        memberships = [
            {"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g1"}},
            {"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g2"}},
        ]
        group_names = {"contactGroups/g1": "Family", "contactGroups/g2": "Friends"}
        assert _relationship_from_memberships(memberships, group_names) == "family"


class TestParseBirthday:
    def test_full_date(self):
        assert _parse_birthday({"year": 1990, "month": 6, "day": 23}) == date(1990, 6, 23)

    def test_no_year_uses_placeholder(self):
        result = _parse_birthday({"year": 0, "month": 6, "day": 23})
        assert result is not None
        assert result.month == 6
        assert result.day == 23
        assert result.year == 2000

    def test_missing_month_returns_none(self):
        assert _parse_birthday({"day": 23}) is None

    def test_none_input_returns_none(self):
        assert _parse_birthday(None) is None

    def test_text_fallback_when_no_date(self):
        result = _parse_birthday(None, "June 23, 1990")
        assert result == date(1990, 6, 23)

    def test_text_fallback_no_year(self):
        result = _parse_birthday(None, "June 23")
        assert result is not None
        assert result.month == 6
        assert result.day == 23

    def test_date_takes_priority_over_text(self):
        result = _parse_birthday({"year": 1990, "month": 6, "day": 23}, "March 15")
        assert result == date(1990, 6, 23)

    def test_unparseable_text_returns_none(self):
        result = _parse_birthday(None, "sometime in summer")
        assert result is None


class TestParseBirthdayText:
    def test_long_month_with_year(self):
        assert _parse_birthday_text("June 15, 1990") == date(1990, 6, 15)

    def test_short_month_with_year(self):
        assert _parse_birthday_text("Jun 15, 1990") == date(1990, 6, 15)

    def test_iso_format(self):
        assert _parse_birthday_text("1990-06-15") == date(1990, 6, 15)

    def test_us_slash_format(self):
        assert _parse_birthday_text("06/15/1990") == date(1990, 6, 15)

    def test_long_month_no_year(self):
        result = _parse_birthday_text("June 15")
        assert result is not None
        assert result.month == 6
        assert result.day == 15

    def test_unrecognised_format_returns_none(self):
        assert _parse_birthday_text("not a date") is None


class TestNextBirthday:
    def test_birthday_later_this_year(self):
        bd = date(1990, 12, 25)
        today = date(2026, 6, 23)
        result = _next_birthday(bd, today)
        assert result == date(2026, 12, 25)

    def test_birthday_already_past_this_year(self):
        bd = date(1990, 1, 1)
        today = date(2026, 6, 23)
        result = _next_birthday(bd, today)
        assert result == date(2027, 1, 1)

    def test_birthday_today(self):
        bd = date(1990, 6, 23)
        today = date(2026, 6, 23)
        result = _next_birthday(bd, today)
        assert result == today

    def test_feb29_non_leap_year_falls_back_to_mar1(self):
        bd = date(2000, 2, 29)
        today = date(2026, 6, 23)
        result = _next_birthday(bd, today)
        assert result == date(2027, 3, 1)


def _make_contact_orm(id=1, provider_id="people/c1", name="Alice", email="alice@example.com", phone=None, birthday=None, is_self=False, relationship=None, website=None):
    c = MagicMock()
    c.id = id
    c.provider_id = provider_id
    c.name = name
    c.email = email
    c.phone = phone
    c.birthday = birthday
    c.is_self = is_self
    c.relationship = relationship
    c.website = website
    c.model_fields = {}
    return c


class TestContactService:
    @pytest.fixture
    def mock_client(self):
        return AsyncMock()

    @pytest.fixture
    def mock_provider(self):
        return AsyncMock()

    @pytest.fixture
    def mock_session(self):
        return AsyncMock()

    @pytest.fixture
    def service(self, mock_client, mock_session):
        svc = ContactService(session=mock_session, client=mock_client)
        svc._birthday_settings = AsyncMock()
        svc._birthday_settings.get.return_value = SimpleNamespace(birthday_lookahead_days=7)
        return svc

    @pytest.fixture
    def service_with_provider(self, mock_client, mock_provider, mock_session):
        return ContactService(session=mock_session, client=mock_client, provider=mock_provider)

    @pytest.mark.asyncio
    async def test_sync_returns_count(self, service, mock_client):
        mock_client.list_connections.return_value = [
            {"resourceName": "people/c1", "names": [{"displayName": "Alice"}]},
            {"resourceName": "people/c2", "names": [{"displayName": "Bob"}]},
        ]
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.upsert = AsyncMock(return_value=2)
            count = await service.sync()

        assert count == 2

    @pytest.mark.asyncio
    async def test_sync_skips_contacts_without_names(self, service, mock_client):
        mock_client.list_connections.return_value = [
            {"resourceName": "people/c1", "names": [{"displayName": "Alice"}]},
            {"resourceName": "people/c2"},
        ]
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.upsert = AsyncMock(return_value=1)
            count = await service.sync()
            call_args = MockRepo.return_value.upsert.call_args[0][0]

        assert len(call_args) == 1
        assert call_args[0]["provider_id"] == "people/c1"
        assert count == 1

    @pytest.mark.asyncio
    async def test_sync_resolves_relationship_from_contact_groups(self, service, mock_client):
        mock_client.list_connections.return_value = [
            {
                "resourceName": "people/c1",
                "names": [{"displayName": "Mom"}],
                "memberships": [
                    {"contactGroupMembership": {"contactGroupResourceName": "contactGroups/g1"}}
                ],
            },
        ]
        mock_client.list_contact_groups.return_value = [
            {"resourceName": "contactGroups/g1", "formattedName": "Family"},
        ]
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.upsert = AsyncMock(return_value=1)
            await service.sync()
            call_args = MockRepo.return_value.upsert.call_args[0][0]

        assert call_args[0]["relationship"] == "family"

    @pytest.mark.asyncio
    async def test_sync_continues_when_contact_groups_fetch_fails(self, service, mock_client):
        mock_client.list_connections.return_value = [
            {"resourceName": "people/c1", "names": [{"displayName": "Alice"}]},
        ]
        mock_client.list_contact_groups.side_effect = Exception("boom")
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.upsert = AsyncMock(return_value=1)
            count = await service.sync()

        assert count == 1

    @pytest.mark.asyncio
    async def test_sync_raises_503_when_client_is_none(self, mock_session):
        from fastapi import HTTPException
        svc = ContactService(session=mock_session)
        with pytest.raises(HTTPException) as exc_info:
            await svc.sync()
        assert exc_info.value.status_code == 503

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_within_window(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Alice"
        contact.birthday = date(1990, 6, 28)
        contact.is_self = False

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert len(result) == 1
        assert result[0]["name"] == "Alice"
        assert result[0]["days_until"] == 5

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_excludes_outside_window(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Bob"
        contact.birthday = date(1990, 7, 20)
        contact.is_self = False

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert result == []

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_default_window_is_7_days(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Carl"
        contact.birthday = date(1990, 7, 1)
        contact.is_self = False
        contact.relationship = "friend"

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert result == []

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_window_follows_the_setting(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Friend"
        contact.birthday = date(1990, 7, 5)
        contact.is_self = False
        contact.relationship = "friend"
        service._birthday_settings.get.return_value = SimpleNamespace(birthday_lookahead_days=14)

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert [r["name"] for r in result] == ["Friend"]

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_family_gets_30_day_window(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Mom"
        contact.birthday = date(1960, 7, 15)
        contact.is_self = False
        contact.relationship = "family"

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert len(result) == 1
        assert result[0]["name"] == "Mom"
        assert result[0]["relationship"] == "family"

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_relative_gets_30_day_window(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Cousin"
        contact.birthday = date(1990, 7, 15)
        contact.is_self = False
        contact.relationship = "relative"

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert len(result) == 1
        assert result[0]["name"] == "Cousin"

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_friend_outside_7_days_excluded(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Friend"
        contact.birthday = date(1990, 7, 15)
        contact.is_self = False
        contact.relationship = "friend"

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert result == []

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_flags_self(self, service):
        today = date(2026, 6, 23)
        contact = MagicMock()
        contact.name = "Sam Example"
        contact.birthday = date(1990, 6, 28)
        contact.is_self = True

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[contact])
            result = await service.get_upcoming_birthdays(today)

        assert len(result) == 1
        assert result[0]["is_self"] is True

    @pytest.mark.asyncio
    async def test_get_upcoming_birthdays_sorted_by_days(self, service):
        today = date(2026, 6, 23)
        c1 = MagicMock()
        c1.name = "Alice"
        c1.birthday = date(1990, 6, 29)
        c1.is_self = False
        c2 = MagicMock()
        c2.name = "Bob"
        c2.birthday = date(1990, 6, 25)
        c2.is_self = False

        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_all_with_birthday = AsyncMock(return_value=[c1, c2])
            result = await service.get_upcoming_birthdays(today)

        assert result[0]["name"] == "Bob"
        assert result[1]["name"] == "Alice"

    @pytest.mark.asyncio
    async def test_get_contact_returns_read(self, service):
        orm = _make_contact_orm()
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=orm)
            result = await service.get_contact(1)
        assert isinstance(result, ContactRead)
        assert result.name == "Alice"

    @pytest.mark.asyncio
    async def test_get_contact_returns_none_when_missing(self, service):
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=None)
            result = await service.get_contact(999)
        assert result is None

    @pytest.mark.asyncio
    async def test_get_contacts_returns_list(self, service):
        orm = _make_contact_orm()
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contacts = AsyncMock(return_value=[orm])
            filters = ContactFilters(
                limit=100, offset=0, name=None, email=None, letter=None, has_birthday=None, relationship=None
            )
            result = await service.get_contacts(filters)
        assert len(result) == 1
        assert result[0].name == "Alice"

    @pytest.mark.asyncio
    async def test_create_contact_raises_503_without_provider(self, service):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            await service.create_contact(ContactCreate(name="New Person"))
        assert exc_info.value.status_code == 503

    @pytest.mark.asyncio
    async def test_create_contact_write_through(self, service_with_provider, mock_provider):
        mock_provider.create = AsyncMock(return_value={"id": "people/cnew"})
        orm = _make_contact_orm(id=5, provider_id="people/cnew", name="New Person")
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.create_contact = AsyncMock(return_value=orm)
            result = await service_with_provider.create_contact(ContactCreate(name="New Person"))

        mock_provider.create.assert_called_once()
        assert result.provider_id == "people/cnew"

    @pytest.mark.asyncio
    async def test_create_contact_forgets_the_cached_names(self, service_with_provider, mock_provider):
        mock_provider.create = AsyncMock(return_value={"id": "people/cnew"})
        orm = _make_contact_orm(id=5, provider_id="people/cnew", name="New Person")
        with patch("app.features.organizer.contacts.service.ContactRepository") as MockRepo, patch(
            "app.features.organizer.contacts.service.invalidate_name_index"
        ) as invalidate:
            MockRepo.return_value.create_contact = AsyncMock(return_value=orm)
            await service_with_provider.create_contact(ContactCreate(name="New Person"))

        invalidate.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_contact_returns_none_when_missing(self, service_with_provider):
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=None)
            result = await service_with_provider.update_contact(999, ContactUpdate(name="X"))
        assert result is None

    @pytest.mark.asyncio
    async def test_update_contact_raises_503_without_provider(self, service):
        from fastapi import HTTPException
        orm = _make_contact_orm()
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=orm)
            with pytest.raises(HTTPException) as exc_info:
                await service.update_contact(1, ContactUpdate(name="Updated"))
        assert exc_info.value.status_code == 503

    @pytest.mark.asyncio
    async def test_update_contact_write_through(self, service_with_provider, mock_provider):
        orm = _make_contact_orm()
        updated_orm = _make_contact_orm(name="Updated Alice")
        mock_provider.update = AsyncMock(return_value={"id": "people/c1"})
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=orm)
            MockRepo.return_value.update_contact = AsyncMock(return_value=updated_orm)
            result = await service_with_provider.update_contact(1, ContactUpdate(name="Updated Alice"))

        mock_provider.update.assert_called_once()
        assert result.name == "Updated Alice"

    @pytest.mark.asyncio
    async def test_delete_contact_raises_503_without_provider(self, service):
        from fastapi import HTTPException
        orm = _make_contact_orm()
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=orm)
            with pytest.raises(HTTPException) as exc_info:
                await service.delete_contact(1)
        assert exc_info.value.status_code == 503

    @pytest.mark.asyncio
    async def test_delete_contact_noop_when_missing(self, service_with_provider):
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=None)
            await service_with_provider.delete_contact(999)
            MockRepo.return_value.delete_contact.assert_not_called()

    @pytest.mark.asyncio
    async def test_delete_contact_write_through(self, service_with_provider, mock_provider):
        orm = _make_contact_orm()
        mock_provider.delete = AsyncMock()
        with __import__("unittest.mock", fromlist=["patch"]).patch(
            "app.features.organizer.contacts.service.ContactRepository"
        ) as MockRepo:
            MockRepo.return_value.get_contact = AsyncMock(return_value=orm)
            MockRepo.return_value.delete_contact = AsyncMock()
            await service_with_provider.delete_contact(1)

        mock_provider.delete.assert_called_once()
        assert mock_provider.delete.call_args[0][0] == "people/c1"


def _person(id=1, name="Борис", birthday=date(1990, 3, 10), relationship="other", phone="+10000000001"):
    return SimpleNamespace(
        id=id, provider_id=f"people/c{id}", name=name, email=None, phone=phone, birthday=birthday,
        is_self=False, relationship=relationship, website=None,
    )


class TestToCard:
    def test_next_birthday_and_age(self):
        card = to_card(_person(), date(2026, 3, 1))
        assert (card.next_birthday, card.days_left, card.turning) == (date(2026, 3, 10), 9, 36)

    def test_year_end_rolls_over(self):
        card = to_card(_person(birthday=date(1990, 1, 2)), date(2026, 12, 30))
        assert (card.next_birthday, card.days_left, card.turning) == (date(2027, 1, 2), 3, 37)

    def test_leap_day_falls_on_first_of_march(self):
        card = to_card(_person(birthday=date(1992, 2, 29)), date(2027, 2, 1))
        assert card.next_birthday == date(2027, 3, 1)

    def test_placeholder_year_gives_no_age(self):
        card = to_card(_person(birthday=date(2000, 3, 10)), date(2026, 3, 1))
        assert card.birth_year is None and card.turning is None

    def test_without_birthday(self):
        card = to_card(_person(birthday=None), date(2026, 3, 1))
        assert card.phone == "+10000000001"
        assert card.next_birthday is None and card.days_left is None


class TestNameLookups:
    def _repo(self, people):
        repo = AsyncMock()
        repo.get_contacts = AsyncMock(return_value=people)
        repo.get_all_with_birthday = AsyncMock(return_value=[p for p in people if p.birthday])
        return patch("app.features.organizer.contacts.service.ContactRepository", return_value=repo), repo

    async def test_name_filter_matches_other_alphabet_and_pages_after_matching(self):
        people = [_person(1, "Вера"), _person(2, "Борис Example"), _person(3, "Борис Sample")]
        patcher, repo = self._repo(people)
        filters = ContactFilters(
            limit=1, offset=1, name="boris", email=None, letter=None, has_birthday=None, relationship="friend"
        )
        with patcher:
            result = await ContactService(MagicMock()).get_contacts(filters)

        assert [c.id for c in result] == [3]
        fetched = repo.get_contacts.call_args.args[0]
        assert (fetched.name, fetched.limit, fetched.offset, fetched.relationship) == (None, None, 0, "friend")

    async def test_find_by_name_keeps_only_the_best_hits(self):
        patcher, _ = self._repo([_person(1, "Anastasia"), _person(2, "Ana")])
        with patcher:
            result = await ContactService(MagicMock()).find_by_name("Ana", date(2026, 3, 1))
        assert [c.id for c in result] == [2]

    @pytest.mark.parametrize(
        "period, expected", [("today", [1]), ("tomorrow", [2]), ("week", [1, 2, 3]), ("month", [1, 2, 3, 4])]
    )
    async def test_birthday_periods(self, period, expected):
        days = {1: date(1990, 3, 1), 2: date(1990, 3, 2), 3: date(1990, 3, 7), 4: date(1990, 3, 31), 5: date(1990, 4, 1)}
        people = [_person(i, f"Person {i}", born) for i, born in days.items()]
        patcher, _ = self._repo(people)
        with patcher:
            result = await ContactService(MagicMock()).get_birthdays(date(2026, 3, 1), period)
        assert [c.id for c in result] == expected

    async def test_birthdays_by_relationship(self):
        patcher, _ = self._repo([_person(1, relationship="friend"), _person(2, relationship="family")])
        with patcher:
            result = await ContactService(MagicMock()).get_birthdays(date(2026, 3, 10), "today", "friend")
        assert [c.id for c in result] == [1]
