import pytest

from server.config import environment
from server.config.environment import (
    ZENITH_HOST,
    get_env,
)


def test_environment_explicit_values_defined():
    """All required environment keys are defined as direct constants."""
    expected_keys = [
        "ZENITH_HOST",
        "ZENITH_PORT",
        "ZENITH_HOME",
        "ZENITH_LOG_LEVEL",
        "ZENITH_MAX_CONTEXT_TOKENS",
        "ZENITH_SUMMARY_THRESHOLD",
        "ZENITH_CONTEXT_COMPACTION_THRESHOLD",
        "ZENITH_ASYNC_SUMMARY_ENABLED",
        "ZENITH_MAX_TOOL_OUTPUT",
        "ZENITH_BASH_TIMEOUT",
        "ZENITH_GIT_TIMEOUT",
        "ZENITH_WEBFETCH_TIMEOUT",
        "ZENITH_WEBFETCH_MAX_BYTES",
        "ZENITH_WEBSEARCH_TIMEOUT",
        "ZENITH_VALIDATION_TIMEOUT",
        "ZENITH_SUMMARIZER_TIMEOUT",
        "ZENITH_MAX_TOKENS",
        "ZENITH_TEMPERATURE",
        "ZENITH_WS_MAX_RECONNECT",
        "ZENITH_WS_RECONNECT_DELAY",
        "ZENITH_WS_RPC_TIMEOUT",
        "ZENITH_GIT_CACHE_TTL",
        "ZENITH_EXPLORE_DELEGATION",
        "ZENITH_EXPLORE_TOKEN_BUDGET",
        "ZENITH_ENRICH_TIMEOUT",
        "ZENITH_SALVAGE_TIMEOUT",
        "ZENITH_MIN_REQUEST_INTERVAL",
    ]
    for key in expected_keys:
        assert hasattr(environment, key), f"Constant '{key}' missing from environment module"


def test_get_env_picks_explicit_config():
    val = get_env("ZENITH_HOST")
    assert val == str(ZENITH_HOST)


def test_missing_key_raises_key_error():
    with pytest.raises(KeyError, match="not defined in environment configuration"):
        get_env("NONEXISTENT_ZENITH_CONFIG_KEY")


def test_process_env_override(monkeypatch):
    monkeypatch.setenv("ZENITH_PORT", "9999")
    assert get_env("ZENITH_PORT") == "9999"

