import importlib
from unittest.mock import patch

from app.db import session


def test_engine_turns_postgres_jit_off():
    """JIT compilation cost about 1s per spend query, far more than running it."""
    original = dict(vars(session))
    try:
        with patch("sqlalchemy.ext.asyncio.create_async_engine") as create:
            importlib.reload(session)
        assert create.call_args.kwargs["connect_args"] == {"server_settings": {"jit": "off"}}
    finally:
        # Other modules hold the original engine and get_session: put them back.
        vars(session).update(original)
