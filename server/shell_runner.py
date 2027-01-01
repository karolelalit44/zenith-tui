"""Platform-shell subprocess runner.

Windows commands must execute through PowerShell via ``create_subprocess_exec`` so
``cmd.exe`` does not pre-parse pipes or PowerShell variables (``$_``).
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import shutil
import signal
import time as _time
from collections.abc import AsyncIterator
from dataclasses import dataclass

logger = logging.getLogger(__name__)

_IS_WINDOWS = platform.system() == "Windows"


def _kill_process_tree(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                process.kill()
            except ProcessLookupError:
                pass
        return
    process.kill()


def resolve_shell() -> str | None:
    if _IS_WINDOWS:
        return shutil.which("pwsh") or shutil.which("powershell")
    return shutil.which("bash")


async def run_shell_command(
    command: str,
    *,
    cwd: str | None = None,
    stdin=asyncio.subprocess.PIPE,
    stdout=asyncio.subprocess.PIPE,
    stderr=asyncio.subprocess.PIPE,
) -> asyncio.subprocess.Process:
    if _IS_WINDOWS:
        shell = resolve_shell()
        if not shell:
            raise RuntimeError(
                "PowerShell (powershell/pwsh) was not found on PATH; "
                "cannot execute Windows commands safely."
            )
        return await asyncio.create_subprocess_exec(
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            cwd=cwd,
        )
    return await asyncio.create_subprocess_shell(
        command,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
        cwd=cwd,
        start_new_session=True,
    )


@dataclass
class ShellStreamEvent:
    kind: str
    data: str
    exit_code: int | None = None


async def run_shell_command_streamed(
    command: str,
    *,
    cwd: str | None = None,
    timeout: float | None = None,
) -> AsyncIterator[ShellStreamEvent]:
    process = await run_shell_command(command, cwd=cwd)
    out_q: asyncio.Queue[tuple[str, str, str | None]] = asyncio.Queue()

    async def _pump(reader: asyncio.StreamReader, kind: str) -> None:
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                await out_q.put(("data", kind, chunk.decode("utf-8", errors="replace")))
        except asyncio.CancelledError:
            pass
        finally:
            await out_q.put(("eof", kind, None))

    reader_tasks = [
        asyncio.create_task(_pump(reader, kind))
        for kind, reader in (("stdout", process.stdout), ("stderr", process.stderr))
        if reader is not None
    ]
    wait_task = asyncio.create_task(process.wait())
    eofs: set[str] = set()
    try:
        deadline = _time.monotonic() + timeout if timeout else None
        while True:
            if deadline is not None:
                remaining = deadline - _time.monotonic()
                if remaining <= 0:
                    _kill_process_tree(process)
                    raise TimeoutError(f"command timed out after {timeout}s")
                pending = asyncio.ensure_future(out_q.get())
                done, _ = await asyncio.wait({pending}, timeout=remaining)
                if pending not in done:
                    pending.cancel()
                    _kill_process_tree(process)
                    raise TimeoutError(f"command timed out after {timeout}s")
                ev = pending.result()
            else:
                ev = await out_q.get()
            if ev[0] == "data":
                if ev[2] is not None:
                    yield ShellStreamEvent(ev[1], ev[2])
            else:
                eofs.add(ev[1])
            if len(eofs) == len(reader_tasks):
                break
    finally:
        if process.returncode is None:
            _kill_process_tree(process)
        for t in reader_tasks:
            t.cancel()
        await asyncio.gather(*reader_tasks, return_exceptions=True)
    await wait_task
    yield ShellStreamEvent("exit", "", process.returncode)
