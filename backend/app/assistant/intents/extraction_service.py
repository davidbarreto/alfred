from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.prompts import DATE_CONTEXT_TEMPLATE, INTENT_EXTRACTION_PROMPT_TEMPLATE
from app.features.culture.constants import EventCategory, FavouriteKind, FavouriteRating
from app.features.location.places.constants import PlaceKind
from app.integrations.llm_calls.repository import create_llm_call
from app.shared.protocols.llm import LlmProvider
from app.shared.utils.timezone import local_now

logger = logging.getLogger(__name__)


class CreateTaskArgs(BaseModel):
    title: str
    deadline: str | None = Field(default=None, description="Due date in ISO 8601 (YYYY-MM-DD), only if stated. Omit otherwise.")
    priority: Literal["low", "medium", "high"] | None = Field(default=None)
    recurrence: str | None = Field(
        default=None,
        description=(
            "Recurrence rule if the task repeats, as an RFC 5545 RRULE fragment: "
            "'FREQ=DAILY', 'FREQ=WEEKLY', 'FREQ=WEEKLY;BYDAY=MO,WE,FR', 'FREQ=MONTHLY', "
            "'FREQ=MONTHLY;INTERVAL=4' or 'FREQ=YEARLY'. Map phrasing like 'once a week' or 'every week' to "
            "'FREQ=WEEKLY' and 'every year' to 'FREQ=YEARLY'. Omit for one-off tasks."
        ),
    )
    estimate: int | None = Field(
        default=None, description="Time the task takes, in whole minutes ('10 min' -> 10, '2h' -> 120). Omit if not stated."
    )
    context: Literal["computer", "phone", "home", "out", "anywhere"] | None = Field(
        default=None,
        description="Where the task can be done, only if stated (e.g. 'on the phone' -> 'phone'). Omit otherwise.",
    )
    available_from: str | None = Field(
        default=None,
        description="'Not before' date in ISO 8601 (YYYY-MM-DD) if the task can only start later, e.g. 'this weekend'. Omit otherwise.",
    )


class GetTasksArgs(BaseModel):
    filter: str | None = Field(default=None)


_ID_AS_SAID = "The number the user gave ('task five' -> 5). Omit if they gave none; never guess it."


class ItemIdArgs(BaseModel):
    id: int | None = Field(default=None, description=_ID_AS_SAID)


class UpdateTaskArgs(ItemIdArgs):
    title: str | None = Field(default=None, description="New title, only when renaming. Omit otherwise.")
    priority: Literal["low", "medium", "high"] | None = Field(default=None)
    status: Literal["todo", "doing", "done", "cancelled"] | None = Field(
        default=None, description="New status, if stated ('in progress' -> 'doing'). Omit otherwise."
    )
    deadline: str | None = Field(default=None, description="New due date in ISO 8601 (YYYY-MM-DD), only if stated.")


class CreateNoteArgs(BaseModel):
    title: str | None = Field(default=None)
    content: str | None = Field(default=None)


class GetCalendarArgs(BaseModel):
    date_range: str | None = Field(default=None)


class CreateEventArgs(BaseModel):
    title: str = Field(description="Name of the event")
    start: str | None = Field(default=None, description="Start datetime in ISO 8601 format (YYYY-MM-DDTHH:MM:SS). Resolve relative expressions like 'next Sunday' using the current date provided.")
    end: str | None = Field(default=None, description="End datetime in ISO 8601 format. Compute from duration hints like '1h' if no explicit end time is given.")
    additional_notes: str | None = Field(default=None)
    recurrence: str | None = Field(default=None, description="Recurrence rule, e.g. 'weekly', 'daily', 'every Monday'")


class AddShoppingItemArgs(BaseModel):
    name: str = Field(description="Name of the item to buy")
    category: str | None = Field(default=None, description="Best-guess category name from context, e.g. 'grocery', 'electronics', 'pharmacy'")
    priority: Literal["need", "want"] | None = Field(default=None)
    quantity: str | int | float | None = Field(default=None, description="Quantity, e.g. 2 or '500g'")
    unit: str | None = Field(default=None, description="Unit of measure, e.g. 'kg', 'bottles', 'packs'")
    store: str | None = Field(default=None, description="Store name if mentioned, e.g. 'Pingo Doce'")


class ListShoppingItemsArgs(BaseModel):
    category: str | None = Field(default=None, description="Category name to filter by, if mentioned")
    status: Literal["pending", "bought", "skipped", "all"] | None = Field(default=None)


