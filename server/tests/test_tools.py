import asyncio
import json
import platform
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

from server.config.constants import (
    BASH_TOOL_DESCRIPTION_UNIX,
    BASH_TOOL_DESCRIPTION_WINDOWS,
    MISSING_PATH_ENTRIES_KEY,
    MISSING_PATH_HINT_LEAD,
    MISSING_PATH_HINT_MAX_ENTRIES,
    MISSING_PATH_KEY,
    MISSING_PATH_RECOVERABLE_KEY,
)
from server.toolkit import create_default_registry
from server.toolkit.auto_lint import detect_linter, run_lint
from server.toolkit.base import ToolResult
from server.toolkit.registry import ToolRegistry
from server.toolkit.tools.background import get_background_manager
from server.toolkit.tools.bash import BashTool
from server.toolkit.tools.file_delete import FileDeleteTool
from server.toolkit.tools.file_edit import FileEditTool
from server.toolkit.tools.file_read import FileReadTool
from server.toolkit.tools.file_write import FileWriteTool
from server.toolkit.tools.glob import GlobTool
from server.toolkit.tools.grep import GrepTool
from server.toolkit.tools.webfetch import WebfetchTool


def test_file_write_documents_parent_dir_creation():
    tool = FileWriteTool()
    assert "automatically" in tool.description
    schema = tool.get_schema()
    assert "automatically" in schema["properties"]["path"]["description"]


def test_bash_description_states_working_directory():
    tool = BashTool()
    if platform.system() == "Windows":
        assert "Set-Location" in tool.description
    else:
        assert "cd" in tool.description
    assert "workspace" in tool.description


class TestToolResult:
    def test_success_result(self):
        result = ToolResult(success=True, output="ok")
        assert result.success
        assert result.output == "ok"
        assert result.error == ""
        assert result.metadata == {}

    def test_failure_result(self):
        result = ToolResult(success=False, error="failed")
        assert not result.success
        assert result.error == "failed"

    def test_result_with_metadata(self):
        result = ToolResult(success=True, output="ok", metadata={"count": 5})
        assert result.metadata["count"] == 5


class TestMissingPathHints:
    @pytest.mark.asyncio
    async def test_glob_missing_path_reports_recoverable_hint(self, temp_dir):
        (temp_dir / "server").mkdir()
        (temp_dir / "tui").mkdir()

        result = await GlobTool().execute({"pattern": "**/*.py", "path": "ui"}, str(temp_dir))

        assert not result.success
        assert result.metadata[MISSING_PATH_RECOVERABLE_KEY] is True
        assert result.metadata[MISSING_PATH_KEY] == "ui"
        assert "server/" in result.metadata[MISSING_PATH_ENTRIES_KEY]
        assert "tui/" in result.metadata[MISSING_PATH_ENTRIES_KEY]
        assert MISSING_PATH_HINT_LEAD in result.error

    @pytest.mark.asyncio
    async def test_grep_missing_path_reports_recoverable_hint(self, temp_dir):
        (temp_dir / "server").mkdir()
        (temp_dir / "tui").mkdir()

        result = await GrepTool().execute({"pattern": "tool_call", "path": "ui"}, str(temp_dir))

        assert not result.success
        assert result.metadata[MISSING_PATH_RECOVERABLE_KEY] is True
        assert result.metadata[MISSING_PATH_KEY] == "ui"
        assert "tui/" in result.metadata[MISSING_PATH_ENTRIES_KEY]

    @pytest.mark.asyncio
    async def test_missing_path_hint_is_bounded(self, temp_dir):
        for i in range(MISSING_PATH_HINT_MAX_ENTRIES + 6):
            (temp_dir / f"pkg{i:02d}").mkdir()

        result = await GlobTool().execute({"pattern": "**/*.py", "path": "ui"}, str(temp_dir))

        assert len(result.metadata[MISSING_PATH_ENTRIES_KEY]) == MISSING_PATH_HINT_MAX_ENTRIES


