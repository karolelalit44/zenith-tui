import re

from .environment import ZENITH_MAX_TOOL_OUTPUT

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
HOST_ENV_VAR = "ZENITH_HOST"
PORT_ENV_VAR = "ZENITH_PORT"
WS_PATH = "/ws"
HEALTH_PATH = "/health"

DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; Zenith-Agent/1.0; +https://example.invalid/zenith)"
DEFAULT_WEBDOWNLOAD_MAX_BYTES = 100 * 1024 * 1024
DEFAULT_WEBSEARCH_MAX_RESULTS = 8
DEFAULT_LLM_MAX_TOKENS = 4096
DEFAULT_LLM_TEMPERATURE = 0.7
DEFAULT_TOKENIZER_MODEL = "cl100k_base"
REQUEST_THROTTLE_JITTER = 0.5


def is_http_url(url: str) -> bool:
    return bool(url and url.strip().lower().startswith(("http://", "https://")))


BUILD_MODE = "build"
PLAN_MODE = "plan"
READ_ONLY_MODE = "read_only"
CREWMATE_MODE = "crewmate"

READ_ONLY_TOOLS = ["file_read", "file_stat", "glob", "grep", "list_dir"]

SALVAGE_INSTRUCTION = (
    "You have run out of steps for this turn. Produce your FINAL ANSWER now "
    "using only the evidence already gathered in this conversation. No tools "
    "are available. State concisely: what you found or changed, what you "
    "verified, and what remains unresolved."
)
SALVAGE_DIGEST_MAX_ITEMS = 10

TERMINAL_STATUS_COMPLETED = "completed"
TERMINAL_STATUS_CANCELLED = "cancelled"
TERMINAL_STATUS_ERROR = "error"
HANDOFF_PLACEHOLDER_CANCELLED = "[Cancelled by user]"
HANDOFF_PLACEHOLDER_ERROR = "[Turn ended with an error]"
HANDOFF_PLACEHOLDER_NO_SUMMARY = "[No summary recorded]"

RUNNING_SUMMARY_MESSAGE_LIMIT = 50
SESSION_STATE_MARKER = "[Session state]"
SESSION_TITLE_MAX_CHARS = 50
EPHEMERAL_TOOL_WINDOW_SIZE = 2

CONTEXT_SUMMARY_THRESHOLD = 0.85
DEFAULT_CONTEXT_WINDOW = 128_000
LARGE_CONTEXT_WINDOW = 200_000
MAX_OUTPUT_TOKENS_CLAMP = 32_768
MIN_OUTPUT_TOKENS_FLOOR = 1_024

CHARS_PER_TOKEN = 4
SUMMARY_FRAMING_TOKENS = 4
MIN_OUTPUT_RESERVE_TOKENS = 8_000
HARD_STOP_USAGE_RATIO = 0.95
COMPACTION_KEEP_LATEST_TOOLS = 6
COMPACTION_KEEP_MIN_TOKENS = 8_000
COMPACTION_KEEP_MAX_TOKENS = 20_000
COMPACTION_KEEP_BUDGET_RATIO = 0.25
SUMMARY_MIN_CHARS = 40

REPO_MAP_WINDOW_RATIO = 0.05
REPO_MAP_MIN_TOKENS = 100
REPO_MAP_MAX_TOKENS = 1_024
REPO_MAP_STALE_AFTER_SECONDS = 30.0

ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[PXQ^_][^\x1b]*\x1b\\|\x1b[()][A-Za-z0-9]"
)

DOOM_LOOP_THRESHOLD = 3
MAX_STEPS_DEFAULT = 25


