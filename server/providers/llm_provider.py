from __future__ import annotations

import ast
import asyncio
import builtins
import json
import logging
import os
import random
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

from server.config.constants import (
    ANSI_RE,
    DEFAULT_CONTEXT_WINDOW,
    MAX_OUTPUT_TOKENS_CLAMP,
    REQUEST_THROTTLE_JITTER,
    default_max_tokens_for_context,
)
from server.config.environment import (
    ZENITH_MAX_TOKENS,
    ZENITH_MIN_REQUEST_INTERVAL,
    ZENITH_STREAM_TIMEOUT,
    ZENITH_STREAM_TTFT_TIMEOUT,
    ZENITH_TEMPERATURE,
)
from server.domain.enums import FinishReason
from server.domain.errors import AuthenticationError, ProviderError, RateLimitError, TimeoutError
from server.logging_config import log_model_payload
from server.storage import load_catalog

from .base import BaseProvider, model_capabilities_from_catalog
from .runtime_context import get_runtime_context_window
from .token_counter import TokenCounter

logger = logging.getLogger(__name__)
_catalog: dict | None = None

# Pre-retry backoff: upstream flakiness (see logs: a retry fired on nearly
# every turn against openrouter/free) must not hammer the provider or burn a
# second full-context request instantly. Small, capped, jittered.
_STREAM_RETRY_BASE_DELAY_S = 2.0
_STREAM_RETRY_MAX_DELAY_S = 8.0
# A stream that opens and then produces nothing the user or the loop can act on
# blocks forever: no final answer, no tool turn, and no chance for the agent to
# self-correct on the next iteration. The bound covers *every* no-output case,
# not just reasoning ones: a provider emitting only empty deltas increments no
# counter at all and would otherwise wait out the full stream timeout.
_STREAM_ACTIONLESS_TIMEOUT_S = 45.0


_QUOTA_EXHAUSTED_KEYWORDS = (
    "free-models-per-day",
    "insufficient_quota",
    "credit_balance",
    "payment_required",
    "add 10 credits",
    "daily quota",
    "daily_limit",
)

_RETRY_DELAY_RE = re.compile(
    r'retrydelay["\']?\s*:\s*["\']?(\d+(?:\.\d+)?)\s*(ms|s|m|h|mins?|seconds?)?["\']?',
    re.IGNORECASE,
)
_RETRY_IN_RE = re.compile(
    r"\b(?:retry(?:\s+(?:in|after))?|try again in|wait(?:\s+for)?|in)\s+(\d+(?:\.\d+)?)\s*(s|seconds?|secs?|milliseconds?|ms|minutes?|mins?|hours?|h)\b",
    re.IGNORECASE,
)
_MIN_REQUEST_INTERVAL_DEFAULT = ZENITH_MIN_REQUEST_INTERVAL


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _normalize_count(value) -> int:
    if value is None:
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _lookup_field(obj: Any, keys: tuple[str, ...]) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if v:
                return v
    else:
        for k in keys:
            v = getattr(obj, k, None)
            if v:
                return v
    return None


_CACHE_TOKEN_KEYS = ("cached_tokens", "cached_content_token_count", "cachedContentTokenCount")


def _extract_cached_tokens(usage: Any) -> int:
    if usage is None:
        return 0
    details = _lookup_field(usage, ("prompt_tokens_details", "promptTokensDetails"))
    cached = _lookup_field(details, _CACHE_TOKEN_KEYS) or _lookup_field(usage, _CACHE_TOKEN_KEYS)
    return _normalize_count(cached)


def _build_usage_payload(usage: Any, response: Any = None) -> dict:
    payload: dict[str, Any] = {
        "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
        "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
        "total_tokens": getattr(usage, "total_tokens", 0) or 0,
        "cached_tokens": _extract_cached_tokens(usage),
    }
    cache_creation = getattr(usage, "cache_creation_input_tokens", None)
    if cache_creation:
        payload["cache_creation_tokens"] = cache_creation
    if response is not None:
        or_cost = _extract_openrouter_cost(response)
        if or_cost is not None:
            payload["_override_cost"] = or_cost
    return payload


def _serialize_tool_calls(tool_calls: Any) -> list[dict]:
    if not tool_calls:
        return []
    return [
        {
            "id": tc.id,
            "type": "function",
            "function": {"name": tc.function.name, "arguments": tc.function.arguments},
        }
        for tc in tool_calls
    ]


