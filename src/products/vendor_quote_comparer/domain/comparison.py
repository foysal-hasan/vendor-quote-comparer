"""Total cost for the quantities you need, then a weighted score."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Context, Decimal
from typing import Annotated, Literal

import regex
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .money import Currency
from .quotes import Item, Quote, Term, TermKind
from .units import Size, show, to_base

WIDE = Context(prec=60)
OLD_RATE_DAYS = 7
MAX_UNUSED = 5
STOP = {"the", "and", "for", "with", "size", "of", "a", "box", "pack", "case", "carton"}
CRITERIA = ("cost", "lead_time", "warranty", "payment")
type Weight = Annotated[int, Field(ge=0, le=100)]


class Need(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    quantity: Decimal = Field(gt=0, max_digits=13, decimal_places=4)
    unit: str = Field(min_length=1, max_length=20)


class Weights(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cost: Weight = 60
    lead_time: Weight = 15
    warranty: Weight = 10
    payment: Weight = 15

    @model_validator(mode="after")
    def at_least_one(self) -> Weights:
        if not sum(self.model_dump().values()):
            raise ValueError("At least one weight must be above zero")
        return self


class Rate(BaseModel):
    rate: Decimal = Field(gt=0, le=1_000_000, decimal_places=8, description="Value of one unit in your currency")
    as_of: date = Field(description="The day this rate was valid")


class Settings(BaseModel):
    weights: Weights = Weights()
    annual_cost_of_money: Decimal = Field(default=Decimal("0.08"), ge=0, le=1, decimal_places=4)
    rates: dict[Currency, Rate] = Field(default={}, description="Entered by you. The service has no market rates.")


class CostLine(BaseModel):
    need: str
    description: str
    packs: int
    pack_price: Decimal
    cost: Decimal
    unit: str
    unit_price: Decimal
    surplus: Decimal
    evidence: str


class Missing(BaseModel):
    need: str
    why: str


class Step(BaseModel):
    label: str
    amount: Decimal
    evidence: str | None = None


class Evaluation(BaseModel):
    vendor: str
    method: Literal["rules", "ai"]
    currency: str
    lines: list[CostLine]
    missing: list[Missing]
    steps: list[Step]
    invoice: Decimal
    total: Decimal = Field(description="Invoice less the value of the payment terms")
    flags: list[str]
    rejected: list[str] = Field(description="AI facts that failed the check against the quote")
    comparable: bool
    terms: dict[TermKind, Term]
    rank: int | None = None
    score: Decimal | None = None
    parts: dict[str, Decimal] | None = None


class Stability(BaseModel):
    tests: int
    changed: list[str]


class Ranking(BaseModel):
    ranked: list[Evaluation]
    not_ranked: list[Evaluation]
    stability: Stability | None


def rounded(value: Decimal, places: int = 2) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP, WIDE)


def words(text: str) -> set[str]:
    found = regex.findall(r"[^\W_]+", text.lower())
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in found} - STOP


def match_items(needs: Sequence[Need], items: Sequence[Item]) -> dict[str, list[Item]]:
    """Give each item to the needs whose words fit it best, and keep the best items of each need. At least half of
    the words must be there. A toilet cleaner is no offer for a floor cleaner when the quote has both."""
    wanted = {n.name: words(n.name) for n in needs}
    found: dict[str, list[tuple[float, Item]]] = {n.name: [] for n in needs}
    for item in items:
        if item.need:
            found.get(item.need, []).append((1, item))
            continue
        there = words(item.evidence)
        overlap = {name: len(w & there) / len(w) if w else 0 for name, w in wanted.items()}
        best = max(overlap.values())
        for name, share in overlap.items():
            if share == best >= 0.5:
                found[name].append((share, item))
    best_of = {name: max((share for share, _ in items), default=0) for name, items in found.items()}
    return {name: [item for share, item in items if share == best_of[name]] for name, items in found.items()}


class _Evaluator:
    """Adds up one quote in the currency of the comparison."""

    def __init__(
        self, vendor: str, quote: Quote, needs: Sequence[Need], currency: str, settings: Settings, today: date
    ):
        self.vendor, self.quote, self.needs, self.settings, self.today = vendor, quote, needs, settings, today
        self.flags = [f"{n.text}: “{n.evidence}”" for n in quote.watch]
        self.lines: list[CostLine] = []
        self.missing: list[Missing] = []
        self.steps: list[Step] = []
        self.comparable = True
        self.shown = currency
        self.rate = self._convert(quote.currency, currency)
        self.values = {kind: term.value for kind, term in quote.terms.items()}

    def _convert(self, stated: str | None, home: str) -> Decimal:
        if self.quote.other_currencies:
            self.comparable = False
            named = ", ".join([str(stated), *self.quote.other_currencies])
            self.flags.append(f"The quote mixes currencies ({named}). Ask for one currency to rank it.")
        if stated is None:
            self.flags.append(f"No currency stated. Assumed {home}.")
            return Decimal(1)
        if stated == home:
            return Decimal(1)
        entered = {str(k): v for k, v in self.settings.rates.items()}.get(stated)
        if entered is None:
            self.comparable, self.shown = False, stated
            self.flags.append(f"No exchange rate for {stated}. Enter one with its date to rank this quote.")
            return Decimal(1)
        age = (self.today - entered.as_of).days
        old = f" It is {age} days old, so check it." if age > OLD_RATE_DAYS else ""
        self.flags.append(f"Converted from {stated} at {show(entered.rate)}, your rate for {entered.as_of}.{old}")
        return entered.rate

    def run(self) -> Evaluation:
        matched = match_items(self.needs, self.quote.items)
        for need in self.needs:
            self._buy(need, matched[need.name])
        self._show_unused([item for items in matched.values() for item in items])
        self._add("Goods", sum((x.cost for x in self.lines), Decimal(0)))
        self._discount_and_minimum()
        self._delivery_and_fees()
        self._tax()
        invoice = self._sum()
        self._payment(invoice)
        return Evaluation(
            vendor=self.vendor, method=self.quote.method, currency=self.shown, lines=self.lines, missing=self.missing,
            steps=self.steps, invoice=invoice, total=self._sum(), flags=self.flags, rejected=self.quote.rejected,
            comparable=self.comparable and bool(self.lines) and not self.missing, terms=self.quote.terms,
        )

    def _buy(self, need: Need, items: Sequence[Item]) -> None:
        wanted, one = to_base(need.quantity, need.unit), to_base(Decimal(1), need.unit).amount
        options, why = _options(wanted, items)
        if not options:
            self.missing.append(Missing(need=need.name, why=why))
            return
        cost, packs, size, item = min(options, key=lambda o: o[0])
        bought = packs * size
        if not item.need and words(need.name) - words(item.evidence):
            self.flags.append(f"{need.name}: only some of these words are in “{item.evidence}”. Check that it fits.")
        self.lines.append(CostLine(
            need=need.name, description=item.description, packs=packs, pack_price=rounded(item.price * self.rate, 4),
            cost=rounded(cost * self.rate), unit=need.unit, unit_price=rounded(item.price * self.rate / size * one, 4),
            surplus=rounded((bought - wanted.amount) / one), evidence=item.evidence,
        ))
        if len(options) > 1:
            self.flags.append(f"{len(options)} lines match {need.name}; the cheapest for your quantity was used.")
        if bought > wanted.amount * Decimal("1.1"):
            extra = rounded((bought / wanted.amount - 1) * 100, 0)
            self.flags.append(f"{need.name}: you must buy {extra:f}% more than you need.")

    def _show_unused(self, used: Sequence[Item]) -> None:
        """A charge under a name the rules do not know would otherwise be missing without a word."""
        known = {id(item) for item in used}
        unused = [f"“{item.evidence}”" for item in self.quote.items if id(item) not in known]
        if unused:
            more = f" and {len(unused) - MAX_UNUSED} more" if len(unused) > MAX_UNUSED else ""
            self.flags.append(f"Priced lines that are not in the total: {', '.join(unused[:MAX_UNUSED])}{more}.")

    def _add(self, label: str, amount: Decimal, evidence: str | None = None) -> None:
        self.steps.append(Step(label=label, amount=rounded(amount), evidence=evidence))

    def _sum(self) -> Decimal:
        return sum((s.amount for s in self.steps), Decimal(0))

    def _discount_and_minimum(self) -> None:
        goods, terms = self._sum(), self.quote.terms
        if discount := terms.get("discount_pct"):
            if goods >= self.values.get("discount_over", Decimal(0)) * self.rate:
                self._add(f"Discount {show(discount.value)}%", -goods * discount.value / 100, discount.evidence)
            else:
                self.flags.append(f"The {show(discount.value)}% discount needs a larger order.")
        if (least := terms.get("min_order")) and self._sum() < least.value * self.rate:
            self._add("Top-up to minimum order", least.value * self.rate - self._sum(), least.evidence)

    def _delivery_and_fees(self) -> None:
        free, delivery = self.quote.terms.get("free_delivery_over"), self.quote.terms.get("delivery")
        if free and self._sum() >= free.value * self.rate:
            self._add("Delivery (free at this order value)", Decimal(0), free.evidence)
        elif delivery:
            self._add("Delivery", delivery.value * self.rate, delivery.evidence)
        else:
            self.flags.append("Delivery charge is not stated. The total may be too low.")
        for fee in self.quote.fees:
            self._add(fee.name, fee.amount * self.rate, fee.evidence)

    def _tax(self) -> None:
        tax, percent = self.quote.tax, self.values.get("tax_pct")
        if tax is None:
            self.flags.append("The quote does not say whether tax is included. Treated as excluded.")
        elif tax.included and percent is not None:
            gross = self._sum()
            self._add(f"Remove {show(percent)}% tax", gross / (1 + percent / 100) - gross, tax.evidence)
        elif tax.included:
            self.flags.append("Prices include tax at an unstated rate, so they look higher than tax-exclusive quotes.")

    def _payment(self, invoice: Decimal) -> None:
        if (credit := self.quote.terms.get("payment_days")) and credit.value:
            yearly = self.settings.annual_cost_of_money
            label = f"Value of {show(credit.value)} days' credit at {show(yearly * 100)}% a year"
            self._add(label, -invoice * yearly * credit.value / 365, credit.evidence)
        stated: tuple[tuple[TermKind, str], ...] = (
            ("payment_days", "Payment terms"), ("lead_days", "Lead time"), ("warranty_months", "Warranty"),
        )
        self.flags += [f"{label} not stated. It scores 0 until you ask." for k, label in stated if k not in self.values]


def _options(wanted: Size, items: Sequence[Item]) -> tuple[list[tuple[Decimal, int, Decimal, Item]], str]:
    """Cost, packs and pack size of each item that fits, or why none does."""
    options, why = [], "not in the quote"
    for item in items:
        if not item.pack_size:
            why = f"pack size is not stated: “{item.evidence}”"
        elif item.dimension != wanted.dimension:
            why = f"sold by {item.dimension}, needed by {wanted.dimension}: “{item.evidence}”"
        else:
            needed = int((wanted.amount / item.pack_size).to_integral_value(ROUND_CEILING))
            packs = max(needed, item.min_packs)
            options.append((packs * item.price, packs, item.pack_size, item))
    return options, why


def evaluate(
    vendor: str, quote: Quote, needs: Sequence[Need], currency: str, settings: Settings, today: date
) -> Evaluation:
    return _Evaluator(vendor, quote, needs, currency, settings, today).run()


def _scores(rows: Sequence[Evaluation], weights: Mapping[str, Decimal]) -> list[tuple[Decimal, dict[str, Decimal]]]:
    zero = Decimal(0)

    def values(kind: TermKind) -> list[Decimal | None]:
        return [r.terms[kind].value if kind in r.terms else None for r in rows]

    def share(kind: TermKind) -> list[Decimal]:
        found = [v or zero for v in values(kind)]
        return [100 * v / max(found) if max(found) else zero for v in found]

    cheapest = min(r.total for r in rows)
    leads = values("lead_days")
    fastest = min((v for v in leads if v is not None), default=zero)
    columns = {
        "cost": [max(100 * cheapest / r.total, zero) if r.total > 0 else zero for r in rows],
        "lead_time": [zero if v is None else 100 * (fastest + 1) / (v + 1) for v in leads],
        "warranty": share("warranty_months"),
        "payment": share("payment_days"),
    }
    whole = sum(weights.values())
    return [
        (
            sum((columns[k][i] * weights[k] for k in CRITERIA), zero) / whole,
            {k: rounded(columns[k][i], 1) for k in CRITERIA},
        )
        for i in range(len(rows))
    ]


def rank(
    needs: Sequence[Need], quotes: Sequence[tuple[str, Quote]], currency: str, settings: Settings, today: date
) -> Ranking:
    rows = [evaluate(vendor, quote, needs, currency, settings, today) for vendor, quote in quotes]
    ranked = [r for r in rows if r.comparable]
    weights = {k: Decimal(v) for k, v in settings.weights.model_dump().items()}
    if ranked:
        for row, (score, parts) in zip(ranked, _scores(ranked, weights), strict=True):
            row.score, row.parts = rounded(score, 1), parts
        ranked.sort(key=lambda r: (-(r.score or 0), r.total))
        for n, row in enumerate(ranked, 1):
            row.rank = n
    return Ranking(
        ranked=ranked, not_ranked=[r for r in rows if not r.comparable], stability=_stability(ranked, weights)
    )


def _stability(ranked: Sequence[Evaluation], weights: Mapping[str, Decimal]) -> Stability | None:
    """Halve and double each weight in turn: does the same vendor still win?"""
    if len(ranked) < 2:
        return None
    changed = []
    for name in CRITERIA:
        for factor, verb in ((Decimal("0.5"), "halved"), (Decimal(2), "doubled")):
            scores = [score for score, _ in _scores(ranked, {**weights, name: weights[name] * factor})]
            winner = ranked[scores.index(max(scores))].vendor
            if winner != ranked[0].vendor:
                changed.append(f"{winner} wins if the {name.replace('_', ' ')} weight is {verb}")
    return Stability(tests=2 * len(CRITERIA), changed=changed)
