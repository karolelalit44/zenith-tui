from __future__ import annotations

import asyncio
import logging
import platform
import re
from typing import Any

from server.config.constants import (
    BASH_TOOL_COMMAND_PARAM_UNIX,
    BASH_TOOL_COMMAND_PARAM_WINDOWS,
    BASH_TOOL_DESCRIPTION_UNIX,
    BASH_TOOL_DESCRIPTION_WINDOWS,
    BASH_WORKDIR_PARAM,
    BUILD_MODE,
    CONCURRENCY_GROUP_SHELL,
    COST_CLASS_HIGH,
    DEFAULT_BASH_TIMEOUT_MS,
    LATENCY_CLASS_HIGH,
    RISK_MEDIUM,
    TOOL_DOMAIN_EXECUTION,
)
from server.shell_runner import run_shell_command_streamed

from ..base import BaseTool, ToolResult
from .background import get_background_manager

logger = logging.getLogger(__name__)


def _is_windows() -> bool:
    return platform.system() == "Windows"



_PS_LISTING = re.compile(r"(?:^|[;|&]|\b)(?:Get-ChildItem|gci|dir|ls)\b", re.IGNORECASE)
_PS_RECURSE = re.compile(r"-(?:Recurs|r)e?(?![a-z])", re.IGNORECASE)
_PS_LIMIT = re.compile(
    r"-First\s+\d+|-TotalCount\s+\d+|-Head\s+\d+|Select-Object\s+-First\s+\d+", re.IGNORECASE
)
_TREE_CMD = re.compile(r"(?:^|[;|&])\s*tree\b")

_UNIX_RECURSIVE_LS = re.compile(r"(?:^|[;|&])\s*(?:ls|ll)\s+(?=[^;|&]*-[^;|&]*R\b)[^;|&]*")
_UNIX_HEAD_PIPE = re.compile(r"\|\s*head\b|\|\s*Select-Object\s+-First\s+\d+", re.IGNORECASE)
_FIND_AT_ROOT = re.compile(
    r"(?:^|[;|&])\s*find\s+(?:\.|\"\.\"|'.'|\./)?\s*(?:$|[;|&]|-)", re.IGNORECASE
)
_FIND_MAXDEPTH = re.compile(r"-maxdepth\s+\d+", re.IGNORECASE)

_RECURSE_REFUSAL = (
    "Refused: unbounded recursive listing would enumerate the ENTIRE workspace. "
    "Scope it instead, e.g.: 'Get-ChildItem <subdir> -Recurse -File | Select-Object "
    "-First 50 FullName' or 'find <subdir> -maxdepth 2' - or use the glob/list_dir "
    "tools, which respect ignore rules."
)


def _assess_enumeration(command: str, workspace_root: str) -> str | None:
    stripped = command.strip()
    if not stripped:
        return None

    limited = bool(_PS_LIMIT.search(stripped)) or bool(_UNIX_HEAD_PIPE.search(stripped))

    if _TREE_CMD.search(stripped) and not _UNIX_HEAD_PIPE.search(stripped):
        return (
            "Refused: 'tree' enumerates the ENTIRE workspace subtree. "
            "This workspace is far too large to list wholesale. Use 'list_dir' "
            "for a single directory, or a scoped listing like: "
            "Get-ChildItem <subdir> | Select-Object Name"
        )

    if (
        (_PS_LISTING.search(stripped) or _UNIX_RECURSIVE_LS.search(stripped))
        and (_PS_RECURSE.search(stripped) or _UNIX_RECURSIVE_LS.search(stripped))
        and not limited
    ):
        return _RECURSE_REFUSAL

    if _FIND_AT_ROOT.search(stripped) and not _FIND_MAXDEPTH.search(stripped) and not limited:
        return (
            "Refused: unscoped 'find .' walks the ENTIRE workspace. Add -maxdepth, "
            "scope to a subdirectory, or pipe through 'head'."
        )
    return None