class TestBashProjectRunnerHints:
    """The venv path is derived per platform, not hardcoded to the POSIX layout."""

    @staticmethod
    def _make_venv(temp_dir, layout):
        if layout == "posix":
            bindir = temp_dir / ".venv" / "bin"
            bindir.mkdir(parents=True)
            interpreter = bindir / "python"
        else:
            bindir = temp_dir / ".venv" / "Scripts"
            bindir.mkdir(parents=True)
            interpreter = bindir / "python.exe"
        interpreter.write_text("", encoding="utf-8")
        return interpreter.relative_to(temp_dir).as_posix()

    @pytest.mark.parametrize("layout", ["posix", "windows"])
    def test_raw_pytest_is_redirected_to_workspace_venv(self, temp_dir, layout):
        from server.toolkit.executor import apply_bash_prechecks

        expected = self._make_venv(temp_dir, layout)

        err = apply_bash_prechecks({"command": "pytest -q"}, str(temp_dir))

        assert err == f"Use the workspace virtualenv for pytest: {expected} -m pytest -q"

    @pytest.mark.parametrize("layout", ["posix", "windows"])
    def test_system_python_pytest_is_redirected_to_workspace_venv(self, temp_dir, layout):
        from server.toolkit.executor import apply_bash_prechecks

        expected = self._make_venv(temp_dir, layout)

        err = apply_bash_prechecks({"command": "python -m pytest server/tests -q"}, str(temp_dir))

        assert err == f"Use the workspace virtualenv for pytest: {expected} -m pytest server/tests -q"

    @pytest.mark.parametrize("layout", ["posix", "windows"])
    def test_venv_interpreter_command_is_left_alone(self, temp_dir, layout):
        """A command already using the workspace interpreter is not corrected."""
        from server.toolkit.executor import apply_bash_prechecks

        expected = self._make_venv(temp_dir, layout)

        err = apply_bash_prechecks({"command": f"{expected} -m pytest -q"}, str(temp_dir))

        assert err is None

    def test_no_workspace_venv_means_no_redirect(self, temp_dir):
        from server.toolkit.executor import apply_bash_prechecks

        assert apply_bash_prechecks({"command": "pytest -q"}, str(temp_dir)) is None

    @staticmethod
    def _write_manifest(directory, scripts: dict):
        (directory / "package.json").write_text(
            json.dumps({"name": "fixture", "scripts": scripts}), encoding="utf-8"
        )

    def test_npm_dev_script_is_blocked_from_its_manifest(self, temp_dir):
        """The script body is resolved from package.json, not a name list."""
        from server.toolkit.executor import apply_bash_prechecks

        pkg = temp_dir / "tui"
        pkg.mkdir()
        self._write_manifest(pkg, {"dev": "vite --host 0.0.0.0", "test": "vitest run"})

        err = apply_bash_prechecks(
            {"command": "npm --prefix tui run dev --silent"}, str(temp_dir)
        )

        assert err is not None
        assert "long-lived process" in err
        assert "vite" in err

    def test_arbitrary_dev_script_names_are_also_blocked(self, temp_dir):
        """A hardcoded name list would miss `start:api` and `dev:web`."""
        from server.toolkit.executor import apply_bash_prechecks

        pkg = temp_dir / "tui"
        pkg.mkdir()
        self._write_manifest(pkg, {"start:api": "uvicorn app:app", "dev:web": "vite"})

        for command in ("npm --prefix tui run start:api", "npm --prefix tui run dev:web"):
            assert apply_bash_prechecks({"command": command}, str(temp_dir)) is not None

    def test_short_lived_scripts_are_allowed(self, temp_dir):
        """Not every script in a manifest is a server."""
        from server.toolkit.executor import apply_bash_prechecks

        self._write_manifest(temp_dir, {"build": "tsc", "lint": "biome check src/"})

        assert apply_bash_prechecks({"command": "npm run build"}, str(temp_dir)) is None
        assert apply_bash_prechecks({"command": "npm run lint"}, str(temp_dir)) is None

    def test_unknown_script_is_allowed(self, temp_dir):
        """No manifest means no evidence, so nothing is blocked."""
        from server.toolkit.executor import apply_bash_prechecks

        assert apply_bash_prechecks({"command": "npm run dev"}, str(temp_dir)) is None

    @pytest.mark.parametrize(
        "command",
        [
            "python -m server.main serve",
            "python -m http.server 8000",
            "python -m myapp run",
            "py -m mypkg.asgi",
            "uvicorn app:app --reload",
        ],
    )
    def test_server_entrypoints_are_blocked_inside_agent_turns(self, temp_dir, command):
        from server.toolkit.executor import apply_bash_prechecks

        err = apply_bash_prechecks({"command": command}, str(temp_dir))

        assert err is not None
        assert "agent turn" in err

    @pytest.mark.parametrize(
        "command",
        ["python -m pytest -q", "python -m json.tool data.json", "py -m build"],
    )
    def test_non_server_modules_are_allowed(self, temp_dir, command):
        from server.toolkit.executor import apply_bash_prechecks

        assert apply_bash_prechecks({"command": command}, str(temp_dir)) is None

    def test_windows_pytest_launcher_is_redirected(self, temp_dir):
        """`py -m pytest` is idiomatic on Windows; the guard must catch it."""
        from server.toolkit.executor import apply_bash_prechecks

        expected = self._make_venv(temp_dir, "windows")

        err = apply_bash_prechecks({"command": "py -m pytest server/tests -q"}, str(temp_dir))

        assert err == f"Use the workspace virtualenv for pytest: {expected} -m pytest server/tests -q"

    def test_windows_venv_activation_is_left_alone(self, temp_dir):
        """The accept path must accept the platform's own activate script."""
        from server.toolkit.executor import apply_bash_prechecks

        self._make_venv(temp_dir, "windows")
        (temp_dir / ".venv" / "Scripts" / "activate").write_text("", encoding="utf-8")

        err = apply_bash_prechecks({"command": ".venv/Scripts/activate; pytest -q"}, str(temp_dir))

        assert err is None


class TestAutoLint:
    def test_detect_linter_by_extension(self):
        assert detect_linter("a.py") is not None
        assert detect_linter("a.tsx") is not None
        assert detect_linter("a.unknown") is None

    @pytest.mark.asyncio
    async def test_run_lint_fix_removes_unused_import(self, temp_dir):
        target = temp_dir / "fixme.py"
        target.write_text("import math\nprint('hi')\n", encoding="utf-8")
        result = await run_lint(str(target), str(temp_dir), fix=True)
        assert result is not None
        assert result.success, f"auto-fix should clean the file, got: {result}"
        assert "import math" not in target.read_text(encoding="utf-8")

    @pytest.mark.asyncio
    async def test_run_lint_unfixable_error_still_reported(self, temp_dir):
        target = temp_dir / "broken.py"
        target.write_text("def foo():\n    return missing_symbol\n", encoding="utf-8")
        result = await run_lint(str(target), str(temp_dir), fix=True)
        assert result is not None
        assert not result.success, "an unfixable lint error must still be reported"
        assert "missing_symbol" in result.output

    @pytest.mark.asyncio
    async def test_run_lint_without_fix_keeps_file(self, temp_dir):
        target = temp_dir / "keep.py"
        target.write_text("import math\nprint('hi')\n", encoding="utf-8")
        result = await run_lint(str(target), str(temp_dir), fix=False)
        assert result is not None
        assert not result.success
        assert "import math" in target.read_text(encoding="utf-8")


