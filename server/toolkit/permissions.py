from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Literal

from server.domain.events import Event, EventKind

from .base import ToolContext, ToolMiddleware, ToolResult

PermissionDecision = Literal["allow", "deny"]
PermissionAction = Literal["allow", "ask", "deny"]


class PermissionManager:

    _ASK_TOOLS = frozenset(
        {
            "file_write",
            "file_edit",
            "file_delete",
            "file_move",
            "file_copy",
            "apply_patch",
            "bash",
        }
    )
    _READ_ONLY_TOOLS = frozenset(
        {
            "file_read",
            "file_stat",
            "glob",
            "grep",
            "list_dir",
            "job_output",
            "job_kill",
            "context_retrieve",
            "todo",
            "discover_capabilities",
            "get_tool_definition",
            "webfetch",
            "websearch",
        }
    )

    def __init__(self, config=None, timeout: float = 300.0) -> None:
        self._config = config
        self.timeout = timeout
        self._emitter: Callable[[str, Event], Awaitable[None]] | None = None
        self.pending: dict[str, dict] = {}
        self._futures: dict[str, asyncio.Future[PermissionDecision]] = {}
        self._session_allow: dict[str, set[str]] = {}
        self._session_deny: dict[str, set[str]] = {}

    def set_emitter(
        self, emitter: Callable[[str, Event], Awaitable[None]] | None
    ) -> None:
        self._emitter = emitter

    def action_for(
        self,
        tool_name: str,
        params: dict,
        mode: str,
        session_id: str | None = None,
    ) -> PermissionAction:
        del params, mode
        if session_id:
            if tool_name in self._session_deny.get(session_id, set()):
                return "deny"
            if tool_name in self._session_allow.get(session_id, set()):
                return "allow"

        if tool_name in self._READ_ONLY_TOOLS:
            return "allow"
        if (
            tool_name == "file_delete"
            and self._config is not None
            and getattr(self._config, "auto_risky", True) is False
        ):
            return "deny"
        if tool_name in self._ASK_TOOLS:
            return "ask"
        return "allow"

    def resolve(
        self,
        request_id: str,
        decision: PermissionDecision,
        *,
        remember: bool = False,
    ) -> bool:
        pending = self.pending.get(request_id)
        if pending is None:
            return False
        session_id = str(pending["session_id"])
        tool_name = str(pending["tool_name"])
        if remember:
            if decision == "allow":
                self._session_allow.setdefault(session_id, set()).add(tool_name)
                self._session_deny.setdefault(session_id, set()).discard(tool_name)
            else:
                self._session_deny.setdefault(session_id, set()).add(tool_name)
                self._session_allow.setdefault(session_id, set()).discard(tool_name)
        future = self._futures.pop(request_id, None)
        self.pending.pop(request_id, None)
        if future is not None and not future.done():
            future.set_result(decision)
        return True

    def resolve_session(
        self,
        session_id: str,
        decision: PermissionDecision,
    ) -> int:
        resolved = 0
        for request_id, pending in list(self.pending.items()):
            if (
                str(pending.get("session_id") or "") == session_id
                and self.resolve(request_id, decision, remember=False)
            ):
                resolved += 1
        return resolved

    async def request(
        self,
        *,
        session_id: str,
        tool_name: str,
        params: dict,
        timeout: float | None = None,
    ) -> PermissionDecision:
        action = self.action_for(tool_name, params, "build", session_id=session_id)
        if action == "allow":
            return "allow"
        if action == "deny":
            return "deny"
        if self._emitter is None:
            return "allow"

        request_id = f"perm_{uuid.uuid4().hex}"
        loop = asyncio.get_running_loop()
        future: asyncio.Future[PermissionDecision] = loop.create_future()
        self._futures[request_id] = future
        pending = {
            "request_id": request_id,
            "session_id": session_id,
            "tool_name": tool_name,
            "params": dict(params),
        }
        self.pending[request_id] = pending
        event = Event(
            kind=EventKind.PERMISSION_REQUEST,
            session_id=session_id,
            data=pending,
        )
        if self._emitter is not None:
            try:
                await self._emitter(session_id, event)
            except Exception:
                self.pending.pop(request_id, None)
                self._futures.pop(request_id, None)
                return "deny"

        try:
            return await asyncio.wait_for(
                future,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except TimeoutError:
            self.pending.pop(request_id, None)
            self._futures.pop(request_id, None)
            return "deny"


class PermissionMiddleware(ToolMiddleware):
    def __init__(self, manager: PermissionManager) -> None:
        self.manager = manager

    async def before_execute(
        self,
        name: str,
        params: dict,
        ctx: ToolContext,
    ) -> bool | ToolResult:
        decision = await self.manager.request(
            session_id=ctx.session_id or "",
            tool_name=name,
            params=params,
        )
        if decision == "allow":
            return True
        if decision == "deny":
            return ToolResult(
                success=False,
                error=f"Permission denied for tool '{name}'",
                stop_turn=False,
                metadata={
                    "permission": "deny",
                    "tool": name,
                },
            )
        return ToolResult(
            success=False,
            error=f"Permission not granted for tool '{name}'",
        )
