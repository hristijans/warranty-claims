"""Read-only access to the purpose-built `ai_read` views; nothing else is visible."""

from typing import Any

from psycopg_pool import AsyncConnectionPool

from ai_service import config


def open_pool() -> AsyncConnectionPool[Any]:
    """A pool for the AI database role, in the shape the LangGraph saver needs."""
    return AsyncConnectionPool(
        conninfo=config.database_conninfo(),
        min_size=1,
        max_size=5,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0},
    )


class ViewReader:
    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def _one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cursor = await conn.execute(sql, args)
            row = await cursor.fetchone()
            names = [d.name for d in cursor.description or []]
        return dict(zip(names, row, strict=True)) if row else None

    async def claim(self, claim_pk: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM ai_read.claim WHERE id = %s", claim_pk)

    async def inspection(self, inspection_id: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM ai_read.inspection WHERE id = %s", inspection_id)

    async def rule_set(self, claim_pk: int) -> dict[str, Any] | None:
        row = await self._one(
            "SELECT rule_set FROM ai_read.pinned_rule_set WHERE claim_pk = %s", claim_pk
        )
        return None if row is None else dict(row["rule_set"])

    async def current_answers(self, inspection_id: int) -> list[dict[str, Any]]:
        async with self._pool.connection() as conn:
            cursor = await conn.execute(
                "SELECT question_id, fact_id, value, seq FROM ai_read.current_answer "
                "WHERE inspection_id = %s ORDER BY seq",
                (inspection_id,),
            )
            names = [d.name for d in cursor.description or []]
            return [dict(zip(names, r, strict=True)) for r in await cursor.fetchall()]

    async def evaluation(self, inspection_id: int) -> dict[str, Any] | None:
        """The engine's current result by id and kind; never an outcome."""
        return await self._one(
            "SELECT id, inspection_id, answer_seq, kind FROM ai_read.evaluation "
            "WHERE inspection_id = %s",
            inspection_id,
        )