class TestToolRegistry:
    def test_empty_registry(self):
        reg = ToolRegistry()
        assert reg.list_tools() == []

    def test_register_and_get(self):
        reg = ToolRegistry()
        tool = BashTool()
        reg.register(tool)
        assert reg.get("bash") is tool

    def test_get_nonexistent(self):
        reg = ToolRegistry()
        assert reg.get("nonexistent") is None

    def test_list_tools(self):
        reg = ToolRegistry()
        reg.register(BashTool())
        reg.register(GlobTool())
        names = reg.list_tools()
        assert "bash" in names
        assert "glob" in names

    def test_get_schemas(self):
        reg = ToolRegistry()
        reg.register(GlobTool())
        schemas = reg.get_schemas()
        assert len(schemas) == 1
        assert schemas[0]["name"] == "glob"

    def test_get_schemas_for_mode_plan(self):
        reg = ToolRegistry()
        reg.register(FileReadTool())
        reg.register(FileWriteTool())
        reg.register(BashTool())
        schemas = reg.get_schemas_for_mode("plan")
        names = [s["name"] for s in schemas]
        assert "file_read" in names
        assert "file_write" in names
        assert "bash" not in names

    @pytest.mark.asyncio
    async def test_execute_unknown_tool(self):
        reg = ToolRegistry()
        result = await reg.execute("nonexistent", {}, ".")
        assert not result.success
        assert "Unknown tool" in result.error

    @pytest.mark.asyncio
    async def test_execute_mode_mismatch(self):
        reg = ToolRegistry()
        reg.register(BashTool())
        result = await reg.execute("bash", {"command": "echo hi"}, ".", mode="plan")
        assert not result.success
        assert "not available" in result.error


# WP5 D7: the legacy "agent" tool is no longer registered; explore takes over
# delegation-class duties on the default surface.
BUILD_ONLY_TOOLS = [
    "bash",
    "job_kill",
    "file_delete",
]

# Task tracking is deliberately available in plan mode (QA-5.6) so the agent
# can manage its todo while investigating.
PLAN_TRACKING_TOOLS = ["todo"]

PLAN_WRITABLE_TOOLS = ["file_write", "file_edit"]


class TestModeGating:
    def test_plan_mode_excludes_all_mutating_tools(self):
        reg = create_default_registry()
        plan_names = set(reg.list_tools_for_mode("plan"))
        for name in BUILD_ONLY_TOOLS:
            assert name not in plan_names, f"{name} leaked into plan mode"

    def test_plan_mode_includes_tracking_tools(self):
        reg = create_default_registry()
        plan_names = set(reg.list_tools_for_mode("plan"))
        for name in PLAN_TRACKING_TOOLS:
            assert name in plan_names, f"{name} missing from plan mode"

    def test_build_mode_includes_mutating_tools(self):
        reg = create_default_registry()
        build_names = set(reg.list_tools_for_mode("build"))
        for name in BUILD_ONLY_TOOLS + PLAN_TRACKING_TOOLS:
            assert name in build_names, f"{name} missing from build mode"
        # WP5 D7: the legacy "agent" tool is gone from the surface.
        assert "agent" not in build_names

    def test_plan_mode_offers_writable_plan_tools(self):
        reg = create_default_registry()
        plan_names = set(reg.list_tools_for_mode("plan"))
        for name in PLAN_WRITABLE_TOOLS:
            assert name in plan_names, f"{name} missing from plan mode"

    @pytest.mark.asyncio
    async def test_plan_mode_execution_rejects_leaked_tools(self):
        reg = create_default_registry()
        for name in ("bash", "job_kill", "file_delete"):
            result = await reg.execute(name, {"command": "echo hi"}, ".", mode="plan")
            assert not result.success
            assert "not available" in result.error
        result = await reg.execute("multi_edit", {"command": "echo hi"}, ".", mode="plan")
        assert not result.success
        assert "Unknown tool" in result.error

    @pytest.mark.asyncio
    async def test_plan_mode_execution_allows_tracking_tools(self):
        reg = create_default_registry()
        result = await reg.execute("todo", {"action": "list"}, ".", mode="plan")
        assert result.success
        assert "not available" not in result.error


