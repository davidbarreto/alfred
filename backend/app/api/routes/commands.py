import html
import logging
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

logger = logging.getLogger(__name__)

from app.assistant.commands.contact_reply import format_contact_reply, is_contact_reply
from app.assistant.commands.executor import execute
from app.assistant.commands.registry import COMMAND_DEFINITIONS
from app.assistant.commands.resolver import detect_commands
from app.assistant.commands.schemas import (
    CommandCatalogAction,
    CommandCatalogResponse,
    CommandDetectRequest,
    CommandDetectResponse,
    CommandExecuteRequest,
    CommandExecuteResponse,
    CommandExtractRequest,
    CommandExtractResponse,
    CommandRespondRequest,
    CommandRespondResponse,
)
from app.assistant.intents.extraction_service import extract_args
from app.assistant.intents.intent_service import get_operation_type
from app.assistant.intents.intent_test_schemas import IntentTestRequest, IntentTestResponse
from app.assistant.intents.intent_test_service import UnknownIntentError
from app.assistant.prompts import RESPOND_SYSTEM_PROMPT
from app.config import get_settings
from app.api.auth import require_auth
from app.dependencies import (
    AccountServiceDep,
    BriefingHistoryServiceDep,
    BudgetTargetServiceDep,
    CalendarEventServiceDep,
    CategoryServiceDep,
    ChunkServiceDep,
    CommandExecutionServiceDep,
    ContactsCRUDServiceDep,
    ConversationServiceDep,
    CsStatsServiceDep,
    DbSessionDep,
    EmbeddingServiceDep,
    ExtractionLlmProviderDep,
    GlobalPauseServiceDep,
    CatchupServiceDep,
    GrammarScopeServiceDep,
    IntentTestServiceDep,
    InterviewProcessServiceDep,
    InterviewStoryServiceDep,
    InterviewPrepQuestionServiceDep,
    InterviewCandidateQuestionServiceDep,
    MetricEntryServiceDep,
    TravelServicesDep,
    RoutineServiceDep,
    DayPlanServiceDep,
    PlanningSettingsServiceDep,
    SavedPlanServiceDep,
    ActivityServiceDep,
    PlaceServicesDep,
    FavouriteServiceDep,
    ShowServicesDep,
    MemoryServiceDep,
    NoteServiceDep,
    ProductionServiceDep,
    RecurringTransactionServiceDep,
    ShoppingServiceDep,
    StudyServicesDep,
    TaskServiceDep,
    TrackServiceDep,
    TransactionServiceDep,
    WorkingMemoryServiceDep,
)
from app.features.core.command_executions.schemas import CommandExecutionCreate, CommandExecutionFilters, CommandExecutionUpdate
from app.integrations.llm_calls.repository import create_llm_call

router = APIRouter(prefix="/commands", tags=["commands"], dependencies=[Depends(require_auth)])


@router.get("/catalog", response_model=CommandCatalogResponse)
async def get_command_catalog() -> CommandCatalogResponse:
    """Machine-readable command catalog, generated live from COMMAND_DEFINITIONS.

    Lets non-Telegram callers (e.g. an MCP server) build their own tool
    definitions without hand-duplicating the command registry.
    """
    domains: dict[str, dict[str, CommandCatalogAction]] = {}
    for cmd_type, actions in COMMAND_DEFINITIONS.items():
        domains[cmd_type] = {
            action_key: CommandCatalogAction(
                action=config.get("action", action_key),
                description=config.get("description", ""),
                details=config.get("details", ""),
                requires_args=config.get("requires_args", False),
                arg_keys=config.get("arg_keys", []),
                flags=sorted(set(config.get("flags", {}).values())),
                implicit_flags=config.get("implicit_flags", {}),
            )
            for action_key, config in actions.items()
        }
    return CommandCatalogResponse(domains=domains)


@router.post("/detect", response_model=CommandDetectResponse)
async def detect_command(
    request: CommandDetectRequest,
    session: DbSessionDep,
    llm_provider: ExtractionLlmProviderDep,
) -> CommandDetectResponse:
    logger.info("POST /commands/detect text=%r command=%s", request.text[:80], request.command)
    commands = await detect_commands(
        request.text,
        command=request.command,
        args=request.args,
        session=session,
        llm_provider=llm_provider,
    )
    intents = [f"{c.type}.{c.command}" for c in commands]
    return CommandDetectResponse(
        operation_type=get_operation_type(intents) if intents else None,
        commands=commands,
        raw_text=request.text,
    )


@router.post("/intent-test", response_model=IntentTestResponse)
async def test_intent_matching(request: IntentTestRequest, service: IntentTestServiceDep) -> IntentTestResponse:
    """Score text against every intent example (read-only, no LLM, no execution)."""
    try:
        return await service.test(request)
    except UnknownIntentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/extract", response_model=CommandExtractResponse)
async def extract_command_args(
    request: CommandExtractRequest,
    session: DbSessionDep,
    llm_provider: ExtractionLlmProviderDep,
) -> CommandExtractResponse:
    logger.info("POST /commands/extract intent=%s text=%r", request.intent, request.text[:80])
    args = await extract_args(request.intent, request.text, llm_provider=llm_provider, session=session)
    return CommandExtractResponse(intent=request.intent, args=args)


