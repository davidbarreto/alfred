"""The financial and travel advisor skills are public and carry method only: no personal data.

Everything about the user (amounts, institutions, accounts, contracts) lives in Alfred's database and is read through
MCP. This guard fails the build when the skill text, or a reference file next to it, contains something that looks
like personal data, so a slip is caught before the public push.
"""
import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2] / ".claude" / "skills"
SKILL_DIRS = [SKILLS / "alfred-financial-advisor", SKILLS / "alfred-travel-advisor"]
SKILL_FILES = sorted(path for directory in SKILL_DIRS for path in directory.rglob("*.md"))

IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
LONG_NUMBER = re.compile(r"(?<![\d.,])\d(?:[ -]?\d){11,18}(?![\d])")  # a card or account number
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
CURRENCY_AMOUNT = re.compile(
    r"(?:[€$£]|\b(?:EUR|USD|BRL|GBP)\b)\s?\d|\d[\d.,]*\s?(?:[€$£]|\b(?:EUR|USD|BRL|GBP|euros?|reais|dollars?)\b)", re.IGNORECASE,
)
# A date with a year (the user's contract and statement dates are data); "2027" alone is also a date here.
DATE = re.compile(r"\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}[-/]\d{1,2}[-/](?:19|20)\d{2}\b")


@pytest.mark.parametrize("directory", SKILL_DIRS, ids=lambda d: d.name)
def test_the_skill_exists(directory):
    assert (directory / "SKILL.md").is_file()


@pytest.mark.parametrize("directory", SKILL_DIRS, ids=lambda d: d.name)
def test_the_skill_description_fits_the_limit(directory):
    description = re.search(r"^description: (.+)$", (directory / "SKILL.md").read_text(), re.MULTILINE).group(1)
    assert len(description) < 1024, f"{directory.name}'s description is {len(description)} characters"


# Built here rather than with `ids=`: the API image ships no skills, and pytest hands an `ids` function its
# "not set" marker for an empty list, which breaks collection of the whole run.
@pytest.mark.parametrize("path", [pytest.param(p, id=f"{p.parent.name}/{p.name}") for p in SKILL_FILES])
@pytest.mark.parametrize("name,pattern", [
    ("an IBAN", IBAN), ("a card or account number", LONG_NUMBER), ("an email address", EMAIL),
    ("a currency amount", CURRENCY_AMOUNT), ("a calendar date", DATE),
])
def test_skill_text_has_no_personal_data(path, name, pattern):
    match = pattern.search(path.read_text())
    assert match is None, f"{path.name} contains {name}: {match.group(0)!r}. Personal data lives in Alfred, not in the skill."


@pytest.mark.parametrize("name,pattern,sample", [
    ("an IBAN", IBAN, "PT50 0000 0000 0000 0000 0000 0"),
    ("a card or account number", LONG_NUMBER, "card 4111 1111 1111 1111"),
    ("an email address", EMAIL, "write to someone@example.com"),
    ("a currency amount", CURRENCY_AMOUNT, "pays 580 EUR a month"),
    ("a currency amount", CURRENCY_AMOUNT, "rent is €900"),
    ("a calendar date", DATE, "paid on 2026-10-05"),
])
def test_the_guard_catches_what_it_should(name, pattern, sample):
    assert pattern.search(sample), f"the guard no longer catches {name}"


@pytest.mark.parametrize("sample", [
    "one month of expenses first", "stage 3 months, then the target", "keep stage 1 untouched", "--months 6",
    "the rate as the contract states it", "months 1-12",
])
def test_the_guard_leaves_method_text_alone(sample):
    for pattern in (IBAN, LONG_NUMBER, EMAIL, CURRENCY_AMOUNT, DATE):
        assert pattern.search(sample) is None
