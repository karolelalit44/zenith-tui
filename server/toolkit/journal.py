
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

MAX_JOURNALLED_BYTES = 8 * 1024 * 1024

MAX_ENTRIES_PER_SESSION = 500


@dataclass
class JournalEntry:

    seq: int
    tool: str
    path: str
    action: Literal["create", "modify", "delete"]
    at: float
    bytes_before: int
    bytes_after: int = 0
    before: bytes | None = field(default=None, repr=False)
    after: bytes | None = field(default=None, repr=False)
    content_omitted: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def describe(self) -> str:
        verb = {"create": "created", "modify": "modified", "delete": "deleted"}[self.action]
        detail = f"{self.bytes_before} -> {self.bytes_after} bytes"
        if self.content_omitted:
            detail += " (content too large to retain)"
        return f"#{self.seq} {verb} {self.path} ({detail})"


class MutationJournal:

    def __init__(self) -> None:
        self._entries: dict[str, list[JournalEntry]] = {}
        self._seq = 0
        self._lock = threading.Lock()

    def record(
        self,
        session_id: str,
        *,
        tool: str,
        path: Path,
        action: Literal["create", "modify", "delete"],
        before: bytes | None,
        after: bytes | None,
        extra: dict[str, Any] | None = None,
    ) -> JournalEntry:
        with self._lock:
            self._seq += 1
            keep = max(len(before or b""), len(after or b"")) <= MAX_JOURNALLED_BYTES
            entry = JournalEntry(
                seq=self._seq,
                tool=tool,
                path=str(path),
                action=action,
                at=time.time(),
                bytes_before=len(before or b""),
                bytes_after=len(after or b""),
                before=before if keep else None,
                after=after if keep else None,
                content_omitted=not keep,
                extra=dict(extra or {}),
            )
            log = self._entries.setdefault(session_id, [])
            log.append(entry)
            if len(log) > MAX_ENTRIES_PER_SESSION:
                del log[: len(log) - MAX_ENTRIES_PER_SESSION]
            return entry

    def entries(self, session_id: str, limit: int | None = None) -> list[JournalEntry]:
        with self._lock:
            log = list(self._entries.get(session_id, []))
        return log[-limit:] if limit else log

    def since(self, session_id: str, seq: int) -> list[JournalEntry]:
        with self._lock:
            return [e for e in self._entries.get(session_id, []) if e.seq > seq]

    def revert(self, session_id: str, seq: int) -> tuple[int, list[str], int]:
        targets = self.since(session_id, seq)
        restored: list[str] = []
        failed: list[str] = []
        for entry in reversed(targets):
            if entry.content_omitted or entry.extra.get("directory"):
                failed.append(entry.path)
                continue
            target = Path(entry.path)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                if entry.action == "create":
                    if target.exists():
                        target.unlink()
                elif entry.before is not None:
                    target.write_bytes(entry.before)
                else:
                    failed.append(entry.path)
                    continue
                restored.append(entry.path)
            except OSError:
                failed.append(entry.path)
        with self._lock:
            log = self._entries.get(session_id)
            if log is not None:
                self._entries[session_id] = [e for e in log if e.seq <= seq]
        return len(restored), failed, seq

    def turn_diff(self, session_id: str, since_seq: int = 0) -> list[JournalEntry]:
        return self.since(session_id, since_seq)

    def clear(self, session_id: str) -> None:
        with self._lock:
            self._entries.pop(session_id, None)

    def clear_all(self) -> None:
        with self._lock:
            self._entries.clear()


JOURNAL = MutationJournal()
