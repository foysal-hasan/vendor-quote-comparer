"""The background job that reads one quote: with rules, or with the AI and a check of every fact."""

from __future__ import annotations

import asyncio
from uuid import UUID

from foundation.application.ports import LanguageModel
from foundation.domain.errors import LimitReached, Unavailable
from products.vendor_quote_comparer.domain.ai_reading import INSTRUCTIONS, AiQuote, build_prompt, check_ai_quote
from products.vendor_quote_comparer.domain.quotes import Quote
from products.vendor_quote_comparer.domain.reading import read_quote

from .ports import QuoteSource, QuoteStatus, QuoteUnits

PRODUCT = "vendor-quote-comparer"


class Reading:
    def __init__(self, units: QuoteUnits, model: LanguageModel):
        self._units, self._model = units, model

    async def read(self, org_id: UUID, quote_id: UUID, run: int) -> None:
        async with self._units(org_id) as unit:
            source = await unit.store.source(quote_id, run)
            plan = await unit.store.plan()
        if source is None:
            return
        reading, error = await asyncio.to_thread(read_quote, source.text), None
        if source.use_ai:
            reading, error = await self._read_with_ai(org_id, plan, source, reading)
        async with self._units(org_id) as unit:
            await unit.store.finish_reading(quote_id, run, QuoteStatus.READY, reading, error)

    async def _read_with_ai(
        self, org_id: UUID, plan: str, source: QuoteSource, by_rules: Quote
    ) -> tuple[Quote, str | None]:
        try:
            found = await self._model.structured(
                org_id=org_id, plan=plan, product=PRODUCT, system=INSTRUCTIONS,
                prompt=build_prompt(source.text, source.needs), schema=AiQuote,
            )
        except (LimitReached, Unavailable) as e:
            return by_rules, e.message
        return await asyncio.to_thread(check_ai_quote, found, source.text, source.needs, by_rules), None

    async def give_up(self, org_id: UUID, quote_id: UUID, run: int) -> None:
        async with self._units(org_id) as unit:
            await unit.store.finish_reading(
                quote_id, run, QuoteStatus.FAILED, None, "The app failed while reading this quote. Save it again."
            )