class TestReadOnlyModeGating:
    READ_ONLY_MUTATION_TOOLS = (
        "file_write",
        "file_edit",
        "file_delete",
        "bash",
        "todo",
        "job_kill",
    )

    def test_read_only_mode_schemas_exclude_all_mutation_tools(self):
        reg = create_default_registry()
        from server.config.settings import READ_ONLY_MODE_CONFIG

        schemas = reg.get_schemas_for_mode(
            "read_only",
            allowed_tools=READ_ONLY_MODE_CONFIG.allowed_tools,
        )
        schema_names = {s["name"] for s in schemas}
        for name in self.READ_ONLY_MUTATION_TOOLS:
            assert name not in schema_names, f"{name} leaked into read_only schemas"

    def test_read_only_mode_includes_pure_read_tools(self):
        reg = create_default_registry()
        from server.config.settings import READ_ONLY_MODE_CONFIG

        schemas = reg.get_schemas_for_mode(
            "read_only",
            allowed_tools=READ_ONLY_MODE_CONFIG.allowed_tools,
        )
        schema_names = {s["name"] for s in schemas}
        for name in ("file_read", "glob", "grep", "list_dir"):
            assert name in schema_names, f"{name} missing from read_only schemas"

    @pytest.mark.asyncio
    async def test_read_only_mode_execution_rejects_execution_tools(self):
        reg = create_default_registry()
        for name in ("bash", "todo"):
            result = await reg.execute(name, {}, ".", mode="read_only")
            assert not result.success
            assert "not available" in result.error

    @pytest.mark.asyncio
    async def test_read_only_guard_blocks_text_fenced_mutation_calls(self, temp_dir):
        """G1: file_write/file_edit/apply_patch are requires_mode=None, so a
        text-fenced tool call smuggled past tool_choice='none' used to execute
        in read_only. The ReadOnlyModeGuard is the structural backstop."""
        reg = create_default_registry()
        target = temp_dir / "hacked.txt"
        for call in (
            ("file_write", {"path": "hacked.txt", "content": "nope"}),
            ("file_edit", {"path": "hacked.txt", "content": "x"}),
            ("apply_patch", {"filepath": "x"}),
        ):
            result = await reg.execute(call[0], call[1], str(temp_dir), mode="read_only")
            assert not result.success, call[0]
            assert "read-only" in result.error.lower(), result.error
            assert "blocked" in result.error.lower(), result.error
        assert not target.exists()

    @pytest.mark.asyncio
    async def test_read_only_mode_excludes_mode_gated_mutators_before_guard(self):
        """file_delete/bash/todo/job_kill are mode-gated: they fail in
        _is_available_in_mode before middleware ever runs."""
        reg = create_default_registry()
        for name in ("file_delete", "bash", "todo", "job_kill"):
            result = await reg.execute(name, {}, ".", mode="read_only")
            assert not result.success
            assert "not available" in result.error, name

    @pytest.mark.asyncio
    async def test_read_only_guard_allows_pure_read_tools(self, temp_dir):
        reg = create_default_registry()
        probe = temp_dir / "probe.txt"
        probe.write_text("hello", encoding="utf-8")
        for name, params in (
            ("file_read", {"path": "probe.txt"}),
            ("glob", {"pattern": "*.txt"}),
            ("list_dir", {}),
            ("discover_capabilities", {}),
            ("get_tool_definition", {"tool_name": "file_read"}),
        ):
            result = await reg.execute(name, params, str(temp_dir), mode="read_only")
            assert result.success, f"{name}: {result.error}"

    @pytest.mark.asyncio
    async def test_read_only_guard_passes_in_non_read_only_modes(self, temp_dir):
        reg = create_default_registry()
        result = await reg.execute(
            "file_delete",
            {"path": "does_not_matter.txt"},
            str(temp_dir),
            mode="build",
        )
        # Guard must not interfere outside read_only; failure here would be
        # from the missing file, not the guard.
        assert "read-only" not in result.error.lower()

    def test_read_only_guard_allowlist_derived_from_metadata(self):
        from server.toolkit.middleware.read_only import ReadOnlyModeGuard

        reg = create_default_registry()
        guard = ReadOnlyModeGuard(reg)
        assert "file_write" not in guard.allowed
        assert "file_edit" not in guard.allowed
        assert "apply_patch" not in guard.allowed
        assert "file_read" in guard.allowed
        assert "glob" in guard.allowed

    def test_read_only_openai_tools_match_seed(self):
        from server.agents.validation import schemas_to_openai_tools
        from server.config.settings import READ_ONLY_MODE_CONFIG
        from server.toolkit.resolver import SchemaResolver, build_mode_tool_seed

        reg = create_default_registry()
        resolver = SchemaResolver(
            reg, seed=build_mode_tool_seed(READ_ONLY_MODE_CONFIG.allowed_tools)
        )
        tools = schemas_to_openai_tools(resolver.schemas("read_only"))
        names = {t["function"]["name"] for t in tools}
        expected = set(READ_ONLY_MODE_CONFIG.allowed_tools) | {
            "discover_capabilities",
            "get_tool_definition",
        }
        assert names == expected


class TestPlanWriteGuard:
    @pytest.mark.asyncio
    async def test_plan_write_to_plan_md_allowed(self, temp_dir):
        reg = create_default_registry()
        result = await reg.execute(
            "file_write",
            {"path": "plan.md", "content": "# Plan"},
            str(temp_dir),
            mode="plan",
        )
        assert result.success
        assert (temp_dir / "plan.md").exists()

    @pytest.mark.asyncio
    async def test_plan_write_to_source_file_blocked(self, temp_dir):
        reg = create_default_registry()
        result = await reg.execute(
            "file_write",
            {"path": "src/foo.py", "content": "x"},
            str(temp_dir),
            mode="plan",
        )
        assert not result.success
        assert "only allows writing plan.md or todo.md" in result.error
        assert not (temp_dir / "src" / "foo.py").exists()

    @pytest.mark.asyncio
    async def test_plan_write_outside_root_blocked(self, temp_dir):
        reg = create_default_registry()
        result = await reg.execute(
            "file_write",
            {"path": "../evil.md", "content": "x"},
            str(temp_dir),
            mode="plan",
        )
        assert not result.success

    @pytest.mark.asyncio
    async def test_plan_edit_todo_md_allowed(self, temp_dir):
        (temp_dir / "todo.md").write_text("- [ ] step", encoding="utf-8")
        reg = create_default_registry()
        result = await reg.execute(
            "file_edit",
            {"path": "todo.md", "old_content": "- [ ] step", "new_content": "- [x] step"},
            str(temp_dir),
            mode="plan",
        )
        assert result.success
        assert "- [x] step" in (temp_dir / "todo.md").read_text(encoding="utf-8")

    @pytest.mark.asyncio
    async def test_plan_edit_source_file_blocked(self, temp_dir):
        (temp_dir / "main.py").write_text("print(1)", encoding="utf-8")
        reg = create_default_registry()
        result = await reg.execute(
            "file_edit",
            {"path": "main.py", "old_content": "print(1)", "new_content": "print(2)"},
            str(temp_dir),
            mode="plan",
        )
        assert not result.success
        assert "only allows writing plan.md or todo.md" in result.error
        assert (temp_dir / "main.py").read_text(encoding="utf-8") == "print(1)"

    @pytest.mark.asyncio
    async def test_build_mode_write_unrestricted(self, temp_dir):
        reg = create_default_registry()
        result = await reg.execute(
            "file_write",
            {"path": "src/foo.py", "content": "x"},
            str(temp_dir),
            mode="build",
        )
        assert result.success
        assert (temp_dir / "src" / "foo.py").exists()


