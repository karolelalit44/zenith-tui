from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from server.api.schemas import (
    CONFIGURED,
    UNCONFIGURED,
    VALIDATED,
    ProviderModelInfo,
    ValidationError,
    ValidationResult,
    ValidationStep,
    ValidationStepStatus,
)
from server.config.constants import (
    DEFAULT_CONTEXT_WINDOW,
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_LLM_TEMPERATURE,
    default_max_tokens_for_context,
    is_http_url,
)
from server.config.environment import ZENITH_VALIDATION_TIMEOUT
from server.providers.llm_provider import LLMProvider, _extract_clean_message
from server.storage import StorageHome, load_catalog, resolve_home
from server.storage.provider_config import (
    read_providers as read_stored_providers,
)
from server.storage.provider_config import (
    save_provider_config,
    upsert_provider_models,
)

logger = logging.getLogger(__name__)
_validated_providers: set[str] = set()


def get_validation_status(provider_id: str, is_configured: bool) -> str:
    if not is_configured:
        return UNCONFIGURED
    return VALIDATED if provider_id in _validated_providers else CONFIGURED


STEP_LABELS: dict[str, str] = {
    "config": "Configuration",
    "base_url": "Base URL",
    "api_key": "API Key",
    "connection": "Connection",
    "auth": "Authentication",
    "models": "Model Catalog",
    "smoke_test": "Smoke Test",
    "save": "Save",
}
_AUTH_REJECTION_HINTS = (
    "authentication",
    "unauthorized",
    "invalid api key",
    "api key invalid",
    "api_key_invalid",
    "401",
    "403",
)


def _is_auth_rejection(exc: Exception) -> bool:
    if exc.__class__.__name__.endswith("AuthenticationError"):
        return True
    msg = (_extract_clean_message(exc) or "").lower()
    return any(hint in msg for hint in _AUTH_REJECTION_HINTS)


def _step_event(key: str, status: ValidationStepStatus, message: str = "") -> dict:
    return {
        "type": "step",
        "key": key,
        "label": STEP_LABELS.get(key, key),
        "status": status.value,
        "message": message,
    }


def _result_event(
    valid: bool,
    provider: str,
    steps: list[ValidationStep],
    models: list[ProviderModelInfo],
    error: ValidationError | None,
) -> dict:
    payload = ValidationResult(
        valid=valid, provider=provider, steps=steps, models=models, error=error
    )
    return {"type": "result", **payload.model_dump()}


def _map_models(raw: Any) -> list[ProviderModelInfo]:
    if not isinstance(raw, dict):
        return []
    data = raw.get("data", [])
    if not isinstance(data, list):
        return []
    out: list[ProviderModelInfo] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        out.append(
            ProviderModelInfo(
                id=mid,
                name=str(item.get("name") or mid),
                context_window=int(
                    item.get("context_window")
                    or item.get("context_length")
                    or (
                        item.get("meta", {}).get("n_ctx")
                        if isinstance(item.get("meta"), dict)
                        else None
                    )
                    or DEFAULT_CONTEXT_WINDOW
                ),
                description=str(item.get("description") or ""),
                is_default=bool(item.get("is_default", False)),
                status=str(item.get("status") or "active"),
            )
        )
    return out


