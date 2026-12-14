from types import SimpleNamespace

from app.assistant.commands.contact_reply import format_contact_reply, is_contact_reply


def _execution(command, result=None, entities=None, status="success", error=None):
    return SimpleNamespace(
        command_name=f"contact.{command}", result=result, entities=entities, status=status, error=error
    )


def _card(**overrides):
    card = {"name": "Никита", "phone": "+10000000001", "next_birthday": "2026-03-10", "days_left": 9, "turning": 36}
    return {**card, **overrides}


class TestIsContactReply:
    def test_only_when_every_execution_is_a_contact_one(self):
        assert is_contact_reply([_execution("search")])
        assert not is_contact_reply([_execution("search"), SimpleNamespace(command_name="task.list")])


class TestFormatContactReply:
    def test_birthday_with_age_and_phone(self):
        reply = format_contact_reply([_execution("birthday", [_card()], {"query": "Nikita"})])
        assert reply == "Никита: 10 Mar (in 9 days), turns 36 · +10000000001"

    def test_birthday_today_without_age(self):
        reply = format_contact_reply([_execution("birthday", [_card(days_left=0, turning=None, phone=None)])])
        assert reply == "Никита: 10 Mar (today)"

    def test_contact_without_birthday(self):
        reply = format_contact_reply([_execution("birthday", [_card(next_birthday=None)])])
        assert reply == "Никита: no birthday saved · +10000000001"

    def test_no_match_names_the_query_and_escapes_it(self):
        reply = format_contact_reply([_execution("birthday", [], {"query": "<Nobody>"})])
        assert reply == 'No contact matches "&lt;Nobody&gt;".'

    def test_birthdays_heading_and_empty(self):
        assert format_contact_reply([_execution("birthdays", [], {"period": "today"})]) == "No birthdays today."
        reply = format_contact_reply([_execution("birthdays", [_card()], {})])
        assert reply.startswith("Birthdays in the next 7 days:\n- Никита")

    def test_list_rows_and_unlabelled_hint(self):
        reply = format_contact_reply([_execution("list", [_card()], {"relationship": "friend"})])
        assert reply == "- Никита · +10000000001 · birthday 10 Mar"
        empty = format_contact_reply([_execution("list", [], {"relationship": "friend"})])
        assert "No contacts are labelled friend" in empty

    def test_get_by_id(self):
        result = {"name": "Ольга", "phone": None, "email": "o@example.com", "birthday": "2000-02-04"}
        reply = format_contact_reply([_execution("get", result)])
        assert reply == "Ольга · no phone saved · o@example.com · birthday 4 Feb"

    def test_failure(self):
        reply = format_contact_reply([_execution("birthdays", status="error", error="400: Unknown period")])
        assert reply == "I couldn't do that: 400: Unknown period"

    def test_long_list_is_cut_at_a_whole_line_with_a_count(self):
        cards = [_card(name=f"Person {i:03}") for i in range(300)]
        reply = format_contact_reply([_execution("list", cards, {})])
        lines = reply.split("\n")
        assert len(reply) <= 3500
        assert lines[-1] == f"… and {300 - (len(lines) - 1)} more"
