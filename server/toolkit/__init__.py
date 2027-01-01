import logging

from server.config.settings import AppSettings

from .base import BaseTool, ToolContext, ToolMiddleware, ToolResult
from .catalog import ToolInventoryEntry, build_inventory
from .discovery import DiscoverCapabilitiesTool, GetToolDefinitionTool
from .registry import ToolRegistry
from .registry_validation import validate_registry
from .resolver import DISCOVERY_TOOLS, SchemaResolver, build_mode_tool_seed
from .schema_metrics import estimate_tool_schema_tokens, measure_registry_schema_tokens
from .tools.apply_patch import ApplyPatchTool
from .tools.bash import BashTool
from .tools.context_retrieve import ContextRetrieveTool
from .tools.file_delete import FileDeleteTool
from .tools.file_edit import FileEditTool
from .tools.file_move import FileCopyTool, FileMoveTool
from .tools.file_read import FileReadTool
from .tools.file_stat import FileStatTool
from .tools.file_write import FileWriteTool
from .tools.glob import GlobTool
from .tools.grep import GrepTool
from .tools.job_kill import JobKillTool
from .tools.job_output import JobOutputTool
from .tools.list_dir import ListDirTool
from .tools.todo import TodoTool
from .tools.webfetch import WebfetchTool
from .tools.websearch import WebsearchTool

logger = logging.getLogger(__name__)

__all__ = [
    "DISCOVERY_TOOLS",
    "ApplyPatchTool",
    "BaseTool",
    "BashTool",
    "ContextRetrieveTool",
    "DiscoverCapabilitiesTool",
    "FileCopyTool",
    "FileDeleteTool",
    "FileEditTool",
    "FileMoveTool",
    "FileReadTool",
    "FileStatTool",
    "FileWriteTool",
    "GetToolDefinitionTool",
    "GlobTool",
    "GrepTool",
    "JobKillTool",
    "JobOutputTool",
    "SchemaResolver",
    "TodoTool",
    "ToolContext",
    "ToolInventoryEntry",
    "ToolMiddleware",
    "ToolRegistry",
    "ToolResult",
    "WebfetchTool",
    "WebsearchTool",
    "build_inventory",
    "build_mode_tool_seed",
    "estimate_tool_schema_tokens",
    "measure_registry_schema_tokens",
    "validate_registry",
]


def create_default_registry(
    timeout: int = 30,
    provider: object | None = None,
    hooks: object | None = None,
    config: AppSettings | None = None,
) -> ToolRegistry:
    from .middleware import (
        HookMiddleware,
        LoggingMiddleware,
        SafetyCheckMiddleware,
    )
    from .middleware.plan_write import PlanWriteGuard
    from .middleware.read_only import ReadOnlyModeGuard
    from .permissions import PermissionManager, PermissionMiddleware

    registry = ToolRegistry()
    registry.register_middleware(LoggingMiddleware())
    registry.register_middleware(PlanWriteGuard())
    permission_manager = PermissionManager(config=config)
    registry.permission_manager = permission_manager
    registry.register(BashTool(timeout=timeout))
    registry.register(FileReadTool())
    registry.register(FileStatTool())
    registry.register(FileWriteTool())
    registry.register(FileEditTool())
    registry.register(ApplyPatchTool())
    registry.register(FileDeleteTool())
    registry.register(FileMoveTool())
    registry.register(FileCopyTool())
    registry.register(GlobTool())
    registry.register(GrepTool())
    registry.register(ListDirTool())
    registry.register(WebfetchTool(provider=provider))
    registry.register(WebsearchTool())
    registry.register(JobOutputTool())
    registry.register(JobKillTool())
    registry.register(TodoTool())
    registry.register(ContextRetrieveTool())
    if config is not None and getattr(config, "explore_delegation", "tool") != "off":
        from .tools.explore_tool import ExploreTool

        registry.register(
            ExploreTool(
                config=config,
                provider=provider,
                tool_registry=registry,
                weak_model=getattr(config, "weak_model", None),
            )
        )
    registry.register(DiscoverCapabilitiesTool(registry=registry))
    registry.register(GetToolDefinitionTool(registry=registry))
    if hooks is not None:
        from server.domain.hooks import HookRunner

        registry.register_middleware(HookMiddleware(HookRunner(hooks)))
    registry.register_middleware(SafetyCheckMiddleware())
    registry.register_middleware(ReadOnlyModeGuard(registry))
    registry.register_middleware(PermissionMiddleware(permission_manager))
    validation_errors = validate_registry(registry)
    if validation_errors:
        for error in validation_errors:
            logger.error("  %s", error)
        raise ValueError(
            "Tool registry validation failed: " + "; ".join(validation_errors)
        )
    return registry
