import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.assistant.intents.extraction_service import (
    AddShoppingItemArgs,
    AddTransactionArgs,
    AddWishlistItemArgs,
    CreateEventArgs,
    CreateTaskArgs,
    CreateNoteArgs,
    GetCalendarArgs,
    GetTasksArgs,
    extract_args,
)
from app.shared.protocols.llm import LlmResponse


def _make_provider(response_text: str) -> MagicMock:
    provider = MagicMock()
    provider.provider = "google"
    provider.model = "gemini-2.0-flash"
    provider.complete = AsyncMock(return_value=LlmResponse(text=response_text, tokens_input=10, tokens_output=5))
    return provider


class TestExtractArgs:
    async def test_unknown_intent_returns_empty_dict(self):
        provider = _make_provider("{}")
        result = await extract_args("finance.budget_set", "some text", llm_provider=provider)
        assert result == {}
        provider.complete.assert_not_called()

    async def test_unmapped_intent_returns_empty_dict(self):
        provider = _make_provider("{}")
        result = await extract_args("unknown", "tell me a joke", llm_provider=provider)
        assert result == {}

    async def test_logs_finish_reason_when_session_given(self):
        payload = json.dumps({"title": "Buy milk", "deadline": None, "priority": None, "recurrence": None})
        provider = MagicMock()
        provider.provider = "google"
        provider.model = "gemini-2.0-flash"
        provider.complete = AsyncMock(
            return_value=LlmResponse(text=payload, tokens_input=10, tokens_output=5, finish_reason="MAX_TOKENS")
        )
        session = AsyncMock()

        with patch("app.assistant.intents.extraction_service.create_llm_call", AsyncMock()) as mock_log:
            await extract_args("task.add", "Buy milk", llm_provider=provider, session=session)

        assert mock_log.call_args.kwargs["finish_reason"] == "MAX_TOKENS"

    async def test_task_add_returns_create_task_args(self):
        payload = json.dumps({"title": "Buy milk", "deadline": "tomorrow", "priority": "high", "recurrence": None})
        provider = _make_provider(payload)
        result = await extract_args("task.add", "Buy milk tomorrow, high priority", llm_provider=provider)
        assert result == {"title": "Buy milk", "deadline": "tomorrow", "priority": "high"}

    async def test_task_add_extracts_planning_fields(self):
        payload = json.dumps({"title": "Buy flixbus tickets", "estimate": 10, "context": "phone"})
        provider = _make_provider(payload)
        result = await extract_args("task.add", "Buy flixbus tickets, 10 min, on the phone", llm_provider=provider)
        assert result["estimate"] == 10
        assert result["context"] == "phone"

    async def test_task_add_extracts_weekly_recurrence(self):
        payload = json.dumps({"title": "Take out the trash", "deadline": None, "priority": None, "recurrence": "FREQ=WEEKLY"})
        provider = _make_provider(payload)
        result = await extract_args("task.add", "Create the task Take out the trash, once a week", llm_provider=provider)
        assert result["recurrence"] == "FREQ=WEEKLY"

    async def test_task_list_returns_get_tasks_args(self):
        payload = json.dumps({"filter": "overdue"})
        provider = _make_provider(payload)
        result = await extract_args("task.list", "show me overdue tasks", llm_provider=provider)
        assert result == {"filter": "overdue"}

    async def test_note_add_returns_create_note_args(self):
        payload = json.dumps({"title": "Meeting insights", "content": "Key decisions from today"})
        provider = _make_provider(payload)
        result = await extract_args("note.add", "Take a note about meeting insights", llm_provider=provider)
        assert result == {"title": "Meeting insights", "content": "Key decisions from today"}

    async def test_event_list_returns_get_calendar_args(self):
        payload = json.dumps({"date_range": "next week"})
        provider = _make_provider(payload)
        result = await extract_args("event.list", "what's on my calendar next week?", llm_provider=provider)
        assert result == {"date_range": "next week"}

    async def test_provider_called_with_user_message(self):
        payload = json.dumps({"title": "Call John"})
        provider = _make_provider(payload)
        await extract_args("task.add", "Call John tomorrow", llm_provider=provider)
        messages = provider.complete.call_args[0][0]
        assert messages[-1] == {"role": "user", "content": "Call John tomorrow"}

    async def test_schema_included_in_system_prompt(self):
        payload = json.dumps({"title": "Call John"})
        provider = _make_provider(payload)
        await extract_args("task.add", "Call John", llm_provider=provider)
        system = provider.complete.call_args[1]["system"]
        assert "title" in system

    async def test_empty_optional_fields_are_omitted(self):
        provider = _make_provider(json.dumps({"title": "Review PRs", "priority": None}))
        result = await extract_args("task.add", "Review PRs", llm_provider=provider)
        assert result == {"title": "Review PRs"}

    async def test_invalid_json_returns_empty_dict(self):
        provider = _make_provider("not valid json at all")
        result = await extract_args("task.add", "Buy milk", llm_provider=provider)
        assert result == {}

    async def test_provider_error_returns_empty_dict(self):
        provider = MagicMock()
        provider.provider = "google"
        provider.model = "gemini-2.0-flash"
        provider.complete = AsyncMock(side_effect=Exception("connection error"))
        result = await extract_args("task.add", "Buy milk", llm_provider=provider)
        assert result == {}

    async def test_strips_json_markdown_fences(self):
        raw = {"title": "Buy milk", "deadline": None, "priority": None}
        fenced = f"```json\n{json.dumps(raw)}\n```"
        provider = _make_provider(fenced)
        result = await extract_args("task.add", "Buy milk", llm_provider=provider)
        assert result["title"] == "Buy milk"

    async def test_strips_plain_markdown_fences(self):
        raw = {"title": "Buy milk", "deadline": None, "priority": None}
        fenced = f"```\n{json.dumps(raw)}\n```"
        provider = _make_provider(fenced)
        result = await extract_args("task.add", "Buy milk", llm_provider=provider)
        assert result["title"] == "Buy milk"


