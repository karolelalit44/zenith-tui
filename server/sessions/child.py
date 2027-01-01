from __future__ import annotations

import asyncio
import logging
import uuid

from server.domain.session import Session

logger = logging.getLogger(__name__)


async def create_crewmate_child_session(parent_id: str, session_repo) -> str:
    if not session_repo:
        return str(uuid.uuid4())
    created_id: str | None = None
    try:
        parent = await session_repo.get(parent_id)
        if not parent:
            return str(uuid.uuid4())
        child = Session(
            id=str(uuid.uuid4()),
            title=f"crewmate-{parent.title}",
            mode=parent.mode,
            parent_session_id=parent_id,
            workspace_root=parent.workspace_root,
            provider=parent.provider,
            model=parent.model,
        )
        created_id = child.id
        child.mark_busy()
        created = await session_repo.create(child)
        parent.add_child(created.id)
        await session_repo.update(parent)
        logger.info("Created child session %s -> %s", parent_id, created.id)
        return created.id
    except asyncio.CancelledError:
        if created_id:
            await settle_crewmate_child_session(created_id, session_repo)
        raise
    except Exception as exc:
        if created_id:
            await settle_crewmate_child_session(created_id, session_repo)
        logger.warning("Failed to create child session: %s", exc)
        return str(uuid.uuid4())


async def settle_crewmate_child_session(child_id: str, session_repo) -> None:
    if not session_repo:
        return
    try:
        child = await session_repo.get(child_id)
        if child:
            child.mark_idle()
            await session_repo.update(child)
    except Exception as exc:
        logger.warning("Failed to settle child session %s: %s", child_id, exc)


async def add_crewmate_parent_usage(
    parent_id: str,
    session_repo,
    tokens: int = 0,
    cost: float = 0.0,
) -> None:
    if not session_repo:
        return
    try:
        parent = await session_repo.get(parent_id)
        if parent:
            parent.add_tokens(tokens, cost)
            parent.message_count += 1
            await session_repo.update(parent)
    except Exception as exc:
        logger.warning("Failed to update parent usage for %s: %s", parent_id, exc)
