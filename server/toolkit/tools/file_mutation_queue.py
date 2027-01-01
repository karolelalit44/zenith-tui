
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


class FileMutationQueue:

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._guard = asyncio.Lock()

    async def _lock_for(self, key: str) -> asyncio.Lock:
        async with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    @staticmethod
    def _key(workspace_root: str) -> str:
        return str(Path(workspace_root).resolve())

    @asynccontextmanager
    async def mutation(self, workspace_root: str | None = None) -> AsyncIterator[None]:
        if workspace_root is None:
            lock = await self._lock_for("__global__")
        else:
            lock = await self._lock_for(self._key(workspace_root))
        async with lock:
            yield

    async def run_exclusive(
        self,
        workspace_root: str,
        fn: Callable[..., Awaitable[T]],
        *args: Any,
        **kwargs: Any,
    ) -> T:
        async with self.mutation(workspace_root):
            return await fn(*args, **kwargs)


FILE_MUTATION_QUEUE: FileMutationQueue = FileMutationQueue()