class TestExtractArgsEventAdd:
    async def test_event_add_extracts_fields(self):
        payload = json.dumps({
            "title": "Batizado Capoeira",
            "start": "2026-06-22T15:00:00",
            "end": "2026-06-22T16:00:00",
            "additional_notes": None,
            "recurrence": None,
        })
        provider = _make_provider(payload)
        result = await extract_args("event.add", "Create an event Batizado Capoeira next Sunday at 3 PM (1h)", llm_provider=provider)
        assert result["title"] == "Batizado Capoeira"
        assert result["start"] == "2026-06-22T15:00:00"
        assert result["end"] == "2026-06-22T16:00:00"

    async def test_event_add_empty_optional_fields_are_omitted(self):
        payload = json.dumps({"title": "Standup"})
        provider = _make_provider(payload)
        result = await extract_args("event.add", "Add standup tomorrow", llm_provider=provider)
        assert "start" not in result
        assert "end" not in result
        assert "additional_notes" not in result
        assert "recurrence" not in result

    async def test_event_add_date_context_in_system_prompt(self):
        payload = json.dumps({"title": "Gym"})
        provider = _make_provider(payload)
        await extract_args("event.add", "Add gym session", llm_provider=provider)
        system = provider.complete.call_args[1]["system"]
        assert "current date" in system.lower()

    async def test_non_date_intent_has_no_date_context(self):
        payload = json.dumps({"title": "My note", "content": None})
        provider = _make_provider(payload)
        await extract_args("note.add", "Save a note", llm_provider=provider)
        system = provider.complete.call_args[1]["system"]
        assert "current date" not in system.lower()

    async def test_event_add_strips_markdown_fences(self):
        raw = {"title": "Batizado Capoeira", "start": "2026-06-22T15:00:00", "end": "2026-06-22T16:00:00", "additional_notes": None, "recurrence": None}
        fenced = f"```json\n{json.dumps(raw)}\n```"
        provider = _make_provider(fenced)
        result = await extract_args("event.add", "Create event next Sunday", llm_provider=provider)
        assert result["title"] == "Batizado Capoeira"


