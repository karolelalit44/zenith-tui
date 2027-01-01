from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from server.config.constants import (
    MISSING_PATH_ENTRIES_KEY,
    MISSING_PATH_HINT_KEY,
    MISSING_PATH_HINT_LEAD,
    MISSING_PATH_HINT_MAX_ENTRIES,
    MISSING_PATH_KEY,
    MISSING_PATH_RECOVERABLE_KEY,
)


class MissingPathHint(TypedDict):

    recoverable_miss: bool
    missing_path: str
    workspace_entries: list[str]
    hint: str


assert set(MissingPathHint.__annotations__) == {
    MISSING_PATH_ENTRIES_KEY,
    MISSING_PATH_HINT_KEY,
    MISSING_PATH_KEY,
    MISSING_PATH_RECOVERABLE_KEY,
}, "MissingPathHint fields and the MISSING_PATH_* constants have drifted"


def workspace_path_hint(base: Path, requested: str | object) -> MissingPathHint:
    requested_text = str(requested or "")
    entries: list[str] = []
    try:
        for child in sorted(base.iterdir(), key=lambda p: p.name.lower()):
            if child.name.startswith("."):
                continue
            suffix = "/" if child.is_dir() else ""
            entries.append(f"{child.name}{suffix}")
            if len(entries) >= MISSING_PATH_HINT_MAX_ENTRIES:
                break
    except OSError:
        entries = []
    hint = MISSING_PATH_HINT_LEAD
    if entries:
        hint += ": " + ", ".join(entries)
    return MissingPathHint(
        recoverable_miss=True,
        missing_path=requested_text,
        workspace_entries=entries,
        hint=hint,
    )