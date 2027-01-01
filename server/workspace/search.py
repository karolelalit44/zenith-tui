
import asyncio
import functools
import json
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

CmdRunner = Callable[[list[str]], Awaitable[tuple[int, str, str]]]


@dataclass(frozen=True)
class SearchMatch:

    path: str
    line_number: int | None = None
    text: str = ""


@functools.lru_cache(maxsize=1)
def _find_rg() -> str | None:
    return shutil.which("rg")


async def _run(argv: list[str], cmd_runner: CmdRunner | None = None) -> tuple[int, str, str]:
    if cmd_runner is not None:
        return await cmd_runner(argv)
    rg = _find_rg()
    if rg is None:
        return 127, "", "rg binary not found on PATH"
    proc = await asyncio.create_subprocess_exec(
        rg, *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await proc.communicate()
    return (
        proc.returncode if proc.returncode is not None else 127,
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


def _parse_grep_output(text: str) -> list[SearchMatch]:
    matches: list[SearchMatch] = []
    for line in text.splitlines():
        line_clean = line.strip()
        if not line_clean:
            continue
        if line_clean.startswith("{") and line_clean.endswith("}"):
            try:
                data = json.loads(line_clean)
                if data.get("type") == "match":
                    match_data = data.get("data", {})
                    path = match_data.get("path", {}).get("text", "")
                    line_no = match_data.get("line_number")
                    lines_text = match_data.get("lines", {}).get("text", "").rstrip("\r\n")
                    matches.append(SearchMatch(path=path, line_number=line_no, text=lines_text))
                    continue
            except json.JSONDecodeError:
                pass
        parts = line.split(":")
        for i in range(len(parts) - 1, 0, -1):
            try:
                line_no = int(parts[i])
            except ValueError:
                continue
            matches.append(
                SearchMatch(
                    path=":".join(parts[:i]),
                    line_number=line_no,
                    text=":".join(parts[i + 1 :]),
                )
            )
            break
    return matches


class RipgrepBackend:

    def __init__(
        self,
        *,
        ignore_files: list[str] | None = None,
        max_results: int = 500,
        cmd_runner: CmdRunner | None = None,
    ) -> None:
        self.ignore_files: list[str] = list(ignore_files or [])
        self.max_results: int = max_results
        self._cmd_runner = cmd_runner

    async def _build_argv(
        self,
        *,
        pattern: str | None = None,
        include: str | None = None,
        files_only: bool = False,
        path: str | None = None,
        fixed_strings: bool = False,
        json_output: bool = False,
        case_sensitive: bool = False,
    ) -> list[str]:
        argv: list[str] = []
        if files_only:
            argv.append("--files")
            if pattern:
                argv.extend(["--glob", pattern])
            argv.extend(["--glob", "!**/.git/**"])
            argv.append("--color")
            argv.append("never")
        else:
            if pattern is None:
                raise ValueError("pattern is required for a content search")
            if fixed_strings:
                argv.extend(["-F", pattern])
            else:
                argv.extend(["-e", pattern])
            if include:
                argv.extend(["--glob", include])
            if not case_sensitive:
                argv.append("-i")
            argv.extend(["--glob", "!**/.git/**"])
            if json_output:
                argv.append("--json")
            argv.extend(
                [
                    "--max-count",
                    str(self.max_results),
                    "--no-heading",
                    "--with-filename",
                    "--line-number",
                    "--color",
                    "never",
                ]
            )
        for f in self.ignore_files:
            argv.extend(["--ignore-file", f])
        if path:
            argv.append(path)
        return argv

    async def grep(
        self,
        pattern: str,
        path: str,
        include: str | None = None,
        fixed_strings: bool = False,
        json_output: bool = False,
        case_sensitive: bool = False,
    ) -> list[SearchMatch]:
        use_json = json_output or (self._cmd_runner is None)
        argv = await self._build_argv(
            pattern=pattern,
            include=include,
            path=path,
            fixed_strings=fixed_strings,
            json_output=use_json,
            case_sensitive=case_sensitive,
        )
        code, out, _ = await _run(argv, self._cmd_runner)
        if code == 2 and not fixed_strings and self._cmd_runner is None:
            return []
        if code not in (0, 1) and not out.strip():
            return []
        return _parse_grep_output(out)[: self.max_results]

    async def glob(self, pattern: str, path: str) -> list[str]:
        argv = await self._build_argv(pattern=pattern, files_only=True, path=path)
        code, out, _ = await _run(argv, self._cmd_runner)
        if code not in (0, 1):
            return []
        return [ln for ln in out.splitlines() if ln.strip()][: self.max_results]


DEFAULT_BACKEND: RipgrepBackend = RipgrepBackend()


__all__ = ["DEFAULT_BACKEND", "RipgrepBackend", "SearchMatch"]
