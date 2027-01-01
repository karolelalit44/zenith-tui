from __future__ import annotations

from server.agents.context import ContextManager
from server.agents.context_slots import ContextSlotRegistry
from server.config.constants import DEFAULT_CONTEXT_WINDOW
from server.config.settings import AppSettings
from server.domain.message import Message


def _slot(name: str, content: str) -> tuple[str, str, tuple[dict, ...]]:
    return (name, "system", ({"role": "system", "content": content},))


def test_slot_registry_only_updates_changed_slots():
    registry = ContextSlotRegistry()

    initial = registry.refresh_slots(
        "session-a",
        (
            _slot("system", "SYSTEM"),
            _slot("plan", "PLAN 1"),
            _slot("summary", "SUMMARY"),
        ),
    )
    assert initial.added == ("system", "plan", "summary")
    assert initial.changed == ()
    assert registry.get_slot("session-a", "plan").revision == 1

    unchanged = registry.refresh_slots(
        "session-a",
        (
            _slot("system", "SYSTEM"),
            _slot("plan", "PLAN 1"),
            _slot("summary", "SUMMARY"),
        ),
    )
    assert unchanged.unchanged == ("system", "plan", "summary")
    assert unchanged.changed == ()
    assert registry.get_slot("session-a", "plan").revision == 1

    refreshed = registry.refresh_slots(
        "session-a",
        (
            _slot("system", "SYSTEM"),
            _slot("plan", "PLAN 2"),
            _slot("summary", "SUMMARY"),
        ),
    )
    assert refreshed.changed == ("plan",)
    assert refreshed.unchanged == ("system", "summary")
    assert registry.get_slot("session-a", "plan").revision == 2


def test_slot_registry_removes_absent_slots_and_keeps_session_scoped_state():
    registry = ContextSlotRegistry()
    registry.refresh_slots("session-a", (_slot("system", "A"), _slot("plan", "P")))
    registry.refresh_slots("session-b", (_slot("system", "B"),))

    diff = registry.refresh_slots("session-a", (_slot("system", "A"),))

    assert diff.removed == ("plan",)
    assert registry.get_slot("session-a", "plan") is None
    assert registry.get_slot("session-b", "system").content == "B"


def test_context_manager_build_refreshes_plan_summary_and_history_independently():
    ctx = ContextManager(
        AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
    )
    history = [
        Message(session_id="slot-session", role="user", content="Hello"),
        Message(session_id="slot-session", role="assistant", content="Hi"),
    ]

    ctx.build_messages(
        history,
        "SYSTEM",
        "Turn 1",
        "gpt-4",
        summary="SUMMARY",
        plan_block="PLAN 1",
        session_id="slot-session",
    )
    initial = ctx.get_context_slot_diff("slot-session")
    assert "system" in initial.added
    assert "plan" in initial.added
    assert "summary" in initial.added
    assert "history" in initial.added
    assert "user" in initial.added

    ctx.build_messages(
        history,
        "SYSTEM",
        "Turn 2",
        "gpt-4",
        summary="SUMMARY",
        plan_block="PLAN 2",
        session_id="slot-session",
    )
    refreshed = ctx.get_context_slot_diff("slot-session")
    assert refreshed.changed == ("plan", "user")
    assert refreshed.unchanged == ("system", "summary", "history")

    assert ctx.get_context_slot("slot-session", "plan").revision == 2
    assert ctx.get_context_slot("slot-session", "summary").revision == 1


def test_context_manager_tracks_named_prefix_slots_for_rebuild_boundaries():
    ctx = ContextManager(
        AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
    )

    ctx.build_messages(
        [],
        "SYSTEM",
        "Hello",
        "gpt-4",
        summary="SUMMARY",
        plan_block="PLAN",
    )
    assert ctx.required_prefix_length() == 3

    ctx.build_messages(
        [],
        "SYSTEM",
        "Hello",
        "gpt-4",
        summary="SUMMARY",
        plan_block="PLAN",
        use_system_prompt=False,
    )
    assert ctx.required_prefix_length() == 0


def test_slot_registry_clear_scope_removes_session_state():
    registry = ContextSlotRegistry()
    registry.refresh_slots("session-a", (_slot("system", "A"),))
    assert registry.get_slot("session-a", "system") is not None

    registry.clear_scope("session-a")

    assert registry.get_slot("session-a", "system") is None
    assert registry.compose_messages("session-a") == []


def test_slot_registry_evicts_oldest_unbounded_session_state():
    registry = ContextSlotRegistry(max_scopes=8)

    for index in range(10):
        registry.refresh_slots(f"session-{index}", (_slot("system", str(index)),))

    assert registry.get_slot("session-0", "system") is None
    assert registry.get_slot("session-1", "system") is None
    assert registry.get_slot("session-9", "system") is not None
