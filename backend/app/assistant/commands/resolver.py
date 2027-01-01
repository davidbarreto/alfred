import logging
import re
import shlex
from datetime import datetime, date
from typing import List, Dict, Any, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.chat_settings.service import ChatSettingsService
from app.assistant.commands.registry import COMMAND_REGISTRY, NL_TRIGGER_INDEX
from app.assistant.commands.schemas import CommandDetail
from app.assistant.intents.intent_service import detect_intent, get_top_intent_candidates
from app.assistant.intents.shortlist_service import resolve_via_shortlist
from app.nlp.normalizer import normalize_date, normalize_priority, clean_text
from app.nlp.extractor import extract_entities, extract_finance_entities, extract_time_range
from app.shared.protocols.llm import LlmProvider
from app.shared.utils.timezone import local_naive_now
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)


def _normalize_date(date_str: str, base_date: datetime | date | None = None) -> str | None:
    """Convert relative date keywords or strings to ISO format."""
    if not date_str:
        return None
    try:
        if base_date is None:
            effective_base = local_naive_now()
        elif isinstance(base_date, datetime):
            effective_base = base_date
        else:
            effective_base = datetime.combine(base_date, datetime.min.time())
        return normalize_date(date_str, base_date=effective_base)
    except Exception as ex:
        logger.error("Date normalization failed for %r: %s", date_str, ex)
        return None


def _parse_tokens(text: str) -> List[str]:
    """Safely split text into tokens, handling quotes."""
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def _split_command_fragments(text: str) -> List[str]:
    """Split the message into slash command fragments."""
    fragments = [fragment.strip() for fragment in re.split(r"(?<=\s)(?=/)", text.strip()) if fragment.strip()]
    return fragments


def _extract_args_and_flags(tokens: List[str], flag_definitions: Dict[str, str]) -> Tuple[List[str], Dict[str, Any]]:
    """Separate positional arguments from flags defined in flag_definitions."""
    _canonical_by_name: Dict[str, str] = {}
    for flag_key, canonical in flag_definitions.items():
        _canonical_by_name[flag_key.lstrip('-')] = canonical
        _canonical_by_name[canonical] = canonical

    args = []
    flags = {}
    i = 0
    key = None
    while i < len(tokens):
        token = tokens[i]
        found = False
        if token in flag_definitions:
            found = True
            key = flag_definitions[token]
        else:
            stripped = token.lstrip('-')
            for flag in (f"--{stripped}", f"-{stripped}"):
                if flag in flag_definitions:
                    found = True
                    key = flag_definitions[flag]
                    break

        if not found and ':' in token:
            kv_key, kv_val = token.split(':', 1)
            canonical = _canonical_by_name.get(kv_key.lower())
            if canonical:
                flags[canonical] = kv_val
                i += 1
                continue

        if found:
            if i + 1 < len(tokens):
                flags[key] = tokens[i+1]
                i += 2
            else:
                flags[key] = True
                i += 1
        else:
            args.append(token)
            i += 1
    return args, flags