_DIRECT_FILE_READ_POSIX = re.compile(
    r"^\s*cat\s+['\"]?([^\s|><;]+)['\"]?\s*$",
    re.IGNORECASE,
)
_DIRECT_FILE_READ_WINDOWS = re.compile(
    r"^\s*(?:cat|type|Get-Content|gc)\s+['\"]?([^\s|><;]+)['\"]?(?:\s+-(?:TotalCount|First|Head)\s+\d+)?\s*$",
    re.IGNORECASE,
)


def _assess_direct_file_read(command: str) -> str | None:
    stripped = command.strip()
    pattern = _DIRECT_FILE_READ_WINDOWS if _is_windows() else _DIRECT_FILE_READ_POSIX
    m = pattern.match(stripped)
    if m:
        path = m.group(1)
        return (
            f"Refused: Do not use shell commands to read files ('{path}'). "
            f"Use the dedicated 'file_read' tool with path='{path}'."
        )
    return None



_LIST_DIR_BYPASS = re.compile(
    r"^\s*(?:ls|dir|ll|gci|Get-ChildItem|Get-Item)\b",
    re.IGNORECASE,
)
_FILE_VIEW_BYPASS = re.compile(
    r"^\s*(?:head|tail|less|more|bat|Get-Content|gc)\b",
    re.IGNORECASE,
)
_FILE_VIEW_OPERAND = re.compile(r"[^\s|;<>]+")
_FILE_VIEW_NUMERIC = re.compile(r"^\d+(?:\.\d+)?$")
_GREP_BYPASS = re.compile(
    r"^\s*(?:grep|egrep|fgrep|rg|ag|ack|Select-String|findstr)\b",
    re.IGNORECASE,
)
_GLOB_BYPASS = re.compile(
    r"^\s*find\b.*-name\b",
    re.IGNORECASE,
)
_SHELL_WRITE_BYPASS = re.compile(
    r"^\s*(?:New-Item|touch|Set-Content|Add-Content|Out-File)\b",
    re.IGNORECASE,
)
_ECHO_REDIRECT_BYPASS = re.compile(
    r"^\s*(?:echo|Write-Output|printf)\b[^|;]*[>]{1,2}\s*\S+",
    re.IGNORECASE,
)
_SED_AWK_INPLACE_BYPASS = re.compile(
    r"^\s*(?:sed|awk)\b[^|;]*\s-i\b",
    re.IGNORECASE,
)
_MOVE_BYPASS = re.compile(
    r"^\s*(?:mv|move|Move-Item|ren|rename)\b",
    re.IGNORECASE,
)
_COPY_BYPASS = re.compile(
    r"^\s*(?:cp|copy|Copy-Item)\b",
    re.IGNORECASE,
)
_DELETE_BYPASS = re.compile(
    r"^\s*(?:rm|rmdir|del|erase|Remove-Item|ri|rd)\b",
    re.IGNORECASE,
)
_STAT_BYPASS = re.compile(
    r"^\s*(?:stat|wc|md5sum|sha256sum|Get-FileHash|file)\b",
    re.IGNORECASE,
)
_APPEND_REDIRECT_BYPASS = re.compile(
    r"^\s*(?:echo|Write-Output|printf)\b[^|;]*>>\s*\S+",
    re.IGNORECASE,
)


def _extract_shell_patch(command: str) -> str | None:
    stripped = command.strip()
    if "*** Begin Patch" not in stripped:
        return None
    match = _PATCH_HEREDOC.fullmatch(stripped)
    if not match:
        return None
    body = match.group("body")
    return body if "*** Begin Patch" in body else None


_PATCH_HEREDOC = re.compile(
    r"""^\s*(?:apply_patch|applypatch|apply-patch)\s*<<-?\s*(?P<q>['"]?)(?P<tag>\w+)(?P=q)\s*
        (?P<body>.*?)
        \s*(?P=tag)\s*$""",
    re.VERBOSE | re.DOTALL,
)


