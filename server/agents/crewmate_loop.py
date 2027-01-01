from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from server.config.constants import BUILD_MODE
from server.config.settings import AGENT_MODES, AppSettings
from server.domain.events import Event, EventKind
from server.domain.message import Message
from server.providers.base import BaseProvider
from server.sessions.child import (
    add_crewmate_parent_usage,
    create_crewmate_child_session,
    settle_crewmate_child_session,
)
from server.toolkit.registry import ToolRegistry

from .context import ContextManager
from .simple_loop import SimpleLoop

logger = logging.getLogger(__name__)


class CrewmateLoop:
    def __init__(
        self,
        config: AppSettings,
        provider: BaseProvider,
        tool_registry: ToolRegistry,
        compaction_service=None,
    ) -> None:
        self.config = config
        self.provider = provider
        self.tool_registry = tool_registry
        self._compaction_service = compaction_service

    async def run(
        self,
        session_id: str,
        plan_output: str,
        user_prompt: str,
        session_repo=None,
        message_repo=None,
    ) -> AsyncIterator[Event]:
        child_session_id = await create_crewmate_child_session(session_id, session_repo)
        try:
            context_manager = ContextManager(self.config)
            agent = SimpleLoop(
                self.config,
                self.provider,
                context_manager,
                self.tool_registry,
                compaction_service=self._compaction_service,
            )
            sub_prompt = (
                f"Implement this plan:\n\n{plan_output}\n\nUser request: {user_prompt}"
                if user_prompt and user_prompt.strip()
                else f"Implement this plan:\n\n{plan_output}"
            )
            mode_config = AGENT_MODES.get(BUILD_MODE)
            model_override = (
                mode_config.model_override if mode_config and mode_config.model_override else None
            )
            response_text = ""
            metrics = {}
            async for event in agent.process_prompt(
                prompt=sub_prompt,
                session_id=child_session_id,
                history=[],
                mode=BUILD_MODE,
                plan_context="",
                model_override=model_override,
            ):
                if event.kind == EventKind.MESSAGE and not event.data.get("partial"):
                    response_text += event.data.get("text", "")
                if event.kind == EventKind.SUCCESS:
                    metrics = event.data
                yield event
            if message_repo and response_text:
                try:
                    assistant_msg = Message(
                        session_id=child_session_id,
                        role="assistant",
                        content=response_text,
                    )
                    await message_repo.create(assistant_msg)
                    logger.info(
                        "Crewmate message persisted: session=%s %d chars",
                        child_session_id,
                        len(response_text),
                    )
                except Exception:
                    logger.exception("Failed to persist crewmate message")
            if session_repo and metrics:
                await add_crewmate_parent_usage(
                    session_id,
                    session_repo,
                    tokens=metrics.get("used", 0),
                )
        finally:
            await settle_crewmate_child_session(child_session_id, session_repo)
