from __future__ import annotations

import time
from threading import Lock
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

_cache: dict[tuple[str, str], tuple[float, int]] = {}
_cache_lock = Lock()
_cache_ttl_seconds = 30.0
_timeout_seconds = 0.75


def _origin(base_url: str) -> str:
    parts = urlsplit(base_url)
    path = parts.path.rstrip("/")
    path = path.removesuffix("/v1")
    path = path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc, path, "", "")).rstrip("/")


def _models_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    path = parts.path.rstrip("/")
    if path.endswith("/v1"):
        models_path = path + "/models"
    elif path:
        models_path = path.rstrip("/") + "/v1/models"
    else:
        models_path = "/v1/models"
    return urlunsplit((parts.scheme, parts.netloc, models_path, "", ""))


def _positive_context(value: Any) -> int | None:
    try:
        context = int(value or 0)
    except (TypeError, ValueError):
        return None
    return context if context > 0 else None


def _extract_props_context(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    for candidate in (
        payload.get("n_ctx"),
        payload.get("context_window"),
        payload.get("context_length"),
    ):
        context = _positive_context(candidate)
        if context is not None:
            return context
    default_settings = payload.get("default_generation_settings")
    if isinstance(default_settings, dict):
        context = _positive_context(default_settings.get("n_ctx"))
        if context is not None:
            return context
        params = default_settings.get("params")
        if isinstance(params, dict):
            context = _positive_context(params.get("n_ctx"))
            if context is not None:
                return context
    model = payload.get("model")
    if isinstance(model, dict):
        for key in ("n_ctx", "context_window", "context_length"):
            context = _positive_context(model.get(key))
            if context is not None:
                return context
    return None


def _extract_models_context(payload: Any, model: str) -> int | None:
    if not isinstance(payload, dict):
        return None
    rows = payload.get("data")
    if not isinstance(rows, list):
        rows = payload.get("models")
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_id = str(row.get("id") or row.get("name") or row.get("model") or "")
        aliases = row.get("aliases")
        matches = row_id == model
        if isinstance(aliases, list):
            matches = matches or model in {
                str(alias) for alias in aliases if isinstance(alias, str)
            }
        if not matches:
            continue
        meta = row.get("meta")
        if isinstance(meta, dict):
            for key in ("n_ctx", "context_window", "context_length"):
                context = _positive_context(meta.get(key))
                if context is not None:
                    return context
        for key in ("context_window", "context_length", "n_ctx"):
            context = _positive_context(row.get(key))
            if context is not None:
                return context
    return None


def get_runtime_context_window(base_url: str | None, model: str | None) -> int | None:
    if not base_url or not model:
        return None
    base_url = base_url.strip().rstrip("/")
    model = model.strip()
    if not base_url or not model:
        return None
    key = (base_url, model)
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]

    context: int | None = None
    origin = _origin(base_url)
    if origin:
        try:
            response = httpx.get(origin + "/props", timeout=_timeout_seconds)
            if response.status_code == 200:
                context = _extract_props_context(response.json())
        except (httpx.HTTPError, ValueError):
            context = None

    if context is None:
        try:
            response = httpx.get(_models_url(base_url), timeout=_timeout_seconds)
            if response.status_code == 200:
                context = _extract_models_context(response.json(), model)
        except (httpx.HTTPError, ValueError):
            context = None

    if context is not None:
        with _cache_lock:
            _cache[key] = (now + _cache_ttl_seconds, context)
    return context

