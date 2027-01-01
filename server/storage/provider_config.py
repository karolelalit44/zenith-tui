"""File-backed provider configuration split across `zenith_catalog.json` (no secrets)
and `user_profile.json` (API keys, per-provider settings, active provider).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from server.config.constants import DEFAULT_LLM_MAX_TOKENS, DEFAULT_LLM_TEMPERATURE

from .catalog_store import load_catalog, read_model_entries, upsert_model
from .paths import StorageHome
from .profile_store import (
    PROFILE_LOCK,
    get_api_key,
    load_profile,
    mask_api_key,
    save_profile,
)

logger = logging.getLogger(__name__)


def read_active_provider(home: StorageHome) -> str | None:
    value = load_profile(home).get("activeProviderId", "")
    return value or None


def _settings_for(profile: dict, pid: str) -> dict:
    raw = (profile.get("providerSettings") or {}).get(pid)
    return raw if isinstance(raw, dict) else {}


def read_providers(home: StorageHome) -> dict[str, dict[str, Any]]:
    """Internal shape including raw API keys (never exposed over HTTP)."""
    profile = load_profile(home)
    active = profile.get("activeProviderId", "")
    pids = set((profile.get("apiKeys") or {}).keys()) | set(
        (profile.get("providerSettings") or {}).keys()
    )
    return {
        pid: {
            "api_key": get_api_key(profile, pid),
            "model": str((cfg := _settings_for(profile, pid)).get("model") or ""),
            "base_url": str(cfg.get("baseUrl") or ""),
            "max_tokens": int(cfg.get("maxTokens", DEFAULT_LLM_MAX_TOKENS)),
            "temperature": float(cfg.get("temperature", DEFAULT_LLM_TEMPERATURE)),
            "is_active": pid == active,
        }
        for pid in sorted(pids)
    }


def read_provider_config_full(
    home: StorageHome,
) -> tuple[str, dict[str, dict[str, Any]]]:
    """Masked, HTTP-safe view merged with catalog metadata."""
    profile = load_profile(home)
    active = profile.get("activeProviderId", "")
    catalog = load_catalog(home)
    models_by_provider = {
        pid: {m["id"]: m for m in pdata.get("models", [])}
        for pid, pdata in catalog.get("providers", {}).items()
    }
    stored_models: dict[str, list[dict]] = {}
    for entry in read_model_entries(home).values():
        stored_models.setdefault(str(entry.get("providerId")), []).append(
            {
                "id": str(entry.get("id", "")),
                "name": str(entry.get("name", "")),
                "context_window": int(entry.get("contextWindow", 128000)),
                "description": str(entry.get("description", "")),
                "is_default": bool(entry.get("isDefault", False)),
            }
        )

    result: dict[str, dict[str, Any]] = {}
    pids = (
        set((profile.get("apiKeys") or {}).keys())
        | set((profile.get("providerSettings") or {}).keys())
        | set(catalog.get("providers", {}).keys())
    )
    for pid in sorted(pids):
        cat_entry = catalog.get("providers", {}).get(pid, {})
        cfg = _settings_for(profile, pid)
        key = get_api_key(profile, pid)
        masked = mask_api_key(key)
        enriched = [
            {
                **m,
                "model_capabilities": models_by_provider.get(pid, {})
                .get(m["id"], {})
                .get("model_capabilities"),
            }
            for m in stored_models.get(pid, [])
        ]
        result[pid] = {
            "id": pid,
            "name": cat_entry.get("name") or pid.title(),
            "description": cat_entry.get("description", ""),
            "api_key": masked,
            "has_api_key": bool(key.strip()),
            "api_key_masked": masked,
            "model": str(cfg.get("model") or ""),
            "base_url": str(cfg.get("baseUrl") or cat_entry.get("base_url") or ""),
            "max_tokens": int(cfg.get("maxTokens", DEFAULT_LLM_MAX_TOKENS)),
            "temperature": float(cfg.get("temperature", DEFAULT_LLM_TEMPERATURE)),
            "is_active": pid == active,
            "adapter": cat_entry.get("adapter", "openai_compat"),
            "api_key_prefix": cat_entry.get("api_key_prefix"),
            "updated_at": cfg.get("updatedAt"),
            "models": enriched,
            "swatch": cat_entry.get("swatch", []),
        }
    return (active, result)


def save_provider_config(
    home: StorageHome,
    provider: str,
    api_key: str = "",
    model: str = "",
    base_url: str = "",
    max_tokens: int = DEFAULT_LLM_MAX_TOKENS,
    temperature: float = DEFAULT_LLM_TEMPERATURE,
    set_active: bool = True,
) -> None:
    # Serialize whole-document profile writes across event-loop and threadpool callers.
    with PROFILE_LOCK:
        profile = load_profile(home)
        existing_cfg = _settings_for(profile, provider)
        new_key = api_key.strip() or get_api_key(profile, provider)
        keys = profile.setdefault("apiKeys", {})
        if new_key:
            keys[provider] = new_key
        else:
            keys.pop(provider, None)

        settings = profile.setdefault("providerSettings", {})
        settings[provider] = {
            **existing_cfg,
            "model": model.strip() or str(existing_cfg.get("model") or ""),
            "baseUrl": (base_url or "").strip() or str(existing_cfg.get("baseUrl") or ""),
            "maxTokens": int(max_tokens),
            "temperature": float(temperature),
            "updatedAt": datetime.now().isoformat(),
        }
        if set_active:
            profile["activeProviderId"] = provider
        save_profile(home, profile)
    logger.info("Saved provider config '%s' (active=%s)", provider, set_active)


def upsert_provider_models(home: StorageHome, provider: str, models: list[dict]) -> None:
    for m in models or []:
        mid = str(m.get("id") or "").strip()
        if not mid:
            continue
        entry = {
            "providerId": provider,
            "id": mid,
            "name": str(m.get("name") or mid),
            "description": str(m.get("description") or ""),
            "contextWindow": int(m.get("context_window") or 128000),
            "isDefault": bool(m.get("is_default", False)),
            "source": "user",
        }
        try:
            upsert_model(home, entry)
        except Exception as e:
            logger.warning("upsert_provider_models: failed for %s/%s: %s", provider, mid, e)
