
from __future__ import annotations

import logging
import threading
from pathlib import Path

from pathspec import GitIgnoreSpec

from server.config.constants import (
    DEFAULT_ZENITH_IGNORE_CONTENT,
    ZENITH_IGNORE_FILE_NAME,
)

logger = logging.getLogger(__name__)


def ignore_file_path(workspace_root: str | Path) -> Path:
    return Path(workspace_root) / ZENITH_IGNORE_FILE_NAME


def ensure_ignore_file(workspace_root: str | Path) -> Path:
    path = ignore_file_path(workspace_root)
    try:
        if not path.exists():
            path.write_text(DEFAULT_ZENITH_IGNORE_CONTENT, encoding="utf-8")
            logger.info("Created %s from default template", path)
    except OSError as e:
        logger.warning("Could not write %s: %s", path, e)
    return path


def _normalize_rel(rel_path: str | Path) -> str:
    text = str(rel_path).replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text.strip("/")


class ZenithIgnoreMatcher:

    def __init__(self, workspace_root: str | Path) -> None:
        self._file = ignore_file_path(workspace_root)
        self._fingerprint: tuple[int, int] | None = None
        self._spec: GitIgnoreSpec | None = None
        self._loaded = False
        self.refresh()

    def refresh(self) -> None:
        try:
            stat = self._file.stat()
            fingerprint: tuple[int, int] | None = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            fingerprint = None
        if self._loaded and fingerprint == self._fingerprint:
            return
        self._fingerprint = fingerprint
        if fingerprint is None:
            self._spec = GitIgnoreSpec.from_lines(DEFAULT_ZENITH_IGNORE_CONTENT.splitlines())
            logger.info("%s absent; applying default ignore template in memory", self._file)
        else:
            try:
                lines = self._file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as e:
                logger.warning("Failed reading %s (%s); using defaults", self._file, e)
                lines = DEFAULT_ZENITH_IGNORE_CONTENT.splitlines()
            self._spec = GitIgnoreSpec.from_lines(lines)
        self._loaded = True

    def is_ignored(self, rel_path: str | Path) -> bool:
        normalized = _normalize_rel(rel_path)
        if not normalized or normalized == ZENITH_IGNORE_FILE_NAME:
            return False
        assert self._spec is not None
        return self._spec.match_file(normalized)

    def is_ignored_dir(self, rel_dir: str | Path) -> bool:
        normalized = _normalize_rel(rel_dir)
        if not normalized or normalized == ZENITH_IGNORE_FILE_NAME:
            return False
        assert self._spec is not None
        return self._spec.match_file(normalized + "/")


_matchers: dict[str, ZenithIgnoreMatcher] = {}
_cache_lock = threading.Lock()


def get_matcher(workspace_root: str | Path) -> ZenithIgnoreMatcher:
    key = str(Path(workspace_root).resolve())
    with _cache_lock:
        matcher = _matchers.get(key)
        if matcher is None:
            matcher = ZenithIgnoreMatcher(key)
            _matchers[key] = matcher
        return matcher


def blocked_as_missing(matcher: ZenithIgnoreMatcher, rel_path: str | Path) -> bool:
    matcher.refresh()
    if matcher.is_ignored(rel_path) or matcher.is_ignored_dir(rel_path):
        logger.info("Ignored by .zenithignore; reporting as not found: %s", rel_path)
        return True
    return False


def mutation_refusal(rel_path: str | Path) -> str:
    return (
        f"Path '{rel_path}' is excluded by {ZENITH_IGNORE_FILE_NAME} and cannot be "
        "written, edited or deleted. Write elsewhere, or remove the rule that "
        f"matches it from {ZENITH_IGNORE_FILE_NAME}."
    )