def _enrich_finance(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Finance-specific NLP enrichment."""
    today = local_today()

    for date_field in ("from_date", "to_date", "date"):
        if date_field in arguments and isinstance(arguments[date_field], str):
            arguments[date_field] = _normalize_date(arguments[date_field], base_date=today) or arguments[date_field]

    if "description" in arguments and isinstance(arguments["description"], str):
        _, entities = extract_finance_entities(arguments["description"], base_date=today)
        for key in ("amount", "currency", "merchant", "type", "date"):
            if key not in arguments and entities.get(key):
                arguments[key] = entities[key]

    return arguments


def _enrich_event(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Extract a start/end date-time from the event title (deterministic /event syntax)."""
    title = arguments.get("title")
    if not isinstance(title, str):
        return arguments

    today = local_today()
    cleaned_text, date_entities = extract_entities(title, base_date=today)
    cleaned_text, time_entities = extract_time_range(cleaned_text)
    arguments["title"] = clean_text(cleaned_text)

    date_part = date_entities.get("deadline") or today.isoformat()
    if not arguments.get("start"):
        if time_entities.get("start_time"):
            arguments["start"] = f"{date_part}T{time_entities['start_time']}:00"
        elif date_entities.get("deadline"):
            arguments["start"] = date_entities["deadline"]
    if not arguments.get("end") and time_entities.get("end_time"):
        arguments["end"] = f"{date_part}T{time_entities['end_time']}:00"

    return arguments


def _enrich_arguments(arguments: Dict[str, Any], cmd_type: str = "") -> Dict[str, Any]:
    """Normalize arguments and extract implicit entities from text fields."""
    if cmd_type == "finance":
        return _enrich_finance(arguments)
    if cmd_type == "event":
        return _enrich_event(arguments)
    if cmd_type in ("memory", "focus", "show"):
        return arguments  # stored as written: no dates or priorities pulled out of it

    today = local_today()

    if "deadline" in arguments and isinstance(arguments["deadline"], str):
        arguments["deadline"] = _normalize_date(arguments["deadline"], base_date=today) or arguments["deadline"]

    if "due" in arguments and isinstance(arguments["due"], str) and not arguments.get("deadline"):
        arguments["deadline"] = _normalize_date(arguments["due"], base_date=today) or arguments["due"]

    if "priority" in arguments and isinstance(arguments["priority"], str):
        arguments["priority"] = normalize_priority(arguments["priority"])

    if "_raw_args" in arguments and isinstance(arguments["_raw_args"], list):
        arguments["task"] = " ".join(arguments.pop("_raw_args"))

    for text_key in ["task", "title", "content", "description"]:
        if text_key in arguments and isinstance(arguments[text_key], str):
            text_val = arguments[text_key]
            cleaned_text, entities = extract_entities(text_val, base_date=today)

            if ("deadline" not in arguments or not arguments["deadline"]) and entities.get("deadline"):
                arguments["deadline"] = entities["deadline"]
            if ("priority" not in arguments or not arguments["priority"]) and entities.get("priority"):
                arguments["priority"] = entities["priority"]

            arguments[text_key] = clean_text(cleaned_text)

    return arguments


def _split_intent(intent: str) -> tuple[str, str]:
    """Split 'task.add' → ('task', 'add'). Returns ('unknown', 'unknown') for bare labels."""
    if "." not in intent:
        return "unknown", "unknown"
    cmd_type, cmd_action = intent.split(".", 1)
    return cmd_type, cmd_action


def _resolve_fragment(cmd_alias: str, remaining_tokens: List[str]) -> CommandDetail | None:
    """Resolve a single command alias + its remaining tokens into a CommandDetail."""
    meta = COMMAND_REGISTRY.get(cmd_alias)
    if not meta:
        return None

    # Handle long-form "/task add …" — strip the action sub-word
    if remaining_tokens and remaining_tokens[0].lower() == meta.action and cmd_alias == f"/{meta.type}":
        remaining_tokens = remaining_tokens[1:]

    args, flags = _extract_args_and_flags(remaining_tokens, meta.flags)

    if meta.requires_args and not args:
        return None

    # Explicit flags override implicit ones set by the alias (e.g. /expense sets type=expense
    # but --type income would still win).
    arguments: Dict[str, Any] = {**meta.implicit_flags, **flags}

    if meta.arg_keys:
        for i, key in enumerate(meta.arg_keys):
            if i < len(args):
                if i == len(meta.arg_keys) - 1:
                    arguments[key] = " ".join(args[i:])
                else:
                    arguments[key] = args[i]
    elif args:
        arguments["_raw_args"] = args

    arguments = _enrich_arguments(arguments, cmd_type=meta.type)

    return CommandDetail(
        type=meta.type,
        command=meta.action,
        confidence=1.0,
        source="deterministic",
        args=arguments,
    )


def _resolve_nl_trigger(text: str) -> CommandDetail | None:
    """Match a fixed natural-language trigger phrase (e.g. "what did i say about") against the
    start of the text and resolve it exactly like the equivalent slash command, reusing arg
    parsing/enrichment. Exists because embedding similarity is dominated by topic words, not
    sentence structure, so phrase-pattern intents (e.g. recall.search, task.add) can score below
    the embedding threshold even for near-identical phrasing to a known example."""
    stripped = text.strip()
    normalized = stripped.lower()
    for trigger, alias in NL_TRIGGER_INDEX:
        if normalized.startswith(trigger):
            remainder = stripped[len(trigger):].strip(" :,.!?")
            tokens = _parse_tokens(remainder)
            cmd = _resolve_fragment(alias, tokens)
            if cmd:
                return cmd
    return None


async def detect_commands(
    text: str,
    command: str | None = None,
    args: str | None = None,
    session: AsyncSession | None = None,
    llm_provider: LlmProvider | None = None,
) -> list[CommandDetail]:
    """
    Detect and parse commands without LLM arg extraction (except the shortlist fallback below).

    With command/args hint: deterministic parse of a pre-extracted command (e.g. Telegram entity).
    Without hint: tries deterministic slash-command parsing, then fixed nl_triggers, then
    embedding-based intent detection. When embeddings don't clear intent_threshold but score
    above intent_shortlist_floor (and llm_provider is given), the top candidate intents are
    handed to an LLM to classify + extract in one call — returned CommandDetail already has
    args populated (source="llm_shortlist"), unlike the plain "intent_detection" path.
    """
    if command:
        logger.debug("detect_commands: hint command=%s args=%r", command, args)
        tokens = _parse_tokens(args or "")
        cmd = _resolve_fragment(command.lower(), tokens)
        if not cmd:
            logger.info("detect_commands: hint command=%s not parsed (missing required args or unknown)", command)
            return []
        logger.info("detect_commands: hint command=%s parsed source=deterministic", command)
        return [cmd]

    fragments = _split_command_fragments(text)
    commands = []
    for fragment in fragments:
        tokens = _parse_tokens(fragment)
        if not tokens:
            continue
        cmd = _resolve_fragment(tokens[0].lower(), tokens[1:])
        if cmd:
            commands.append(cmd)

    if commands:
        logger.info("detect_commands: %d deterministic command(s) parsed from text", len(commands))
        return commands

    nl_cmd = _resolve_nl_trigger(text)
    if nl_cmd:
        logger.info("detect_commands: nl_trigger matched -> %s.%s", nl_cmd.type, nl_cmd.command)
        return [nl_cmd]

    if session is None or not text.strip():
        return []

    logger.debug("detect_commands: no slash commands or nl triggers, falling back to intent detection text=%r", text[:100])
    tuning = await ChatSettingsService(session).get()
    threshold = tuning.intent_threshold
    intent_result = await detect_intent(text, session, threshold=threshold)
    cmd_type, cmd_action = _split_intent(intent_result.intent)

    if intent_result.intent != "unknown" and intent_result.confidence >= threshold:
        logger.info(
            "detect_commands: intent=%s confidence=%.4f >= threshold=%.4f",
            intent_result.intent, intent_result.confidence, threshold,
        )
        return [CommandDetail(
            type=cmd_type,
            command=cmd_action,
            confidence=intent_result.confidence,
            source="intent_detection",
            args={},
        )]

    if llm_provider is not None and intent_result.confidence >= tuning.intent_shortlist_floor:
        candidates = await get_top_intent_candidates(text, session, limit=tuning.intent_shortlist_k)
        candidates = [c for c in candidates if c.confidence >= tuning.intent_shortlist_floor]
        if candidates:
            logger.debug(
                "detect_commands: shortlisting %d candidate(s) for text=%r: %s",
                len(candidates), text[:100], [(c.intent, c.confidence) for c in candidates],
            )
            resolved = await resolve_via_shortlist(text, candidates, llm_provider, session)
            if resolved:
                logger.info(
                    "detect_commands: shortlist resolved intent=%s confidence=%.4f",
                    resolved.intent, resolved.confidence,
                )
                return [resolved]

    logger.info(
        "detect_commands: intent=%s confidence=%.4f below threshold=%.4f or unknown, no command",
        intent_result.intent, intent_result.confidence, threshold,
    )
    return []
