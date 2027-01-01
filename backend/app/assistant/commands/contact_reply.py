"""Fixed replies for contact commands, so names and phone numbers are never rewritten by an LLM."""
import html
from datetime import date
from typing import Any

from app.features.core.command_executions.schemas import CommandExecutionRead

_MAX_CHARS = 3400
_PERIOD_LABELS = {"today": "today", "tomorrow": "tomorrow", "week": "in the next 7 days", "month": "in the next 30 days"}


def is_contact_reply(executions: list[CommandExecutionRead]) -> bool:
    return all(ex.command_name.startswith("contact.") for ex in executions)


def format_contact_reply(executions: list[CommandExecutionRead]) -> str:
    """HTML-escaped for Telegram and capped at a whole line."""
    lines: list[str] = []
    for execution in executions:
        if lines:
            lines.append("")
        lines.extend(_lines(execution))
    return _capped([html.escape(line, quote=False) for line in lines])


def _lines(execution: CommandExecutionRead) -> list[str]:
    if execution.status != "success":
        return [f"I couldn't do that: {execution.error or 'unknown error'}"]
    command = execution.command_name.partition(".")[2]
    args = execution.entities or {}
    result: Any = execution.result
    if command == "get":
        parts = [result["name"], result.get("phone") or "no phone saved", result.get("email")]
        if result.get("birthday"):
            born = date.fromisoformat(result["birthday"])
            parts.append(f"birthday {born:%-d %b}")
        return [" · ".join(p for p in parts if p)]
    if command == "birthdays":
        period = str(args.get("period") or "week").lower()
        label = _PERIOD_LABELS[period]
        if not result:
            return [f"No birthdays {label}."]
        return [f"Birthdays {label}:", *[f"- {_birthday_line(card)}" for card in result]]
    if command == "birthday":
        if not result:
            return [f'No contact matches "{args.get("query")}".']
        return [_birthday_line(card) for card in result]
    if not result:
        if command == "list" and args.get("relationship"):
            return [
                f"No contacts are labelled {args['relationship'].replace('_', ' ')}. "
                "Add the label in Google Contacts, then sync."
            ]
        return [f'No contact matches "{args.get("query")}".' if command == "search" else "No contacts found."]
    return [f"- {_contact_line(card)}" for card in result]


def _birthday_line(card: dict) -> str:
    phone = card.get("phone")
    if card.get("next_birthday") is None:
        parts = [f"{card['name']}: no birthday saved"]
    else:
        when = date.fromisoformat(card["next_birthday"])
        days = card["days_left"]
        relative = {0: "today", 1: "tomorrow"}.get(days, f"in {days} days")
        turning = f", turns {card['turning']}" if card.get("turning") else ""
        parts = [f"{card['name']}: {when:%-d %b} ({relative}){turning}"]
    if phone:
        parts.append(phone)
    return " · ".join(parts)


def _contact_line(card: dict) -> str:
    parts = [card["name"], card.get("phone") or "no phone saved"]
    if card.get("next_birthday"):
        parts.append(f"birthday {date.fromisoformat(card['next_birthday']):%-d %b}")
    return " · ".join(parts)


def _capped(lines: list[str]) -> str:
    text = "\n".join(lines)
    if len(text) <= _MAX_CHARS:
        return text
    kept: list[str] = []
    size = 0
    for line in lines:
        size += len(line) + 1
        if size > _MAX_CHARS:
            break
        kept.append(line)
    return "\n".join([*kept, f"… and {len(lines) - len(kept)} more"])
