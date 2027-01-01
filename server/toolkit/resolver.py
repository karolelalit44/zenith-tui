from __future__ import annotations

from collections import OrderedDict

from server.config.constants import (
    DISCOVER_CAPABILITIES_TOOL,
    GET_TOOL_DEFINITION_TOOL,
    MAX_ACTIVE_TOOLS_PER_TURN,
)
from server.toolkit.registry import ToolRegistry
from server.toolkit.schema_metrics import estimate_tool_schema_tokens

DISCOVERY_TOOLS: tuple[str, ...] = (DISCOVER_CAPABILITIES_TOOL, GET_TOOL_DEFINITION_TOOL)


def build_mode_tool_seed(seed_tools: list[str] | None = None) -> list[str]:
    seed = list(seed_tools or [])
    for name in DISCOVERY_TOOLS:
        if name not in seed:
            seed.append(name)
    return seed


class SchemaResolver:

    def __init__(
        self,
        registry: ToolRegistry | None,
        seed: list[str] | None = None,
        max_tools: int = MAX_ACTIVE_TOOLS_PER_TURN,
    ) -> None:
        self.registry = registry
        self._always_on: tuple[str, ...] = tuple(DISCOVERY_TOOLS) + tuple(seed or [])
        self._max_tools = max_tools
        self._active: OrderedDict[str, None] = OrderedDict()
        self._schema_token_cache: tuple[tuple[tuple[str, ...], str, str], int] | None = None
        for name in seed or []:
            self.request_tool(name)

    def is_active(self, name: str) -> bool:
        return name in self._active

    def active_names(self) -> list[str]:
        return list(self._active)

    def request_tool(self, name: str) -> bool:
        if self.registry is None or self.registry.get(name) is None:
            return False
        if name in self._active:
            self._active.move_to_end(name)
            return True
        self._active[name] = None
        self._evict()
        return True

    def request_tools(self, names: list[str]) -> list[str]:
        if self.registry is None:
            return []
        requested = [n for n in names if self.registry.get(n) is not None]
        for name in requested:
            if name in self._active:
                self._active.move_to_end(name)
            else:
                self._active[name] = None
        self._evict(protected=set(requested))
        return [n for n in requested if n in self._active]

    def _evict(self, protected: set[str] | None = None) -> None:
        protected = protected or set()
        while len(self._active) > self._max_tools:
            for name in self._active:
                if name not in self._always_on and name not in protected:
                    del self._active[name]
                    break
            else:
                break

    def schemas(self, mode: str) -> list[dict]:
        if self.registry is None:
            return []
        return self.registry.get_schemas_for_mode(
            mode, allowed_tools=list(self._active)
        )

    def openai_tools(self, mode: str) -> list[dict]:
        from server.agents.validation import schemas_to_openai_tools

        return schemas_to_openai_tools(self.schemas(mode))

    def schema_tokens(self, model: str, mode: str | None = None) -> int:
        if self.registry is None:
            return 0
        active = tuple(self._active)
        cache_key = (active, model, mode or "")
        cached = self._schema_token_cache
        if cached is not None and cached[0] == cache_key:
            return cached[1]
        total = 0
        if mode:
            schemas = self.schemas(mode)
            tools = [self.registry.get(s["name"]) for s in schemas if isinstance(s, dict) and "name" in s]
        else:
            tools = [self.registry.get(name) for name in active]
        for tool in tools:
            if tool is None:
                continue
            total += estimate_tool_schema_tokens(tool.get_schema(), tool.description, model)
        self._schema_token_cache = (cache_key, total)
        return total
