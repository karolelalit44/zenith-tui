"""Typed configuration model for Zenith."""

from dataclasses import dataclass

from pydantic import BaseModel, Field, field_validator

from .constants import (
    BUILD_MODE,
    DEFAULT_EXPLORE_DELEGATION,
    EXPLORE_DELEGATION_MODES,
    PLAN_MODE,
    READ_ONLY_MODE,
    READ_ONLY_TOOLS,
)
from .environment import (
    ZENITH_ASYNC_SUMMARY_ENABLED,
    ZENITH_BASH_TIMEOUT,
    ZENITH_CONTEXT_COMPACTION_THRESHOLD,
    ZENITH_EXPLORE_TOKEN_BUDGET,
    ZENITH_HOME,
    ZENITH_LOG_LEVEL,
    ZENITH_MAX_CONTEXT_TOKENS,
    ZENITH_SUMMARY_THRESHOLD,
)
from .providers import ProviderConfig

CORE_PLAN_TOOLS = [
    "file_read",
    "file_stat",
    "file_write",
    "file_edit",
    "file_move",
    "file_copy",
    "glob",
    "grep",
    "websearch",
    "webfetch",
    "todo",
]


@dataclass(frozen=True)
class AgentModeConfig:
    name: str
    allowed_tools: list[str] | None = None
    seed_tools: list[str] | None = None
    description: str = ""
    model_override: str | None = None
    tool_choice: str = "auto"
    crewmate: bool = False


PLAN_MODE_CONFIG = AgentModeConfig(
    name=PLAN_MODE,
    allowed_tools=CORE_PLAN_TOOLS,
    description="Read-only analysis and planning with core tools and dynamic escalation.",
)
CORE_BUILD_TOOLS = [
    "file_read",
    "file_stat",
    "file_edit",
    "file_write",
    "apply_patch",
    "file_move",
    "file_copy",
    "bash",
    "glob",
    "grep",
    "websearch",
    "webfetch",
    "todo",
]
BUILD_MODE_CONFIG = AgentModeConfig(
    name=BUILD_MODE,
    allowed_tools=CORE_BUILD_TOOLS,
    description="Full execution with core tools and dynamic schema escalation.",
    crewmate=True,
)
READ_ONLY_MODE_CONFIG = AgentModeConfig(
    name=READ_ONLY_MODE,
    allowed_tools=READ_ONLY_TOOLS,
    description="Pure read-only investigation: no file-mutation tools attached.",
    tool_choice="none",
)
AGENT_MODES: dict[str, AgentModeConfig] = {
    PLAN_MODE: PLAN_MODE_CONFIG,
    BUILD_MODE: BUILD_MODE_CONFIG,
    READ_ONLY_MODE: READ_ONLY_MODE_CONFIG,
}


class ToolConfig(BaseModel):
    bash_enabled: bool = True
    file_write_enabled: bool = True
    file_edit_enabled: bool = True
    file_delete_enabled: bool = True
    max_bash_timeout: int = Field(default=ZENITH_BASH_TIMEOUT, ge=1, le=300)


class HooksConfig(BaseModel):
    pre_tool_use: list[str] = Field(default_factory=list)
    post_tool_use: list[str] = Field(default_factory=list)
    session_start: list[str] = Field(default_factory=list)
    timeout: int = Field(default=30, ge=1, le=300)


class AppSettings(BaseModel):
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    active_provider: str = ""
    workspace_root: str = "."
    home_dir: str = ZENITH_HOME
    log_level: str = ZENITH_LOG_LEVEL
    tools: ToolConfig = Field(default_factory=ToolConfig)
    max_context_tokens: int = ZENITH_MAX_CONTEXT_TOKENS
    summary_threshold: float = ZENITH_SUMMARY_THRESHOLD
    context_compaction_threshold: float = ZENITH_CONTEXT_COMPACTION_THRESHOLD
    async_summary_enabled: bool = ZENITH_ASYNC_SUMMARY_ENABLED
    auto_approve_plan: bool = False
    auto_overwrite: bool = True
    auto_risky: bool = True
    repo_map_enabled: bool = True
    repo_map_tokens: int | None = None
    plan_model: str | None = None
    weak_model: str | None = None
    explore_delegation: str = DEFAULT_EXPLORE_DELEGATION
    explore_token_budget: int = Field(default=ZENITH_EXPLORE_TOKEN_BUDGET, ge=1_000)
    allowed_ws_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost",
            "https://localhost",
            "http://127.0.0.1",
            "https://127.0.0.1",
        ]
    )
    allow_empty_ws_origin: bool = True
    hooks: HooksConfig = Field(default_factory=HooksConfig)

    @field_validator("active_provider")
    @classmethod
    def validate_active_provider(cls, v: str) -> str:
        return (v or "").strip()

    @field_validator("explore_delegation")
    @classmethod
    def validate_explore_delegation(cls, v: str) -> str:
        mode = (v or "").strip().lower()
        if mode not in EXPLORE_DELEGATION_MODES:
            raise ValueError(
                f"explore_delegation must be one of {', '.join(EXPLORE_DELEGATION_MODES)}"
            )
        return mode

    def get_active_provider_config(self) -> ProviderConfig | None:
        return self.providers.get(self.active_provider)

    def require_active_provider_config(self) -> ProviderConfig:
        config = self.get_active_provider_config()
        if config is None:
            raise ValueError(
                f"Provider '{self.active_provider}' is not configured. Available: {list(self.providers.keys()) or 'none'}. Configure and activate a provider via the setup wizard."
            )
        return config