def _assess_dedicated_tool_bypass(command: str) -> str | None:
    stripped = command.strip()
    if not stripped:
        return None
    segments = [s.strip() for s in re.split(r"[|;&]+", stripped) if s.strip()]
    for seg in segments:
        if _LIST_DIR_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'ls/dir/Get-ChildItem/Get-Item' for listing. "
                "Use dedicated 'list_dir' for a single directory or 'glob' for pattern search. "
                "Example: list_dir(path='server') or glob(pattern='**/*.py', path='server')."
            )
        if _FILE_VIEW_BYPASS.match(seg):
            operands = [t for t in _FILE_VIEW_OPERAND.findall(seg)[1:] if not t.startswith("-")]
            if not any(not _FILE_VIEW_NUMERIC.match(o) for o in operands):
                continue
            path = next(o for o in operands if not _FILE_VIEW_NUMERIC.match(o))
            return (
                f"Refused: Do not use shell file viewers for reading. "
                f"Use dedicated 'file_read' tool. Example: file_read(path='{path}')."
            )
        if _GREP_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'grep/rg/ag/Select-String' for code search. "
                "Use dedicated 'grep' tool. Example: grep(pattern='def foo', path='server', include='*.py')."
            )
        if _GLOB_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'find -name' for file discovery. "
                "Use dedicated 'glob' tool. Example: glob(pattern='**/*.py', path='server')."
            )
        if _SHELL_WRITE_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'New-Item/touch/Set-Content/Out-File' for file creation. "
                "Use dedicated 'file_write' (new file) or 'file_edit' (existing file)."
            )
        if _APPEND_REDIRECT_BYPASS.match(seg):
            return (
                "Refused: Do not use shell '>>' redirection to append to a file. "
                "Use dedicated 'file_write' with mode='append'. "
                "Example: file_write(path='log.txt', content='...', mode='append')."
            )
        if _ECHO_REDIRECT_BYPASS.match(seg):
            return (
                "Refused: Do not use shell redirection 'echo > file' for file creation. "
                "Use dedicated 'file_write' tool. Example: file_write(path='path/to/file', content='...')."
            )
        if _SED_AWK_INPLACE_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'sed -i / awk -i' for file editing. "
                "Use dedicated 'file_edit' with old_content/new_content, or "
                "start_line/end_line to address a region by position."
            )
        if _MOVE_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'mv' to move or rename a file. "
                "Use dedicated 'file_move', which refuses to overwrite an existing "
                "destination and can be reverted. "
                "Example: file_move(path='a.ts', to='b.ts')."
            )
        if _COPY_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'cp' to copy a file. "
                "Use dedicated 'file_copy', which refuses to overwrite an existing "
                "destination. Example: file_copy(path='a.ts', to='b.ts')."
            )
        if _DELETE_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'rm/rmdir/Remove-Item' to delete a file or "
                "directory. Use dedicated 'file_delete', which blocks deleting the "
                "workspace root, refuses to recurse through a symlink out of the "
                "workspace, and records the removed content so the deletion is "
                "reversible. Example: file_delete(path='build/')."
            )
        if _STAT_BYPASS.match(seg):
            return (
                "Refused: Do not use shell 'stat/wc/md5sum/sha256sum' to inspect a file. "
                "Use dedicated 'file_stat', which reports size, line count, type and a "
                "content hash in one call, and whose hash the mutating tools accept as "
                "an 'expected_sha256' drift guard. Example: file_stat(path='a.ts')."
            )
    return None


