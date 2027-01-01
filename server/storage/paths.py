
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

HOME_ENV_VAR = "ZENITH_HOME"

__all__ = ["HOME_ENV_VAR", "StorageHome", "default_home", "project_slug", "resolve_home"]


def default_home() -> Path:
    from server.config.environment import ZENITH_HOME

    return Path(ZENITH_HOME).expanduser().resolve()


def resolve_home() -> Path:
    from server.config.environment import ZENITH_HOME

    raw = os.environ.get("ZENITH_HOME") or ZENITH_HOME
    return Path(raw).expanduser().resolve()


def project_slug(workspace_root: str) -> str:
    try:
        abs_path = str(Path(workspace_root).expanduser().resolve())
    except OSError:
        abs_path = str(workspace_root)
    slug = re.sub(r"[^A-Za-z0-9]", "-", abs_path).strip("-")
    return slug[:200] or "default"


class StorageHome:

    def __init__(self, root: Path | str | None = None) -> None:
        self.root: Path = Path(root).expanduser().resolve() if root else resolve_home()
        self.lock = asyncio.Lock()

        self.profile_path = self.root / "user_profile.json"
        self.catalog_path = self.root / "zenith_catalog.json"
        self.projects_dir = self.root / "projects"

    def ensure_layout(self) -> None:
        for d in (
            self.root,
            self.projects_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def project_dir(self, workspace_root: str) -> Path:
        return self.projects_dir / project_slug(workspace_root)

    def session_file(self, session_id: str, workspace_root: str) -> Path:
        safe = "".join(c for c in session_id if c.isalnum() or c in "-_")
        if not safe or safe != session_id:
            raise ValueError(f"Invalid session id: {session_id!r}")
        return self.project_dir(workspace_root) / f"{safe}.jsonl"

    def __repr__(self) -> str:
        return f"StorageHome({str(self.root)!r})"
