from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager
from functools import wraps
from importlib.metadata import version as _get_version
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import StreamingResponse

from server.config.constants import HEALTH_PATH, WS_PATH
from server.config.loader import load_config, providers_requiring_key
from server.domain.errors import ConfigError
from server.providers.registry import ProviderRegistry
from server.storage import (
    StorageHome,
    ensure_materialized,
    load_profile,
    public_profile,
    resolve_home,
    update_preferences,
)
from server.storage.usage_store import FileTokenUsageRepository
from server.toolkit import create_default_registry
from server.workspace.ignore import ensure_ignore_file, ignore_file_path

if TYPE_CHECKING:
    from server.config.settings import AppSettings
from .protocol import make_error_response
from .provider_validation import (
    get_provider_catalog,
    get_provider_list,
    get_provider_models,
    ndjson_validate_stream,
    set_provider_model,
)
from .schemas import (
    MissingItem,
    ProviderModelRequest,
    ProviderValidationRequest,
    StartupResult,
    StartupStatus,
)
from .websocket import ZenithHandler

try:
    __version__ = _get_version("zenith")
except Exception:
    __version__ = "0.1.0"

logger = logging.getLogger(__name__)
_WS_TOKEN = os.environ.get("ZENITH_WS_TOKEN", "")
_handler: ZenithHandler | None = None
_home: StorageHome | None = None
_usage_repo: FileTokenUsageRepository | None = None


def _validate_provider_config(config: AppSettings, provider: str | None = None) -> None:
    active = (provider or config.active_provider or "").strip()
    if not active:
        raise ConfigError("No active provider configured.")
    providers = config.providers or {}
    provider_config = providers.get(active)
    if not provider_config:
        raise ConfigError(
            f"Provider '{active}' is not configured. Available: {list(providers.keys()) or 'none'}. Use the /provider command to configure a provider."
        )
    if active in providers_requiring_key() and not (provider_config.api_key or "").strip():
        raise ConfigError(
            f"API key for '{active}' is missing. Configure it via the /provider command."
        )
    if not (provider_config.model or "").strip():
        raise ConfigError(
            f"Model for '{active}' is not set. Select a model via the /provider command."
        )


def _wrap_provider_guard(dispatch_fn):
    @wraps(dispatch_fn)
    async def middleware(ws, method: str, rid, params: dict, session_id: str | None):
        if method.startswith("prompt."):
            try:
                requested = (params or {}).get("provider") or None
                dispatch_self = getattr(dispatch_fn, "__self__", None)
                if dispatch_self is not None:
                    _validate_provider_config(dispatch_self.config, requested)
            except ConfigError as e:
                await ws.send_text(make_error_response(rid, -32000, str(e)))
                return session_id
        return await dispatch_fn(ws, method, rid, params, session_id)

    return middleware


def _validate_startup(workspace_root: str = ".") -> StartupResult:
    missing: list[MissingItem] = []
    try:
        config = load_config(workspace_root)
    except Exception as e:
        logger.error("Config load failed: %s", e)
        return StartupResult(
            status=StartupStatus.CONFIGURATION_REQUIRED,
            missing=[MissingItem.CONFIG_FILE],
            message=f"Could not load configuration: {e}",
        )
    providers = config.providers or {}
    active = config.active_provider
    if not providers or not active or active not in providers:
        missing.append(MissingItem.PROVIDER)
    provider_config = providers.get(active) if active else None
    active_model = (provider_config.model or "") if provider_config else ""
    if not active_model:
        missing.append(MissingItem.MODEL)
    if (
        provider_config
        and active in providers_requiring_key()
        and not (provider_config.api_key or "").strip()
    ):
        missing.append(MissingItem.API_KEY)
    if not config.workspace_root or not Path(config.workspace_root).exists():
        missing.append(MissingItem.WORKSPACE)
    return StartupResult(
        status=StartupStatus.READY if not missing else StartupStatus.CONFIGURATION_REQUIRED,
        missing=missing,
        active_provider=active or "",
        active_model=active_model,
        provider_count=len(providers),
        message=f"Missing configuration: {', '.join(m.value for m in missing)}" if missing else "",
    )


def _normalize_origin(origin: str) -> str | None:
    raw = origin.strip()
    if not raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port is not None else ""
    return f"{parsed.scheme}://{host}{port}"


def _is_allowed_ws_origin(config: AppSettings, origin: str) -> bool:
    normalized = _normalize_origin(origin)
    if normalized is None:
        return config.allow_empty_ws_origin and not origin.strip()
    allowed = {
        value
        for candidate in config.allowed_ws_origins
        if (value := _normalize_origin(candidate)) is not None
    }
    return normalized in allowed


async def _do_startup() -> None:
    global _handler, _home, _usage_repo
    logger.info("Starting Zenith backend...")
    try:
        home = StorageHome(resolve_home())
        _home = home
        ensure_materialized(home)
        _usage_repo = FileTokenUsageRepository(home)
        config = load_config()
        ensure_ignore_file(config.workspace_root)
        logger.info(
            "Config loaded: provider=%s, home=%s, ignore=%s",
            config.active_provider,
            config.home_dir,
            ignore_file_path(config.workspace_root),
        )
        registry = ProviderRegistry.from_config(config.providers, config.active_provider)
        tool_registry = create_default_registry(
            timeout=config.tools.max_bash_timeout,
            provider=registry.get(config.active_provider),
            hooks=config.hooks,
            config=config,
        )
        _handler = ZenithHandler(
            config=config, home=home, registry=registry, tool_registry=tool_registry
        )
        _handler.handlers.dispatch = _wrap_provider_guard(_handler.handlers.dispatch)  # type: ignore[method-assign]
        logger.info("Handler initialized — server ready")
    except Exception as e:
        logger.error("Startup error encountered: %s", e)
        raise


