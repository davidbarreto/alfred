import pytest
from app.assistant.commands.resolver import detect_commands
from app.assistant.commands.registry import (
    COMMAND_REGISTRY,
    COMMAND_DEFINITIONS,
    _build_registry,
    FLAG_TAGS,
    FLAG_PRIORITY,
    FLAG_DUE,
    FLAG_STATUS,
    TASK_ADD_FLAGS,
    TASK_LIST_FLAGS,
    TASK_UPDATE_FLAGS,
)
from app.assistant.commands.schemas import CommandMetadata


class TestBuildRegistry:
    def test_returns_dict(self):
        registry = _build_registry()
        assert isinstance(registry, dict)

    def test_all_aliases_lowercase(self):
        registry = _build_registry()
        for alias in registry:
            assert alias == alias.lower(), f"Alias '{alias}' should be lowercase"

    def test_alias_maps_to_command_metadata(self):
        registry = _build_registry()
        for alias, meta in registry.items():
            assert isinstance(meta, CommandMetadata)
            assert meta.type
            assert meta.action

    def test_every_definition_alias_is_registered(self):
        registry = _build_registry()
        for cmd_type, actions in COMMAND_DEFINITIONS.items():
            for action_name, config in actions.items():
                for alias in config["aliases"]:
                    assert alias.lower() in registry, (
                        f"Alias '{alias}' for {cmd_type}.{action_name} not in registry"
                    )


class TestCommandRegistryTaskAdd:
    @pytest.mark.parametrize("alias", ["/taskadd", "/t", "/ta", "/task"])
    def test_task_add_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "task"
        assert meta.action == "add"
        assert meta.requires_args is True
        assert meta.arg_keys == ["title"]

    def test_task_add_has_deadline_flag(self):
        meta = COMMAND_REGISTRY["/taskadd"]
        assert "-d" in meta.flags or "--due" in meta.flags

    def test_task_add_has_priority_flag(self):
        meta = COMMAND_REGISTRY["/taskadd"]
        assert "-p" in meta.flags or "--priority" in meta.flags

    def test_task_add_has_tags_flag(self):
        meta = COMMAND_REGISTRY["/ta"]
        assert "-t" in meta.flags or "--tags" in meta.flags


class TestCommandRegistryTaskList:
    @pytest.mark.parametrize("alias", ["/tasklist", "/tl", "/list", "/tasks"])
    def test_task_list_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "task"
        assert meta.action == "list"
        assert meta.requires_args is False

    def test_task_list_has_status_flag(self):
        meta = COMMAND_REGISTRY["/tasklist"]
        assert "-s" in meta.flags or "--status" in meta.flags

    def test_task_list_has_limit_flag(self):
        meta = COMMAND_REGISTRY["/tasklist"]
        assert "--limit" in meta.flags


class TestCommandRegistryTaskUpdate:
    @pytest.mark.parametrize("alias", ["/tu", "/taskupd"])
    def test_task_update_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "task"
        assert meta.action == "update"
        assert meta.requires_args is True
        assert meta.arg_keys == ["id"]

    def test_task_update_has_urgency_flag(self):
        meta = COMMAND_REGISTRY["/tu"]
        assert "-u" in meta.flags or "--urgency" in meta.flags


class TestCommandRegistryTaskSnooze:
    @pytest.mark.parametrize("alias", ["/tasksnooze", "/snooze"])
    def test_task_snooze_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "task"
        assert meta.action == "snooze"
        assert meta.requires_args is True
        assert meta.arg_keys == ["id"]

    def test_task_snooze_has_days_flag(self):
        meta = COMMAND_REGISTRY["/snooze"]
        assert "-d" in meta.flags or "--days" in meta.flags


class TestCommandRegistryTaskActions:
    @pytest.mark.parametrize("alias", ["/taskdone", "/td", "/done"])
    def test_task_complete_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "task"
        assert meta.action == "complete"
        assert meta.requires_args is True

    @pytest.mark.parametrize("alias", ["/taskdelete", "/trm", "/taskrm"])
    def test_task_delete_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "task"
        assert meta.action == "delete"
        assert meta.requires_args is True


class TestCommandRegistryNotes:
    @pytest.mark.parametrize("alias", ["/noteadd", "/n", "/na", "/note"])
    def test_note_add_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "note"
        assert meta.action == "add"
        assert meta.requires_args is True

    @pytest.mark.parametrize("alias", ["/notelist", "/nl", "/notes"])
    def test_note_list_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "note"
        assert meta.action == "list"

    @pytest.mark.parametrize("alias", ["/notesearch", "/ns", "/notefind"])
    def test_note_search_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "note"
        assert meta.action == "search"

    @pytest.mark.parametrize("alias", ["/noteget", "/ng"])
    def test_note_get_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "note"
        assert meta.action == "get"
        assert meta.requires_args is True
        assert meta.arg_keys == ["id"]

    @pytest.mark.parametrize("alias", ["/notedelete", "/nd", "/nrm", "/noterm"])
    def test_note_delete_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "note"
        assert meta.action == "delete"