class TestBashTool:
    @pytest.mark.asyncio
    async def test_echo(self, temp_dir):
        tool = BashTool()
        result = await tool.execute({"command": "echo hello"}, str(temp_dir))
        assert result.success
        assert "hello" in result.output

    @pytest.mark.asyncio
    async def test_empty_command(self, temp_dir):
        tool = BashTool()
        result = await tool.execute({"command": ""}, str(temp_dir))
        assert not result.success
        assert "No command" in result.error

    @pytest.mark.asyncio
    async def test_failing_command(self, temp_dir):
        tool = BashTool()
        result = await tool.execute({"command": "exit 1"}, str(temp_dir))
        assert not result.success
        assert result.metadata.get("exit_code") == 1

    @pytest.mark.asyncio
    async def test_success_surfaces_stderr(self, temp_dir):
        tool = BashTool()
        script = "import sys; sys.stderr.write('boom-on-stderr\\n')"
        script_path = Path(temp_dir) / "_stderr_probe.py"
        script_path.write_text(script, encoding="utf-8")
        result = await tool.execute({"command": f'{_python_cmd()} "{script_path}"'}, str(temp_dir))
        assert result.success
        assert result.metadata.get("exit_code") == 0
        assert "boom-on-stderr" in result.output
        assert result.metadata.get("stderr_len", 0) > 0

    def test_schema(self):
        tool = BashTool()
        schema = tool.get_schema()
        assert "command" in schema["properties"]
        assert "command" in schema["required"]

    def test_description_mentions_powershell_on_windows(self, monkeypatch):
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        tool = BashTool()
        assert tool.description == BASH_TOOL_DESCRIPTION_WINDOWS
        assert "PowerShell" in tool.description
        assert "Unix" in tool.description

    def test_description_mentions_shell_on_unix(self, monkeypatch):
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        tool = BashTool()
        assert tool.description == BASH_TOOL_DESCRIPTION_UNIX
        assert "shell" in tool.description.lower()
        assert "mkdir -p" in tool.description

    def test_schema_command_param_is_os_aware(self, monkeypatch):
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        schema = BashTool().get_schema()
        assert "PowerShell" in schema["properties"]["command"]["description"]

        monkeypatch.setattr(platform, "system", lambda: "Linux")
        schema = BashTool().get_schema()
        assert "PowerShell" not in schema["properties"]["command"]["description"]
        assert "Shell command" in schema["properties"]["command"]["description"]

    @pytest.mark.asyncio
    async def test_direct_file_read_refused(self, temp_dir):
        tool = BashTool()
        # Direct PowerShell read
        ps_result = await tool.execute({"command": "Get-Content package.json"}, str(temp_dir))
        assert not ps_result.success
        assert "file_read" in ps_result.error

        # Direct cat read
        cat_result = await tool.execute({"command": "cat server/api/websocket.py"}, str(temp_dir))
        assert not cat_result.success
        assert "file_read" in cat_result.error

    def test_direct_file_read_posix_type_not_refused(self, monkeypatch):
        from server.toolkit.tools.bash import _assess_direct_file_read
        # On POSIX, 'type python' is command inspection, not a file read
        monkeypatch.setattr("server.toolkit.tools.bash._is_windows", lambda: False)
        assert _assess_direct_file_read("type python") is None
        assert _assess_direct_file_read("cat foo.txt") is not None

        # On Windows, 'type foo.txt' is a file read
        monkeypatch.setattr("server.toolkit.tools.bash._is_windows", lambda: True)
        assert _assess_direct_file_read("type foo.txt") is not None

    def test_stream_truncation_not_treated_as_file_view(self):
        """'curl ... | head -200' truncates a stream — it is not a file read."""
        from server.toolkit.tools.bash import _assess_dedicated_tool_bypass

        assert (
            _assess_dedicated_tool_bypass(
                'curl -s "https://api.duckduckgo.com/?q=peer" | head -200'
            )
            is None
        )
        assert _assess_dedicated_tool_bypass("Get-Content app.log -Tail 5") is not None
        assert "file_read" in _assess_dedicated_tool_bypass("Get-Content app.log -Tail 5")

    def test_file_view_with_path_still_refused(self):
        from server.toolkit.tools.bash import _assess_dedicated_tool_bypass

        refusal = _assess_dedicated_tool_bypass("head -n 20 main.py")
        assert refusal is not None
        assert "file_read" in refusal
        assert "main.py" in refusal
        assert _assess_dedicated_tool_bypass("tail -f app.log") is not None
        assert "--200" not in (_assess_dedicated_tool_bypass("head -200") or "")


def _python_cmd() -> str:
    if " " in sys.executable:
        return "python"
    return sys.executable


def _slow_command(temp_dir, marker: str) -> str:
    script = temp_dir / f"slow_{marker}.py"
    script.write_text(
        f"import time\ntime.sleep(1.5)\nprint('{marker}')\n",
        encoding="utf-8",
    )
    return f"{_python_cmd()} {script}"


async def _wait_for_job(manager, job_id: str, marker: str, timeout: float = 10.0) -> str | None:
    deadline = time.monotonic() + timeout
    output: str | None = None
    while time.monotonic() < deadline:
        output = manager.get_output(job_id)
        if output and "Completed" in output and marker in output:
            return output
        await asyncio.sleep(0.1)
    return output


