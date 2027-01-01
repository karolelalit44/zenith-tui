from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from server.config.constants import (
    DEFAULT_CONTEXT_WINDOW,
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_LLM_TEMPERATURE,
    default_max_tokens_for_context,
)
from server.providers.runtime_context import get_runtime_context_window
from server.providers.validation import get_validation_status, validate_provider
from server.storage import StorageHome, load_catalog, resolve_home
from server.storage.provider_config import (
    read_provider_config_full,
    read_providers,
    save_provider_config,
    upsert_provider_models,
)

from .schemas import (
    UNCONFIGURED,
    ProviderCatalogItem,
    ProviderInfo,
    ProviderListResponse,
    ProviderModelInfo,
    ProviderModelListResponse,
    ProviderModelRequest,
    ProviderValidationRequest,
)

logger = logging.getLogger(__name__)


def _make_model_info(m: dict[str, Any]) -> ProviderModelInfo:
    mid = str(m.get("id") or "")
    return ProviderModelInfo(
        id=mid,
        name=m.get("name") or mid,
        context_window=m.get("context_window") or DEFAULT_CONTEXT_WINDOW,
        max_output_tokens=m.get("max_output_tokens"),
        description=m.get("description") or "",
        is_default=bool(m.get("is_default")),
        model_capabilities=m.get("model_capabilities") or {},
        pricing=m.get("pricing") or {},
    )


def _is_provider_configured(p: dict[str, Any], cat: dict[str, Any], has_key: bool) -> bool:
    if bool(cat.get("requires_api_key", True)):
        return has_key
    if not str(p.get("model") or "").strip():
        return False
    if bool(cat.get("custom_flow", False)):
        return bool(str(p.get("base_url") or cat.get("base_url") or "").strip())
    return True


def build_provider_info(
    pid: str, p: dict[str, Any], catalog: dict, active_provider: str
) -> ProviderInfo:
    cat = catalog.get("providers", {}).get(pid) or {}
    has_key = bool(p.get("has_api_key"))
    status = get_validation_status(pid, _is_provider_configured(p, cat, has_key))
    options: dict[str, Any] = {
        k: v
        for k, v in cat.items()
        if k != "_catalog_version" and (not isinstance(v, (dict, list)))
    }
    models: dict[str, ProviderModelInfo] = {}
    cat_models = cat.get("models", [])
    curated = bool(cat_models) and (not bool(cat.get("custom_flow", False)))
    if not curated:
        for m in p.get("models", []):
            try:
                if m.get("id"):
                    models[m["id"]] = _make_model_info(m)
            except Exception:
                continue
    for m in cat_models:
        mid = m.get("id")
        if not mid or mid in models:
            continue
        models[mid] = _make_model_info(m)
    if pid in {"local_llm", "openai_compatible"}:
        base_url = str(p.get("base_url") or cat.get("base_url") or "")
        active_model = str(p.get("model") or "")
        runtime_context = get_runtime_context_window(base_url, active_model)
        if runtime_context is not None:
            for model_id, model_info in models.items():
                if not active_model or model_id == active_model:
                    model_info.context_window = runtime_context
    return ProviderInfo(
        id=pid,
        name=cat.get("name") or p.get("name") or pid,
        description=cat.get("description") or p.get("description") or "",
        adapter=cat.get("adapter") or p.get("adapter") or "openai_compat",
        swatch=cat.get("swatch") or p.get("swatch") or [],
        capabilities=cat.get("capabilities") or {},
        api_key_prefix=cat.get("api_key_prefix") or p.get("api_key_prefix"),
        requires_api_key=bool(cat.get("requires_api_key", True)),
        config_fields=cat.get("config_fields") or [],
        options=options,
        has_api_key=has_key,
        api_key_masked=p.get("api_key_masked") or "",
        validation_status=status,
        last_validation_error="",
        is_active=pid == active_provider or bool(p.get("is_active")),
        model=p.get("model") or "",
        models=models,
        is_popular=bool(cat.get("is_popular", False)),
        base_url_style=cat.get("base_url_style") or "",
        supports_prompt_caching=bool(cat.get("supports_prompt_caching", False)),
        supports_thinking_headers=bool(cat.get("supports_thinking_headers", False)),
        custom_flow=bool(cat.get("custom_flow", False)),
        env_keys=cat.get("env_keys") or [],
    )


def _default_home() -> StorageHome:
    return StorageHome(resolve_home())


