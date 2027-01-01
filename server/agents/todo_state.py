from __future__ import annotations

import builtins
import threading
from dataclasses import dataclass, field
from typing import Any

_TODO_STATUSES = ("pending", "in_progress", "completed", "blocked", "cancelled")
_PRIORITIES = ("low", "medium", "high")

ACTIVE_TODO_STATUSES: frozenset[str] = frozenset({"pending", "in_progress"})
ACTIONABLE_TODO_STATUSES: frozenset[str] = ACTIVE_TODO_STATUSES | {"blocked"}

_TODO_STATUS_MARKERS = {
    "pending": "[ ]",
    "in_progress": "[~]",
    "completed": "[x]",
    "blocked": "[!]",
    "cancelled": "[-]",
}


def normalize_status(status: str | None) -> str:
    s = str(status or "").strip().lower().replace("-", "_").replace(" ", "_")
    if s in ("todo", "pending", "open", "queued", "not_started"):
        return "pending"
    if s in ("in_progress", "inprogress", "running", "active", "working"):
        return "in_progress"
    if s in ("completed", "done", "success", "finished", "resolved", "closed"):
        return "completed"
    if s in ("blocked", "waiting", "paused", "stalled"):
        return "blocked"
    if s in ("cancelled", "canceled", "aborted", "failed", "rejected"):
        return "cancelled"
    return "pending"


def render_todo_markdown(entries: list[dict] | list[TodoEntry]) -> str:
    lines = ["# Todos", ""]
    for entry in entries:
        data = entry.to_dict() if isinstance(entry, TodoEntry) else entry
        status = normalize_status(str(data.get("status") or "pending"))
        marker = _TODO_STATUS_MARKERS.get(status, "[ ]")
        title = str(data.get("title") or "untitled")
        suffix = ""
        priority = str(data.get("priority") or "medium")
        if priority != "medium":
            suffix += f" (priority: {priority})"
        notes = str(data.get("notes") or "").strip()
        if notes:
            suffix += f" — {notes}"
        lines.append(f"- {marker} {title}{suffix}")
    return "\n".join(lines) + "\n"


@dataclass
class TodoEntry:
    id: str
    title: str
    status: str = "pending"
    priority: str = "medium"
    order: int = 0
    depends_on: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "priority": self.priority,
            "order": self.order,
            "depends_on": list(self.depends_on),
            "notes": self.notes,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> TodoEntry:
        return TodoEntry(
            id=str(data.get("id") or ""),
            title=str(data.get("title") or ""),
            status=normalize_status(str(data.get("status") or "pending")),
            priority=str(data.get("priority") or "medium"),
            order=int(data.get("order") or 0),
            depends_on=[str(x) for x in (data.get("depends_on") or [])],
            notes=str(data.get("notes") or ""),
        )


class TodoState:
    def __init__(self, session_id: str) -> None:
        self._session_id = session_id
        self._entries: dict[str, TodoEntry] = {}
        self._next_id = 1

    def reset(self) -> None:
        self._entries.clear()
        self._next_id = 1

    def add(
        self,
        title: str,
        priority: str = "medium",
        status: str = "pending",
        depends_on: list[str] | None = None,
        notes: str = "",
        existing_id: str | None = None,
    ) -> TodoEntry:
        norm_status = normalize_status(status)
        if existing_id and existing_id in self._entries:
            entry = self._entries[existing_id]
            entry.title = title
            entry.status = norm_status
            entry.priority = priority if priority in _PRIORITIES else entry.priority
            if depends_on is not None:
                entry.depends_on = list(depends_on)
            if notes:
                entry.notes = notes
            return entry

        tid = existing_id if existing_id else f"t{self._next_id}"
        if not existing_id:
            self._next_id += 1
        entry = TodoEntry(
            id=tid,
            title=title,
            status=norm_status,
            priority=priority if priority in _PRIORITIES else "medium",
            order=len(self._entries),
            depends_on=list(depends_on or []),
            notes=notes,
        )
        self._entries[tid] = entry
        return entry

    def update(
        self,
        task_id: str,
        title: str | None = None,
        status: str | None = None,
        priority: str | None = None,
        notes: str | None = None,
    ) -> TodoEntry | None:
        entry = self._entries.get(task_id)
        if entry is None:
            return None
        if title is not None:
            entry.title = title
        if status is not None:
            entry.status = normalize_status(status)
        if priority is not None:
            entry.priority = priority if priority in _PRIORITIES else entry.priority
        if notes is not None:
            entry.notes = notes
        return entry

    def complete(self, task_id: str) -> TodoEntry | None:
        return self.update(task_id, status="completed")

    def remove(self, task_id: str) -> bool:
        if task_id not in self._entries:
            return False
        del self._entries[task_id]
        return True

    def get(self, task_id: str) -> TodoEntry | None:
        return self._entries.get(task_id)

    def list(self) -> builtins.list[TodoEntry]:
        return sorted(self._entries.values(), key=lambda e: e.order)

    def active(self, *, include_blocked: bool = True) -> builtins.list[TodoEntry]:
        statuses = ACTIONABLE_TODO_STATUSES if include_blocked else ACTIVE_TODO_STATUSES
        return [e for e in self.list() if e.status in statuses]

    def has_active(self, *, include_blocked: bool = True) -> bool:
        return bool(self.active(include_blocked=include_blocked))

    def snapshot(self) -> builtins.list[dict[str, Any]]:
        return [e.to_dict() for e in self.list()]

    def hydrate(self, entries: builtins.list[dict[str, Any]]) -> None:
        self._entries.clear()
        self._next_id = 1
        for data in entries or []:
            entry = TodoEntry.from_dict(data)
            self._entries[entry.id] = entry
            idx = int(entry.id[1:]) if entry.id.startswith("t") else 0
            self._next_id = max(self._next_id, idx + 1)


_STORE: dict[str, TodoState] = {}
_LOCK = threading.Lock()


def get_todo_state(session_id: str) -> TodoState:
    if not session_id:
        return _SESSIONLESS_TODO
    with _LOCK:
        state = _STORE.get(session_id)
        if state is None:
            state = TodoState(session_id)
            _STORE[session_id] = state
        return state


def reset_todo_state(session_id: str) -> None:
    if not session_id:
        return
    with _LOCK:
        state = _STORE.get(session_id)
        if state is not None:
            state.reset()


_SESSIONLESS_TODO = TodoState("__sessionless__")
