"""Environment configuration and typed process-env accessors."""

from __future__ import annotations

import os
from pathlib import Path


def _default_home() -> str:
    return str(Path.home() / ".zenith")


ZENITH_HOST: str = os.environ.get("ZENITH_HOST") or "127.0.0.1"
ZENITH_PORT: int = int(os.environ.get("ZENITH_PORT") or 8765)
ZENITH_HOME: str = os.environ.get("ZENITH_HOME") or _default_home()
ZENITH_LOG_LEVEL: str = os.environ.get("ZENITH_LOG_LEVEL") or "info"
ZENITH_MAX_CONTEXT_TOKENS: int = int(os.environ.get("ZENITH_MAX_CONTEXT_TOKENS") or 128000)
ZENITH_SUMMARY_THRESHOLD: float = float(os.environ.get("ZENITH_SUMMARY_THRESHOLD") or 0.8)
ZENITH_CONTEXT_COMPACTION_THRESHOLD: float = float(
    os.environ.get("ZENITH_CONTEXT_COMPACTION_THRESHOLD") or 0.7
)
ZENITH_ASYNC_SUMMARY_ENABLED: bool = (
    os.environ.get("ZENITH_ASYNC_SUMMARY_ENABLED", "false").strip().lower()
    in {"1", "true", "yes", "on"}
)
ZENITH_MAX_TOOL_OUTPUT: int = int(os.environ.get("ZENITH_MAX_TOOL_OUTPUT") or 10000)
ZENITH_BASH_TIMEOUT: int = int(os.environ.get("ZENITH_BASH_TIMEOUT") or 300)
ZENITH_GIT_TIMEOUT: int = int(os.environ.get("ZENITH_GIT_TIMEOUT") or 300)
ZENITH_WEBFETCH_TIMEOUT: int = int(os.environ.get("ZENITH_WEBFETCH_TIMEOUT") or 300)
ZENITH_WEBFETCH_MAX_BYTES: int = int(os.environ.get("ZENITH_WEBFETCH_MAX_BYTES") or 50000)
ZENITH_WEBDOWNLOAD_MAX_BYTES: int = int(
    os.environ.get("ZENITH_WEBDOWNLOAD_MAX_BYTES") or 100 * 1024 * 1024
)
ZENITH_WEBSEARCH_TIMEOUT: int = int(os.environ.get("ZENITH_WEBSEARCH_TIMEOUT") or 300)
ZENITH_VALIDATION_TIMEOUT: int = int(os.environ.get("ZENITH_VALIDATION_TIMEOUT") or 300)
ZENITH_SUMMARIZER_TIMEOUT: float = float(os.environ.get("ZENITH_SUMMARIZER_TIMEOUT") or 300.0)
ZENITH_MAX_TOKENS: int = int(os.environ.get("ZENITH_MAX_TOKENS") or 8192)
ZENITH_TEMPERATURE: float = float(os.environ.get("ZENITH_TEMPERATURE") or 0.7)
ZENITH_STREAM_TIMEOUT: float = float(os.environ.get("ZENITH_STREAM_TIMEOUT") or 180.0)
ZENITH_STREAM_TTFT_TIMEOUT: float = float(os.environ.get("ZENITH_STREAM_TTFT_TIMEOUT") or 120.0)
ZENITH_WS_MAX_RECONNECT: int = int(os.environ.get("ZENITH_WS_MAX_RECONNECT") or 5)
ZENITH_WS_RECONNECT_DELAY: int = int(os.environ.get("ZENITH_WS_RECONNECT_DELAY") or 1000)
ZENITH_WS_RPC_TIMEOUT: int = int(os.environ.get("ZENITH_WS_RPC_TIMEOUT") or 60000)
ZENITH_GIT_CACHE_TTL: int = int(os.environ.get("ZENITH_GIT_CACHE_TTL") or 30000)
ZENITH_EXPLORE_DELEGATION: str = os.environ.get("ZENITH_EXPLORE_DELEGATION") or "tool"
ZENITH_EXPLORE_TOKEN_BUDGET: int = int(os.environ.get("ZENITH_EXPLORE_TOKEN_BUDGET") or 120000)
ZENITH_ENRICH_TIMEOUT: float = float(os.environ.get("ZENITH_ENRICH_TIMEOUT") or 20.0)
ZENITH_SALVAGE_TIMEOUT: float = float(os.environ.get("ZENITH_SALVAGE_TIMEOUT") or 60.0)
ZENITH_MIN_REQUEST_INTERVAL: float = float(os.environ.get("ZENITH_MIN_REQUEST_INTERVAL") or 0.0)

for _k, _v in list(globals().items()):
    if _k.startswith("ZENITH_"):
        os.environ.setdefault(
            _k, ("true" if _v else "false") if isinstance(_v, bool) else str(_v)
        )


def get_env(key: str) -> str:
    raw = os.environ.get(key)
    if raw is not None and raw.strip() != "":
        return raw.strip()
    val = globals().get(key)
    if val is not None:
        return str(val)
    raise KeyError(f"Environment variable '{key}' is not defined in environment configuration.")