def _resolve_config(
    provider_id: str, api_key: str, base_url: str, model: str, home: StorageHome
) -> tuple[dict, dict]:
    catalog = load_catalog(home)
    entry = catalog.get("providers", {}).get(provider_id) or {}
    stored = read_stored_providers(home).get(provider_id) or {}
    resolved_key = (api_key or "").strip() or (stored.get("api_key") or "")
    catalog_base = (entry.get("base_url") or "").strip()
    if entry.get("base_url_style") != "user" and catalog_base:
        resolved_base = (base_url or "").strip() or catalog_base
    else:
        resolved_base = (base_url or "").strip() or (stored.get("base_url") or "") or catalog_base
    resolved_model = (
        (model or "").strip() or (stored.get("model") or "") or (entry.get("default_model") or "")
    )
    max_tokens = stored.get("max_tokens")
    temperature = stored.get("temperature")
    if max_tokens is None or temperature is None:
        models = entry.get("models", [])
        for m in models:
            if m.get("id") == resolved_model:
                ctx = m.get("context_window", DEFAULT_CONTEXT_WINDOW)
                if max_tokens is None:
                    max_tokens = m.get("max_output_tokens", default_max_tokens_for_context(ctx))
                if temperature is None:
                    temperature = m.get("default_temperature", DEFAULT_LLM_TEMPERATURE)
                break
    if max_tokens is None:
        max_tokens = DEFAULT_LLM_MAX_TOKENS
    if temperature is None:
        temperature = DEFAULT_LLM_TEMPERATURE
    config = {
        "api_key": resolved_key,
        "base_url": resolved_base,
        "model": resolved_model,
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
        "adapter": entry.get("adapter", "openai_compat"),
        "litellm_prefix": entry.get("litellm_prefix", ""),
        "requires_api_key": bool(entry.get("requires_api_key", True)),
        "api_key_prefix": entry.get("api_key_prefix"),
    }
    return (entry, config)


def _base_url_endpoint(base_url: str) -> str:
    return base_url.rstrip("/") + "/models"


