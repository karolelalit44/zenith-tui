from __future__ import annotations

from typing import Any

from server.config.constants import (
    CONCURRENCY_GROUP_READONLY,
    COST_CLASS_LOW,
    LATENCY_CLASS_LOW,
    RISK_SAFE,
    TOOL_DOMAIN_READ,
)
from server.storage import StorageHome, ensure_materialized, resolve_home
from server.storage.session_store import FileMessageRepository

from ..base import BaseTool, ToolResult
from ..registry import current_tool_session_id


def _preview(text: str, limit: int = 1800) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n... (archived content truncated)"


class ContextRetrieveTool(BaseTool):
    name = "context_retrieve"
    description = (
        "Retrieve a bounded excerpt from this session's archived compaction history "
        "by optional text query. Use it when a previously compacted detail, file, "
        "error, or decision may contain needed continuity."
    )
    capability_id = "context_retrieval"
    read_only = True
    concurrency_group = CONCURRENCY_GROUP_READONLY
    domains = (TOOL_DOMAIN_READ,)
    search_terms = ("context", "memory", "compaction", "history", "retrieve")
    risk_level = RISK_SAFE
    cost_class = COST_CLASS_LOW
    latency_class = LATENCY_CLASS_LOW

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Optional text to match against an archived summary or message."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum matching archives to return.",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 20,
                },
            },
            "required": [],
        }

    async def execute(
        self, params: dict[str, Any], workspace_root: str
    ) -> ToolResult:
        session_id = current_tool_session_id.get()
        if not session_id:
            return ToolResult(
                success=False,
                error="Archived context is unavailable outside a session.",
            )

        query = str(params.get("query") or "").strip()
        try:
            limit = int(params.get("limit", 5))
        except (TypeError, ValueError):
            limit = 5
        limit = min(20, max(1, limit))

        home = StorageHome(resolve_home())
        ensure_materialized(home)
        archives = await FileMessageRepository(home).get_compaction_archives(
            session_id, limit=20
        )
        if not archives:
            return ToolResult(
                success=True,
                output="No archived context is available for this session.",
                metadata={"archives": 0, "matches": 0},
            )

        needle = query.lower()
        matches: list[dict] = []
        for archive in reversed(archives):
            summary = str(archive.get("summary") or "")
            messages = archive.get("messages")
            message_records = messages if isinstance(messages, list) else []
            matching_messages: list[dict] = []
            for message in message_records:
                if not isinstance(message, dict):
                    continue
                content = str(message.get("content") or "")
                if not needle or needle in summary.lower() or needle in content.lower():
                    matching_messages.append(message)
            if needle and needle not in summary.lower() and not matching_messages:
                continue
            matches.append(
                {
                    "archive": archive,
                    "matching_messages": matching_messages,
                }
            )
            if len(matches) >= limit:
                break

        if not matches:
            return ToolResult(
                success=True,
                output=f"No archived context matched query: {query}",
                metadata={"archives": len(archives), "matches": 0},
            )

        sections: list[str] = []
        char_budget = 12000
        for match in matches:
            archive = match["archive"]
            archive_id = str(archive.get("id") or "unknown")
            created_at = str(archive.get("created_at") or "")
            summary = str(archive.get("summary") or "")
            matching_messages = match["matching_messages"]
            header = f"[Archived context {archive_id}"
            if created_at:
                header += f" at {created_at}"
            header += "]"
            section = f"{header}\nSummary: {summary or '(none)'}"
            if matching_messages:
                section += "\nMessages:"
                for message in matching_messages:
                    role = str(message.get("role") or "unknown")
                    content = _preview(str(message.get("content") or ""))
                    section += f"\n- {role}: {content}"
            if len("\n\n".join(sections + [section])) > char_budget:
                section = section[: max(0, char_budget - sum(len(s) for s in sections))]
                section = section.rstrip() + "\n... (archive retrieval truncated)"
            sections.append(section)
            if sum(len(s) for s in sections) >= char_budget:
                break

        output = "\n\n".join(sections)
        return ToolResult(
            success=True,
            output=output,
            metadata={
                "archives": len(archives),
                "matches": len(matches),
                "query": query,
                "truncated": len(output) >= char_budget,
            },
        )
