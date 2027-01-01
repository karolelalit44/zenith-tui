from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Protocol

from server.agents.summarizer import ConversationSummarizer
from server.config.constants import RUNNING_SUMMARY_MESSAGE_LIMIT

if TYPE_CHECKING:
    from server.config.settings import AppSettings
    from server.providers.base import BaseProvider

logger = logging.getLogger(__name__)


class SessionRepositoryProtocol(Protocol):
    async def get(self, session_id: str) -> Any | None: ...

    async def update(self, session: Any) -> Any: ...


class MessageRepositoryProtocol(Protocol):
    async def get_by_session(
        self, session_id: str, limit: int = 50
    ) -> list[Any]: ...


class RunningSummaryScheduler:
    """Schedules non-blocking per-turn summaries guarded by a monotonic generation counter."""

    def __init__(
        self,
        config: AppSettings,
        provider: BaseProvider,
        session_repo: SessionRepositoryProtocol,
        message_repo: MessageRepositoryProtocol,
    ) -> None:
        self._config = config
        self._provider = provider
        self._session_repo = session_repo
        self._message_repo = message_repo
        self._generations: dict[str, int] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._inflight: set[asyncio.Task] = set()
        self._serialize = asyncio.Lock()

    def schedule(self, session_id: str) -> None:
        if not getattr(self._config, "async_summary_enabled", False):
            return
        generation = self._generations.get(session_id, 0) + 1
        self._generations[session_id] = generation
        task = asyncio.get_running_loop().create_task(self._run(session_id, generation))
        self._tasks[session_id] = task
        self._inflight.add(task)
        task.add_done_callback(self._on_task_done)

    def _on_task_done(self, task: asyncio.Task) -> None:
        self._inflight.discard(task)
        for sid, current in list(self._tasks.items()):
            if current is task:
                self._tasks.pop(sid, None)

    async def drain(self) -> None:
        """Await all in-flight tasks (including superseded ones still holding resources)."""
        pending = [t for t in self._inflight if not t.done()]
        for task in pending:
            try:
                await task
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("Async running summary drain failed: %s", e)

    async def _run(self, session_id: str, generation: int) -> None:
        try:
            if self._generations.get(session_id) != generation:
                return
            messages = await self._message_repo.get_by_session(
                session_id, limit=RUNNING_SUMMARY_MESSAGE_LIMIT
            )
            if not messages:
                return
            session = await self._session_repo.get(session_id)
            if session is None:
                return
            previous = ((session.metadata or {}).get("summary") or "").strip() or None
            model = str(getattr(self._provider, "model", "") or "")
            async with self._serialize:
                summary = await ConversationSummarizer(self._config, self._provider).summarize(
                    messages, model, session_id=session_id, previous_summary=previous
                )
            if not summary or self._generations.get(session_id) != generation:
                return
            session.metadata["summary"] = summary
            await self._session_repo.update(session)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Async running summary failed for %s: %s", session_id, e)
