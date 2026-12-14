"""The Postman smoke loans must not hardcode dates: a fixed-date loan ends up repaid and the what-if assertions rot."""
import json
import re
from pathlib import Path

_COLLECTION = Path(__file__).resolve().parents[2] / "postman" / "finance.collection.json"
_FIXED_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _loans_folder_requests() -> list[tuple[str, str]]:
    folders = json.loads(_COLLECTION.read_text())["item"]
    folder = next(f for f in folders if f["name"] == "Loans, Goals and Planning")
    return [(i["name"], json.dumps(i["request"])) for i in folder["item"] if "loan" in i["name"].lower()]


def test_loan_requests_do_not_hardcode_dates():
    offenders = [name for name, request in _loans_folder_requests() if _FIXED_DATE.search(request)]

    assert offenders == []