def default_max_tokens_for_context(context_window: int) -> int:
    if context_window <= 0:
        return DEFAULT_LLM_MAX_TOKENS
    return min(
        context_window,
        max(MIN_OUTPUT_TOKENS_FLOOR, min(context_window // 2, MAX_OUTPUT_TOKENS_CLAMP)),
    )


MAX_TOOL_NAME_LENGTH = 64
MAX_TOOL_DESCRIPTION_LENGTH = 400
DEFAULT_TOOL_TIMEOUT_MS = 30_000
DEFAULT_BASH_TIMEOUT_MS = 60_000

RISK_SAFE = "safe"
RISK_LOW = "low"
RISK_MEDIUM = "medium"
RISK_HIGH = "high"

CONCURRENCY_GROUP_READONLY = "read_only"
CONCURRENCY_GROUP_WORKSPACE_MUTATION = "workspace_mutation"
CONCURRENCY_GROUP_SHELL = "shell"
CONCURRENCY_GROUP_CREWMATE = "crewmate"

COST_CLASS_LOW = "low"
COST_CLASS_MEDIUM = "medium"
COST_CLASS_HIGH = "high"
LATENCY_CLASS_LOW = "low"
LATENCY_CLASS_HIGH = "high"

TOOL_DOMAIN_WORKSPACE_DISCOVERY = "workspace_discovery"
TOOL_DOMAIN_READ = "read"
TOOL_DOMAIN_EDIT = "edit"
TOOL_DOMAIN_EXECUTION = "execution"
TOOL_DOMAIN_WEB = "web"
TOOL_DOMAIN_TASK = "task"
TOOL_DOMAIN_CREWMATE = "crewmate"
TOOL_DOMAIN_DISCOVERY = "discovery"

CAPABILITY_TOOL_DISCOVERY = "tool_discovery"
DISCOVER_CAPABILITIES_TOOL = "discover_capabilities"
GET_TOOL_DEFINITION_TOOL = "get_tool_definition"
MAX_ACTIVE_TOOLS_PER_TURN = 20

FILE_WRITE_TOOL = "file_write"
FILE_EDIT_TOOL = "file_edit"
FILE_DELETE_TOOL = "file_delete"
FILE_READ_TOOL = "file_read"
APPLY_PATCH_TOOL = "apply_patch"
BASH_TOOL = "bash"
TERMINAL_TOOL = "terminal"

FILE_OVERWRITE_PARAM = "overwrite"
BASH_WORKDIR_PARAM = "workdir"
EXPECTED_HASH_PARAM = "expected_sha256"

AUTO_LINT_FIX_ENABLED = True

MISSING_PATH_RECOVERABLE_KEY = "recoverable_miss"
MISSING_PATH_KEY = "missing_path"
MISSING_PATH_ENTRIES_KEY = "workspace_entries"
MISSING_PATH_HINT_KEY = "hint"
MISSING_PATH_HINT_MAX_ENTRIES = 12
MISSING_PATH_HINT_LEAD = "Use an existing workspace path"

CREWMATE_OBSERVATION_CHARS = 400

BASH_TOOL_DESCRIPTION_WINDOWS = (
    "Run a PowerShell command in the workspace for process execution (tests, lint, "
    "build). PowerShell only; never Unix commands like ls -la, mkdir -p. NEVER use "
    "bash to list, search, read, write, or edit files: use list_dir, glob, grep, "
    "file_read, file_write, file_edit. All shell listings (dir, ls, Get-ChildItem) "
    "are refused. To act in a subfolder: 'Set-Location <folder>;'."
)
BASH_TOOL_DESCRIPTION_UNIX = (
    "Run a shell command in the workspace for process execution (tests, lint, build). "
    "POSIX/bash only: mkdir -p, rm; never PowerShell. NEVER use bash to list, search, "
    "read, write, or edit files: use list_dir, glob, grep, file_read, file_write, "
    "file_edit. All shell listings (ls, dir, find) are refused. "
    "To act in a subfolder: 'cd <folder> &&'."
)
BASH_TOOL_COMMAND_PARAM_WINDOWS = "PowerShell command to execute (Windows PowerShell syntax only)"
BASH_TOOL_COMMAND_PARAM_UNIX = "Shell command to execute (POSIX/bash syntax only)"

FILE_EXISTS_ERROR_MARKER = "already exists"
FILE_ALREADY_EXISTS_ERROR = (
    "File already exists: {path}. Use {overwrite_param}: true to replace it."
)

MAX_TOOL_OUTPUT_BASELINE = ZENITH_MAX_TOOL_OUTPUT

ATTACHMENT_MAX_FILE = 512 * 1024
ATTACHMENT_MAX_TOTAL = 2 * 1024 * 1024

ZENITH_IGNORE_FILE_NAME = ".zenithignore"
DEFAULT_ZENITH_IGNORE_CONTENT = """\
# .zenithignore — paths Zenith treats as nonexistent (never scanned or altered).
# Syntax mirrors .gitignore: one pattern per line, '#' comments,
# trailing '/' pins a directory, '*' wildcards are allowed, '!' negates.
.git/
.svn/
.hg/
node_modules/
__pycache__/
.pytest_cache/
.mypy_cache/
.mypy/
.ruff_cache/
.tox/
.cache/
htmlcov/
.nyc_output/
coverage/
.venv/
venv/
dist/
build/
.next/
.turbo/
.gemini/
.idea/
.vscode/
.zenith/
.agents/
.freebuff/
ref_repo/
reference_repo/
data/
.env
.env.*
*.log
package-lock.json
pnpm-lock.yaml
yarn.lock
poetry.lock
Cargo.lock
"""

GLOB_MAX_RESULTS = 100
GLOB_MAX_OUTPUT_CHARS = 10_000
GREP_MAX_RESULTS = 100
GREP_MAX_OUTPUT_CHARS = 10_000
BROAD_PATTERN_THRESHOLD = 50
TOOL_DIGEST_MAX_CHARS = 300
DEFAULT_FILE_READ_LINES = 250
MAX_FILE_READ_LINES = 1000
FILE_READ_MAX_OUTPUT_CHARS = 40_000
TOOL_MAX_OUTPUT_CHARS = 15_000

EXPLORE_TOOL = "explore"
APPOGEE_AGENT_ID = "apogee"
APPOGEE_AGENT_NAME = "Apogee"
APPOGEE_AGENT_ROLE = "Codebase Cartographer"
EXPLORE_BUDGETS: dict[str, dict[str, int]] = {
    "quick": {"timeout_s": 150, "context_tokens": 32_000},
    "standard": {"timeout_s": 240, "context_tokens": 64_000},
    "deep": {"timeout_s": 360, "context_tokens": 96_000},
}
EXPLORE_THOROUGHNESS_LEVELS = ("quick", "standard", "deep")
DEFAULT_EXPLORE_THOROUGHNESS = "standard"
EXPLORE_PARALLEL_DEFAULT = 2
EXPLORE_BUDGET_WINDOW_SECONDS = 600.0
CREWMATE_TOOL_CALL_LIMIT = 12
EXPLORE_DELEGATION_MODES = ("off", "tool", "proactive")
DEFAULT_EXPLORE_DELEGATION = "tool"
EXPLORE_RESULT_MAX_CHARS = 2_000
EXPLORE_CUSTOM_NAME_MAX_CHARS = 32
EXPLORE_CUSTOM_ROLE_MAX_CHARS = 48
EXPLORE_CUSTOM_FOCUS_MAX_CHARS = 600
EXPLORE_BRIEF_MAX_CHARS = 1_600
ENRICH_SKIP_MIN_CHARS = 120
ENRICH_DELIVERABLE_VERBS = (
    "find",
    "locate",
    "map",
    "trace",
    "list",
    "identify",
    "compare",
    "audit",
)
