import pytest

from app.features.finance.imports.registry import get_parser
from app.integrations.banco_inter.fatura_parser import _installment_plan_signals as inter_signals
from app.integrations.nubank.card_statement_parser import _installment_plan_signals as nubank_signals
from app.shared.protocols.statement import ParsedRow


@pytest.mark.parametrize(
    "provider,signals,line",
    [
        ("banco_inter_card", inter_signals, "SAMPLE SHOP (Parcela 02 de 03)"),
        ("nubank_card", nubank_signals, "Sample Shop - Parcela 2/3"),
    ],
)
def test_rule_suffix_matches_installment_lines_only(provider, signals, line):
    row = ParsedRow.__new__(ParsedRow)
    row.raw_description = line
    [signal] = signals([row])
    pattern = (signal.plan_ref + get_parser(provider).installment_rule_suffix).lower()

    assert pattern in line.lower()
    assert pattern not in f"HOTEL {signal.plan_ref}".lower()