class CompleteShoppingItemArgs(BaseModel):
    id: int | None = Field(default=None, description="ID of the shopping item if specified")
    name: str | None = Field(default=None, description="Name of the item if no ID given, e.g. 'milk'")


class DeleteShoppingItemArgs(BaseModel):
    id: int | None = Field(default=None, description="ID of the shopping item if specified")
    name: str | None = Field(default=None, description="Name of the item if no ID given")


class AddWishlistItemArgs(BaseModel):
    name: str = Field(description="Name of the item to add to the wishlist")
    category: str | None = Field(default=None, description="Best-guess category name from context, e.g. 'grocery', 'electronics', 'pharmacy'")
    estimated_price: str | int | float | None = Field(default=None, description="Estimated price if mentioned, e.g. 150")
    url: str | None = Field(default=None)


class PromoteWishlistItemArgs(BaseModel):
    id: int | None = Field(default=None, description="ID of the wishlist item if specified")
    name: str | None = Field(default=None, description="Name of the item if no ID given")
    priority: Literal["need", "want"] | None = Field(default=None)


class AddTransactionArgs(BaseModel):
    amount: str | int | float = Field(description="Monetary amount, e.g. 10 or 45.50")
    currency: str | None = Field(default=None, description="Currency code, e.g. 'EUR', 'USD'. Default to EUR if not mentioned.")
    type: Literal["expense", "income"] | None = Field(default=None, description="'expense' for spending/payments, 'income' for received money. Default to 'expense'.")
    merchant: str | None = Field(default=None, description="Store or merchant name if mentioned, e.g. 'Pingo Doce', 'Netflix'")
    description: str | None = Field(default=None, description="Short description of the transaction if mentioned beyond the merchant")
    date: str | None = Field(default=None, description="Transaction date in ISO 8601 format (YYYY-MM-DD). Resolve relative expressions like 'today' or 'yesterday' using the current date provided.")
    account: str | None = Field(default=None, description="Account name if explicitly mentioned, e.g. 'Revolut', 'checking account'")


class SearchTasksArgs(BaseModel):
    query: str = Field(description="Search query to find relevant tasks")


class WeatherArgs(BaseModel):
    location: str = Field(description="City name or location exactly as stated by the user, e.g. 'Paris', 'New York', 'Marseille, France', 'Rio de Janeiro'. Include country or state if the user mentioned it. Default to the user's home city if no location is mentioned.")
    date: str | None = Field(default=None, description="Date in ISO 8601 format (YYYY-MM-DD). Resolve relative expressions like 'today' or 'tomorrow' using the current date provided. Omit if not mentioned.")


class ReminderArgs(BaseModel):
    title: str = Field(description="What the user wants to be reminded about")
    remind_at: str = Field(description="When to send the reminder, as ISO 8601 datetime (YYYY-MM-DDTHH:MM:SS). Resolve relative expressions like 'in 2 hours' or 'at 3pm' using the current date and time provided.")


_SERIES_DESCRIPTION = (
    "Name of the thing being measured, as a lowercase kebab-case slug built from the user's wording, "
    "e.g. 'commute-work' for 'going to work', 'sleep', 'coffee'. Do not include the transport mode or other options; those are tags."
)


class MetricStartArgs(BaseModel):
    series: str = Field(description=_SERIES_DESCRIPTION)
    tags: str | None = Field(default=None, description="Options being compared, comma separated, e.g. 'bus' or 'car,rain'. Omit if none.")
    note: str | None = Field(default=None)


class MetricStopArgs(BaseModel):
    series: str | None = Field(default=None, description=_SERIES_DESCRIPTION + " Omit if the user did not name what they are stopping.")
    ago: str | None = Field(
        default=None,
        description="How long ago it actually ended, as a short duration like '5m', '1h30m' or '45s'. Only if the user said they finished earlier. Omit otherwise.",
    )


class MetricLogArgs(BaseModel):
    series: str = Field(description=_SERIES_DESCRIPTION)
    value: str | int | float | None = Field(
        default=None, description="The number to record, e.g. 7.5 for 'slept 7.5 hours'. Omit for a plain event such as 'had a coffee'."
    )
    tags: str | None = Field(default=None, description="Comma separated options, if mentioned. Omit if none.")
    note: str | None = Field(default=None)