async def _do_shutdown() -> None:
    global _handler, _usage_repo
    _usage_repo = None
    _handler = None
    logger.info("Zenith backend stopped")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await _do_startup()
        yield
    finally:
        await _do_shutdown()


app = FastAPI(title="Zenith Backend", version=__version__, lifespan=lifespan)


@app.get(HEALTH_PATH)
async def health():
    storage_ok = _home is not None and _home.root.exists()
    return {
        "status": "ok",
        "handler": _handler is not None,
        "version": __version__,
        "storage": {
            "status": "ok" if storage_ok else "error",
            "home": str(_home.root) if _home else None,
        },
    }


@app.get("/status")
async def status():
    if _handler is None:
        return {"ready": False}
    return {
        "ready": True,
        "provider": _handler.config.active_provider,
        "workspace": _handler.config.workspace_root,
        "tools": _handler.tool_registry.list_tools(),
        "storage": {
            "status": "ok" if (_home and _home.root.exists()) else "error",
            "home": str(_home.root) if _home else None,
        },
    }


@app.get("/startup/validate")
def startup_validate():
    return _validate_startup().model_dump()


@app.get("/startup/providers")
def startup_providers_list():
    return get_provider_list().model_dump()


@app.get("/providers")
def providers_list():
    return [item.model_dump() for item in get_provider_catalog()]


@app.get("/providers/{provider_id}/models")
def providers_models(provider_id: str, offset: int = 0, limit: int = 50):
    return get_provider_models(provider_id, offset=offset, limit=limit).model_dump()


@app.post("/startup/providers/{provider_id}/validate")
async def startup_providers_validate(
    provider_id: str, request: ProviderValidationRequest | None = None, stream: int = 1
):
    if stream == 0:
        from server.providers.validation import validate_provider_collect

        result = await validate_provider_collect(
            provider_id=provider_id,
            api_key=request.api_key if request else "",
            base_url=request.base_url if request else "",
            model=request.model if request else "",
        )
        if result.valid:
            _reload_config_after_validate(provider_id)
        return result.model_dump()
    return StreamingResponse(
        ndjson_validate_stream(provider_id, request, on_success=_reload_config_after_validate),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache"},
    )


def _reload_config_after_validate(provider_id: str) -> None:
    if _handler is None:
        return
    if any(
        getattr(exc, "is_active", False)
        for exc in getattr(_handler, "_session_executors", {}).values()
    ):
        logger.info(
            "Skipping provider '%s' reload after validation: active turn is executing",
            provider_id,
        )
        return
    try:
        _handler._reload_provider(provider_id)
        logger.info("Provider '%s' reloaded after validation", provider_id)
    except Exception as e:
        logger.warning("Failed to reload provider '%s' after validation: %s", provider_id, e)


@app.post("/startup/providers/{provider_id}/model")
async def startup_providers_model(provider_id: str, request: ProviderModelRequest):
    try:
        info = set_provider_model(provider_id, request)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.warning("Failed to save model for '%s': %s", provider_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to save model: {e}")
    if _handler is not None:
        _handler._reload_provider(provider_id)
    return info.model_dump()


@app.get("/profile")
def get_profile():
    home = _home or StorageHome(resolve_home())
    return public_profile(load_profile(home))


@app.put("/profile/preferences")
def put_profile_preferences(request: dict):
    if not isinstance(request, dict) or not request:
        raise HTTPException(status_code=400, detail="preferences object is required")
    try:
        home = _home or StorageHome(resolve_home())
        return {"ok": True, "preferences": update_preferences(home, request)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.warning("Failed to save preferences: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to save preferences: {e}")


@app.get("/usage/token-stats")
async def token_usage_stats(since: str | None = None, until: str | None = None):
    if _usage_repo is None:
        return {"models": [], "totals": {}}
    try:
        models = await _usage_repo.get_stats_by_model(since=since, until=until)
        totals = await _usage_repo.get_total_stats(since=since, until=until)
        return {"models": models, "totals": totals}
    except Exception as e:
        logger.warning("Failed to fetch token stats: %s", e)
        return {"models": [], "totals": {}}


@app.get("/usage/cost-summary")
async def token_cost_summary(period: str = "all"):
    if _usage_repo is None:
        return {"data": []}
    try:
        return {"data": await _usage_repo.get_cost_summary(period=period)}
    except Exception as e:
        logger.warning("Failed to fetch cost summary: %s", e)
        return {"data": []}


@app.websocket(WS_PATH)
async def websocket_endpoint(websocket: WebSocket):
    if _handler is None:
        await websocket.close(code=1011, reason="Server not ready")
        return
    origin = websocket.headers.get("origin", "")
    if not _is_allowed_ws_origin(_handler.config, origin):
        logger.warning("WebSocket rejected: unexpected origin %s", origin)
        await websocket.close(code=4003, reason="Unexpected origin")
        return
    if _WS_TOKEN:
        query_token = websocket.query_params.get("token", "")
        if not secrets.compare_digest(query_token, _WS_TOKEN):
            logger.warning("WebSocket rejected: invalid token from %s", websocket.client)
            await websocket.close(code=4001, reason="Invalid auth token")
            return
    await websocket.accept()
    try:
        await _handler.handle(websocket)
    except Exception:
        logger.exception("WebSocket handler error")
        raise


def create_app() -> FastAPI:
    return app