@router.post("/execute", response_model=CommandExecuteResponse)
async def execute_command(
    request: CommandExecuteRequest,
    cmd_execution_service: CommandExecutionServiceDep,
    task_service: TaskServiceDep,
    note_service: NoteServiceDep,
    event_service: CalendarEventServiceDep,
    transaction_service: TransactionServiceDep,
    account_service: AccountServiceDep,
    budget_service: BudgetTargetServiceDep,
    recurring_service: RecurringTransactionServiceDep,
    category_service: CategoryServiceDep,
    shopping_service: ShoppingServiceDep,
    track_service: TrackServiceDep,
    chunk_service: ChunkServiceDep,
    working_memory_service: WorkingMemoryServiceDep,
    embedding_service: EmbeddingServiceDep,
    production_service: ProductionServiceDep,
    conversation_service: ConversationServiceDep,
    cs_stats_service: CsStatsServiceDep,
    study_services: StudyServicesDep,
    pause_service: GlobalPauseServiceDep,
    catchup_service: CatchupServiceDep,
    contact_service: ContactsCRUDServiceDep,
    memory_service: MemoryServiceDep,
    favourite_service: FavouriteServiceDep,
    show_services: ShowServicesDep,
    interview_process_service: InterviewProcessServiceDep,
    interview_story_service: InterviewStoryServiceDep,
    interview_prep_service: InterviewPrepQuestionServiceDep,
    interview_candidate_service: InterviewCandidateQuestionServiceDep,
    metric_service: MetricEntryServiceDep,
    travel_services: TravelServicesDep,
    routine_service: RoutineServiceDep,
    day_plan_service: DayPlanServiceDep,
    planning_settings_service: PlanningSettingsServiceDep,
    saved_plan_service: SavedPlanServiceDep,
    activity_service: ActivityServiceDep,
    place_services: PlaceServicesDep,
    grammar_scope_service: GrammarScopeServiceDep,
    briefing_history_service: BriefingHistoryServiceDep,
    session: DbSessionDep,
):
    logger.info("POST /commands/execute %s.%s source=%s", request.type, request.command, request.source)
    execution = await cmd_execution_service.create(
        CommandExecutionCreate(
            message_id=request.message_id,
            source=request.source,
            command_name=f"{request.type}.{request.command}",
            entities=request.args,
        )
    )

    try:
        result: Any = await execute(
            cmd_type=request.type,
            command=request.command,
            arguments=request.args,
            task_service=task_service,
            note_service=note_service,
            event_service=event_service,
            transaction_service=transaction_service,
            account_service=account_service,
            budget_service=budget_service,
            recurring_service=recurring_service,
            category_service=category_service,
            shopping_service=shopping_service,
            track_service=track_service,
            chunk_service=chunk_service,
            working_memory_service=working_memory_service,
            embedding_service=embedding_service,
            production_service=production_service,
            conversation_service=conversation_service,
            cs_stats_service=cs_stats_service,
            study_services=study_services,
            pause_service=pause_service,
            catchup_service=catchup_service,
            contact_service=contact_service,
            memory_service=memory_service,
            favourite_service=favourite_service,
            show_services=show_services,
            interview_process_service=interview_process_service,
            interview_story_service=interview_story_service,
            interview_prep_service=interview_prep_service,
            interview_candidate_service=interview_candidate_service,
            metric_service=metric_service,
            travel_services=travel_services,
            routine_service=routine_service,
            day_plan_service=day_plan_service,
            planning_settings_service=planning_settings_service,
            saved_plan_service=saved_plan_service,
            activity_service=activity_service,
            place_services=place_services,
            source=request.source,
            grammar_scope_service=grammar_scope_service,
            briefing_history_service=briefing_history_service,
            session=session,
            message_id=request.message_id,
        )
        entity_id = result.get("id") if isinstance(result, dict) else None
        logger.info(
            "Command executed: %s.%s execution_id=%d status=success entity_id=%s",
            request.type, request.command, execution.id, entity_id,
        )
        await cmd_execution_service.update(
            execution.id,
            CommandExecutionUpdate(
                status="success",
                result=result,
                entity_type=request.type,
                entity_id=entity_id,
                executed_at=datetime.now(timezone.utc),
            ),
        )
    except Exception as exc:
        if isinstance(exc, HTTPException) and 400 <= exc.status_code < 500:
            logger.warning(
                "Command rejected: %s.%s execution_id=%d status=%d error=%s",
                request.type, request.command, execution.id, exc.status_code, exc.detail,
            )
        else:
            logger.error(
                "Command failed: %s.%s execution_id=%d error=%s",
                request.type, request.command, execution.id, exc,
            )
        await cmd_execution_service.update(
            execution.id,
            CommandExecutionUpdate(
                status="error",
                error=str(exc),
                executed_at=datetime.now(timezone.utc),
            ),
        )
        raise

    return CommandExecuteResponse(
        command_execution_id=execution.id,
        type=request.type,
        command=request.command,
        status="ok",
        result=result,
    )