class StudyLogArgs(BaseModel):
    item: str = Field(description="The practice item the user did, as a short name from their wording, e.g. 'spider' or 'scales'.")
    minutes: int | None = Field(default=None, description="Minutes practised, if mentioned. Omit if not.")
    value: str | int | float | None = Field(default=None, description="A measured number such as BPM or a score, if mentioned. Omit if not.")
    rating: str | None = Field(default=None, description="One of again, hard, good, easy, if the user says how it went ('felt good' is good, 'struggled' is hard). Omit if not said.")
    note: str | None = Field(default=None)


class StudySkipArgs(BaseModel):
    item: str = Field(description="The practice item to skip, as a short name from the user's wording.")


class TravelTripGetArgs(BaseModel):
    trip: str = Field(
        description=(
            "The trip the user means, as a short name or place from their wording, e.g. 'Rome' for 'my trip to Rome', "
            "'December' for 'my December trip'. Use 'next' when they ask about their next or upcoming trip without naming it."
        )
    )


class PlaceAddArgs(BaseModel):
    name: str = Field(
        description="Short name for the place as the user would say it, e.g. 'Pharmacy by school', 'Office', 'Market'"
    )
    kind: PlaceKind | None = Field(
        default=None,
        description=(
            "What kind of place it is: an office or workplace is work, a shopping centre mall, a bazaar-style shop "
            "with a bit of everything variety_store, a doctor or dentist health, concerts or cinema venue, a sight "
            "attraction, an airport or station transport; other when none fits"
        ),
    )
    everyday: bool | None = Field(
        default=None,
        description=(
            "true when the user goes there regularly (their shop, gym, school), false for a place visited once "
            "(a restaurant tried, a sight). Omit when the wording doesn't say."
        ),
    )
    address: str | None = Field(default=None, description="Street address only if the user gave one. Omit otherwise.")
    opening_hours: str | None = Field(
        default=None,
        description=(
            "Opening hours only if stated, as 'mon-fri 08:00-20:00; sat 09:00-13:00; sun closed'. "
            "Omit when not mentioned; never guess."
        ),
    )
    sells: str | None = Field(
        default=None, description="Comma-separated shopping categories it is used for, if stated, e.g. 'groceries,bakery'"
    )


class PlaceGradeArgs(BaseModel):
    place: str = Field(description="The place's name as the user said it, e.g. 'Cafe Example', 'the sushi place'")
    grade: int = Field(ge=1, le=5, description="The grade from 1 to 5 (stars, or 'out of 5')")
    date: str | None = Field(
        default=None, description="YYYY-MM-DD when the user says when they went (yesterday, on Saturday). Omit for today."
    )
    notes: str | None = Field(default=None, description="What the user said about it, in a short phrase. Omit if nothing.")


class SpendingTagsArgs(BaseModel):
    period: str | None = Field(
        default=None,
        description="The period as one of: 'this month', 'last month', 'this quarter', 'this year', 'all time'. Omit if not said.",
    )
    tags: str | None = Field(
        default=None,
        description="Comma-separated tags to look inside, only when the user names some, e.g. 'travel'. Omit otherwise.",
    )


_NAME_AS_SAID = "The person's name exactly as said, without 's and without translating or changing alphabet"


class ContactNameArgs(BaseModel):
    query: str = Field(description=_NAME_AS_SAID)


class ContactBirthdaysArgs(BaseModel):
    period: Literal["today", "tomorrow", "week", "month"] | None = Field(
        default=None, description="'week' for this or next few days, 'month' for this month. Omit if not said."
    )
    relationship: Literal["family", "relative", "close_friend", "friend", "kid"] | None = Field(
        default=None, description="Only when the user limits it to family, relatives, close friends, friends or kids. Omit otherwise."
    )


class ContactListArgs(BaseModel):
    relationship: Literal["family", "relative", "close_friend", "friend", "kid"] | None = Field(
        default=None, description="family, relative, close_friend, friend or kid, if the user names one. Omit otherwise."
    )


class FavouriteAddArgs(BaseModel):
    name: str = Field(description="The artist, band, work, person or venue as the user named it")
    kind: FavouriteKind | None = Field(default=None, description="What it is. Omit for a singer or band.")
    rating: FavouriteRating | None = Field(
        default=None, description="love, like, or avoid when the user dislikes it. Omit if not said."
    )


