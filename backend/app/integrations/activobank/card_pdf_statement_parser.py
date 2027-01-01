"""Parser for ActivoBank (PT) credit-card statement PDFs ("Extrato Visa Classic").

Format notes (differs from the account-history and card-CSV exports):
- Text-based PDF; movements live under a ``DETALHE DOS MOVIMENTOS`` section
- Row shape: ``2026/07/06 2026/07/07 COMPRA 4681 KEF FOOD MARSEILLE 1 54.80``
  (Data Movimento, Data Valor, description, amount) -- network markers
  (``VIS``/``MB``), FX sub-lines, and "Fracionada xN" continuation lines sit
  on their own following line and are simply not matched by the row pattern.
- Statements from ~Oct 2026 on print shorter dates: ``MM/DD`` in movements
  (year inferred from the period end, see ``_parse_date``) and ``YY/MM/DD``
  in the installment table. Long descriptions also wrap, leaving the network
  marker and amount on a later line (``10/25 10/30 COMPRA 4681 X`` /
  ``789-Y`` / ``VIS 116.29``); ``_join_wrapped_row`` re-joins those.
  ``ParsedRow.date_posted`` (the field the import service treats as the
  transaction's actual date) is populated from Data Valor, not Data
  Movimento -- see ``_build_movement_row``.

Two provider registrations, same parsing code (see ``registry.py``):
- ``activobank_card_pdf`` (``installments_only=True``, the default): only
  emits Capital-installment rows and installment-plan-open signals. Ordinary
  movements (regular COMPRA, fees, payments, transfers) are NOT emitted --
  the user's daily CSV import already covers those, and re-importing them
  from the PDF risks silent duplicates since card-format dedup only matches
  by (date, description, amount) content-key, with no guarantee the CSV and
  PDF exports format descriptions identically.
- ``activobank_card_pdf_full`` (``installments_only=False``): emits every
  movement too -- for the one-off historical backfill of months with no CSV
  import at all. Never auto-detected (``can_parse`` always False); must be
  explicitly selected.

Installment ("fracionado") purchases -- the split-payment plan:
- A fracionado purchase posts its FULL price once in ``DETALHE DOS
  MOVIMENTOS``, flagged by a "Fracionada xN" line right below it. That full
  amount is never actually charged in one go -- it's replaced by the real
  monthly installment, so that row is always skipped entirely (in both
  modes) and never becomes a transaction.
- Plan identity/tracking data comes entirely from ``DETALHE DE TRANSAÇÕES
  COM PAGAMENTO FRACIONADO`` (the schedule table below), not from the
  "Fracionada xN" line -- one ``ParsedInstallmentPlanSignal`` per distinct
  ``plan_ref`` (e.g. "00024") seen in that table, carrying its description,
  original purchase price ("Valor Transação"), and total_installments
  (max installment position seen for that ref). The schedule table always
  shows a plan's full *remaining* tail in one statement (confirmed against
  real exports -- a plan already a few months in still lists every
  installment through completion, not just the next one or two), so this
  resolves the same way whether the statement covers the plan's opening
  month or one much later, with no dependency on catching the one-time
  purchase line in a different section of the same PDF.
- The real monthly charge is Capital + Juros + Imposto do Selo (together
  called "Mensalidade") from ``DETALHE DE TRANSAÇÕES COM PAGAMENTO
  FRACIONADO``. That section is a full projection of ALL remaining
  installments as of this statement (it lists future months too), so only
  the row(s) whose "Data Movimento" falls inside the current statement
  period are kept -- otherwise every future month's statement would re-list
  (and we'd re-import) the same installment again.
- Only the Capital column becomes the row's amount; Juros and Imposto do
  Selo are carried separately as ``installment_juros``/``installment_duty``
  (informational -- the import service accumulates them on the plan, they
  are never inserted as their own transaction here). In ``full`` mode, the
  movements-sourced ``JUROS PAG FRACIONADO``/``IMPOSTO DO SELO`` lines are
  ALSO emitted as ordinary transactions (real fees/interest charges); in
  ``installments_only`` mode they're skipped like every other ordinary
  movement, on the assumption the daily CSV import already has them.

Other rows (full mode only):
- ``PAGAMENTO CARTAO...`` rows (with or without a leading ``>``) are money
  paid into the card, tagged ``suggested_type="transfer"`` and positive --
  paying off your own card is never income, it's your own money clearing
  debt already counted as spend when each underlying charge posted
- ``TRANSFERENCIA CARTAO CREDITO <ref>`` rows send money out of the card to
  another account; also tagged ``suggested_type="transfer"`` but negative
- ``TRANSAÇÕES EM MOEDA DIFERENTE DE EUR`` is a redundant FX summary of
  rows already listed in movements -- skipped in both modes
- No running balance; dedup relies on the occurrence-counter fallback
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from dateutil.relativedelta import relativedelta

from app.shared.protocols.statement import ParsedInstallmentPlanSignal, ParsedRow, ParsedStatement

logger = logging.getLogger(__name__)

_ANCHOR = "EXTRATO VISA CLASSIC ACTIVOBANK"
_INSTALLMENTS_START = "DETALHE DE TRANSAÇÕES COM PAGAMENTO FRACIONADO"
_MOVEMENTS_START = "DETALHE DOS MOVIMENTOS"
_MOVEMENTS_END = "TRANSAÇÕES EM MOEDA DIFERENTE"

_DATE = r"(?:\d{4}/\d{2}/\d{2}|\d{2}/\d{2})"
_AMOUNT = r"\d{1,3}(?: \d{3})*\.\d{2}"
_ROW_RE = re.compile(rf"^({_DATE}) ({_DATE}) (.+?) ({_AMOUNT})$")
_ROW_START_RE = re.compile(rf"^({_DATE}) ({_DATE}) (.+)$")
_WRAPPED_TAIL_RE = re.compile(rf"^(?:(?:VIS|MB) )?({_AMOUNT})$")
_NETWORK_SUFFIX_RE = re.compile(r" (?:VIS|MB)$")
# Schedule data line: Valor Transação, Capital em Dívida, TAN, Plano, Capital, Juros,
# IS, Mensalidade. Amounts >= 1 000 print with a space ("2 265.17"), so the field
# count varies and the line can't be split on whitespace.
_SCHEDULE_DATA_RE = re.compile(
    rf"^({_AMOUNT}) {_AMOUNT} [\d.]+% (\d+/\d+) ({_AMOUNT}) ({_AMOUNT}) ({_AMOUNT}) {_AMOUNT}$"
)
_INSTALLMENT_LINE_RE = re.compile(r"^(\d{2,4}/\d{2}/\d{2})\s+(.+)$")
_CARD_RE = re.compile(r"Conta Cart.o:\s*([\d-]+)", re.IGNORECASE)
_PERIOD_RE = re.compile(r"Extrato de:\s*(\d{4})/(\d{2})/(\d{2}) a (\d{4})/(\d{2})/(\d{2})")
_FRACIONADA_RE = re.compile(r"^Fracionada x(\d+)", re.IGNORECASE)
# RESUMO DE MOVIMENTOS: previous debt, credits, debits, current debt -- four amounts on one
# line right after the "do Extrato Atual" column header.
_SUMMARY_RE = re.compile(
    rf"do Extrato Atual\s*\n\s*{_AMOUNT} {_AMOUNT} {_AMOUNT} ({_AMOUNT})\s*\n"
)


def _pdf_text(content: bytes) -> str | None:
    """Extract all page text; tolerates exports prefixed with null bytes."""
    from pypdf import PdfReader

    marker = content.find(b"%PDF")
    if marker < 0:
        return None
    try:
        reader = PdfReader(io.BytesIO(content[marker:]))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        logger.warning("ActivoBank card PDF extraction failed: error=%s", exc)
        return None


def _parse_amount(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(" ", ""))
    except InvalidOperation:
        return None


def _parse_date(raw: str, period_end: date | None = None) -> date | None:
    """Parse ``YYYY/MM/DD``, ``YY/MM/DD`` or year-less ``MM/DD``.

    ``MM/DD`` takes its year from ``period_end``: the latest such date not after
    it, so a December movement on a January statement lands in the prior year.
    """
    parts = raw.split("/")
    try:
        if len(parts) == 3:
            year = int(parts[0])
            return date(year + 2000 if year < 100 else year, int(parts[1]), int(parts[2]))
        if len(parts) == 2 and period_end is not None:
            month, day = int(parts[0]), int(parts[1])
            candidate = date(period_end.year, month, day)
            return candidate if candidate <= period_end else date(period_end.year - 1, month, day)
    except ValueError:
        return None
    return None


def _within_period(day: date, period_start: date | None, period_end: date | None) -> bool:
    if period_start is None or period_end is None:
        return False
    return period_start <= day <= period_end


def _join_wrapped_row(lines: list[str], i: int) -> tuple[str, int]:
    """Re-join a movement whose description wraps onto following lines.

    Returns the single-line form (``<dates> <description> <amount>``) and the
    number of lines consumed; a line that already carries its amount is returned
    unchanged (consumed=1). Anything that isn't a clean wrap is left untouched.
    """
    line = lines[i]
    if _ROW_RE.match(line) or _ROW_START_RE.match(line) is None:
        return line, 1
    parts = [line]
    for offset in range(1, 4):
        if i + offset >= len(lines):
            break
        nxt = lines[i + offset]
        tail = _WRAPPED_TAIL_RE.match(nxt)
        if tail is not None:
            return f"{' '.join(parts)} {tail.group(1)}", offset + 1
        if _ROW_START_RE.match(nxt) or not nxt:
            break
        parts.append(nxt)
    return line, 1


def _build_movement_row(description: str, amount: Decimal, date_movimento: date, date_valor: date) -> ParsedRow:
    """Build a movement row, using Data Valor as the transaction's canonical date.

    ``ParsedRow.date_posted`` is what the import service treats as the actual
    transaction date (dedup key, FX lookup, stored ``date``) across every
    provider -- so it's populated with Data Valor here, not Data Movimento,
    even though the field name says "posted". Data Movimento is kept on
    ``date_value`` purely for record-keeping.
    """
    description = description.strip()
    if description.startswith(">"):
        description = description[1:].strip()
    desc_upper = description.upper()

    if desc_upper.startswith("PAGAMENTO CARTAO"):
        signed_amount = amount
        suggested_type = "transfer"
    elif desc_upper.startswith("TRANSFERENCIA CARTAO CREDITO"):
        signed_amount = -amount
        suggested_type = "transfer"
    else:
        signed_amount = -amount
        suggested_type = None

    return ParsedRow(
        date_posted=date_valor,
        date_value=date_movimento,
        raw_description=description,
        amount=signed_amount,
        currency="EUR",
        balance_after=None,
        suggested_type=suggested_type,
    )


@dataclass
class _ParseResult:
    rows: list[ParsedRow]
    installment_plans_opened: list[ParsedInstallmentPlanSignal]


@dataclass
class _PlanInfo:
    description: str
    original_amount: Decimal
    max_position: int
    # (position, date) of the earliest installment listed.
    earliest: tuple[int, date] | None = None


def _first_installment_date(earliest: tuple[int, date] | None) -> date | None:
    if earliest is None:
        return None
    position, day = earliest
    return day - relativedelta(months=position - 1)


def _parse_text(
    text: str, period_start: date | None, period_end: date | None, installments_only: bool
) -> _ParseResult:
    rows: list[ParsedRow] = []
    # plan_ref -> accumulated info, built from every installment-table row seen
    # regardless of period filtering (see module docstring: the table always shows a
    # plan's full remaining tail in one statement).
    plan_info: dict[str, _PlanInfo] = {}
    lines = [line.strip() for line in text.splitlines()]
    n = len(lines)
    state = "none"
    i = 0
    while i < n:
        line = lines[i]

        if _INSTALLMENTS_START in line:
            state = "installments"
            i += 1
            continue
        if _MOVEMENTS_START in line:
            state = "movements"
            i += 1
            continue
        if _MOVEMENTS_END in line:
            state = "none"
            i += 1
            continue

        if state == "installments":
            match = _INSTALLMENT_LINE_RE.match(line)
            if match is not None and i + 1 < n:
                row_date = _parse_date(match.group(1), period_end)
                description = match.group(2).strip()
                data = _SCHEDULE_DATA_RE.match(lines[i + 1])
                if data is not None:
                    valor_transacao = _parse_amount(data.group(1))
                    plano = data.group(2)
                    ref, position = plano.split("/")
                    position = int(position)
                    existing = plan_info.get(ref)
                    if existing is None:
                        plan_info[ref] = _PlanInfo(
                            # "Valor Transação" prints unsigned like every other
                            # amount column here -- negate to match the expense
                            # sign convention used everywhere else (e.g. -capital
                            # below), since this value is later compared directly
                            # against a real Transaction.amount (find_unmatched_transaction)
                            # and substituted as one for transfer matching
                            # (get_transfer_match_candidates).
                            description=description, original_amount=-valor_transacao, max_position=position
                        )
                    else:
                        existing.max_position = max(existing.max_position, position)
                    info = plan_info[ref]
                    if row_date is not None and (info.earliest is None or position < info.earliest[0]):
                        info.earliest = (position, row_date)
                    capital = _parse_amount(data.group(3))
                    if row_date is not None and capital is not None and _within_period(
                        row_date, period_start, period_end
                    ):
                        rows.append(
                            ParsedRow(
                                date_posted=row_date,
                                date_value=row_date,
                                raw_description=f"{description} ({plano})",
                                amount=-capital,
                                currency="EUR",
                                balance_after=None,
                                flag_reason="installment_capital",
                                installment_juros=_parse_amount(data.group(4)),
                                installment_duty=_parse_amount(data.group(5)),
                                note=f"Installment {plano}",
                            )
                        )
                i += 2
                continue
            i += 1
            continue

        if state == "movements":
            joined, consumed = _join_wrapped_row(lines, i)
            match = _ROW_RE.match(joined)
            if match is None:
                i += 1
                continue

            posted_raw, value_raw, description, amount_raw = match.groups()
            description = _NETWORK_SUFFIX_RE.sub("", description)

            next_line = lines[i + consumed] if i + consumed < n else ""
            if _FRACIONADA_RE.match(next_line) is not None:
                # The full purchase price is never actually charged in one go -- it's
                # replaced by the real monthly installment(s), so this row is always
                # skipped (both modes). Plan identity/tracking comes from the
                # installment schedule table instead (see module docstring).
                i += consumed
                continue

            if installments_only:
                i += consumed
                continue

            date_movimento = _parse_date(posted_raw, period_end)
            date_valor = _parse_date(value_raw, period_end)
            amount = _parse_amount(amount_raw)
            if date_movimento is None or amount is None:
                i += consumed
                continue

            rows.append(
                _build_movement_row(description, amount, date_movimento, date_valor or date_movimento)
            )
            i += consumed
            continue

        i += 1

    plans_opened = [
        ParsedInstallmentPlanSignal(
            plan_ref=ref,
            description=info.description,
            original_amount=info.original_amount,
            total_installments=info.max_position,
            first_installment_date=_first_installment_date(info.earliest),
        )
        for ref, info in plan_info.items()
    ]
    return _ParseResult(rows=rows, installment_plans_opened=plans_opened)


def _parse_closing_balance(text: str) -> Decimal | None:
    """The statement's own "Saldo em Dívida" at issue, as a (negative) account balance.
    It is the bank's full debt -- including the unbilled remaining principal of every
    installment plan -- which a ledger of monthly installment charges can't reproduce,
    so it anchors the card balance (see ImportService._sync_account_balance)."""
    match = _SUMMARY_RE.search(text)
    if not match:
        return None
    debt = _parse_amount(match.group(1))
    return -debt if debt is not None else None


class ActivoBankCardPdfStatementParser:

    def __init__(self, installments_only: bool = True) -> None:
        self._installments_only = installments_only

    @property
    def provider(self) -> str:
        return "activobank_card_pdf" if self._installments_only else "activobank_card_pdf_full"

    def can_parse(self, filename: str, content: bytes) -> bool:
        if not self._installments_only:
            # "Full" backfill mode is never auto-detected -- it must be explicitly
            # selected, since it re-imports ordinary movements the daily CSV import
            # would otherwise already have.
            return False
        if not filename.lower().endswith(".pdf") or b"%PDF" not in content[:1_000_000]:
            return False
        text = _pdf_text(content)
        return text is not None and _ANCHOR in text

    def parse(self, content: bytes) -> ParsedStatement:
        text = _pdf_text(content) or ""

        period_start: date | None = None
        period_end: date | None = None
        period_match = _PERIOD_RE.search(text)
        if period_match:
            sy, sm, sd, ey, em, ed = (int(g) for g in period_match.groups())
            period_start = date(sy, sm, sd)
            period_end = date(ey, em, ed)

        result = _parse_text(text, period_start, period_end, self._installments_only)

        card_match = _CARD_RE.search(text)
        return ParsedStatement(
            provider=self.provider,
            account_number=card_match.group(1) if card_match else None,
            currency="EUR",
            period_start=period_start,
            period_end=period_end,
            closing_balance=_parse_closing_balance(text),
            rows=result.rows,
            installment_plans_opened=result.installment_plans_opened,
        )
