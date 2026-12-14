import importlib.util
from pathlib import Path
from unittest.mock import MagicMock


def _ops(monkeypatch, direction: str) -> MagicMock:
    path = Path(__file__).parents[1] / "alembic" / "versions" / "109_memory_topic.py"
    spec = importlib.util.spec_from_file_location("migration_109", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    op = MagicMock()
    monkeypatch.setattr(module, "op", op)
    getattr(module, direction)()
    return op


class TestMigration109:
    def test_upgrade_adds_an_indexed_nullable_topic(self, monkeypatch):
        op = _ops(monkeypatch, "upgrade")
        table, column = op.add_column.call_args.args
        assert (table, column.name, column.type.length, column.nullable) == ("memories", "topic", 50, True)
        op.create_index.assert_called_once_with("ix_core_memories_topic", "memories", ["topic"], schema="core")

    def test_downgrade_drops_the_index_then_the_column(self, monkeypatch):
        op = _ops(monkeypatch, "downgrade")
        assert [call[0] for call in op.method_calls] == ["drop_index", "drop_column"]
