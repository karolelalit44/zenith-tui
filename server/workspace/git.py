from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from server.config.environment import ZENITH_GIT_TIMEOUT

logger = logging.getLogger(__name__)


def _git_timeout() -> int:
    return ZENITH_GIT_TIMEOUT


class GitOps:
    def __init__(self, workspace_root: str) -> None:
        self.root = Path(workspace_root).resolve()
        self._git_root: Path | None = None

    def find_git_root(self) -> Path | None:
        if self._git_root is not None:
            return self._git_root
        current = self.root
        while current != current.parent:
            if (current / ".git").exists():
                self._git_root = current
                return current
            current = current.parent
        return None

    def is_git_repo(self) -> bool:
        return self.find_git_root() is not None

    def _run(self, *args: str, timeout: int | None = None) -> tuple[int, str, str]:
        root = self.find_git_root()
        if not root:
            return (-1, "", "Not a git repository")
        if timeout is None:
            timeout = _git_timeout()
        try:
            result = subprocess.run(
                ["git"] + list(args),
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            return (result.returncode, result.stdout, result.stderr)
        except FileNotFoundError:
            return (-1, "", "git executable not found")
        except subprocess.TimeoutExpired:
            return (-1, "", f"git command timed out after {timeout}s")

    def diff_path(self, file_path: str) -> str:
        if not self.is_git_repo():
            return ""
        code, stdout, _ = self._run("diff", "--", file_path)
        if code != 0:
            return ""
        if stdout:
            return stdout
        status_code, status_out, _ = self._run("status", "--porcelain", "--", file_path)
        if status_code != 0:
            return ""
        untracked = any(line.startswith("??") for line in status_out.splitlines())
        if not untracked:
            return ""
        add_code, _, _ = self._run("add", "-N", "--", file_path)
        if add_code != 0:
            return ""
        diff_code, diff_out, _ = self._run("diff", "--", file_path)
        return diff_out if diff_code == 0 else ""

