from unittest.mock import patch

import pytest

from app.integrations.google.genai_client import new_genai_client

_PROVIDERS = [
    "audio_analysis_provider",
    "conversation_provider",
    "llm_provider",
    "transcription_provider",
    "tts_provider",
]


def test_client_uses_the_v1beta_api_because_v1_rejects_system_instructions():
    with patch("app.integrations.google.genai_client.genai.Client") as client:
        new_genai_client("key")

    kwargs = client.call_args.kwargs
    assert kwargs["api_key"] == "key"
    assert kwargs["http_options"].api_version == "v1beta"


@pytest.mark.parametrize("module", _PROVIDERS)
def test_every_provider_builds_its_client_through_the_helper(module):
    import importlib
    import inspect

    source = inspect.getsource(importlib.import_module(f"app.integrations.google.{module}"))
    assert "genai.Client(" not in source
    assert "new_genai_client(" in source
