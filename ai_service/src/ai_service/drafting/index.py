"""Retrieval over a policy's clauses. The clauses are the chunks (a smarter chunker is deferred).

Vectors are plain float arrays and similarity is computed here, so no database extension is
needed; the `ai` schema stores them so an index outlives the run that built it.
"""

import math
from dataclasses import dataclass
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool


@dataclass(frozen=True)
class IndexedClause:
    id: str
    label: str
    text: str
    vector: tuple[float, ...]


def cosine(a: tuple[float, ...] | list[float], b: tuple[float, ...] | list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class ClauseIndex:
    """The clauses of one policy only: a search can never return another policy's text."""

    def __init__(self, clauses: list[IndexedClause]) -> None:
        self._clauses = clauses

    def search(self, query: list[float], k: int = 4) -> list[IndexedClause]:
        ranked = sorted(self._clauses, key=lambda c: (-cosine(c.vector, query), c.label))
        return [c for c in ranked[:k] if cosine(c.vector, query) > 0]

    def __len__(self) -> int:
        return len(self._clauses)


class IndexStore(Protocol):
    async def save(
        self, upload_id: int, run_id: str, model: str, clauses: list[IndexedClause]
    ) -> None: ...


class PgIndexStore:
    """Writes the vectors to `ai.clause_embedding` through the AI role."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def save(
        self, upload_id: int, run_id: str, model: str, clauses: list[IndexedClause]
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM clause_embedding WHERE upload_id = %s", (upload_id,))
            for c in clauses:
                await conn.execute(
                    "INSERT INTO clause_embedding (upload_id, clause_id, run_id, model, embedding)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    (upload_id, int(c.id), run_id, model, list(c.vector)),
                )