async def validate_provider(
    provider_id: str,
    api_key: str = "",
    base_url: str = "",
    model: str = "",
    home: StorageHome | None = None,
    workspace_root: str = ".",
) -> AsyncIterator[dict]:
    home = home or StorageHome(resolve_home())
    steps = {key: ValidationStep(key=key, label=label) for key, label in STEP_LABELS.items()}
    models: list[ProviderModelInfo] = []

    def _emit(key: str, status: ValidationStepStatus, message: str = "") -> dict:
        steps[key] = ValidationStep(key=key, label=STEP_LABELS[key], status=status, message=message)
        return _step_event(key, status, message)

    def _fail(key: str, code: str, message: str) -> tuple[dict, dict]:
        return (
            _emit(key, ValidationStepStatus.FAILED, message),
            _result_event(
                False,
                provider_id,
                [steps[k] for k in STEP_LABELS],
                models,
                ValidationError(code=code, message=message),
            ),
        )

    try:
        entry, cfg = _resolve_config(provider_id, api_key, base_url, model, home)
    except Exception as e:
        logger.warning("validate '%s': config resolution failed: %s", provider_id, e)
        for ev in _fail("config", "CONFIG", str(e)):
            yield ev
        return
    if not entry:
        for ev in _fail("config", "UNKNOWN_PROVIDER", f"Unknown provider '{provider_id}'."):
            yield ev
        return
    yield _emit("config", ValidationStepStatus.SUCCESS, f"Using {entry.get('name', provider_id)}")

    yield _emit("base_url", ValidationStepStatus.RUNNING)
    base_url = cfg["base_url"]
    if not base_url:
        for ev in _fail("base_url", "MISSING_BASE_URL", "Base URL is required."):
            yield ev
        return
    if not is_http_url(base_url):
        for ev in _fail(
            "base_url", "INVALID_BASE_URL", f"Base URL '{base_url}' must start with http:// or https://"
        ):
            yield ev
        return
    yield _emit("base_url", ValidationStepStatus.SUCCESS, base_url)

    yield _emit("api_key", ValidationStepStatus.RUNNING)
    api_key = cfg["api_key"]
    if cfg["requires_api_key"] and not api_key.strip():
        for ev in _fail("api_key", "MISSING_API_KEY", "API key is required."):
            yield ev
        return
    prefix = cfg.get("api_key_prefix")
    key_note = "Optional (no key required)" if not cfg["requires_api_key"] else "Provided"
    if prefix and api_key.strip() and not api_key.strip().startswith(prefix):
        key_note = f"Key does not start with '{prefix}…' — the auth step will verify it"
    yield _emit("api_key", ValidationStepStatus.SUCCESS, key_note)

    timeout = ZENITH_VALIDATION_TIMEOUT
    endpoint = _base_url_endpoint(base_url)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key.strip() else {}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(endpoint, headers=headers)
    except httpx.TimeoutException:
        for ev in _fail("connection", "CONNECTION_TIMEOUT", f"Connection timed out after {timeout}s."):
            yield ev
        return
    except httpx.HTTPError as exc:
        for ev in _fail(
            "connection", "CONNECTION_FAILED", f"Could not reach {endpoint}: {_extract_clean_message(exc)}"
        ):
            yield ev
        return
    yield _emit("connection", ValidationStepStatus.SUCCESS, endpoint)

    if resp.status_code in (401, 403):
        for ev in _fail("auth", "AUTH_FAILED", "Authentication failed — the API key was rejected."):
            yield ev
        return
    yield _emit("auth", ValidationStepStatus.SUCCESS, f"Authenticated (HTTP {resp.status_code})")

    yield _emit("models", ValidationStepStatus.RUNNING)
    if resp.status_code == 200:
        try:
            models = _map_models(resp.json())
        except Exception as e:
            logger.debug("validate '%s': model catalog parse failed: %s", provider_id, e)
            models = []
        for m in models:
            yield {"type": "model", "model": m.model_dump()}
    yield _emit(
        "models",
        ValidationStepStatus.SUCCESS,
        f"Discovered {len(models)} model(s)" if models else "No models returned — use manual entry",
    )

    yield _emit("smoke_test", ValidationStepStatus.RUNNING)
    smoke_model = cfg["model"]
    smoke_error = ""
    is_auth_error = False
    if smoke_model:
        try:
            import litellm

            litellm.drop_params = True
            temp_provider = LLMProvider(
                name=provider_id,
                api_key=api_key,
                base_url=base_url,
                model=smoke_model,
                max_tokens=min(16, cfg.get("max_tokens") or 16),
                temperature=0.0,
                enable_thinking=False,
            )
            await asyncio.wait_for(
                temp_provider.complete([{"role": "user", "content": "Say OK"}]), timeout=timeout
            )
        except ImportError:
            logger.warning("litellm not available — smoke test skipped")
        except TimeoutError:
            smoke_error = f"Smoke test timed out after {timeout}s"
        except Exception as exc:
            is_auth_error = _is_auth_rejection(exc)
            smoke_error = _extract_clean_message(exc)
    else:
        smoke_error = "No model selected for smoke test"
    if smoke_error:
        step_key = "auth" if is_auth_error else "smoke_test"
        err_code = "AUTH_FAILED" if is_auth_error else "SMOKE_TEST_FAILED"
        for ev in _fail(step_key, err_code, smoke_error):
            yield ev
        return
    yield _emit("smoke_test", ValidationStepStatus.SUCCESS, "Completed 'Say OK' round-trip")

    yield _emit("save", ValidationStepStatus.RUNNING)
    try:
        stored = read_stored_providers(home).get(provider_id) or {}
        save_provider_config(
            home,
            provider=provider_id,
            api_key=api_key,
            model=stored.get("model") or smoke_model,
            base_url=base_url or "",
            max_tokens=cfg["max_tokens"],
            temperature=cfg["temperature"],
            set_active=False,
        )
        if entry.get("custom_flow") and models:
            upsert_provider_models(home, provider_id, models=[m.model_dump() for m in models])
    except Exception as e:
        logger.warning("validate '%s': save failed: %s", provider_id, e)
        for ev in _fail("save", "SAVE_FAILED", f"Failed to save configuration: {e}"):
            yield ev
        return
    _validated_providers.add(provider_id)
    yield _emit("save", ValidationStepStatus.SUCCESS, "Configuration saved")
    yield _result_event(True, provider_id, [steps[k] for k in STEP_LABELS], models, None)


async def validate_provider_collect(
    provider_id: str,
    api_key: str = "",
    base_url: str = "",
    model: str = "",
    home: StorageHome | None = None,
    workspace_root: str = ".",
) -> ValidationResult:
    result: ValidationResult | None = None
    async for event in validate_provider(
        provider_id, api_key, base_url, model, home, workspace_root
    ):
        if event.get("type") == "result":
            result = ValidationResult(**{k: v for k, v in event.items() if k != "type"})
    if result is None:
        result = ValidationResult(
            valid=False,
            provider=provider_id,
            error=ValidationError(code="UNKNOWN", message="No result"),
        )
    return result
