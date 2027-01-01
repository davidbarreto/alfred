from __future__ import annotations

import logging
from datetime import date, timedelta

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.organizer.contacts.name_match import best_matches, search_matches
from app.features.organizer.contacts.notification_settings.service import ContactBirthdaySettingsService
from app.features.organizer.contacts.repository import ContactRepository
from app.features.organizer.contacts.schemas import (
    ContactCard,
    ContactCreate,
    ContactFilters,
    ContactRead,
    ContactUpdate,
)
from app.integrations.google_contacts.client import GoogleContactsClient
from app.shared.protocols.storage import StorageProvider
from app.shared.utils.name_index import invalidate_name_index

logger = logging.getLogger(__name__)

# Close relatives are listed at least this far ahead, whatever the birthday look-ahead setting says.
_BIRTHDAY_LOOKAHEAD_DAYS_BY_RELATIONSHIP = {
    "family": 30,
    "relative": 30,
}
# Google label -> relationship, closest first: a contact carrying several labels takes the first one listed here.
_RELATIONSHIP_LABEL_MAP = {
    "family": "family",
    "relatives": "relative",
    "close friends": "close_friend",
    "kids": "kid",
    "friends": "friend",
}
_PLACEHOLDER_YEAR = 2000
# Days ahead of today, first and last, each birthday period covers.
BIRTHDAY_PERIODS = {"today": (0, 0), "tomorrow": (1, 1), "week": (0, 6), "month": (0, 30)}
_NO_WRITE_ACCESS_DETAIL = (
    "Google Contacts write access not authorized. "
    "Re-authorize via GET /integration/google-contacts/oauth/url (full contacts scope required)."
)


class ContactService:
    def __init__(
        self,
        session: AsyncSession,
        client: GoogleContactsClient | None = None,
        provider: StorageProvider | None = None,
    ) -> None:
        self._client = client
        self._session = session
        self._provider = provider
        self._birthday_settings = ContactBirthdaySettingsService(session)

    async def sync(self) -> int:
        if self._client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Google Contacts not authorized.",
            )
        raw = await self._client.list_connections()
        try:
            groups = await self._client.list_contact_groups()
        except Exception:
            logger.warning("Failed to fetch Google contact groups; skipping relationship sync", exc_info=True)
            groups = []
        group_names = {
            g["resourceName"]: g.get("formattedName") or g.get("name") or ""
            for g in groups
            if g.get("resourceName")
        }
        rows = [_to_row(c, group_names) for c in raw if _has_useful_data(c)]
        repo = ContactRepository(self._session)
        count = await repo.upsert(rows)
        invalidate_name_index()
        logger.info("Synced %d contacts from Google", count)
        return count

    async def get_contact(self, contact_id: int) -> ContactRead | None:
        repo = ContactRepository(self._session)
        contact = await repo.get_contact(contact_id)
        if contact is None:
            return None
        return ContactRead.model_validate(contact)

    async def get_contacts(self, filters: ContactFilters) -> list[ContactRead]:
        repo = ContactRepository(self._session)
        if filters.name is None:
            contacts = await repo.get_contacts(filters)
        else:
            # Names are matched in Python (other alphabet, accents), so paging happens after matching.
            candidates = await repo.get_contacts(
                ContactFilters(
                    limit=None,
                    offset=0,
                    name=None,
                    email=filters.email,
                    letter=filters.letter,
                    has_birthday=filters.has_birthday,
                    relationship=filters.relationship,
                )
            )
            matches = search_matches(filters.name, candidates, key=lambda c: c.name)
            contacts = matches[filters.offset:][: filters.limit]
        return [ContactRead.model_validate(c) for c in contacts]

    async def find_by_name(self, name: str, today: date) -> list[ContactCard]:
        """The contacts a spoken or typed name most likely means."""
        repo = ContactRepository(self._session)
        contacts = await repo.get_contacts(
            ContactFilters(
                limit=None, offset=0, name=None, email=None, letter=None, has_birthday=None, relationship=None
            )
        )
        return [to_card(c, today) for c in best_matches(name, contacts, key=lambda c: c.name)]

    async def get_birthdays(self, today: date, period: str, relationship: str | None = None) -> list[ContactCard]:
        first, last = BIRTHDAY_PERIODS[period]
        repo = ContactRepository(self._session)
        cards = [
            to_card(contact, today)
            for contact in await repo.get_all_with_birthday()
            if relationship is None or contact.relationship == relationship
        ]
        return sorted((c for c in cards if first <= c.days_left <= last), key=lambda c: (c.days_left, c.name))

    async def create_contact(self, contact_create: ContactCreate) -> ContactRead:
        if self._provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_NO_WRITE_ACCESS_DETAIL,
            )
        record = await self._provider.create(contact_create.model_dump(), self._session)
        repo = ContactRepository(self._session)
        contact = await repo.create_contact(contact_create, record["id"])
        invalidate_name_index()
        logger.info("Contact created: id=%d name=%r", contact.id, contact_create.name)
        return ContactRead.model_validate(contact)

    async def update_contact(self, contact_id: int, contact_update: ContactUpdate) -> ContactRead | None:
        repo = ContactRepository(self._session)
        contact = await repo.get_contact(contact_id)
        if contact is None:
            return None
        if self._provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_NO_WRITE_ACCESS_DETAIL,
            )
        await self._provider.update(
            contact.provider_id,
            contact_update.model_dump(exclude_unset=True),
            self._session,
        )
        updated = await repo.update_contact(contact_id, contact_update)
        invalidate_name_index()
        logger.info("Contact updated: id=%d", contact_id)
        return ContactRead.model_validate(updated)

    async def delete_contact(self, contact_id: int) -> None:
        repo = ContactRepository(self._session)
        contact = await repo.get_contact(contact_id)
        if contact is None:
            return
        if self._provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_NO_WRITE_ACCESS_DETAIL,
            )
        await self._provider.delete(contact.provider_id, self._session)
        await repo.delete_contact(contact_id)
        invalidate_name_index()
        logger.info("Contact deleted: id=%d", contact_id)

    async def get_upcoming_birthdays(self, today: date) -> list[dict]:
        """Birthdays within `organizer.birthday_lookahead_days` (family and relatives at least 30 days)."""
        repo = ContactRepository(self._session)
        contacts = await repo.get_all_with_birthday()
        base = (await self._birthday_settings.get()).birthday_lookahead_days
        result = []
        for contact in contacts:
            lookahead = max(base, _BIRTHDAY_LOOKAHEAD_DAYS_BY_RELATIONSHIP.get(contact.relationship, 0))
            window_end = today + timedelta(days=lookahead)
            next_bd = _next_birthday(contact.birthday, today)  # type: ignore[arg-type]
            if today <= next_bd <= window_end:
                result.append({
                    "name": contact.name,
                    "days_until": (next_bd - today).days,
                    "date": next_bd,
                    "is_self": contact.is_self,
                    "relationship": contact.relationship,
                })
        result.sort(key=lambda x: x["days_until"])
        return result


