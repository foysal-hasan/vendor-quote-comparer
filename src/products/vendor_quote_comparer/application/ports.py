"""Storage the comparer needs. Each unit of work belongs to one organization."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from foundation.application.ports import JobQueue
from products.vendor_quote_comparer.domain.comparison import Need, Settings
from products.vendor_quote_comparer.domain.quotes import Quote


class QuoteStatus(StrEnum):
    READING = "reading"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True)
class ComparisonInfo:
    id: UUID
    name: str
    currency: str
    quotes: int
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class Comparison:
    id: UUID
    name: str
    currency: str
    needs: list[Need]
    settings: Settings
    version: int
    settings_by: str | None
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class StoredQuote:
    id: UUID
    vendor: str
    status: QuoteStatus
    run: int
    use_ai: bool
    error: str | None
    reading: Quote | None
    updated_by: str
    updated_at: datetime


@dataclass(frozen=True)
class QuoteSource:
    """What a reading job needs."""

    text: str
    use_ai: bool
    needs: list[str]


class QuoteStore(Protocol):
    async def plan(self) -> str: ...
    async def lock_storage(self) -> None: ...
    async def stored_items(self) -> int:
        """Comparisons and quotes together."""

    async def add_comparison(self, name: str, currency: str, needs: Sequence[Need], actor: str) -> UUID: ...
    async def comparisons(self, before: UUID | None, limit: int) -> list[ComparisonInfo]: ...
    async def comparison(self, comparison_id: UUID) -> Comparison | None: ...
    async def save_settings(self, comparison_id: UUID, version: int, settings: Settings, actor: str) -> bool:
        """Only if `version` is still the current one."""

    async def delete_comparison(self, comparison_id: UUID) -> bool: ...

    async def quotes(self, comparison_id: UUID) -> list[StoredQuote]: ...
    async def quote_text(self, comparison_id: UUID, quote_id: UUID) -> str | None: ...
    async def add_quote(self, comparison_id: UUID, vendor: str, text: str, use_ai: bool, actor: str) -> UUID | None:
        """None when the vendor already has a quote here."""

    async def replace_quote(
        self, comparison_id: UUID, quote_id: UUID, run: int, text: str, use_ai: bool, actor: str
    ) -> int | None:
        """Start reading a new text and return its run. None if `run` is no longer the current one."""

    async def delete_quote(self, comparison_id: UUID, quote_id: UUID) -> bool: ...
    async def source(self, quote_id: UUID, run: int) -> QuoteSource | None:
        """None when this run is no longer the current one, or is finished."""

    async def finish_reading(
        self, quote_id: UUID, run: int, status: QuoteStatus, reading: Quote | None, error: str | None
    ) -> bool: ...


class QuoteUnit(Protocol):
    @property
    def store(self) -> QuoteStore: ...
    @property
    def jobs(self) -> JobQueue: ...


class QuoteUnits(Protocol):
    def __call__(self, org_id: UUID) -> AbstractAsyncContextManager[QuoteUnit]: ...
