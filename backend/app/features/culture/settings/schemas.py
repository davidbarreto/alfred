"""The `culture.*` settings of the events advisor (docs/modules/culture.md)."""
from pydantic import BaseModel, field_validator

from app.features.core.settings.metadata import setting
from app.features.culture.constants import EVENT_CATEGORIES


def _comma_list(value: str) -> str:
    return ", ".join(dict.fromkeys(part.strip() for part in value.split(",") if part.strip()))


def parse_category_activities(text: str) -> dict[str, str]:
    """`concert: Concerts` per line, into {category: activity name}."""
    activities: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        category, separator, activity = (part.strip() for part in line.partition(":"))
        category = category.lower()
        if not separator or not activity or category not in EVENT_CATEGORIES:
            raise ValueError(
                f"each line is 'category: activity name' with a category of {', '.join(EVENT_CATEGORIES)}; got {line.strip()!r}"
            )
        activities[category] = activity
    return activities


class CultureSettingsRead(BaseModel):
    usual_countries: str = "PT, ES"
    short_trip_cities: str = ""
    family_visit_cities: str = ""
    companions: str = ""
    ticket_price_limit_eur: int = 0
    budget_tag: str = "events"
    category_activities: str = ""
    on_sale_reminder_days: int = 2
    book_by_reminder_days: int = 7
    import_enabled: bool = True


class CultureSettingsUpdate(BaseModel):
    """A field left out, or null, is untouched; an empty text clears it."""

    usual_countries: str | None = setting(
        "Usual countries", "Two-letter codes, comma separated (PT, ES).",
        widget="text", group="Where", max_length=200,
    )
    short_trip_cities: str | None = setting(
        "Short-trip cities", "Cities worth a short cheap flight, comma separated.",
        widget="text", group="Where", max_length=500,
    )
    family_visit_cities: str | None = setting(
        "Family-visit cities", "Events there can be matched with a family visit. Comma separated.",
        widget="text", group="Where", max_length=500,
    )
    companions: str | None = setting(
        "Who comes along", "Free text: who usually goes, and to what.",
        widget="longtext", group="Taste and money", max_length=1000,
    )
    ticket_price_limit_eur: int | None = setting(
        "Ticket price limit", "Per ticket. 0 = no limit.", unit="EUR", group="Taste and money", ge=0, le=10000,
    )
    budget_tag: str | None = setting(
        "Budget finance tag", "Ticket charges and the yearly events budget use this tag.",
        widget="text", group="Taste and money", max_length=50,
    )
    category_activities: str | None = setting(
        "Activity per category", "One per line, category: activity name (concert: Concerts). Logged when you went.",
        widget="longtext", group="Taste and money", max_length=1000,
    )
    on_sale_reminder_days: int | None = setting(
        "Remind before tickets go on sale", "", unit="days", group="Reminders", ge=0, le=60,
    )
    book_by_reminder_days: int | None = setting(
        "Remind before the book-by date", "", unit="days", group="Reminders", ge=0, le=60,
    )
    import_enabled: bool | None = setting(
        "Import favourites", "The weekly import from connected sources (Spotify).", group="Import",
    )

    @field_validator("usual_countries")
    @classmethod
    def _countries(cls, value: str | None) -> str | None:
        if value is None:
            return None
        codes = _comma_list(value.upper())
        if any(len(code) != 2 or not code.isalpha() for code in codes.split(", ") if code):
            raise ValueError("use two-letter country codes, comma separated")
        return codes

    @field_validator("short_trip_cities", "family_visit_cities")
    @classmethod
    def _cities(cls, value: str | None) -> str | None:
        return None if value is None else _comma_list(value)

    @field_validator("budget_tag")
    @classmethod
    def _tag(cls, value: str | None) -> str | None:
        return None if value is None else value.strip().lower()

    @field_validator("category_activities")
    @classmethod
    def _activities(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return "\n".join(f"{category}: {name}" for category, name in parse_category_activities(value).items())