class TestCommandRegistryEvents:
    @pytest.mark.parametrize("alias", ["/eventadd", "/ea", "/event"])
    def test_event_add_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "event"
        assert meta.action == "add"

    @pytest.mark.parametrize("alias", ["/eventlist", "/el", "/events"])
    def test_event_list_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "event"
        assert meta.action == "list"

    @pytest.mark.parametrize("alias", ["/eventdelete", "/ed", "/edel", "/eventrm", "/cancel"])
    def test_event_delete_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "event"
        assert meta.action == "delete"

    @pytest.mark.parametrize("alias", ["/eu", "/eventupd", "/move"])
    def test_event_update_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "event"
        assert meta.action == "update"


class TestCommandRegistryHelp:
    @pytest.mark.parametrize("alias", ["/help", "/h", "/?"])
    def test_help_aliases(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert meta.type == "help"
        assert meta.action == "help"


class TestFlagConstants:
    def test_flag_tags(self):
        assert "-t" in FLAG_TAGS
        assert FLAG_TAGS["-t"] == "tags"

    def test_flag_priority(self):
        assert "-p" in FLAG_PRIORITY
        assert FLAG_PRIORITY["-p"] == "priority"

    def test_task_add_flags_composition(self):
        assert "-d" in TASK_ADD_FLAGS   # deadline
        assert "-p" in TASK_ADD_FLAGS   # priority
        assert "-t" in TASK_ADD_FLAGS   # tags

    def test_task_list_flags_composition(self):
        assert "--limit" in TASK_LIST_FLAGS
        assert "-s" in TASK_LIST_FLAGS  # status

    def test_task_update_flags_composition(self):
        assert "-s" in TASK_UPDATE_FLAGS  # status
        assert "-p" in TASK_UPDATE_FLAGS  # priority
        assert "-t" in TASK_UPDATE_FLAGS  # tags
        assert TASK_UPDATE_FLAGS["--repeat"] == "recurrence"  # e.g. turn a one-off into FREQ=YEARLY


class TestMcpReservedArgNames:
    def test_no_command_uses_action_as_arg_or_flag(self):
        # The MCP server reserves `action` for its action-selector param and refuses to
        # build any tool whose command declares it, which takes the whole server down.
        for cmd_type, actions in COMMAND_DEFINITIONS.items():
            for action_name, config in actions.items():
                names = set(config.get("arg_keys", [])) | set(config.get("flags", {}).values())
                assert "action" not in names, f"{cmd_type}.{action_name} declares reserved name 'action'"


class TestInterviewPrepCommandParsing:
    def test_storyadd_keeps_full_star_text_and_flags(self):
        from app.assistant.commands.resolver import _parse_tokens, _resolve_fragment

        tokens = _parse_tokens("/storyadd Outage at peak | Restore service | Rolled back fast | Back in 5 min --strength 4 -t oncall,ops")
        detail = _resolve_fragment(tokens[0], tokens[1:])

        assert detail is not None
        assert (detail.type, detail.command) == ("interview_story", "add")
        assert detail.args["text"] == "Outage at peak | Restore service | Rolled back fast | Back in 5 min"
        assert detail.args["strength"] == "4"
        assert detail.args["tags"] == "oncall,ops"

    def test_candidateadd_takes_whole_question_and_category_flag(self):
        from app.assistant.commands.resolver import _parse_tokens, _resolve_fragment

        tokens = _parse_tokens("/candidateadd How is on-call organised? --category Tech")
        detail = _resolve_fragment(tokens[0], tokens[1:])

        assert detail is not None
        assert detail.args == {"text": "How is on-call organised?", "category": "Tech"}


class TestCommandDescriptions:
    def test_descriptions_fit_telegram_hard_limit(self):
        too_long = [
            f"{cmd_type}.{action}"
            for cmd_type, actions in COMMAND_DEFINITIONS.items()
            for action, config in actions.items()
            if len(config.get("description", "")) > 256
        ]
        assert too_long == []

    def test_details_never_reach_registry_metadata(self):
        for meta in COMMAND_REGISTRY.values():
            assert "details" not in meta._fields


class TestSpendingTagsCommand:
    @pytest.mark.parametrize("alias", ["/spendingtags", "/stg", "/toptags", "/tagspend"])
    def test_aliases_map_to_finance_spending_tags(self, alias):
        meta = COMMAND_REGISTRY[alias]
        assert (meta.type, meta.action) == ("finance", "spending_tags")

    def test_takes_period_top_tags_and_currency(self):
        flags = COMMAND_REGISTRY["/spendingtags"].flags
        assert {flags["--period"], flags["--top"], flags["--tags"], flags["--tags-mode"], flags["--currency"]} == {
            "period", "top_n", "tags", "tags_mode", "currency",
        }


class TestContactCommands:
    @pytest.mark.parametrize(
        "alias, relationship", [("/friends", "friend"), ("/family", "family"), ("/relatives", "relative")]
    )
    def test_group_aliases_list_that_relationship(self, alias, relationship):
        meta = COMMAND_REGISTRY[alias]
        assert (meta.type, meta.action, meta.implicit_flags) == ("contact", "list", {"relationship": relationship})

    async def test_birthday_takes_a_multi_word_name(self):
        [detail] = await detect_commands("/birthday Ольга Example")
        assert (detail.command, detail.args) == ("birthday", {"query": "Ольга Example"})

    async def test_birthdays_takes_an_optional_period(self):
        [bare] = await detect_commands("/birthdays")
        [today] = await detect_commands("/birthdays today")
        assert (bare.args, today.args) == ({}, {"period": "today"})