class TestExtractArgsTransactionAdd:
    async def test_transaction_add_extracts_all_fields(self):
        payload = json.dumps({
            "amount": "10",
            "currency": "EUR",
            "type": "expense",
            "merchant": "Pingo Doce",
            "description": None,
            "date": "2026-06-28",
            "account": None,
        })
        provider = _make_provider(payload)
        result = await extract_args("finance.transaction_add", "I spent 10 euros in Pingo Doce today", llm_provider=provider)
        assert result["amount"] == "10"
        assert result["currency"] == "EUR"
        assert result["type"] == "expense"
        assert result["merchant"] == "Pingo Doce"
        assert result["date"] == "2026-06-28"

    async def test_transaction_add_empty_optional_fields_are_omitted(self):
        payload = json.dumps({"amount": "45"})
        provider = _make_provider(payload)
        result = await extract_args("finance.transaction_add", "spent 45 euros", llm_provider=provider)
        assert "merchant" not in result
        assert "description" not in result
        assert "date" not in result
        assert "account" not in result

    async def test_transaction_add_includes_date_context_in_system_prompt(self):
        payload = json.dumps({"amount": "10"})
        provider = _make_provider(payload)
        await extract_args("finance.transaction_add", "spent 10 euros today", llm_provider=provider)
        system = provider.complete.call_args[1]["system"]
        assert "current date" in system.lower()

    async def test_transaction_add_income_type(self):
        payload = json.dumps({
            "amount": "3500",
            "currency": "EUR",
            "type": "income",
            "merchant": None,
            "description": "salary",
            "date": None,
            "account": None,
        })
        provider = _make_provider(payload)
        result = await extract_args("finance.transaction_add", "I received my salary of 3500 euros", llm_provider=provider)
        assert result["type"] == "income"
        assert result["amount"] == "3500"

    async def test_transaction_add_accepts_bare_numeric_amount(self):
        # Regression: Gemini often ignores the "as a string" hint and returns a bare
        # JSON number for amount, which used to fail Pydantic validation entirely and
        # silently return {} (creating a phantom €0.00 transaction downstream).
        payload = json.dumps({
            "amount": 30,
            "currency": "EUR",
            "type": "expense",
            "merchant": "Continente",
            "description": None,
            "date": None,
            "account": None,
        })
        provider = _make_provider(payload)
        result = await extract_args("finance.transaction_add", "I spent 30 euros in Continente", llm_provider=provider)
        assert result["amount"] == 30
        assert result["merchant"] == "Continente"

    async def test_transaction_add_accepts_bare_float_amount(self):
        payload = json.dumps({
            "amount": 45.5,
            "currency": "EUR",
            "type": "expense",
            "merchant": None,
            "description": None,
            "date": None,
            "account": None,
        })
        provider = _make_provider(payload)
        result = await extract_args("finance.transaction_add", "spent 45.50 euros", llm_provider=provider)
        assert result["amount"] == 45.5


class TestNumericStringFieldsAcceptBareNumbers:
    """Same Pydantic v2 gotcha (bare JSON numbers rejected by plain `str` fields) also
    affected these optional fields — regression coverage for the schema fix directly."""

    def test_shopping_quantity_accepts_int(self):
        args = AddShoppingItemArgs.model_validate({"name": "milk", "quantity": 2})
        assert args.quantity == 2

    def test_shopping_quantity_still_accepts_string(self):
        args = AddShoppingItemArgs.model_validate({"name": "milk", "quantity": "500g"})
        assert args.quantity == "500g"

    def test_wishlist_estimated_price_accepts_int(self):
        args = AddWishlistItemArgs.model_validate({"name": "headphones", "estimated_price": 150})
        assert args.estimated_price == 150


class TestExtractArgsMetrics:
    async def test_start_extracts_series_and_tags(self):
        payload = json.dumps({"series": "commute-work", "tags": "bus", "note": None})
        result = await extract_args("metric.start", "Starting my commute to work by bus", llm_provider=_make_provider(payload))
        assert result == {"series": "commute-work", "tags": "bus"}

    async def test_stop_without_series_and_with_ago(self):
        payload = json.dumps({"series": None, "ago": "5m"})
        result = await extract_args("metric.stop", "I arrived 5 minutes ago", llm_provider=_make_provider(payload))
        assert result == {"ago": "5m"}

    async def test_log_accepts_bare_number_value(self):
        payload = json.dumps({"series": "sleep", "value": 7.5, "tags": None, "note": None})
        result = await extract_args("metric.log", "Log that I slept 7.5 hours", llm_provider=_make_provider(payload))
        assert result["series"] == "sleep"
        assert result["value"] == 7.5

    async def test_log_plain_event_has_no_value(self):
        payload = json.dumps({"series": "coffee"})
        result = await extract_args("metric.log", "Record a coffee", llm_provider=_make_provider(payload))
        assert "value" not in result

    async def test_start_without_series_fails_soft(self):
        result = await extract_args("metric.start", "start", llm_provider=_make_provider("{}"))
        assert result == {}


class TestExtractArgsById:
    @pytest.mark.parametrize(
        "intent", ["task.complete", "task.skip", "task.delete", "note.delete", "event.delete"]
    )
    async def test_extracts_the_spoken_id(self, intent):
        result = await extract_args(intent, "number 5", llm_provider=_make_provider('{"id": 5}'))
        assert result == {"id": 5}

    async def test_missing_id_is_omitted(self):
        result = await extract_args("event.delete", "cancel the gym", llm_provider=_make_provider('{"id": null}'))
        assert result == {}

    async def test_task_update_keeps_only_the_stated_changes(self):
        payload = json.dumps({"id": 7, "deadline": "2027-01-08", "title": None, "priority": None, "status": None})
        provider = _make_provider(payload)

        result = await extract_args("task.update", "Move task 7 to next Friday", llm_provider=provider)

        assert result == {"id": 7, "deadline": "2027-01-08"}
        assert "current date" in provider.complete.call_args[1]["system"].lower()