# Telegram rejects messages over 4096 chars; keep well under that after the LLM
# wraps our summary in its own prose.
_MAX_RESPONSE_CHARS = 3500
_LIST_DISPLAY_LIMIT = 10
_TEXT_FIELD_MAX = 240


def _truncate_text(value: str) -> str:
    # Collapse embedded newlines/whitespace first so multi-line content (e.g. note
    # bodies) can't leak literal "\n" sequences into the LLM prompt via repr-like
    # formatting further down the pipeline.
    collapsed = " ".join(value.split())
    if len(collapsed) <= _TEXT_FIELD_MAX:
        return collapsed
    return collapsed[:_TEXT_FIELD_MAX].rstrip() + "…"


def _summarize_item(item: Any) -> Any:
    if not isinstance(item, dict):
        return item
    return {k: (_truncate_text(v) if isinstance(v, str) else v) for k, v in item.items()}


def _format_item(item: Any) -> str:
    if not isinstance(item, dict):
        return str(item)
    fields = ", ".join(f"{k}={v}" for k, v in item.items())
    return f"{{{fields}}}"


def _summarize_list(items: list[Any]) -> str:
    total = len(items)
    if total == 0:
        return "(empty — no items found)"
    shown = [_summarize_item(item) for item in items[:_LIST_DISPLAY_LIMIT]]
    shown_text = "; ".join(_format_item(item) for item in shown)
    if total <= _LIST_DISPLAY_LIMIT:
        return f"{total} item(s): {shown_text}"
    omitted = items[_LIST_DISPLAY_LIMIT:]
    omitted_ids = [item.get("id") for item in omitted if isinstance(item, dict) and item.get("id") is not None]
    ids_note = f" IDs not shown: {omitted_ids}." if omitted_ids else ""
    return (
        f"{total} item(s) total, showing {_LIST_DISPLAY_LIMIT} most recent: {shown_text}. "
        f"{total - _LIST_DISPLAY_LIMIT} more not shown.{ids_note}"
    )


_TRUNCATION_NOTICE = "\n\n(message truncated — too long to send)"


def _cap_response_length(text: str) -> str:
    if len(text) <= _MAX_RESPONSE_CHARS:
        return text
    return text[: _MAX_RESPONSE_CHARS - len(_TRUNCATION_NOTICE)].rstrip() + _TRUNCATION_NOTICE


def _format_result(result: Any) -> str:
    if result is None:
        return "(no data)"
    if isinstance(result, list):
        return _summarize_list(result)
    if isinstance(result, dict):
        parts = []
        for key, value in result.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                parts.append(f"{key}: {_summarize_list(value)}")
            else:
                parts.append(f"{key}={value!r}")
        return "{" + ", ".join(parts) + "}"
    return str(result)


@router.post("/respond", response_model=CommandRespondResponse)
async def respond_to_commands(
    request: CommandRespondRequest,
    session: DbSessionDep,
    cmd_execution_service: CommandExecutionServiceDep,
    llm_provider: ExtractionLlmProviderDep,
) -> CommandRespondResponse:
    logger.info("POST /commands/respond message_id=%d", request.message_id)
    executions = await cmd_execution_service.list(
        CommandExecutionFilters(message_id=request.message_id)
    )
    if not executions:
        logger.warning("No executions found for message_id=%d", request.message_id)
        return CommandRespondResponse(response="")
    if is_contact_reply(executions):
        return CommandRespondResponse(response=format_contact_reply(executions))

    lines = []
    for ex in executions:
        if ex.status == "success":
            lines.append(f"- {ex.command_name}: success. Result: {_format_result(ex.result)}")
        else:
            lines.append(f"- {ex.command_name}: failed — {ex.error or 'unknown error'}")

    summary = "\n".join(lines)
    prompt_messages = [{"role": "user", "content": f"Commands executed:\n{summary}"}]
    t0 = time.monotonic()
    llm_response = await llm_provider.complete(prompt_messages, system=RESPOND_SYSTEM_PROMPT)
    latency_ms = int((time.monotonic() - t0) * 1000)

    await create_llm_call(
        session,
        provider=llm_provider.provider,
        model=llm_provider.model,
        feature="command_respond",
        prompt=[{"role": "system", "content": RESPOND_SYSTEM_PROMPT}] + prompt_messages,
        response=llm_response.text,
        tokens_input=llm_response.tokens_input,
        tokens_output=llm_response.tokens_output,
        finish_reason=llm_response.finish_reason,
        latency_ms=latency_ms,
    )
    # This response is always sent to Telegram with parse_mode=HTML (see the n8n "Send
    # Message" node), so raw '<'/'>'/'&' from command descriptions or user data (e.g.
    # 'roleplay <scenario>') must be escaped or Telegram rejects the message as invalid HTML.
    response_text = html.escape(llm_response.text.strip(), quote=False)
    capped_text = _cap_response_length(response_text)
    if capped_text != response_text:
        logger.warning(
            "Command respond text truncated: message_id=%d original_len=%d",
            request.message_id, len(response_text),
        )
    return CommandRespondResponse(response=capped_text)