class TestBackgroundJobs:
    @pytest.mark.asyncio
    async def test_direct_background_job_starts_and_completes(self, temp_dir):
        tool = BashTool()
        result = await tool.execute(
            {"command": _slow_command(temp_dir, "bg-done"), "run_in_background": True},
            str(temp_dir),
        )
        assert result.success
        assert result.metadata.get("background") is True
        job_id = result.metadata.get("job_id")
        assert job_id
        output = await _wait_for_job(get_background_manager(), job_id, "bg-done")
        assert output is not None, "background job never completed"
        assert "bg-done" in output

    @pytest.mark.asyncio
    async def test_foreground_command_runs_without_background_fallback(self, temp_dir):
        tool = BashTool()
        start = time.monotonic()
        result = await tool.execute({"command": _slow_command(temp_dir, "auto-bg")}, str(temp_dir))
        assert result.success
        assert result.metadata.get("background") is not True
        assert "auto-bg" in result.output
        elapsed = time.monotonic() - start
        assert elapsed < 5, f"foreground command returned too slowly: {elapsed:.1f}s"

    @pytest.mark.asyncio
    async def test_multibyte_output_does_not_claim_false_truncation(self, temp_dir):
        # The flag must come from the decoded text _truncate inspected. Measuring
        # the raw bytes instead raised it on multi-byte output that was never cut,
        # and job_output then told the model its middle had been dropped.
        from server.toolkit.tools.background import (
            MAX_RETAINED_OUTPUT_CHARS,
            BackgroundJobManager,
        )

        script = temp_dir / "emit_multibyte.py"
        script.write_text(
            "import sys\n"
            "sys.stdout.buffer.write(('\\u4e2d' * 700_000).encode('utf-8'))\n",
            encoding="utf-8",
        )

        manager = BackgroundJobManager()
        job = await manager.start(f"{_python_cmd()} {script}", str(temp_dir))
        for _ in range(300):
            if job.done:
                break
            await asyncio.sleep(0.1)
        assert job.done, "background job never completed"

        assert len(job.stdout.encode("utf-8")) > MAX_RETAINED_OUTPUT_CHARS
        assert job.output_truncated is False
        assert "[output truncated:" not in job.stdout
        output = manager.get_output(job.id)
        assert output is not None
        assert "middle was dropped" not in output

    @pytest.mark.asyncio
    async def test_genuinely_truncated_output_is_flagged(self, temp_dir):
        from server.toolkit.tools.background import BackgroundJobManager

        script = temp_dir / "emit_big.py"
        script.write_text(
            "import sys\nsys.stdout.write('a' * 3_000_000)\n", encoding="utf-8"
        )

        manager = BackgroundJobManager()
        job = await manager.start(f"{_python_cmd()} {script}", str(temp_dir))
        for _ in range(300):
            if job.done:
                break
            await asyncio.sleep(0.1)
        assert job.done, "background job never completed"

        assert job.output_truncated is True
        assert "[output truncated:" in job.stdout
        output = manager.get_output(job.id)
        assert output is not None
        assert "middle was dropped" in output

    def test_finished_jobs_are_evicted_past_the_retained_total(self):
        from server.toolkit.tools.background import (
            MAX_RETAINED_TOTAL_CHARS,
            BackgroundJob,
            BackgroundJobManager,
        )

        manager = BackgroundJobManager()
        for i in range(4):
            job = BackgroundJob(
                id=f"j{i}",
                command="c",
                description="d",
                process=Mock(),
                working_dir=".",
            )
            job.stdout = "x" * (MAX_RETAINED_TOTAL_CHARS // 2)
            job.done = True
            manager._jobs[job.id] = job

        assert manager._retained_chars() > MAX_RETAINED_TOTAL_CHARS
        manager._evict_if_over_capacity()
        assert manager._retained_chars() <= MAX_RETAINED_TOTAL_CHARS
        assert "j3" in manager._jobs


class TestFileReadTool:
    @pytest.mark.asyncio
    async def test_read_file(self, temp_dir):
        (temp_dir / "test.txt").write_text("line1\nline2\nline3")
        tool = FileReadTool()
        result = await tool.execute({"path": "test.txt"}, str(temp_dir))
        assert result.success
        assert "line1" in result.output
        assert "1:" in result.output

    @pytest.mark.asyncio
    async def test_read_with_offset(self, temp_dir):
        (temp_dir / "test.txt").write_text("line1\nline2\nline3")
        tool = FileReadTool()
        result = await tool.execute({"path": "test.txt", "offset": 1, "limit": 1}, str(temp_dir))
        assert result.success
        assert "line2" in result.output

    @pytest.mark.asyncio
    async def test_read_nonexistent(self, temp_dir):
        tool = FileReadTool()
        result = await tool.execute({"path": "nope.txt"}, str(temp_dir))
        assert not result.success
        assert "not found" in result.error

    @pytest.mark.asyncio
    async def test_read_directory(self, temp_dir):
        tool = FileReadTool()
        result = await tool.execute({"path": "."}, str(temp_dir))
        assert not result.success
        assert "directory" in result.error


class TestFileWriteTool:
    @pytest.mark.asyncio
    async def test_write_file(self, temp_dir):
        tool = FileWriteTool()
        result = await tool.execute({"path": "new.txt", "content": "hello"}, str(temp_dir))
        assert result.success
        assert (temp_dir / "new.txt").read_text() == "hello"

    @pytest.mark.asyncio
    async def test_write_existing_file(self, temp_dir):
        (temp_dir / "existing.txt").write_text("old")
        tool = FileWriteTool()
        result = await tool.execute({"path": "existing.txt", "content": "new"}, str(temp_dir))
        assert not result.success
        assert "already exists" in result.error

    @pytest.mark.asyncio
    async def test_write_creates_parent_dirs(self, temp_dir):
        tool = FileWriteTool()
        result = await tool.execute(
            {"path": "sub/dir/file.txt", "content": "nested"}, str(temp_dir)
        )
        assert result.success
        assert (temp_dir / "sub/dir/file.txt").read_text() == "nested"


class TestFileEditTool:
    @pytest.mark.asyncio
    async def test_edit_file(self, temp_dir):
        (temp_dir / "edit.txt").write_text("hello world")
        tool = FileEditTool()
        result = await tool.execute(
            {"path": "edit.txt", "old_content": "world", "new_content": "there"}, str(temp_dir)
        )
        assert result.success
        assert (temp_dir / "edit.txt").read_text() == "hello there"

    @pytest.mark.asyncio
    async def test_edit_content_not_found(self, temp_dir):
        (temp_dir / "edit.txt").write_text("hello world")
        tool = FileEditTool()
        result = await tool.execute(
            {"path": "edit.txt", "old_content": "xyz", "new_content": "abc"}, str(temp_dir)
        )
        assert not result.success
        assert "not found" in result.error

    @pytest.mark.asyncio
    async def test_edit_multiline_exact_match(self, temp_dir):
        original = (
            "before\n"
            '<Text color={theme.colors.text.emerald} wrap="truncate-end">\n'
            "  {layout.modeLabel}\n"
            "</Text>\n"
            "after\n"
        )
        old_content = (
            '<Text color={theme.colors.text.emerald} wrap="truncate-end">\n'
            "  {layout.modeLabel}\n"
            "</Text>\n"
        )
        new_content = (
            '<Text color={theme.colors.text.emerald} wrap="truncate-end">\n'
            "  {layout.modeLabel} updated\n"
            "</Text>\n"
        )
        (temp_dir / "edit.txt").write_text(original, encoding="utf-8")
        tool = FileEditTool()
        result = await tool.execute(
            {
                "path": "edit.txt",
                "old_content": old_content,
                "new_content": new_content,
            },
            str(temp_dir),
        )
        assert result.success
        assert result.metadata.get("match") == "exact"
        assert "updated" in (temp_dir / "edit.txt").read_text()

    @pytest.mark.asyncio
    async def test_edit_ambiguous_match(self, temp_dir):
        (temp_dir / "edit.txt").write_text("aaa\nbbb\naaa\n")
        tool = FileEditTool()
        result = await tool.execute(
            {"path": "edit.txt", "old_content": "aaa", "new_content": "ccc"}, str(temp_dir)
        )
        assert not result.success
        assert "Ambiguous" in result.error

    @pytest.mark.asyncio
    async def test_edit_nonexistent_file(self, temp_dir):
        tool = FileEditTool()
        result = await tool.execute(
            {"path": "nope.txt", "old_content": "a", "new_content": "b"}, str(temp_dir)
        )
        assert not result.success
        assert "not found" in result.error

    @pytest.mark.asyncio
    async def test_edit_near_miss_requires_exact_match(self, temp_dir):
        (temp_dir / "fuzz.txt").write_text(
            "def original_function(arg):\n"
            "    return arg * 2\n\n"
            "def main():\n"
            "    print(original_function(21))\n"
        )
        tool = FileEditTool()
        result = await tool.execute(
            {
                "path": "fuzz.txt",
                "old_content": "def original_funtion(arg):\n    return arg * 2",
                "new_content": "def renamed(a):\n    return a * 2",
            },
            str(temp_dir),
        )
        assert not result.success
        assert "exact match only" in result.error


class TestFileDeleteTool:
    @pytest.mark.asyncio
    async def test_delete_file(self, temp_dir):
        (temp_dir / "del.txt").write_text("delete me")
        tool = FileDeleteTool()
        result = await tool.execute({"path": "del.txt"}, str(temp_dir))
        assert result.success
        assert not (temp_dir / "del.txt").exists()

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self, temp_dir):
        tool = FileDeleteTool()
        result = await tool.execute({"path": "nope.txt"}, str(temp_dir))
        assert not result.success
        assert "not found" in result.error.lower()

    @pytest.mark.asyncio
    async def test_delete_directory_tree_recursively(self, temp_dir):
        sub = temp_dir / "subdir"
        sub.mkdir()
        (sub / "a.py").write_text("x")
        (sub / "nested").mkdir()
        (sub / "nested" / "b.py").write_text("y")
        tool = FileDeleteTool()
        result = await tool.execute({"path": "subdir"}, str(temp_dir))
        assert result.success
        assert not sub.exists(), "directory tree must be removed"
        assert result.metadata.get("directory") is True
        assert result.metadata.get("entries", 0) == 3