def _accumulate_tool_call_deltas(accumulated: dict[int, dict], tool_calls: Any) -> None:
    for tc_delta in tool_calls:
        idx = getattr(tc_delta, "index", 0)
        tc = accumulated.setdefault(
            idx,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        tc_id = getattr(tc_delta, "id", None)
        if tc_id:
            tc["id"] = tc_id
        fn = getattr(tc_delta, "function", None)
        if fn is not None:
            if getattr(fn, "name", None):
                tc["function"]["name"] = fn.name
            if getattr(fn, "arguments", None):
                tc["function"]["arguments"] += fn.arguments


def _get_catalog() -> dict:
    global _catalog
    if _catalog is None:
        _catalog = load_catalog()
    return _catalog


def _to_litellm_model(prefix: str, model_id: str) -> str:
    if not prefix:
        return model_id
    if model_id.startswith(prefix):
        return model_id
    return f"{prefix}{model_id}"


def is_gemini_3_plus(model_id: str) -> bool:
    """Gemini 3+ deprecates temperature/top_p/top_k sampling controls."""
    if not model_id:
        return False
    match = re.match(r"gemini-(\d+)(?:\.(\d+))?", model_id.lower())
    return bool(match and int(match.group(1)) >= 3)


def _set_api_key(provider_name: str, api_key: str | None) -> None:
    if not api_key:
        return
    entry = _get_catalog().get("providers", {}).get(provider_name) or {}
    for env_var in entry.get("env_keys") or []:
        os.environ[env_var] = api_key



def _unwrap_bytes_literal(text: str) -> str:
    stripped = text.strip()
    for marker in ("b'", 'b"'):
        start = stripped.find(marker)
        if start < 0:
            continue
        quote = marker[1]
        end = stripped.rfind(quote)
        if end <= start + 2:
            continue
        try:
            payload = ast.literal_eval(stripped[start : end + 1])
        except (ValueError, SyntaxError, TypeError):
            continue
        if isinstance(payload, bytes):
            return payload.decode("utf-8", errors="replace")
    return text


def _extract_json_error_message(text: str) -> str:
    decoder = json.JSONDecoder()
    idx = 0
    while True:
        idx = text.find("{", idx)
        if idx < 0:
            return ""
        try:
            obj, end = decoder.raw_decode(text, idx)
        except json.JSONDecodeError:
            idx += 1
            continue
        if isinstance(obj, dict):
            err = obj.get("error")
            if isinstance(err, dict):
                msg = err.get("message")
                if msg:
                    return str(msg)
            msg = obj.get("message")
            if msg:
                return str(msg)
        idx = max(idx + 1, end)


def _extract_clean_message(exc: Exception) -> str:
    raw = _strip_ansi(str(exc))
    for candidate in (raw, _unwrap_bytes_literal(raw)):
        inner_msg = _extract_json_error_message(candidate)
        if inner_msg:
            return inner_msg
    for prefix in (
        "GroqException - ",
        "NVIDIAException - ",
        "OpenAIException - ",
        "AnthropicException - ",
    ):
        idx = raw.rfind(prefix)
        if idx >= 0:
            return raw[idx + len(prefix) :]
    if "LiteLLM" in raw or "litellm" in raw:
        parts = raw.split(": ", 2)
        if len(parts) >= 3:
            return parts[2]
    return raw


def _parse_retry_delay(text: str) -> float | None:
    if not text:
        return None
    match = _RETRY_DELAY_RE.search(text) or _RETRY_IN_RE.search(text)
    if not match:
        return None
    try:
        value = float(match.group(1))
    except (TypeError, ValueError):
        return None
    unit = (match.group(2) or "").lower()
    if unit in ("ms", "millisecond", "milliseconds"):
        return value / 1000.0
    if unit in ("m", "min", "mins", "minute", "minutes"):
        return value * 60.0
    if unit in ("h", "hr", "hrs", "hour", "hours"):
        return value * 3600.0
    return value


def _extract_retry_after(exc: Exception) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if headers:
        ra = headers.get("retry-after")
        if ra is not None:
            try:
                return float(ra)
            except (TypeError, ValueError):
                pass
    body_parts = [_strip_ansi(str(exc))]
    if resp is not None:
        for attr in ("content", "body", "text"):
            raw = getattr(resp, attr, None)
            if raw is None:
                continue
            if isinstance(raw, bytes):
                try:
                    raw = raw.decode("utf-8", errors="replace")
                except Exception:  
                    continue
            body_parts.append(str(raw))
    for text in body_parts:
        parsed = _parse_retry_delay(text)
        if parsed is not None:
            return parsed
    return None


def _classify_provider_error(exc: Exception, provider_name: str) -> ProviderError:
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        resp = getattr(exc, "response", None)
        if resp is not None:
            status_code = getattr(resp, "status_code", None)
    try:
        status_code = int(status_code) if status_code is not None else None
    except (TypeError, ValueError):
        status_code = None

    msg = _strip_ansi(str(exc)).lower()
    clean = _extract_clean_message(exc)
    retry_after = _extract_retry_after(exc)
    is_quota_exhausted = any(q in msg for q in _QUOTA_EXHAUSTED_KEYWORDS)

    def _auth_err() -> AuthenticationError:
        return AuthenticationError(
            f"Authentication failed for provider '{provider_name}': {clean}\nTip: Check your API key is set correctly in settings.",
            provider=provider_name,
        )

    def _rate_err() -> RateLimitError:
        return RateLimitError(
            f"Rate limited by provider '{provider_name}': {clean}",
            provider=provider_name,
            retry_after=retry_after,
            recoverable=not is_quota_exhausted,
        )

    def _timeout_err() -> TimeoutError:
        return TimeoutError(
            f"Timeout from provider '{provider_name}': {clean}", provider=provider_name
        )

    def _ctx_err(prefixed: bool = True) -> ProviderError:
        text = f"Context window exceeded for provider '{provider_name}': {clean}" if prefixed else clean
        return ProviderError(
            text, provider=provider_name, code="CONTEXT_EXCEEDED", recoverable=True
        )

    try:
        import litellm

        if isinstance(exc, litellm.ContextWindowExceededError):
            return _ctx_err()
        if isinstance(exc, litellm.RateLimitError):
            return _rate_err()
        if isinstance(exc, litellm.AuthenticationError):
            return _auth_err()
        if isinstance(exc, litellm.BadRequestError):
            if any(k in msg for k in ("context", "token", "length")):
                return _ctx_err(prefixed=False)
            return ProviderError(clean, provider=provider_name, code="BAD_REQUEST")
        if isinstance(exc, litellm.APITimeoutError):
            return _timeout_err()
        if isinstance(exc, litellm.APIError):
            return ProviderError(clean, provider=provider_name, code="API_ERROR", recoverable=True)
    except (ImportError, AttributeError):
        pass

    if status_code in (401, 403) or any(
        k in msg for k in ("401", "unauthorized", "invalid api key", "authentication")
    ):
        return _auth_err()
    if status_code == 429 or "429" in msg or "rate limit" in msg or is_quota_exhausted:
        return _rate_err()
    if status_code in (408, 504) or "timeout" in msg or "timed out" in msg:
        return _timeout_err()
    if (status_code == 400 and any(k in msg for k in ("context", "token", "length"))) or any(
        k in msg for k in ("context_window", "context window", "maximum context", "too many tokens")
    ):
        return _ctx_err()
    return ProviderError(clean, provider=provider_name)


def _extract_openrouter_cost(response: Any) -> float | None:
    for getter in (
        lambda r: (getattr(r, "_hidden_params", None) or {}).get("additional_headers"),
        lambda r: getattr(r, "response_headers", None),
    ):
        try:
            cost_str = (getter(response) or {}).get("x-openrouter-cost") or ""
            if cost_str:
                return float(cost_str)
        except (AttributeError, TypeError, ValueError):
            pass
    return None


def _map_finish_reason(raw: str | None) -> FinishReason:
    if not raw:
        return FinishReason.STOP
    mapping = {
        "stop": FinishReason.STOP,
        "length": FinishReason.LENGTH,
        "tool_calls": FinishReason.TOOL_CALLS,
        "content_filter": FinishReason.CONTENT_FILTER,
        "function_call": FinishReason.TOOL_CALLS,
    }
    return mapping.get(raw.lower(), FinishReason.STOP)


def _get_model_config(name: str, model_id: str) -> dict:
    try:
        catalog = _get_catalog()
        provider_entry = catalog["providers"].get(name, {})
        for m in provider_entry.get("models", []):
            if m["id"] == model_id:
                caps = m.get("model_capabilities", {})
                ctx = m.get("context_window", DEFAULT_CONTEXT_WINDOW)
                return {
                    "context_window": ctx,
                    "max_output_tokens": m.get(
                        "max_output_tokens", min(ctx // 4, MAX_OUTPUT_TOKENS_CLAMP)
                    ),
                    "default_temperature": m.get(
                        "default_temperature",
                        0.0 if caps.get("reasoning") else ZENITH_TEMPERATURE,
                    ),
                    # Capability overrides the default; otherwise Gemini 3+ drops
                    # sampling controls (deprecated by the provider).
                    "supports_temperature": (
                        caps["supports_temperature"]
                        if "supports_temperature" in caps
                        else not is_gemini_3_plus(model_id)
                    ),
                    "enable_thinking": caps.get("thinking", False),
                    "supports_tools": caps.get("function_calling", True),
                    "use_system_prompt": m.get("use_system_prompt", True),
                    "streaming": m.get("streaming", True),
                    "extra_params": m.get("extra_params", None),
                    "edit_format": m.get(
                        "edit_format", "tool" if caps.get("function_calling") else "diff"
                    ),
                }
    except Exception:
        pass
    return {
        "context_window": DEFAULT_CONTEXT_WINDOW,
        "max_output_tokens": ZENITH_MAX_TOKENS,
        "default_temperature": ZENITH_TEMPERATURE,
        "supports_temperature": True,
        "enable_thinking": False,
        "supports_tools": True,
        "use_system_prompt": True,
        "streaming": True,
        "extra_params": None,
        "edit_format": "tool",
    }


def _resolve_min_request_interval(provider_name: str) -> float:
    try:
        entry = _get_catalog().get("providers", {}).get(provider_name) or {}
        rate_limit = entry.get("rate_limit") or {}
        rpm = rate_limit.get("requests_per_minute")
        if isinstance(rpm, (int, float)) and rpm > 0:
            return 60.0 / float(rpm)
        catalog_interval = rate_limit.get("min_request_interval")
        if isinstance(catalog_interval, (int, float)) and catalog_interval >= 0:
            return float(catalog_interval)
    except Exception:
        pass
    return _MIN_REQUEST_INTERVAL_DEFAULT


class _RequestThrottle:
    def __init__(self, min_interval: float, jitter: float = REQUEST_THROTTLE_JITTER):
        self.min_interval = max(0.0, min_interval)
        self.jitter = jitter
        self._last_start: float | None = None

    async def wait(self) -> float:
        if self.min_interval <= 0:
            return 0.0
        now = time.monotonic()
        if self._last_start is not None:
            needed = self.min_interval - (now - self._last_start)
            if needed > 0:
                delay = needed + random.uniform(0, self.jitter)
                await asyncio.sleep(delay)
                self._last_start = time.monotonic()
                return delay
        self._last_start = now
        return 0.0


_CONTROL_TOKEN_RE = re.compile(r"<\|(\w+)\|>")

# ChatML control tokens a provider tokenizer will act on if it sees one inside
# message content. Only these are defused.
_CONTROL_TOKEN_NAMES = frozenset(
    {
        "im_start",
        "im_end",
        "endoftext",
        "end",
        "start",
        "system",
        "user",
        "assistant",
        "channel",
        "message",
        "constrain",
        "tool",
        "eot_id",
        "eom_id",
        "python_tag",
    }
)


def _escape_control_tokens(text: str) -> str:
    """Defuse recognized ChatML control tokens without rewriting ordinary source syntax."""
    if "<|" not in text:
        return text
    return _CONTROL_TOKEN_RE.sub(
        lambda m: f"< |{m.group(1)} |>" if m.group(1) in _CONTROL_TOKEN_NAMES else m.group(0),
        text,
    )


def _sanitize_messages_for_llm(messages: list[dict]) -> list[dict]:
    """Strip internal Zenith metadata before sending messages to upstream providers."""
    allowed_keys = {"role", "content", "name", "tool_calls", "tool_call_id", "function_call"}
    clean: list[dict] = []
    for m in messages:
        if not isinstance(m, dict):
            clean.append(m)
            continue
        item = {k: v for k, v in m.items() if k in allowed_keys}
        content = item.get("content")
        if isinstance(content, str):
            item["content"] = _escape_control_tokens(content)
        clean.append(item)
    return clean


class LLMProvider(BaseProvider):
    def __init__(
        self,
        name: str,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        enable_thinking: bool | None = None,
        reasoning_budget: int | None = None,
        reasoning_effort: str | None = None,
        extra_params: dict | None = None,
        use_system_prompt: bool | None = None,
        streaming: bool | None = None,
        weak_model: str | None = None,
    ):
        catalog = _get_catalog()
        provider_entry = catalog["providers"].get(name, {})
        resolved_model = model or provider_entry.get("default_model")
        if not resolved_model:
            raise ValueError(
                f"No model specified and no default_model in catalog for provider '{name}'. Provide a model explicitly or add one to the provider catalog."
            )
        model_cfg = _get_model_config(name, resolved_model)
        resolved_max_tokens = (
            max_tokens if max_tokens is not None else model_cfg["max_output_tokens"]
        )
        resolved_temperature = (
            temperature
            if temperature is not None
            else (0.3 if name == "local_llm" else model_cfg["default_temperature"])
        )
        runtime_base_url = base_url or provider_entry.get("base_url")
        runtime_context = get_runtime_context_window(runtime_base_url, resolved_model)
        if runtime_context is not None:
            resolved_max_tokens = min(
                resolved_max_tokens,
                default_max_tokens_for_context(runtime_context),
            )
        super().__init__(name, resolved_model, resolved_max_tokens, resolved_temperature)
        self.api_key = api_key.strip() if api_key else None
        self.base_url = base_url.strip() if base_url else None
        self.context_window = runtime_context or model_cfg["context_window"]
        self.enable_thinking = (
            enable_thinking if enable_thinking is not None else model_cfg["enable_thinking"]
        )
        self.reasoning_budget = reasoning_budget
        self.reasoning_effort = (
            reasoning_effort
            if reasoning_effort is not None
            else ("low" if name == "local_llm" else None)
        )
        self.capabilities = model_capabilities_from_catalog(name, resolved_model)
        self.extra_params = (
            extra_params if extra_params is not None else model_cfg.get("extra_params")
        )
        self.use_system_prompt = (
            use_system_prompt
            if use_system_prompt is not None
            else model_cfg.get("use_system_prompt", True)
        )
        self.streaming_enabled = (
            streaming if streaming is not None else model_cfg.get("streaming", True)
        )
        self.edit_format = model_cfg.get("edit_format", "tool")
        self.supports_temperature = model_cfg.get("supports_temperature", True)
        self.weak_model = weak_model
        self._model_config = model_cfg
        self._last_native_tool_calls: list[dict] = []
        self._last_usage: dict = {}
        self._cumulative_usage: dict = {}
        self._last_finish_reason: FinishReason = FinishReason.STOP
        self._last_ttft_ms: int | None = None
        # Set when _stream_impl retries a failed attempt mid-stream; consumers
        # (llm_stream) surface a transient "retrying" notice to the user.
        self._retry_notice: bool = False
        # Hard guard: the retry-notice and per-call metrics are instance state,
        # so two concurrent streams on one provider would cross-consume them.
        # Stream calls are serialized per provider today; this makes a future
        # concurrent caller fail loudly instead of silently glitching.
        self._streams_in_flight = 0
        self._token_counter = TokenCounter()
        self._throttle = _RequestThrottle(_resolve_min_request_interval(name))
        _set_api_key(name, self.api_key)
        litellm_prefix = provider_entry.get("litellm_prefix", "")
        if not litellm_prefix and self.base_url:
            litellm_prefix = "openai/"
        self._litellm_prefix = litellm_prefix
        self._litellm_model = _to_litellm_model(litellm_prefix, self.model)
        self._base_url_style = provider_entry.get("base_url_style") or ""
        self._supports_thinking_headers = bool(
            provider_entry.get("supports_thinking_headers", False)
        )
        if not self.base_url:
            self.base_url = provider_entry.get("base_url")
        if self.base_url:
            self.base_url = self.base_url.strip().rstrip("/")
        logger.info(
            "LLMProvider init: name=%s model=%s litellm_model=%s max_tokens=%d temperature=%.2f",
            name,
            self.model,
            self._litellm_model,
            self.max_tokens,
            self.temperature,
        )

    def _build_completion_kwargs(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        stream: bool = False,
        tool_choice: str | None = None,
        response_format: dict | None = None,
        model_override: str | None = None,
    ) -> dict:
        litellm_model = self._litellm_model
        if model_override and model_override != self.model:
            litellm_model = _to_litellm_model(self._litellm_prefix, model_override)
        clean_messages = _sanitize_messages_for_llm(messages)
        kwargs: dict = {
            "model": litellm_model,
            "messages": clean_messages,
            "max_tokens": self.max_tokens,
            "stream": stream and self.streaming_enabled,
            "drop_params": True,
        }
        if self.supports_temperature:
            kwargs["temperature"] = self.temperature
        if self.name == "local_llm":
            kwargs["top_p"] = 0.95
            kwargs["seed"] = 1234
        if stream and self.streaming_enabled:
            kwargs["stream_options"] = {"include_usage": True}
        if self.base_url and self._base_url_style != "gemini":
            kwargs["api_base"] = self.base_url
        if self.api_key:
            kwargs["api_key"] = self.api_key
        elif self.base_url and self._base_url_style != "gemini":
            # LiteLLM/OpenAI-compatible clients still require a non-empty key
            # parameter even when the upstream local server does not.
            kwargs["api_key"] = "sk-no-key-required"
        if tools and self._model_config.get("supports_tools", True):
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice or "auto"
        if response_format:
            kwargs["response_format"] = response_format
        if self.enable_thinking and self._supports_thinking_headers:
            thinking_cfg: dict = {"type": "enabled"}
            if self.reasoning_budget is not None:
                thinking_cfg["budget_tokens"] = self.reasoning_budget
            kwargs["thinking"] = thinking_cfg
        if self.reasoning_effort:
            if self.name == "local_llm":
                kwargs["chat_template_kwargs"] = {
                    "reasoning_effort": self.reasoning_effort
                }
            else:
                kwargs["reasoning_effort"] = self.reasoning_effort
        if self.extra_params and isinstance(self.extra_params, dict):
            for k, v in self.extra_params.items():
                if k not in ("api_key", "api_base", "model", "messages"):
                    kwargs[k] = v
        # Gemini 3+ deprecates temperature/top_p/top_k. Drop them defensively
        # even if a catalog or extra_params still advertises them, to avoid the
        # provider-side DeprecationWarning and future removal breakage.
        if is_gemini_3_plus(self.model):
            for _deprecated in (
                "temperature",
                "top_p",
                "top_k",
                "frequency_penalty",
                "presence_penalty",
            ):
                kwargs.pop(_deprecated, None)
        return kwargs

    async def complete(
        self, messages: list[dict], tools: list[dict] | None = None, model: str | None = None
    ) -> str:
        try:
            return await self._complete_impl(messages, tools, model)
        except ProviderError:
            raise
        except Exception as e:
            logger.error("COMPLETE ERROR model=%s error=%s", self._litellm_model, str(e)[:500])
            raise _classify_provider_error(e, self.name) from e

    def _build_openai_compat_request(
        self,
        messages: list[dict],
        *,
        stream: bool,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        response_format: dict | None = None,
        model_override: str | None = None,
    ) -> tuple[Any, str, str, dict]:
        from openai import AsyncOpenAI

        selected_model = model_override or self.model
        base_url = (self.base_url or "http://127.0.0.1:8080/v1").rstrip("/")
        client = AsyncOpenAI(base_url=base_url, api_key=self.api_key or "sk-no-key-required")
        request: dict[str, Any] = {
            "model": selected_model,
            "messages": _sanitize_messages_for_llm(messages),
            "max_tokens": self.max_tokens,
            "stream": stream,
        }
        if stream:
            request["stream_options"] = {"include_usage": True}
        if self.supports_temperature:
            request["temperature"] = self.temperature
        if self.name == "local_llm":
            request["top_p"] = 0.95
            request["seed"] = 1234
        if tools:
            request["tools"] = tools
            request["tool_choice"] = tool_choice or "auto"
        if response_format:
            request["response_format"] = response_format
        if self.reasoning_effort:
            request["extra_body"] = {
                "chat_template_kwargs": {"reasoning_effort": self.reasoning_effort}
            }
        if self.extra_params:
            for key, value in self.extra_params.items():
                if key not in ("api_key", "api_base", "model", "messages"):
                    request[key] = value
        return client, selected_model, base_url, request

    def _stream_timeout_error(self, message: str) -> ProviderError:
        return ProviderError(
            message,
            provider=self.name,
            code="STREAM_TIMEOUT",
            recoverable=True,
        )

    async def _next_stream_chunk(
        self,
        stream: Any,
        stream_t0: float,
        *,
        first_chunk: bool = False,
        attempt: int | None = None,
    ) -> Any:
        suffix = f" after {attempt} attempt(s)" if attempt is not None else ""
        total_msg = f"Stream exceeded {ZENITH_STREAM_TIMEOUT:.0f}s total timeout{suffix}"
        remaining = ZENITH_STREAM_TIMEOUT - (time.monotonic() - stream_t0)
        if remaining <= 0:
            raise self._stream_timeout_error(total_msg)
        wait_s = min(ZENITH_STREAM_TTFT_TIMEOUT, remaining) if first_chunk else remaining
        try:
            return await asyncio.wait_for(anext(stream), timeout=wait_s)
        except builtins.TimeoutError as exc:
            if first_chunk and (
                attempt is None or remaining > ZENITH_STREAM_TTFT_TIMEOUT
            ):
                raise self._stream_timeout_error(
                    f"Stream did not yield first chunk within {ZENITH_STREAM_TTFT_TIMEOUT:.0f}s"
                ) from exc
            raise self._stream_timeout_error(total_msg) from exc

    async def _complete_impl_openai_compatible(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        model: str | None = None,
    ) -> str:
        self._reset_cumulative_usage()
        self._last_native_tool_calls = []
        client, selected_model, base_url, request = self._build_openai_compat_request(
            messages, stream=False, tools=tools, model_override=model
        )
        await self._throttle.wait()
        t0 = time.monotonic()
        try:
            response = await client.chat.completions.create(**request)
            elapsed = (time.monotonic() - t0) * 1000
            choice = response.choices[0]
            content = choice.message.content or ""
            raw_finish = getattr(choice, "finish_reason", None)
            self._last_finish_reason = _map_finish_reason(raw_finish)
            usage = getattr(response, "usage", None)
            if usage:
                self._last_usage = _build_usage_payload(usage)
                self._accumulate_usage(self._last_usage)
            self._last_native_tool_calls = _serialize_tool_calls(
                getattr(choice.message, "tool_calls", None)
            )
            logger.info(
                "OPENAI-COMPAT COMPLETE model=%s elapsed=%.0fms finish=%s content_len=%d tools=%d",
                selected_model,
                elapsed,
                raw_finish,
                len(content),
                len(self._last_native_tool_calls),
            )
            return content
        except Exception as e:
            logger.error(
                "OPENAI-COMPAT COMPLETE ERROR model=%s base_url=%s error=%s",
                selected_model,
                base_url,
                str(e),
            )
            raise

    async def _complete_impl(
        self, messages: list[dict], tools: list[dict] | None = None, model: str | None = None
    ) -> str:
        if self.name in {"local_llm", "openai_compatible"}:
            return await self._complete_impl_openai_compatible(messages, tools, model)
        import litellm

        self._reset_cumulative_usage()
        kwargs = self._build_completion_kwargs(messages, tools, stream=False, model_override=model)
        log_model_payload(logger, kwargs, call_type="complete")
        await self._throttle.wait()
        t0 = time.monotonic()
        self._last_native_tool_calls = []
        try:
            response = await litellm.acompletion(**kwargs)
            elapsed = (time.monotonic() - t0) * 1000
            choice = response.choices[0]
            content = choice.message.content or ""
            raw_finish = getattr(choice, "finish_reason", None)
            usage = getattr(response, "usage", None)
            if usage:
                self._last_usage = _build_usage_payload(usage, response)
                self._accumulate_usage(self._last_usage)
            self._last_finish_reason = _map_finish_reason(raw_finish)
            self._last_native_tool_calls = _serialize_tool_calls(choice.message.tool_calls)
            logger.info(
                "API RESPONSE (complete) model=%s elapsed=%.0fms finish=%s content_len=%d tools=%d",
                self._litellm_model,
                elapsed,
                raw_finish,
                len(content),
                len(self._last_native_tool_calls),
            )
            return content
        except Exception as e:
            logger.error(
                "API ERROR (complete) model=%s elapsed=%.0fms error=%s",
                self._litellm_model,
                (time.monotonic() - t0) * 1000,
                str(e),
            )
            raise

    def _reset_cumulative_usage(self) -> None:
        self._cumulative_usage = {}

    @contextmanager
    def preserve_usage_ledger(self) -> Iterator[None]:
        """Preserve turn cumulative usage across nested utility calls (e.g. summarization)."""
        saved = dict(self._cumulative_usage)
        try:
            yield
        finally:
            self._cumulative_usage = saved

    def _accumulate_usage(self, usage: dict) -> None:
        for k in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "cached_tokens",
            "cache_creation_tokens",
        ):
            self._cumulative_usage[k] = self._cumulative_usage.get(k, 0) + (usage.get(k, 0) or 0)

    async def _stream_impl_openai_compatible(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        response_format: dict | None = None,
    ) -> AsyncIterator[tuple[str, str | None]]:
        self._reset_cumulative_usage()
        self._last_native_tool_calls = []
        self._last_ttft_ms = None
        self._retry_notice = False
        accumulated_tool_calls: dict[int, dict] = {}
        stream_usage: dict | None = None
        streamed_finish: str | None = None
        client, _, _, request = self._build_openai_compat_request(
            messages,
            stream=True,
            tools=tools,
            tool_choice=tool_choice,
            response_format=response_format,
        )
        await self._throttle.wait()
        stream_t0 = time.monotonic()
        try:
            stream = await asyncio.wait_for(
                client.chat.completions.create(**request),
                timeout=ZENITH_STREAM_TTFT_TIMEOUT,
            )
        except builtins.TimeoutError as exc:
            raise self._stream_timeout_error(
                f"Stream did not yield first chunk within {ZENITH_STREAM_TTFT_TIMEOUT:.0f}s"
            ) from exc

        first_chunk_time: float | None = None
        while True:
            try:
                chunk = await self._next_stream_chunk(
                    stream, stream_t0, first_chunk=(first_chunk_time is None)
                )
            except StopAsyncIteration:
                break
            if first_chunk_time is None:
                first_chunk_time = time.monotonic()
                self._last_ttft_ms = round((first_chunk_time - stream_t0) * 1000)
            if getattr(chunk, "usage", None):
                stream_usage = _build_usage_payload(chunk.usage)
            choices = getattr(chunk, "choices", None)
            if not choices:
                continue
            raw_finish = getattr(choices[0], "finish_reason", None)
            if raw_finish:
                streamed_finish = str(raw_finish)
            delta = getattr(choices[0], "delta", None)
            if delta is None:
                continue
            content = getattr(delta, "content", None)
            if content:
                yield (content, None)
            reasoning = getattr(delta, "reasoning_content", None)
            if reasoning:
                yield ("", reasoning)
            tool_calls = getattr(delta, "tool_calls", None)
            if tool_calls:
                _accumulate_tool_call_deltas(accumulated_tool_calls, tool_calls)

        if accumulated_tool_calls:
            self._last_native_tool_calls = [
                accumulated_tool_calls[idx]
                for idx in sorted(accumulated_tool_calls)
                if accumulated_tool_calls[idx]["function"]["name"]
            ]
        if stream_usage:
            self._last_usage = dict(stream_usage)
            self._accumulate_usage(stream_usage)
        if streamed_finish:
            self._last_finish_reason = _map_finish_reason(streamed_finish)

    async def stream(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        response_format: dict | None = None,
    ) -> AsyncIterator[tuple[str, str | None]]:
        if self._streams_in_flight:
            raise ProviderError(
                "Concurrent LLM streams on one provider are not supported",
                provider=self.name,
                code="CONCURRENT_STREAM",
                recoverable=False,
            )
        self._streams_in_flight += 1
        try:
            async for chunk, event_type in self._stream_impl(
                messages, tools, tool_choice=tool_choice, response_format=response_format
            ):
                yield (chunk, event_type)
        except ProviderError:
            raise
        except Exception as e:
            logger.error("STREAM ERROR model=%s error=%s", self._litellm_model, str(e))
            raise _classify_provider_error(e, self.name) from e
        finally:
            self._streams_in_flight -= 1

    async def _stream_impl(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        response_format: dict | None = None,
    ) -> AsyncIterator[tuple[str, str | None]]:
        if self.name in {"local_llm", "openai_compatible"}:
            async for native_chunk in self._stream_impl_openai_compatible(
                messages,
                tools,
                tool_choice=tool_choice,
                response_format=response_format,
            ):
                yield native_chunk
            return
        import litellm

        kwargs = self._build_completion_kwargs(
            messages, tools, stream=True, tool_choice=tool_choice, response_format=response_format
        )
        log_model_payload(logger, kwargs, call_type="stream")
        await self._throttle.wait()
        t0 = time.monotonic()
        self._last_native_tool_calls = []
        self._last_ttft_ms = None
        self._retry_notice = False
        accumulated_tool_calls: dict[int, dict] = {}
        chunk_count = 0
        content_chars = 0
        reasoning_chars = 0
        first_chunk_time: float | None = None
        stream_usage: dict | None = None
        streamed_finish: str | None = None
        attempt = 0
        actionless_truncated = False
        while True:
            if (time.monotonic() - t0) > ZENITH_STREAM_TIMEOUT:
                raise self._stream_timeout_error(
                    f"Stream exceeded {ZENITH_STREAM_TIMEOUT:.0f}s total timeout after {attempt} attempt(s)"
                )
            leg_t0 = time.monotonic()
            try:
                stream = await asyncio.wait_for(
                    litellm.acompletion(**kwargs), timeout=ZENITH_STREAM_TTFT_TIMEOUT
                )
                try:
                    chunk: Any = await self._next_stream_chunk(
                        stream, t0, first_chunk=True, attempt=attempt
                    )
                except StopAsyncIteration:
                    break
                first_chunk_time = time.monotonic()
                ttft_ms = (first_chunk_time - leg_t0) * 1000
                if ttft_ms > ZENITH_STREAM_TTFT_TIMEOUT * 1000:
                    raise self._stream_timeout_error(
                        f"Time to first chunk exceeded {ZENITH_STREAM_TTFT_TIMEOUT:.0f}s"
                    )
                self._last_ttft_ms = round(ttft_ms)
                while True:
                    if (time.monotonic() - t0) > ZENITH_STREAM_TIMEOUT:
                        raise self._stream_timeout_error(
                            f"Stream exceeded {ZENITH_STREAM_TIMEOUT:.0f}s total timeout after {attempt} attempt(s)"
                        )
                    chunk_count += 1
                    if chunk.choices:
                        raw_chunk_finish = getattr(chunk.choices[0], "finish_reason", None)
                        if raw_chunk_finish:
                            streamed_finish = str(raw_chunk_finish)
                    delta = chunk.choices[0].delta if chunk.choices else None
                    if getattr(chunk, "usage", None):
                        stream_usage = _build_usage_payload(chunk.usage)
                    if delta:
                        if delta.content:
                            content_chars += len(delta.content)
                            yield (delta.content, None)
                        reasoning = getattr(delta, "reasoning_content", None)
                        if reasoning:
                            reasoning_chars += len(reasoning)
                            yield ("", reasoning)
                        if delta.tool_calls:
                            _accumulate_tool_call_deltas(accumulated_tool_calls, delta.tool_calls)
                        if (
                            first_chunk_time is not None
                            and content_chars == 0
                            and not accumulated_tool_calls
                            and (time.monotonic() - first_chunk_time) >= _STREAM_ACTIONLESS_TIMEOUT_S
                        ):
                            actionless_truncated = True
                            logger.warning(
                                "API STREAM ACTIONLESS model=%s elapsed_since_first_chunk=%.1fs "
                                "chunks=%d reasoning=%d; ending stream so the loop can continue",
                                self._litellm_model,
                                time.monotonic() - first_chunk_time,
                                chunk_count,
                                reasoning_chars,
                            )
                            break
                    try:
                        chunk = await self._next_stream_chunk(stream, t0, attempt=attempt)
                    except StopAsyncIteration:
                        break
            except ProviderError:
                raise
            except asyncio.CancelledError:
                raise
            except builtins.TimeoutError:
                raise self._stream_timeout_error(
                    f"Stream did not open within {ZENITH_STREAM_TTFT_TIMEOUT:.0f}s"
                ) from None
            except Exception as e:
                if attempt > 0 or content_chars > 0 or reasoning_chars > 0 or accumulated_tool_calls:
                    raise
                attempt += 1
                chunk_count = 0
                content_chars = 0
                reasoning_chars = 0
                first_chunk_time = None
                stream_usage = None
                streamed_finish = None
                delay = min(
                    _STREAM_RETRY_BASE_DELAY_S * attempt,
                    _STREAM_RETRY_MAX_DELAY_S,
                ) + random.uniform(0, 1.0)
                self._retry_notice = True
                logger.warning(
                    "API STREAM RETRY model=%s attempt=%d backoff=%.1fs error=%r",
                    self._litellm_model,
                    attempt,
                    delay,
                    e,
                )
                await asyncio.sleep(delay)
                continue
            break
        elapsed = (time.monotonic() - t0) * 1000
        finish = None
        if accumulated_tool_calls:
            self._last_native_tool_calls = [
                accumulated_tool_calls[i] for i in sorted(accumulated_tool_calls)
            ]
            finish = "tool_calls"
        if streamed_finish:
            self._last_finish_reason = _map_finish_reason(streamed_finish)
        elif accumulated_tool_calls:
            self._last_finish_reason = FinishReason.TOOL_CALLS
        elif actionless_truncated:
            self._last_finish_reason = FinishReason.LENGTH
        else:
            self._last_finish_reason = FinishReason.STOP
        if stream_usage:
            self._last_usage = dict(stream_usage)
            or_cost = _extract_openrouter_cost(stream)
            if or_cost is not None:
                self._last_usage["_override_cost"] = or_cost
            self._accumulate_usage(stream_usage)
        logger.info(
            "API STREAM DONE model=%s elapsed=%.0fms chunks=%d content=%d reasoning=%d tools=%d finish=%s",
            self._litellm_model,
            elapsed,
            chunk_count,
            content_chars,
            reasoning_chars,
            len(accumulated_tool_calls),
            finish or ("actionless" if actionless_truncated else None),
        )

    async def validate(self) -> bool:
        try:
            await self.complete([{"role": "user", "content": "Say OK"}])
            return True
        except Exception as e:
            logger.warning("Provider '%s' validate() failed: %s", self.name, e)
            return False

    async def list_models(self) -> list[str]:
        try:
            catalog = _get_catalog()
            provider_entry = catalog["providers"].get(self.name, {})
            models = provider_entry.get("models", [])
            if models:
                return [m["id"] for m in models]
        except Exception as e:
            logger.warning("Could not list models from catalog for provider '%s': %s", self.name, e)
        return [self.model]

    def count_tokens(self, messages: list[dict]) -> int:
        return self._token_counter.count_messages(messages, self.model)
