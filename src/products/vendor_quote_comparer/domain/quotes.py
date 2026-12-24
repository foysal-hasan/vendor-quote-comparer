"""What was read from one quote. Every fact keeps the text that proves it."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

type TermKind = Literal[
    "delivery", "free_delivery_over", "min_order", "discount_pct", "discount_over", "payment_days", "lead_days",
    "warranty_months", "tax_pct",
]


class Item(BaseModel):
    description: str
    dimension: str | None = None
    pack_size: Decimal | None = None  # in base units
    price: Decimal
    min_packs: int = 1
    need: str | None = None
    evidence: str


class Term(BaseModel):
    value: Decimal
    evidence: str


class TaxWording(BaseModel):
    included: bool
    evidence: str


class Fee(BaseModel):
    name: str
    amount: Decimal
    evidence: str


class Note(BaseModel):
    text: str
    evidence: str


class Quote(BaseModel):
    currency: str | None = None
    other_currencies: list[str] = []
    items: list[Item] = []
    fees: list[Fee] = []
    terms: dict[TermKind, Term] = {}
    tax: TaxWording | None = None
    watch: list[Note] = []
    rejected: list[str] = []
    method: Literal["rules", "ai"] = "rules"
