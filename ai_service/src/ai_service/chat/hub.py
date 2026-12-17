"""In-process fan-out of live events to the open streams of one inspection.

One AI-service process serves chat today; a second process would need a shared bus.
"""

import asyncio
from collections import defaultdict
from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True)
class Item:
    event: BaseModel
    event_id: int | None


class EventHub:
    def __init__(self) -> None:
        self._queues: dict[int, set[asyncio.Queue[Item]]] = defaultdict(set)
        self._locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    def subscribe(self, inspection_id: int) -> asyncio.Queue[Item]:
        queue: asyncio.Queue[Item] = asyncio.Queue()
        self._queues[inspection_id].add(queue)
        return queue

    def unsubscribe(self, inspection_id: int, queue: asyncio.Queue[Item]) -> None:
        self._queues[inspection_id].discard(queue)
        if not self._queues[inspection_id]:
            del self._queues[inspection_id]

    def publish(self, inspection_id: int, event: BaseModel, event_id: int | None = None) -> None:
        for queue in list(self._queues.get(inspection_id, ())):
            queue.put_nowait(Item(event, event_id))

    def lock(self, inspection_id: int) -> asyncio.Lock:
        """One graph run at a time per inspection."""
        return self._locks[inspection_id]
