from __future__ import annotations

import hashlib
import logging
import threading
import time as _time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SessionFileRecord:
    path: str
    content_hash: str
    size: int
    writes: int = 0
    edits: int = 0
    last_read_at: float = 0.0
    last_edited_at: float = 0.0
    created_at: float = field(default_factory=_time.time)


_STORE: dict[str, dict[str, SessionFileRecord]] = {}
_READ_CACHE: dict[str, dict[str, dict]] = {}
_MAX_READ_CACHE_ENTRIES = 200
_LOCK = threading.Lock()


def _bound_entries(store: dict, session_id: str, cap: int) -> None:
    """Caller must hold ``_LOCK``."""
    entries = store.get(session_id)
    if entries is None:
        return
    while len(entries) > cap:
        entries.pop(next(iter(entries)))


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _session_map(session_id: str) -> dict[str, SessionFileRecord]:
    return _STORE.setdefault(session_id, {})


def record_read(session_id: str, path: str) -> None:
    now = _time.time()
    with _LOCK:
        rec = _session_map(session_id).get(path)
        if rec is None:
            rec = SessionFileRecord(path=path, content_hash="", size=0, last_read_at=now)
        else:
            rec.last_read_at = now
        _session_map(session_id)[path] = rec


def record_write(session_id: str, path: str, content: str) -> None:
    now = _time.time()
    c_hash = _content_hash(content)
    size = len(content.encode("utf-8"))
    with _LOCK:
        _cache_evict(session_id, path)
        rec = _session_map(session_id).get(path)
        if rec is None:
            rec = SessionFileRecord(
                path=path,
                content_hash=c_hash,
                size=size,
                writes=1,
                last_edited_at=now,
            )
        else:
            rec.content_hash = c_hash
            rec.size = size
            rec.writes += 1
            rec.last_edited_at = now
        _session_map(session_id)[path] = rec


def evict_file_cache(session_id: str, path: str) -> None:
    with _LOCK:
        _cache_evict(session_id, path)
        if session_id in _STORE:
            _STORE[session_id].pop(path, None)


def evict_read_cache_path(path: str) -> None:
    """Invalidate ``path`` across all sessions so background/delegated writes stay coherent."""
    with _LOCK:
        for paths in _READ_CACHE.values():
            paths.pop(path, None)


def is_identical_replay(session_id: str, path: str, content: str) -> bool:
    with _LOCK:
        rec = _session_map(session_id).get(path)
        if rec is None or not rec.content_hash:
            return False
        return rec.content_hash == _content_hash(content)


def _cache_evict(session_id: str, path: str) -> None:
    paths = _READ_CACHE.get(session_id)
    if paths is not None:
        paths.pop(path, None)


def cache_file_read(
    session_id: str,
    path: str,
    offset: int,
    limit: int,
    output: str,
    mtime_ns: int,
    size: int,
    total_lines: int,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Cache slice keyed by resolved ``path`` and ``(mtime_ns, size)`` stat fingerprint."""
    with _LOCK:
        entry = _READ_CACHE.get(session_id, {}).get(path)
        if entry is None or entry.get("mtime_ns") != mtime_ns or entry.get("size") != size:
            entry = {
                "mtime_ns": mtime_ns,
                "size": size,
                "total_lines": total_lines,
                "slices": {},
                "history": [],
            }
            _READ_CACHE.setdefault(session_id, {})[path] = entry
        entry["total_lines"] = total_lines
        entry["slices"][(offset, limit)] = {
            "output": output,
            "metadata": dict(metadata or {}),
        }
        if (offset, limit) not in entry["history"]:
            entry["history"].append((offset, limit))
        _bound_entries(_READ_CACHE, session_id, _MAX_READ_CACHE_ENTRIES)


def get_cached_read_entry(
    session_id: str, path: str, offset: int, limit: int, mtime_ns: int, size: int
) -> dict[str, Any] | None:
    with _LOCK:
        entry = _READ_CACHE.get(session_id, {}).get(path)
        if entry is None:
            return None
        if entry.get("mtime_ns") != mtime_ns or entry.get("size") != size:
            _cache_evict(session_id, path)
            return None
        slice_entry = entry.get("slices", {}).get((offset, limit))
        if slice_entry is None:
            return None
        slice_entry["count"] = slice_entry.get("count", 0) + 1
        return slice_entry


def get_cached_read(
    session_id: str, path: str, offset: int, limit: int, mtime_ns: int, size: int
) -> str | None:
    slice_entry = get_cached_read_entry(session_id, path, offset, limit, mtime_ns, size)
    if slice_entry is None:
        return None
    return str(slice_entry.get("output", ""))


def get_read_history(session_id: str, path: str) -> list[tuple[int, int]]:
    with _LOCK:
        entry = _READ_CACHE.get(session_id, {}).get(path)
        if entry is None:
            return []
        return list(entry.get("history", []))


def is_range_covered(
    session_id: str, path: str, offset: int, limit: int, mtime_ns: int | None = None, size: int | None = None
) -> bool:
    return covering_slice_for(session_id, path, offset, limit, mtime_ns=mtime_ns, size=size) is not None


def covering_slice_for(
    session_id: str, path: str, offset: int, limit: int, mtime_ns: int | None = None, size: int | None = None
) -> tuple[int, int] | None:
    with _LOCK:
        entry = _READ_CACHE.get(session_id, {}).get(path)
        if entry is None:
            return None
        if mtime_ns is not None and entry.get("mtime_ns") != mtime_ns:
            _cache_evict(session_id, path)
            return None
        if size is not None and entry.get("size") != size:
            _cache_evict(session_id, path)
            return None
        end = offset + limit
        for h_off, h_lim in entry.get("history", []):
            if h_off <= offset and h_off + h_lim >= end:
                return (h_off, h_lim)
        return None


def reset_session(session_id: str) -> None:
    with _LOCK:
        _STORE.pop(session_id, None)
        _READ_CACHE.pop(session_id, None)

