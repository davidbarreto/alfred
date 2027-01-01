"""Reading bank statement exports: file decoding, European-format amounts and merchant text."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation


def decode(content: bytes) -> str:
    """Decode a statement export, tolerating UTF-8 (with BOM) and Windows-1252."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("cp1252", errors="replace")


def parse_european_amount(raw: str) -> Decimal | None:
    """Parse ``-1 234,56`` / ``1.234,56`` / ``- 1.237,51`` style amounts."""
    cleaned = raw.strip().replace("\xa0", "").replace(" ", "").replace(".", "").replace(",", ".")
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


_CONTACTLESS_SUFFIX_RE = re.compile(r"\s+CONT(?:ACTLESS)?\s*$", re.IGNORECASE)
_INSTALLMENT_SUFFIX_RE = re.compile(r"\(\d+/\d+\)\s*$")
# Shortest text trusted as a cut-off spelling: long enough to hold more than the
# card prefix ("COMPRA 1234") plus a few letters of the merchant.
_MIN_TRUNCATED_LENGTH = 16


def _merchant_key(description: str) -> str:
    return re.sub(r"[\W_]+", "", _CONTACTLESS_SUFFIX_RE.sub("", description)).upper()


def same_merchant(left: str, right: str) -> bool:
    """Whether two bank descriptions name the same purchase across exports, which
    differ in punctuation, spacing and where they cut a long name off. An
    installment charge ("... (00001/2)") is never the purchase it pays for."""
    if _INSTALLMENT_SUFFIX_RE.search(left) or _INSTALLMENT_SUFFIX_RE.search(right):
        return left == right
    shorter, longer = sorted((_merchant_key(left), _merchant_key(right)), key=len)
    if shorter == longer:
        return True
    return len(shorter) >= _MIN_TRUNCATED_LENGTH and longer.startswith(shorter)