class FavouriteListArgs(BaseModel):
    kind: FavouriteKind | None = Field(default=None, description="Only when the user limits it to one kind. Omit otherwise.")


class ShowListArgs(BaseModel):
    status: Literal["new", "interested", "booked"] | None = Field(
        default=None, description="booked for tickets the user has, interested or new if they say so. Omit otherwise."
    )
    category: EventCategory | None = Field(default=None, description="Only when the user names one kind of show.")


_INTENT_SCHEMAS: dict[str, type[BaseModel]] = {
    "task.add": CreateTaskArgs,
    "task.list": GetTasksArgs,
    "task.search": SearchTasksArgs,
    "task.update": UpdateTaskArgs,
    "task.complete": ItemIdArgs,
    "task.skip": ItemIdArgs,
    "task.delete": ItemIdArgs,
    "note.delete": ItemIdArgs,
    "event.delete": ItemIdArgs,
    "note.add": CreateNoteArgs,
    "event.add": CreateEventArgs,
    "event.list": GetCalendarArgs,
    "shopping.add": AddShoppingItemArgs,
    "shopping.list": ListShoppingItemsArgs,
    "shopping.complete": CompleteShoppingItemArgs,
    "shopping.delete": DeleteShoppingItemArgs,
    "wishlist.add": AddWishlistItemArgs,
    "wishlist.promote": PromoteWishlistItemArgs,
    "finance.transaction_add": AddTransactionArgs,
    "weather.current": WeatherArgs,
    "reminder.set": ReminderArgs,
    "metric.start": MetricStartArgs,
    "metric.stop": MetricStopArgs,
    "metric.log": MetricLogArgs,
    "study.log": StudyLogArgs,
    "study.skip": StudySkipArgs,
    "travel_trip.get": TravelTripGetArgs,
    "place.add": PlaceAddArgs,
    "place.grade": PlaceGradeArgs,
    "finance.spending_tags": SpendingTagsArgs,
    "contact.birthday": ContactNameArgs,
    "contact.birthdays": ContactBirthdaysArgs,
    "contact.search": ContactNameArgs,
    "contact.list": ContactListArgs,
    "favourite.add": FavouriteAddArgs,
    "favourite.list": FavouriteListArgs,
    "show.list": ShowListArgs,
}

_INTENTS_WITH_DATES = {"task.add", "task.update", "event.add", "event.list", "finance.transaction_add", "weather.current", "reminder.set", "place.grade"}


def get_schema_for_intent(intent: str) -> type[BaseModel] | None:
    return _INTENT_SCHEMAS.get(intent)



async def extract_args(
    intent: str,
    text: str,
    llm_provider: LlmProvider,
    session: AsyncSession | None = None,
) -> dict:
    logger.debug("extract_args: intent=%s text=%r", intent, text[:80])
    schema_cls = _INTENT_SCHEMAS.get(intent)
    if schema_cls is None:
        logger.debug("extract_args: no schema for intent=%s, skipping", intent)
        return {}

    schema_str = json.dumps(schema_cls.model_json_schema(), indent=2)
    date_context = ""
    if intent in _INTENTS_WITH_DATES:
        now = local_now().strftime("%A, %B %d, %Y at %H:%M %Z")
        date_context = DATE_CONTEXT_TEMPLATE.format(now=now)
    system_prompt = INTENT_EXTRACTION_PROMPT_TEMPLATE.format(date_context=date_context, schema=schema_str)
    messages = [{"role": "user", "content": text}]

    try:
        t0 = time.monotonic()
        llm_response = await llm_provider.complete(messages, system=system_prompt)
        latency_ms = int((time.monotonic() - t0) * 1000)

        if session is not None:
            await create_llm_call(
                session,
                provider=llm_provider.provider,
                model=llm_provider.model,
                feature=f"intent_extraction.{intent}",
                prompt=[{"role": "system", "content": system_prompt}] + messages,
                response=llm_response.text,
                tokens_input=llm_response.tokens_input,
                tokens_output=llm_response.tokens_output,
                finish_reason=llm_response.finish_reason,
                latency_ms=latency_ms,
            )

        raw = llm_response.text.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        parsed = schema_cls.model_validate_json(raw)
        result = parsed.model_dump(exclude_none=True)
        logger.debug("Extraction successful: intent=%s fields=%s", intent, list(result.keys()))
        return result
    except Exception as exc:
        logger.warning("LLM extraction failed (intent=%s): %s", intent, exc)
        return {}
