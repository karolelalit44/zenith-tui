from __future__ import annotations

import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

from server.config.constants import ANSI_RE

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
BRIGHT_BLACK = "\033[90m"
BRIGHT_RED = "\033[91m"
BRIGHT_GREEN = "\033[92m"
BRIGHT_YELLOW = "\033[93m"
BRIGHT_BLUE = "\033[94m"
BRIGHT_MAGENTA = "\033[95m"
BRIGHT_CYAN = "\033[96m"
BRIGHT_WHITE = "\033[97m"

ROLE_COLORS: dict[str, str] = {
    "system": BRIGHT_MAGENTA,
    "user": BRIGHT_GREEN,
    "assistant": BRIGHT_YELLOW,
    "tool": BRIGHT_BLUE,
}


def _clamp_single_line(text: str, max_chars: int = 120) -> str:
    if not text:
        return text
    flat = " ".join(text.split())
    return flat if len(flat) <= max_chars else flat[: max_chars - 1].rstrip() + "…"


EXACT_HIGHLIGHTS: dict[str, str] = {
    "PROMPT.RECEIVED": f"{BOLD}{BRIGHT_CYAN}PROMPT.RECEIVED{RESET}",
    "PROMPT.RESOLVED": f"{BOLD}{CYAN}PROMPT.RESOLVED{RESET}",
    "_execute START": f"{BOLD}{BRIGHT_MAGENTA}_execute START{RESET}",
    "API CALL": f"{BOLD}{BRIGHT_CYAN}API CALL{RESET}",
    "API RESPONSE": f"{BOLD}{BRIGHT_GREEN}API RESPONSE{RESET}",
    "API STREAM OPENED": f"{BOLD}{BRIGHT_BLUE}API STREAM OPENED{RESET}",
    "API FIRST CHUNK": f"{DIM}{BRIGHT_CYAN}API FIRST CHUNK{RESET}",
    "[TOOL CALL]": f"{BOLD}{BRIGHT_YELLOW}[TOOL CALL]{RESET}",
    "[TOOL RESULT]": f"{BOLD}{BRIGHT_BLUE}[TOOL RESULT]{RESET}",
    "[ASSISTANT MESSAGE]": f"{BOLD}{BRIGHT_WHITE}[ASSISTANT MESSAGE]{RESET}",
    "[THINKING]": f"{DIM}{BRIGHT_MAGENTA}[THINKING]{RESET}",
}
_INJECTED_ATTACHMENT_RE = re.compile(r"\bInjected (\d+) attachment block\(s\)")
_INJECTED_ATTACHMENT_REPL = f"{BOLD}{BRIGHT_YELLOW}Injected \\1 attachment block(s){RESET}"


def highlight_info_message(msg: str) -> str:
    for target, replacement in EXACT_HIGHLIGHTS.items():
        if target in msg:
            msg = msg.replace(target, replacement)
    if "Injected " in msg and "attachment block" in msg:
        msg = _INJECTED_ATTACHMENT_RE.sub(_INJECTED_ATTACHMENT_REPL, msg)
    return msg


class ColoredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        orig = (record.levelname, record.name, record.msg)
        try:
            lvl = record.levelno
            raw_msg = record.msg if isinstance(record.msg, str) and "\033[" not in record.msg else None
            if lvl == logging.DEBUG:
                record.levelname = f"{DIM}{BRIGHT_BLACK}{record.levelname:<7}{RESET}"
                record.name = f"{DIM}{BRIGHT_BLACK}{record.name}{RESET}"
                if raw_msg is not None:
                    record.msg = f"{DIM}{BRIGHT_BLACK}{raw_msg}{RESET}"
            elif lvl == logging.WARNING:
                record.levelname = f"{BOLD}{BRIGHT_YELLOW}{record.levelname:<7}{RESET}"
                record.name = f"{BRIGHT_CYAN}{record.name}{RESET}"
                if raw_msg is not None:
                    record.msg = f"{BRIGHT_YELLOW}{raw_msg}{RESET}"
            elif lvl >= logging.ERROR:
                badge = "\033[1;41;97m" if lvl >= logging.CRITICAL else f"{BOLD}{BRIGHT_RED}"
                record.levelname = f"{badge}{record.levelname:<7}{RESET}"
                record.name = f"{BRIGHT_CYAN}{record.name}{RESET}"
                if raw_msg is not None:
                    record.msg = f"{BOLD}{BRIGHT_RED}{raw_msg}{RESET}"
            else:
                record.levelname = f"{BRIGHT_GREEN}{record.levelname:<7}{RESET}"
                record.name = f"{BRIGHT_CYAN}{record.name}{RESET}"
                if raw_msg is not None:
                    record.msg = highlight_info_message(raw_msg)
            return super().format(record)
        finally:
            record.levelname, record.name, record.msg = orig

    def formatException(self, ei: Any) -> str:
        return f"{BRIGHT_RED}{super().formatException(ei)}{RESET}"


class PlainFileFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return ANSI_RE.sub("", super().format(record))


class SafeStreamHandler(logging.StreamHandler):

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
        except UnicodeEncodeError:
            try:
                msg = self.format(record)
                encoding = getattr(self.stream, "encoding", "utf-8") or "utf-8"
                safe_msg = msg.encode(encoding, errors="replace").decode(encoding)
                self.stream.write(safe_msg + self.terminator)
                self.flush()
            except Exception:
                self.handleError(record)

    def handleError(self, record: logging.LogRecord) -> None:
        exc_type, exc_val, _ = sys.exc_info()
        if (
            exc_type is not None
            and issubclass(exc_type, (ValueError, OSError))
            and "closed" in str(exc_val or "").lower()
        ):
            return
        super().handleError(record)


def _truthy_env(name: str) -> bool:
    return os.getenv(name, "").lower() in ("1", "true", "yes")


def _stringify_content(raw_content: Any) -> str:
    if raw_content is None:
        return "(empty)"
    if isinstance(raw_content, str):
        return raw_content
    if isinstance(raw_content, (list, dict)):
        try:
            return json.dumps(raw_content, indent=2, ensure_ascii=False)
        except Exception:
            return str(raw_content)
    return str(raw_content)


def format_model_payload(
    kwargs: dict[str, Any],
    call_type: str = "stream",
    max_chars_per_msg: int | None = None,
) -> str:
    if not isinstance(kwargs, dict):
        kwargs = {}
    messages: list[dict[str, Any]] = kwargs.get("messages") or []
    tools: list[dict[str, Any]] = kwargs.get("tools") or []

    if max_chars_per_msg is None:
        if _truthy_env("ZENITH_LOG_FULL_PAYLOAD"):
            max_chars_per_msg = 0
        else:
            try:
                max_chars_per_msg = int(os.getenv("ZENITH_LOG_PAYLOAD_MAX_CHARS", "50000"))
            except ValueError:
                max_chars_per_msg = 50000

    banner_w = 88
    div_double = f"{BRIGHT_CYAN}{'═' * banner_w}{RESET}"
    lines: list[str] = [
        "",
        div_double,
        f"{BOLD}{BRIGHT_CYAN}>>> LLM OUTBOUND PAYLOAD [{call_type}]{RESET} {BOLD}model={kwargs.get('model', 'unknown')}{RESET}",
        (
            f"    {BRIGHT_BLACK}Messages:{RESET} {BOLD}{len(messages)}{RESET} | "
            f"{BRIGHT_BLACK}Tools:{RESET} {BOLD}{len(tools)}{RESET} | "
            f"{BRIGHT_BLACK}Temp:{RESET} {kwargs.get('temperature')} | "
            f"{BRIGHT_BLACK}MaxTokens:{RESET} {kwargs.get('max_tokens')} | "
            f"{BRIGHT_BLACK}ToolChoice:{RESET} {kwargs.get('tool_choice')}"
        ),
        f"{BRIGHT_BLACK}{'─' * banner_w}{RESET}",
    ]

    total_msgs = len(messages)
    for idx, msg in enumerate(messages):
        is_final = idx == total_msgs - 1
        if not isinstance(msg, dict):
            lines.append(f"  {BRIGHT_BLACK}[MSG {idx + 1}/{total_msgs}]{RESET} {msg}")
            continue

        raw_role = str(msg.get("role") or "unknown").lower()
        role_color = ROLE_COLORS.get(raw_role, BRIGHT_WHITE)
        content_str = _stringify_content(msg.get("content"))
        chars_count = len(content_str)

        meta_parts = [
            f"{k}={msg[k]}" for k in ("name", "tool_call_id") if msg.get(k)
        ]
        meta_str = f" {BRIGHT_BLACK}{' '.join(meta_parts)}{RESET}" if meta_parts else ""

        if is_final:
            box_color = BRIGHT_GREEN if raw_role == "user" else BRIGHT_CYAN
            title = (
                f"★ FINAL OUTBOUND MESSAGE (Message {idx + 1}/{total_msgs}) "
                f"— [{raw_role.upper()}] ({chars_count:,} chars){meta_str}"
            )
            lines.extend([
                f"{box_color}╔{'═' * (banner_w - 2)}╗{RESET}",
                f"{box_color}║{RESET} {BOLD}{box_color}{title}{RESET}",
                f"{box_color}╚{'═' * (banner_w - 2)}╝{RESET}",
            ])
        else:
            lines.append(
                f"{BRIGHT_BLACK}[MSG {idx + 1}/{total_msgs}]{RESET} "
                f"{role_color}[{raw_role.upper()}]{RESET}{meta_str} "
                f"{BRIGHT_BLACK}({chars_count:,} chars){RESET}"
            )
            lines.append(f"{BRIGHT_BLACK}{'─' * 40}{RESET}")

        if max_chars_per_msg and max_chars_per_msg > 0 and chars_count > max_chars_per_msg:
            lines.extend([
                content_str[: max_chars_per_msg - 1000],
                (
                    f"\n{BRIGHT_YELLOW}... [Truncated {chars_count - max_chars_per_msg:,} chars. "
                    f"Set ZENITH_LOG_FULL_PAYLOAD=1 to view entire payload] ...{RESET}\n"
                ),
                content_str[-1000:],
            ])
        else:
            lines.append(content_str)

        tool_calls = msg.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            lines.append(f"  {BRIGHT_CYAN}Tool Calls ({len(tool_calls)}):{RESET}")
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    lines.append(f"    • {tc}")
                    continue
                func = tc.get("function") or {}
                func_args = func.get("arguments", "")
                try:
                    formatted_args = (
                        json.dumps(json.loads(func_args), ensure_ascii=False)
                        if isinstance(func_args, str) and func_args.strip().startswith(("{", "["))
                        else str(func_args)
                    )
                except Exception:
                    formatted_args = str(func_args)
                lines.append(
                    f"    {BRIGHT_BLUE}•{RESET} {BOLD}{func.get('name', 'unknown')}{RESET}"
                    f"({formatted_args}) {BRIGHT_BLACK}[id: {tc.get('id', '')}]{RESET}"
                )

        if is_final:
            lines.append(f"{box_color}{'─' * banner_w}{RESET}")
        elif idx < total_msgs - 1:
            lines.append("")

    if isinstance(tools, list) and tools:
        lines.append(f"{BOLD}{BRIGHT_CYAN}Registered Tools ({len(tools)}){RESET}")
        for tool in tools:
            if not isinstance(tool, dict):
                lines.append(f"  • {tool}")
                continue
            func = tool.get("function") or tool
            t_desc = _clamp_single_line((func.get("description") or "").strip().split("\n")[0])
            params = func.get("parameters") or {}
            props = list((params.get("properties") or {}).keys())
            reqs = set(params.get("required") or [])
            sig = f"({', '.join(p if p in reqs else f'{p}?' for p in props)})" if props else "()"
            lines.append(
                f"  {BRIGHT_BLUE}•{RESET} {BOLD}{func.get('name', 'unknown')}{RESET}{sig} "
                f"{BRIGHT_BLACK}— {t_desc}{RESET}"
            )

    lines.extend([div_double, ""])
    return "\n".join(lines)


