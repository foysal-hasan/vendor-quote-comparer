"""Comparer storage in Postgres. Row-level security limits every query to one organization; queries
also name `org_id`, so they use the right index and stay correct on their own."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from psycopg.types.json import Jsonb

from foundation.infrastructure.database import Database, Row
from foundation.infrastructure.jobs import PostgresJobs
from foundation.infrastructure.organization_store import OrganizationStore
from products.vendor_quote_comparer.application.ports import (
    Comparison,
    ComparisonInfo,
    QuoteSource,
    QuoteStatus,
    StoredQuote,
)
from products.vendor_quote_comparer.domain.comparison import Need, Settings
from products.vendor_quote_comparer.domain.quotes import Quote


class PostgresQuotes(OrganizationStore):
    async def lock_storage(self) -> None:
        await self._one("SELECT pg_advisory_xact_lock(hashtextextended('vendor_quote:' || %(org)s::text, 0))")

    async def stored_items(self) -> int:
        row = await self._one(
            """SELECT (SELECT count(*) FROM vendor_quote_comparisons WHERE org_id = %(org)s)
                    + (SELECT count(*) FROM vendor_quote_quotes WHERE org_id = %(org)s) AS n"""
        )
        return row["n"] if row else 0

    # Comparisons

    async def add_comparison(self, name: str, currency: str, needs: Sequence[Need], actor: str) -> UUID:
        row = await self._one(
            """INSERT INTO vendor_quote_comparisons (org_id, name, currency, needs, settings, created_by)
               VALUES (%(org)s, %(name)s, %(currency)s, %(needs)s, %(settings)s, %(actor)s) RETURNING id""",
            name=name, currency=currency, needs=Jsonb([n.model_dump(mode="json") for n in needs]),
            settings=Jsonb(Settings().model_dump(mode="json")), actor=actor,
        )
        assert row is not None  # noqa: S101
        return row["id"]

    async def comparisons(self, before: UUID | None, limit: int) -> list[ComparisonInfo]:
        rows = await self._all(
            """SELECT id, name, currency, created_by, created_at,
                      (SELECT count(*) FROM vendor_quote_quotes q
                       WHERE q.org_id = %(org)s AND q.comparison_id = c.id) AS quotes
               FROM vendor_quote_comparisons c
               WHERE org_id = %(org)s AND (%(before)s::uuid IS NULL OR id < %(before)s)
               ORDER BY id DESC LIMIT %(limit)s""",
            before=before, limit=limit,
        )
        return [ComparisonInfo(**r) for r in rows]

    async def comparison(self, comparison_id: UUID) -> Comparison | None:
        row = await self._one(
            """SELECT id, name, currency, needs, settings, version, settings_by, created_by, created_at
               FROM vendor_quote_comparisons WHERE org_id = %(org)s AND id = %(id)s""",
            id=comparison_id,
        )
        if row is None:
            return None
        values: Row = row | {
            "needs": [Need.model_validate(n) for n in row["needs"]],
            "settings": Settings.model_validate(row["settings"]),
        }
        return Comparison(**values)

    async def save_settings(self, comparison_id: UUID, version: int, settings: Settings, actor: str) -> bool:
        return await self._changed(
            """UPDATE vendor_quote_comparisons
               SET settings = %(settings)s, settings_by = %(actor)s, version = version + 1
               WHERE org_id = %(org)s AND id = %(id)s AND version = %(version)s""",
            id=comparison_id, version=version, settings=Jsonb(settings.model_dump(mode="json")), actor=actor,
        )

    async def delete_comparison(self, comparison_id: UUID) -> bool:
        return await self._changed(
            "DELETE FROM vendor_quote_comparisons WHERE org_id = %(org)s AND id = %(id)s", id=comparison_id
        )

    # Quotes

    async def quotes(self, comparison_id: UUID) -> list[StoredQuote]:
        rows = await self._all(
            """SELECT id, vendor, status, run, use_ai, error, reading, updated_by, updated_at FROM vendor_quote_quotes
               WHERE org_id = %(org)s AND comparison_id = %(comparison)s ORDER BY id""",
            comparison=comparison_id,
        )
        return [_stored_quote(r) for r in rows]

    async def quote_text(self, comparison_id: UUID, quote_id: UUID) -> str | None:
        row = await self._one(
            """SELECT body FROM vendor_quote_quotes
               WHERE org_id = %(org)s AND comparison_id = %(comparison)s AND id = %(id)s""",
            comparison=comparison_id, id=quote_id,
        )
        return row["body"] if row else None

    async def add_quote(self, comparison_id: UUID, vendor: str, text: str, use_ai: bool, actor: str) -> UUID | None:
        row = await self._one(
            """INSERT INTO vendor_quote_quotes (org_id, comparison_id, vendor, body, use_ai, updated_by)
               SELECT %(org)s, id, %(vendor)s, %(text)s, %(use_ai)s, %(actor)s FROM vendor_quote_comparisons
               WHERE org_id = %(org)s AND id = %(comparison)s FOR KEY SHARE
               ON CONFLICT (comparison_id, lower(vendor)) DO NOTHING RETURNING id""",
            comparison=comparison_id, vendor=vendor, text=text, use_ai=use_ai, actor=actor,
        )
        return row["id"] if row else None

    async def replace_quote(
        self, comparison_id: UUID, quote_id: UUID, run: int, text: str, use_ai: bool, actor: str
    ) -> int | None:
        row = await self._one(
            """UPDATE vendor_quote_quotes SET body = %(text)s, use_ai = %(use_ai)s, status = 'reading', run = run + 1,
               reading = NULL, error = NULL, updated_by = %(actor)s, updated_at = now()
               WHERE org_id = %(org)s AND comparison_id = %(comparison)s AND id = %(id)s AND run = %(run)s
               RETURNING run""",
            comparison=comparison_id, id=quote_id, run=run, text=text, use_ai=use_ai, actor=actor,
        )
        return row["run"] if row else None

    async def delete_quote(self, comparison_id: UUID, quote_id: UUID) -> bool:
        return await self._changed(
            """DELETE FROM vendor_quote_quotes
               WHERE org_id = %(org)s AND comparison_id = %(comparison)s AND id = %(id)s""",
            comparison=comparison_id, id=quote_id,
        )

    async def source(self, quote_id: UUID, run: int) -> QuoteSource | None:
        row = await self._one(
            """SELECT q.body, q.use_ai, c.needs FROM vendor_quote_quotes q
               JOIN vendor_quote_comparisons c ON c.id = q.comparison_id AND c.org_id = q.org_id
               WHERE q.org_id = %(org)s AND q.id = %(id)s AND q.run = %(run)s AND q.status = 'reading'""",
            id=quote_id, run=run,
        )
        return QuoteSource(row["body"], row["use_ai"], [n["name"] for n in row["needs"]]) if row else None

    async def finish_reading(
        self, quote_id: UUID, run: int, status: QuoteStatus, reading: Quote | None, error: str | None
    ) -> bool:
        return await self._changed(
            """UPDATE vendor_quote_quotes SET status = %(status)s, reading = %(reading)s, error = %(error)s
               WHERE org_id = %(org)s AND id = %(id)s AND run = %(run)s AND status = 'reading'""",
            id=quote_id, run=run, status=status.value, error=error,
            reading=Jsonb(reading.model_dump(mode="json")) if reading else None,
        )


def _stored_quote(row: Row) -> StoredQuote:
    values: Row = row | {
        "status": QuoteStatus(row["status"]),
        "reading": Quote.model_validate(row["reading"]) if row["reading"] else None,
    }
    return StoredQuote(**values)


@dataclass(frozen=True)
class QuoteSession:
    store: PostgresQuotes
    jobs: PostgresJobs


class PostgresQuoteUnits:
    def __init__(self, database: Database):
        self._database = database

    @asynccontextmanager
    async def __call__(self, org_id: UUID) -> AsyncIterator[QuoteSession]:
        async with self._database.transaction(org_id) as connection:
            yield QuoteSession(PostgresQuotes(connection, org_id), PostgresJobs(connection))
