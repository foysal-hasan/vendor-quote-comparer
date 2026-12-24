"""HTTP routes. They translate between JSON and the use cases, and nothing else."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from foundation.api.dependencies import PrincipalDep
from products.vendor_quote_comparer.application.comparisons import Comparisons
from products.vendor_quote_comparer.domain.comparison import Settings

from .schemas import (
    ComparisonIn,
    ComparisonInfoOut,
    ComparisonOut,
    QuoteChange,
    QuoteIn,
    QuoteTextOut,
    SettingsIn,
)

Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[UUID | None, Query(description="Return items older than this id")]


def build_router(comparisons: Comparisons) -> APIRouter:
    router = APIRouter(tags=["Vendor quote comparer"])

    async def show(who: PrincipalDep, comparison_id: UUID) -> ComparisonOut:
        return ComparisonOut.of(await comparisons.view(who.org_id, comparison_id))

    @router.get("/comparisons")
    async def list_comparisons(
        who: PrincipalDep, before: Before = None, limit: Limit = 50
    ) -> list[ComparisonInfoOut]:
        """Your comparisons, newest first."""
        return [ComparisonInfoOut.model_validate(c) for c in await comparisons.list(who.org_id, before, limit)]

    @router.post("/comparisons", status_code=201)
    async def create_comparison(body: ComparisonIn, who: PrincipalDep) -> ComparisonOut:
        """Name what you need to buy, with quantities and units. Quotes are added afterwards."""
        return await show(who, await comparisons.create(who.org_id, who.actor, body.name, body.currency, body.needs))

    @router.get("/comparisons/{comparison_id}")
    async def get_comparison(comparison_id: UUID, who: PrincipalDep) -> ComparisonOut:
        """The quotes, the ranking, what is missing and what to ask each vendor."""
        return await show(who, comparison_id)

    @router.delete("/comparisons/{comparison_id}", status_code=204)
    async def delete_comparison(comparison_id: UUID, who: PrincipalDep) -> None:
        """Deletes the comparison with its quotes."""
        await comparisons.delete(who.org_id, comparison_id)

    @router.put("/comparisons/{comparison_id}/settings")
    async def change_settings(comparison_id: UUID, body: SettingsIn, who: PrincipalDep) -> ComparisonOut:
        """Weights, the yearly cost of money, and your own exchange rates with their dates."""
        settings = Settings.model_validate(body.model_dump(exclude={"version"}))
        await comparisons.change_settings(who.org_id, who.actor, comparison_id, body.version, settings)
        return await show(who, comparison_id)

    @router.get("/comparisons/{comparison_id}/export.csv")
    async def export(comparison_id: UUID, who: PrincipalDep) -> Response:
        """The ranking as CSV: one row per amount, with the line of the quote that proves it."""
        content = await comparisons.export(who.org_id, comparison_id)
        headers = {"Content-Disposition": 'attachment; filename="comparison.csv"'}
        # The byte order mark tells spreadsheets that the file is UTF-8.
        return Response(content.encode("utf-8-sig"), media_type="text/csv", headers=headers)

    @router.post("/comparisons/{comparison_id}/quotes", status_code=202)
    async def add_quote(comparison_id: UUID, body: QuoteIn, who: PrincipalDep) -> ComparisonOut:
        """Reading runs in the background. Read the comparison until no quote has the status `reading`."""
        await comparisons.add_quote(who.org_id, who.actor, comparison_id, body.vendor, body.text, body.use_ai)
        return await show(who, comparison_id)

    @router.get("/comparisons/{comparison_id}/quotes/{quote_id}")
    async def get_quote_text(comparison_id: UUID, quote_id: UUID, who: PrincipalDep) -> QuoteTextOut:
        """The text of a quote as it was pasted."""
        return QuoteTextOut(text=await comparisons.quote_text(who.org_id, comparison_id, quote_id))

    @router.put("/comparisons/{comparison_id}/quotes/{quote_id}", status_code=202)
    async def replace_quote(
        comparison_id: UUID, quote_id: UUID, body: QuoteChange, who: PrincipalDep
    ) -> ComparisonOut:
        """Saves a corrected text and reads it again in the background."""
        await comparisons.replace_quote(
            who.org_id, who.actor, comparison_id, quote_id, body.run, body.text, body.use_ai
        )
        return await show(who, comparison_id)

    @router.delete("/comparisons/{comparison_id}/quotes/{quote_id}", status_code=204)
    async def delete_quote(comparison_id: UUID, quote_id: UUID, who: PrincipalDep) -> None:
        """Removes one vendor from the comparison."""
        await comparisons.delete_quote(who.org_id, comparison_id, quote_id)

    return router
