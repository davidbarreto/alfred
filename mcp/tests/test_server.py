from app.instructions import INSTRUCTIONS
from app.server import mcp_server


def test_instructions_are_sent_on_connect():
    assert mcp_server.create_initialization_options().instructions == INSTRUCTIONS


def test_instructions_name_each_store_tool():
    for tool in ("alfred_memory", "alfred_note", "alfred_focus", "alfred_recall"):
        assert tool in INSTRUCTIONS


def test_instructions_send_module_facts_to_module_tools():
    for tool in ("alfred_place", "alfred_contact", "alfred_finance", "alfred_travel_trip"):
        assert tool in INSTRUCTIONS