def log_model_payload(
    logger: logging.Logger,
    kwargs: dict[str, Any],
    call_type: str = "stream",
) -> None:
    force_info = _truthy_env("ZENITH_LOG_PAYLOADS")
    if not logger.isEnabledFor(logging.DEBUG) and not force_info:
        return
    try:
        payload_text = format_model_payload(kwargs, call_type=call_type)
        (logger.info if force_info else logger.debug)(payload_text)
    except Exception as exc:
        model_name = kwargs.get("model") if isinstance(kwargs, dict) else "unknown"
        msgs_cnt = len(kwargs.get("messages") or []) if isinstance(kwargs, dict) else 0
        logger.warning(
            "Failed to format model payload: %s (model=%s, messages=%d)",
            exc,
            model_name,
            msgs_cnt,
        )


def _enable_windows_ansi() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def setup_logging(
    level: str | int | None = None,
    log_file: str | Path = "zenith_server.log",
) -> None:
    _enable_windows_ansi()
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    if level is None:
        resolved_level = getattr(logging, os.getenv("ZENITH_LOG_LEVEL", "INFO").upper(), logging.INFO)
    elif isinstance(level, str):
        resolved_level = getattr(logging, level.upper(), logging.INFO)
    else:
        resolved_level = level

    console_handler = SafeStreamHandler(sys.stdout)
    console_handler.setLevel(resolved_level)
    console_handler.setFormatter(
        ColoredFormatter(f"{BRIGHT_BLACK}%(asctime)s{RESET} [%(levelname)s] %(name)s: %(message)s")
    )

    file_handler = logging.FileHandler(str(log_file), mode="w", encoding="utf-8")
    file_handler.setLevel(resolved_level)
    file_handler.setFormatter(PlainFileFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)
    root_logger.handlers.clear()
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    for noisy in ("LiteLLM", "urllib3", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