class BashTool(BaseTool):
    name = "bash"

    @property
    def description(self) -> str:  # type: ignore[override]
        return BASH_TOOL_DESCRIPTION_WINDOWS if _is_windows() else BASH_TOOL_DESCRIPTION_UNIX

    capability_id = "command_execution"
    requires_mode = BUILD_MODE
    read_only = False
    timeout_ms = DEFAULT_BASH_TIMEOUT_MS
    concurrency_group = CONCURRENCY_GROUP_SHELL
    domains = (TOOL_DOMAIN_EXECUTION,)
    search_terms = (
        "shell",
        "bash",
        "command",
        "run",
        "execute",
        "terminal",
    )
    risk_level = RISK_MEDIUM
    cost_class = COST_CLASS_HIGH
    latency_class = LATENCY_CLASS_HIGH

    def __init__(self, timeout: int = 30) -> None:
        self.timeout = timeout

    def get_schema(self) -> dict:
        command_desc = (
            BASH_TOOL_COMMAND_PARAM_WINDOWS if _is_windows() else BASH_TOOL_COMMAND_PARAM_UNIX
        )
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": command_desc},
                "timeout": {"type": "integer", "description": "Timeout seconds", "default": 30},
                "run_in_background": {
                    "type": "boolean",
                    "description": "Run in background",
                    "default": False,
                },
            },
            "required": ["command"],
        }

    async def execute(self, params: dict[str, Any], workspace_root: str) -> ToolResult:
        command = params.get("command", "")
        workdir = params.get(BASH_WORKDIR_PARAM) or workspace_root
        timeout = params.get("timeout", self.timeout)
        run_in_background = params.get("run_in_background", False)
        if not command.strip():
            return ToolResult(success=False, error="No command provided")
        dedicated = _assess_dedicated_tool_bypass(command)
        if dedicated:
            return ToolResult(success=False, error=dedicated)
        refusal = _assess_enumeration(command, workspace_root)
        if refusal:
            from server.workspace.index import get_workspace_stats

            try:
                stats = get_workspace_stats(workspace_root)
                detail = (
                    f" Workspace has ~{stats.total_files} files ({stats.describe_top_level()})."
                )
            except Exception:
                detail = ""
            return ToolResult(success=False, error=f"{refusal}{detail}")
        read_refusal = _assess_direct_file_read(command)
        if read_refusal:
            return ToolResult(success=False, error=read_refusal)
        patch_text = _extract_shell_patch(command)
        if patch_text is not None:
            from .apply_patch import ApplyPatchTool

            return await ApplyPatchTool().execute({"patch": patch_text}, workdir)
        if run_in_background:
            return await self._start_background(command, workdir, params.get("description", ""))
        return await self._execute_streamed(command, workdir, timeout)

    async def _execute_streamed(self, command: str, workdir: str, timeout: int) -> ToolResult:
        chunks: list[str] = []
        stderr_chunks: list[str] = []
        exit_code: int | None = None
        try:
            async for event in run_shell_command_streamed(command, cwd=workdir, timeout=timeout):
                if event.kind in ("stdout", "stderr"):
                    chunks.append(event.data)
                    if event.kind == "stderr":
                        stderr_chunks.append(event.data)
                elif event.kind == "exit":
                    exit_code = event.exit_code
        except TimeoutError:
            return ToolResult(success=False, error=f"Command timed out after {timeout}s")
        except RuntimeError as exc:
            return ToolResult(success=False, error=str(exc))

        output = "".join(chunks)
        return ToolResult(
            success=exit_code == 0,
            output=output,
            error="" if exit_code == 0 else output,
            metadata={"exit_code": exit_code, "stderr_len": len("".join(stderr_chunks))},
        )

    async def _start_background(self, command: str, workdir: str, description: str) -> ToolResult:
        manager = get_background_manager()
        job = await manager.start(command, workdir, description)
        try:
            await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass
        output = manager.get_output(job.id)
        if output is None:
            return ToolResult(success=False, error="Failed to start background job")
        if job.done:
            manager.remove(job.id)
            return ToolResult(
                success=job.exit_code == 0,
                output=output,
                error="" if job.exit_code == 0 else output,
                metadata={"exit_code": job.exit_code, "background": False, "job_id": job.id},
            )
        return ToolResult(
            success=True,
            output=f"Background job started with ID: {job.id}\nCommand: {command}\n\nUse job_output tool to view output or job_kill to terminate.",
            metadata={"background": True, "job_id": job.id},
        )