def to_card(contact, today: date) -> ContactCard:
    card = ContactCard(id=contact.id, name=contact.name, phone=contact.phone, relationship=contact.relationship)
    if contact.birthday is None:
        return card
    card.next_birthday = _next_birthday(contact.birthday, today)
    card.days_left = (card.next_birthday - today).days
    if contact.birthday.year != _PLACEHOLDER_YEAR:
        card.birth_year = contact.birthday.year
        card.turning = card.next_birthday.year - card.birth_year or None
    return card


def _has_useful_data(raw: dict) -> bool:
    names = raw.get("names") or []
    return bool(names)


def _to_row(raw: dict, group_names: dict[str, str] | None = None) -> dict:
    names = raw.get("names") or []
    emails = raw.get("emailAddresses") or []
    phones = raw.get("phoneNumbers") or []
    birthdays = raw.get("birthdays") or []
    memberships = raw.get("memberships") or []
    urls = raw.get("urls") or []

    name = names[0].get("displayName", "") if names else ""
    email = emails[0].get("value") if emails else None
    phone = phones[0].get("value") if phones else None
    website = urls[0].get("value") if urls else None
    if birthdays:
        bd_obj = birthdays[0]
        birthday = _parse_birthday(bd_obj.get("date"), bd_obj.get("text"))
    else:
        birthday = None

    return {
        "provider_id": raw["resourceName"],
        "name": name,
        "email": email,
        "phone": phone,
        "birthday": birthday,
        "relationship": _relationship_from_memberships(memberships, group_names or {}),
        "website": website,
    }


def _relationship_from_memberships(memberships: list[dict], group_names: dict[str, str]) -> str:
    labels = {
        group_names.get((m.get("contactGroupMembership") or {}).get("contactGroupResourceName"), "").strip().lower()
        for m in memberships
    }
    return next((value for label, value in _RELATIONSHIP_LABEL_MAP.items() if label in labels), "other")


_BIRTHDAY_TEXT_FORMATS = [
    ("%B %d, %Y", True),
    ("%b %d, %Y", True),
    ("%Y-%m-%d", True),
    ("%m/%d/%Y", True),
    ("%d/%m/%Y", True),
    ("%B %d", False),
    ("%b %d", False),
    ("%m/%d", False),
]


def _parse_birthday_text(text: str) -> date | None:
    from datetime import datetime as _dt
    for fmt, has_year in _BIRTHDAY_TEXT_FORMATS:
        try:
            d = _dt.strptime(text.strip(), fmt)
            year = d.year if has_year else _PLACEHOLDER_YEAR
            return date(year, d.month, d.day)
        except ValueError:
            continue
    logger.warning("Could not parse birthday text %r", text)
    return None


def _parse_birthday(bd: dict | None, text: str | None = None) -> date | None:
    if bd:
        month = bd.get("month")
        day = bd.get("day")
        if month and day:
            year = bd.get("year") or _PLACEHOLDER_YEAR
            try:
                return date(year, month, day)
            except ValueError:
                pass
    if text:
        return _parse_birthday_text(text)
    return None


def _next_birthday(birthday: date, today: date) -> date:
    try:
        candidate = birthday.replace(year=today.year)
    except ValueError:
        candidate = date(today.year, 3, 1)
    if candidate < today:
        try:
            candidate = birthday.replace(year=today.year + 1)
        except ValueError:
            candidate = date(today.year + 1, 3, 1)
    return candidate
