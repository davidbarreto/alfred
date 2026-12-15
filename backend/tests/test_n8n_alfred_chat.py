import json
from pathlib import Path

_WORKFLOW = Path(__file__).resolve().parents[2] / "n8n" / "workflows" / "AlfredChat.json"


def _node(name: str) -> dict:
    return next(n for n in json.loads(_WORKFLOW.read_text())["nodes"] if n["name"] == name)


def test_execute_commands_sends_the_extracted_args_when_extraction_ran():
    params = _node("Execute Commands")["parameters"]["bodyParameters"]["parameters"]
    args = next(p["value"] for p in params if p["name"] == "args")

    assert "$('Extract Args').item.json.args" in args
    assert "$('Extract Args').isExecuted" in args
    # Commands that skip extraction (slash commands) keep the args the detection parsed.
    assert "$('Needs Args Extraction').item.json.commands.args" in args
