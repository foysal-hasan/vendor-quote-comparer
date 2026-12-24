"""Request and response shapes. Amounts are decimal numbers written as strings, so no cent is lost."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from foundation.api.text import Text
from products.vendor_quote_comparer.application.comparisons import ComparisonView
from products.vendor_quote_comparer.application.ports import QuoteStatus
from products.vendor_quote_comparer.domain.comparison import Evaluation, Need, Settings, Stability
from products.vendor_quote_comparer.domain.money import Currency

MAX_NEEDS = 50


class NeedIn(Need):
    name: Text = Field(min_length=1, max_length=120)


class ComparisonIn(BaseModel):
    name: Text = Field(min_length=1, max_length=120)
    currency: Currency = Field(description="Every total is shown in this currency. It cannot change later.")
    needs: list[NeedIn] = Field(min_length=1, max_length=MAX_NEEDS)


class ComparisonInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    currency: str
    quotes: int
    created_by: str
    created_at: datetime


class SettingsIn(Settings):
    version: int = Field(description="The `version` you read. A newer one means somebody else saved first.")


class QuoteTextIn(BaseModel):
    text: Text = Field(min_length=1, max_length=50_000)
    use_ai: bool = Field(default=False, description="For free-form emails. Every fact is checked against the text.")


class QuoteIn(QuoteTextIn):
    vendor: Text = Field(min_length=1, max_length=120)


class QuoteChange(QuoteTextIn):
    run: int = Field(description="The `run` you read. A newer one means somebody else saved first.")


class QuoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    vendor: str
    status: QuoteStatus
    run: int
    use_ai: bool
    error: str | None = Field(description="Why the AI did not read this quote, or why reading failed")
    updated_by: str
    updated_at: datetime


class QuoteTextOut(BaseModel):
    text: str


class ComparisonOut(BaseModel):
    id: UUID
    name: str
    currency: str
    needs: list[Need]
    settings: Settings
    version: int
    settings_by: str | None
    created_by: str
    created_at: datetime
    quotes: list[QuoteOut]
    ranked: list[Evaluation]
    not_ranked: list[Evaluation]
    stability: Stability | None = Field(description="Whether the winner changes when a weight is halved or doubled")

    @classmethod
    def of(cls, view: ComparisonView) -> ComparisonOut:
        quotes = [QuoteOut.model_validate(q) for q in view.quotes]
        return cls(**{**vars(view.comparison), **vars(view.ranking), "quotes": quotes})
