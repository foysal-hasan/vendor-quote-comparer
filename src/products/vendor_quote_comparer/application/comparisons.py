"""Creating comparisons, adding quotes and ranking them."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from foundation.domain.errors import Conflict, InvalidInput, LimitReached, NotFound
from foundation.domain.plans import PLANS
from products.vendor_quote_comparer.domain.comparison import Need, Ranking, Settings, rank
from products.vendor_quote_comparer.domain.export import to_csv
from products.vendor_quote_comparer.domain.units import to_base

from .ports import Comparison, ComparisonInfo, QuoteStore, QuoteUnits, StoredQuote

READ_JOB = "vendor_quotes.read"
MAX_QUOTES = 20


@dataclass(frozen=True)
class ComparisonView:
    comparison: Comparison
    quotes: list[StoredQuote]
    ranking: Ranking


class Comparisons:
    def __init__(self, units: QuoteUnits):
        self._units = units

    async def create(self, org_id: UUID, actor: str, name: str, currency: str, needs: Sequence[Need]) -> UUID:
        needs = [n.model_copy(update={"name": " ".join(n.name.split()), "unit": n.unit.strip()}) for n in needs]
        name = name.strip()
        if not name or not all(n.name for n in needs):
            raise InvalidInput("The comparison and every item need a name.")
        if len({n.name for n in needs}) < len(needs):
            raise InvalidInput("Each item needs a different name.")
        for need in needs:
            try:
                to_base(need.quantity, need.unit)
            except ValueError as e:
                raise InvalidInput(str(e)) from e
        async with self._units(org_id) as unit:
            await _check_storage(unit.store)
            return await unit.store.add_comparison(name, currency, needs, actor)

    async def list(self, org_id: UUID, before: UUID | None, limit: int) -> list[ComparisonInfo]:
        async with self._units(org_id) as unit:
            return await unit.store.comparisons(before, limit)

    async def view(self, org_id: UUID, comparison_id: UUID) -> ComparisonView:
        async with self._units(org_id) as unit:
            comparison = await _existing(unit.store, comparison_id)
            quotes = await unit.store.quotes(comparison_id)
        read = [(q.vendor, q.reading) for q in quotes if q.reading]
        ranking = await asyncio.to_thread(
            rank, comparison.needs, read, comparison.currency, comparison.settings, _today()
        )
        return ComparisonView(comparison, quotes, ranking)

    async def export(self, org_id: UUID, comparison_id: UUID) -> str:
        return to_csv((await self.view(org_id, comparison_id)).ranking)

    async def change_settings(
        self, org_id: UUID, actor: str, comparison_id: UUID, version: int, settings: Settings
    ) -> None:
        async with self._units(org_id) as unit:
            comparison = await _existing(unit.store, comparison_id)
            if comparison.currency in settings.rates:
                raise InvalidInput(f"{comparison.currency} is the currency of this comparison and needs no rate.")
            # Someone east of UTC may already be on the next day.
            if any(r.as_of > _today() + timedelta(days=1) for r in settings.rates.values()):
                raise InvalidInput("The date of an exchange rate cannot be in the future.")
            if not await unit.store.save_settings(comparison_id, version, settings, actor):
                raise Conflict("Someone else changed these settings. Load the comparison again.")

    async def delete(self, org_id: UUID, comparison_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_comparison(comparison_id):
                raise NotFound("There is no such comparison.")

    async def quote_text(self, org_id: UUID, comparison_id: UUID, quote_id: UUID) -> str:
        async with self._units(org_id) as unit:
            text = await unit.store.quote_text(comparison_id, quote_id)
        if text is None:
            raise NotFound("There is no such quote.")
        return text

    async def add_quote(
        self, org_id: UUID, actor: str, comparison_id: UUID, vendor: str, text: str, use_ai: bool
    ) -> UUID:
        vendor = " ".join(vendor.split())
        if not vendor or not text.strip():
            raise InvalidInput("A quote needs a vendor and some text.")
        async with self._units(org_id) as unit:
            await _check_storage(unit.store)
            await _existing(unit.store, comparison_id)
            if len(await unit.store.quotes(comparison_id)) >= MAX_QUOTES:
                raise InvalidInput(f"A comparison holds at most {MAX_QUOTES} quotes.")
            quote_id = await unit.store.add_quote(comparison_id, vendor, text, use_ai, actor)
            if quote_id is None:
                raise Conflict(f"{vendor} already has a quote here. Edit that one.")
            await unit.jobs.add(READ_JOB, {"quote_id": str(quote_id), "run": 1}, org_id)
        return quote_id

    async def replace_quote(
        self, org_id: UUID, actor: str, comparison_id: UUID, quote_id: UUID, run: int, text: str, use_ai: bool
    ) -> None:
        if not text.strip():
            raise InvalidInput("The quote is empty.")
        async with self._units(org_id) as unit:
            if await unit.store.quote_text(comparison_id, quote_id) is None:
                raise NotFound("There is no such quote.")
            new_run = await unit.store.replace_quote(comparison_id, quote_id, run, text, use_ai, actor)
            if new_run is None:
                raise Conflict("Someone else changed this quote. Load the comparison again.")
            await unit.jobs.add(READ_JOB, {"quote_id": str(quote_id), "run": new_run}, org_id)

    async def delete_quote(self, org_id: UUID, comparison_id: UUID, quote_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_quote(comparison_id, quote_id):
                raise NotFound("There is no such quote.")


async def _existing(store: QuoteStore, comparison_id: UUID) -> Comparison:
    comparison = await store.comparison(comparison_id)
    if comparison is None:
        raise NotFound("There is no such comparison.")
    return comparison


async def _check_storage(store: QuoteStore) -> None:
    await store.lock_storage()
    limit = PLANS[await store.plan()].storage_items
    if await store.stored_items() >= limit:
        raise LimitReached(f"Your plan includes {limit} comparisons and quotes together. Delete some or upgrade.")


def _today() -> date:
    return datetime.now(UTC).date()
