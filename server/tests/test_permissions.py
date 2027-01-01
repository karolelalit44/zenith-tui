import asyncio

import pytest

from server.domain.events import EventKind
from server.toolkit.permissions import PermissionManager


@pytest.mark.asyncio
async def test_mutating_tools_default_to_ask():
    manager = PermissionManager()

    assert manager.action_for("file_read", {}, "build") == "allow"
    assert manager.action_for("file_write", {"path": "a.txt"}, "build") == "ask"
    assert manager.action_for("file_delete", {"path": "a.txt"}, "build") == "ask"
    assert manager.action_for("bash", {"command": "echo ok"}, "build") == "ask"


@pytest.mark.asyncio
async def test_permission_request_can_be_approved_and_remembered():
    events = []

    async def emit(session_id, event):
        events.append((session_id, event))

    manager = PermissionManager()
    manager.set_emitter(emit)

    task = asyncio.create_task(
        manager.request(
            session_id="session-1",
            tool_name="file_edit",
            params={"path": "main.py"},
        )
    )
    await asyncio.sleep(0)

    assert len(events) == 1
    session_id, event = events[0]
    assert session_id == "session-1"
    assert event.kind == EventKind.PERMISSION_REQUEST
    request_id = event.data["request_id"]

    assert manager.resolve(request_id, "allow", remember=True) is True
    assert await task == "allow"
    assert manager.action_for(
        "file_edit",
        {"path": "main.py"},
        "build",
        session_id="session-1",
    ) == "allow"


@pytest.mark.asyncio
async def test_permission_request_can_be_denied():
    manager = PermissionManager()
    async def emit(session_id, event):
        return None
    manager.set_emitter(emit)
    task = asyncio.create_task(
        manager.request(
            session_id="session-2",
            tool_name="file_delete",
            params={"path": "precious.txt"},
            timeout=1,
        )
    )
    await asyncio.sleep(0)

    pending = list(manager.pending.values())
    assert len(pending) == 1
    request_id = pending[0]["request_id"]
    assert manager.resolve(request_id, "deny", remember=False) is True
    assert await task == "deny"


@pytest.mark.asyncio
async def test_cancel_resolves_all_pending_requests_for_session():
    manager = PermissionManager()
    async def emit(session_id, event):
        return None
    manager.set_emitter(emit)
    task = asyncio.create_task(
        manager.request(
            session_id="session-cancel",
            tool_name="file_write",
            params={"path": "probe.txt"},
        )
    )
    await asyncio.sleep(0)
    assert manager.resolve_session("session-cancel", "deny") == 1
    assert await task == "deny"


@pytest.mark.asyncio
async def test_permission_request_times_out():
    manager = PermissionManager()
    async def emit(session_id, event):
        return None
    manager.set_emitter(emit)
    decision = await manager.request(
        session_id="session-3",
        tool_name="apply_patch",
        params={"patch": "*** Begin Patch"},
        timeout=0.01,
    )
    assert decision == "deny"