def get_provider_list(home: StorageHome | None = None) -> ProviderListResponse:
    home = home or _default_home()
    catalog = load_catalog(home)
    max_context_tokens = 0
    try:
        from server.config.loader import load_config

        max_context_tokens = int(load_config().max_context_tokens)
    except Exception:
        pass
    active: str = ""
    providers_dict: dict[str, dict[str, Any]] = {}
    try:
        active, providers_dict = read_provider_config_full(home)
    except Exception as e:
        logger.warning("get_provider_list: read failed: %s", e)
    ids = list(dict.fromkeys([*catalog.get("providers", {}).keys(), *providers_dict.keys()]))
    infos = [build_provider_info(pid, providers_dict.get(pid, {}), catalog, active or "") for pid in ids]
    connected = [info.id for info in infos if info.validation_status != UNCONFIGURED]
    return ProviderListResponse(
        all=infos, active=active or "", connected=connected, max_context_tokens=max_context_tokens
    )


def get_provider_catalog(home: StorageHome | None = None) -> list[ProviderCatalogItem]:
    home = home or _default_home()
    providers = load_catalog(home).get("providers", {})
    return [
        ProviderCatalogItem(
            id=pid,
            name=entry.get("name") or pid,
            type="custom" if entry.get("custom_flow") else "default",
            base_url=entry.get("base_url") or "",
        )
        for pid, entry in providers.items()
    ]


def get_provider_models(
    provider_id: str,
    offset: int = 0,
    limit: int = 50,
    home: StorageHome | None = None,
) -> ProviderModelListResponse:
    home = home or _default_home()
    catalog = load_catalog(home)
    active = ""
    providers_dict: dict[str, Any] = {}
    try:
        active, providers_dict = read_provider_config_full(home)
    except Exception as e:
        logger.warning("get_provider_models: read failed: %s", e)
    p = providers_dict.get(provider_id, {})
    info = build_provider_info(provider_id, p, catalog, active)
    all_models = list(info.models.values())
    total = len(all_models)
    safe_offset = max(0, offset)
    safe_limit = max(0, limit)
    page = all_models[safe_offset : safe_offset + safe_limit] if safe_limit else []
    return ProviderModelListResponse(models=page, total=total, offset=safe_offset, limit=safe_limit)


def set_provider_model(
    provider_id: str, request: ProviderModelRequest, home: StorageHome | None = None
) -> ProviderInfo:
    home = home or _default_home()
    model = request.model.strip()
    if not model:
        raise ValueError("Model is required.")
    existing = read_providers(home).get(provider_id, {})
    runtime_context = (
        get_runtime_context_window(existing.get("base_url", ""), model)
        if provider_id in {"local_llm", "openai_compatible"}
        else None
    )
    context_window = runtime_context or int(
        existing.get("max_tokens", DEFAULT_LLM_MAX_TOKENS)
    )
    max_tokens = (
        default_max_tokens_for_context(context_window)
        if runtime_context is not None
        else int(existing.get("max_tokens", DEFAULT_LLM_MAX_TOKENS))
    )
    save_provider_config(
        home,
        provider=provider_id,
        api_key=existing.get("api_key", ""),
        model=model,
        base_url=existing.get("base_url", ""),
        max_tokens=max_tokens,
        temperature=existing.get("temperature", DEFAULT_LLM_TEMPERATURE),
        set_active=True,
    )
    upsert_provider_models(
        home,
        provider_id,
        models=[
            {
                "id": model,
                "name": model,
                "context_window": runtime_context or DEFAULT_CONTEXT_WINDOW,
                "description": "",
                "is_default": False,
            }
        ],
    )
    catalog = load_catalog(home)
    active, providers_dict = read_provider_config_full(home)
    p = providers_dict.get(provider_id, {})
    return build_provider_info(provider_id, p, catalog, active)


async def ndjson_validate_stream(
    provider_id: str,
    request: ProviderValidationRequest | None,
    home: StorageHome | None = None,
    on_success=None,
) -> AsyncIterator[str]:
    home = home or _default_home()
    req = request or ProviderValidationRequest()
    valid = False
    async for event in validate_provider(
        provider_id=provider_id,
        api_key=req.api_key,
        base_url=req.base_url,
        model=req.model,
        home=home,
    ):
        yield (json.dumps(event) + "\n")
        if event.get("type") == "result":
            valid = bool(event.get("valid"))
    if valid and on_success is not None:
        on_success(provider_id)