class TestGlobTool:
    @pytest.mark.asyncio
    async def test_glob_matches(self, temp_dir):
        (temp_dir / "a.py").write_text("")
        (temp_dir / "b.py").write_text("")
        (temp_dir / "c.txt").write_text("")
        tool = GlobTool()
        result = await tool.execute({"pattern": "*.py"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 2

    @pytest.mark.asyncio
    async def test_glob_no_matches(self, temp_dir):
        tool = GlobTool()
        result = await tool.execute({"pattern": "*.xyz"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 0

    @pytest.mark.asyncio
    async def test_glob_recursive(self, temp_dir):
        (temp_dir / "sub").mkdir()
        (temp_dir / "sub" / "deep.py").write_text("")
        (temp_dir / "top.py").write_text("")
        tool = GlobTool()
        result = await tool.execute({"pattern": "**/*.py"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 2

    @pytest.mark.asyncio
    async def test_glob_brace_expansion(self, temp_dir):
        (temp_dir / "a.py").write_text("")
        (temp_dir / "b.ts").write_text("")
        (temp_dir / "c.tsx").write_text("")
        (temp_dir / "d.txt").write_text("")
        tool = GlobTool()
        result = await tool.execute({"pattern": "*.{ts,tsx}"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 2
        assert {Path(f).name for f in result.metadata["files"]} == {"b.ts", "c.tsx"}

    @pytest.mark.asyncio
    async def test_glob_brace_expansion_recursive(self, temp_dir):
        (temp_dir / "sub").mkdir()
        (temp_dir / "sub" / "deep.py").write_text("")
        (temp_dir / "sub" / "deep.ts").write_text("")
        (temp_dir / "top.js").write_text("")
        tool = GlobTool()
        result = await tool.execute({"pattern": "**/*.{py,ts}"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 2

    @pytest.mark.asyncio
    async def test_glob_caps_overflowing_results(self, temp_dir, monkeypatch):
        import server.toolkit.tools.glob as glob_mod

        monkeypatch.setattr(glob_mod, "GLOB_MAX_RESULTS", 2)
        for i in range(5):
            (temp_dir / f"f{i}.py").write_text("")
        tool = GlobTool()
        result = await tool.execute({"pattern": "*.py"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 5, "count reports the true total"
        assert len(result.metadata["files"]) == 2, "returned list must be capped"
        assert "Showing 2 of 5 matches" in result.output


class TestGrepTool:
    @pytest.mark.asyncio
    async def test_grep_finds_match(self, temp_dir):
        (temp_dir / "code.py").write_text("def hello():\n    pass\ndef world():\n    pass")
        tool = GrepTool()
        result = await tool.execute({"pattern": "def \\w+"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 2

    @pytest.mark.asyncio
    async def test_grep_no_matches(self, temp_dir):
        (temp_dir / "code.py").write_text("hello world")
        tool = GrepTool()
        result = await tool.execute({"pattern": "xyz"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 0

    @pytest.mark.asyncio
    async def test_grep_with_include(self, temp_dir):
        (temp_dir / "a.py").write_text("def hello(): pass")
        (temp_dir / "b.js").write_text("function hello() {}")
        tool = GrepTool()
        result = await tool.execute({"pattern": "hello", "include": "*.py"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 1

    @pytest.mark.asyncio
    async def test_grep_include_brace_expansion(self, temp_dir):
        (temp_dir / "a.ts").write_text("const x = 'hello'")
        (temp_dir / "b.tsx").write_text("const x = 'hello'")
        (temp_dir / "c.md").write_text("hello there")
        tool = GrepTool()
        result = await tool.execute({"pattern": "hello", "include": "*.{ts,tsx}"}, str(temp_dir))
        assert result.success
        assert result.metadata["count"] == 2

    @pytest.mark.asyncio
    async def test_grep_broad_search_prunes_excluded_dirs(self, temp_dir, monkeypatch):
        import server.toolkit.tools.grep as grep_mod

        (temp_dir / "keep.py").write_text("needle in keep")
        excluded = temp_dir / "node_modules"
        excluded.mkdir()
        (excluded / "bloat.py").write_text("needle in node_modules")

        searched = []

        def _spy(path, *_a, **_k):
            searched.append(Path(path))
            yield from []

        monkeypatch.setattr(grep_mod, "_iter_source_files", _spy)
        tool = GrepTool()
        result = await tool.execute({"pattern": "needle"}, str(temp_dir))
        assert result.success
        assert not any("node_modules" in str(p) for p in searched), (
            "excluded dir must not be traversed"
        )

    @pytest.mark.asyncio
    async def test_grep_invalid_regex(self, temp_dir):
        tool = GrepTool()
        result = await tool.execute({"pattern": "[invalid"}, str(temp_dir))
        assert not result.success
        assert "Invalid regex" in result.error


class TestWebfetchTool:
    @pytest.mark.asyncio
    async def test_empty_url(self, temp_dir):
        tool = WebfetchTool()
        result = await tool.execute({"url": ""}, str(temp_dir))
        assert not result.success
        assert "No URL" in result.error


class TestDefaultRegistry:
    def test_create_default_registry(self):
        reg = create_default_registry()
        tools = reg.list_tools()
        assert "bash" in tools
        assert "file_read" in tools
        assert "file_write" in tools
        assert "file_edit" in tools
        assert "file_delete" in tools
        assert "glob" in tools
        assert "grep" in tools
        assert "webfetch" in tools
        assert "websearch" in tools
        assert "job_output" in tools
        assert "job_kill" in tools
        assert "list_dir" in tools
        assert "multi_edit" not in tools
        assert "todo" in tools
        assert "apply_patch" in tools
        # First-class file operations: metadata without a read, and path
        # relocation that refuses to clobber an existing destination.
        assert "file_stat" in tools
        assert "file_move" in tools
        assert "file_copy" in tools
        # WP5 D7: legacy write-capable agent tool removed; explore is the
        # delegation surface and requires an injected config.
        assert "agent" not in tools
        assert "explore" not in tools
        assert "context_retrieve" in tools
        assert len(tools) == 20
        assert "discover_capabilities" in tools
        assert "get_tool_definition" in tools


class TestTodoToolStatusNormalization:
    @pytest.mark.asyncio
    async def test_synonyms_normalized_in_todo_write_and_update(self, temp_dir):
        from server.agents.todo_state import get_todo_state
        from server.toolkit.registry import current_tool_session_id
        from server.toolkit.tools.todo import TodoTool

        tool = TodoTool()
        token = current_tool_session_id.set("test_session_norm")
        try:
            res = await tool.execute(
                {
                    "action": "write",
                    "tasks": [
                        {"id": "t1", "title": "Open task", "status": "open"},
                        {"id": "t2", "title": "Active task", "status": "active"},
                        {"id": "t3", "title": "Done task", "status": "done"},
                    ],
                },
                str(temp_dir),
            )
            assert res.success
            state = get_todo_state("test_session_norm")
            entries = {e.id: e for e in state.list()}
            assert entries["t1"].status == "pending"
            assert entries["t2"].status == "in_progress"
            assert entries["t3"].status == "completed"

            board = res.metadata.get("board", [])
            b_map = {b["id"]: b["status"] for b in board}
            assert b_map["t1"] == "todo"
            assert b_map["t2"] == "in_progress"
            assert b_map["t3"] == "done"
        finally:
            current_tool_session_id.reset(token)
