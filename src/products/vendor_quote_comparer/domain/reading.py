"""Reads a quote line by line with rules. The first rule that knows a line takes it."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .money import MONEY, UNIT_PRICE, Money, dollar_of, find_money, is_unclear, last_money, named_currencies, price_in
from .quotes import Fee, Item, Note, Quote, TaxWording, Term, TermKind
from .units import CONTAINER, NUMBER, parse_pack, to_number

MAX_LINE = 1000
MAX_ITEMS = 300
MAX_NOTES = 40
MAX_MINIMUM = 10**9
MAX_DAYS = 3650

WATCH = re.compile(
    r"auto(?:matic(?:ally)?)?[- ]renew|renews? auto|restock|non[- ]?refundable|cancellation fee|subject to change"
    r"|price increase|fuel surcharge may|minimum term|exclusive"
)
LEAD = re.compile(
    r"(?:delivery|shipping|freight|carriage)\b.*\b(?:time|within)\b|lead[- ]?time"
    r"|(?:delivery|ships?|dispatch\w*)\b[^$€£]*\b(?:day|week)s?\b"
)
DELIVERY = re.compile(r"\b(?:delivery|shipping|freight|carriage)\b")
FREE = re.compile(r"\bfree\b(?! of\b)|\bfree of charge\b|\bno charge\b")
INCLUDED = re.compile(r"\bincluded\b")
NOT_INCLUDED = re.compile(r"\b(?:not|isn't|never)\s+(?:\w+\s+)?included\b|\bexcluded\b")
OVER = re.compile(r"\b(?:over|above|from|exceed\w*)\b")
MIN_ORDER = re.compile(r"\b(?:min(?:imum)?\.? order|mov)\b")
EARLY_PAYMENT = re.compile(r"\bif\b.*\b(?:paid|pay)|within \d+ days|early")
TAX = re.compile(r"\b(?:vat|tax|gst)\b")
TAX_NUMBER = re.compile(r"\b(?:vat|tax|gst) (?:no|number|id|reg)")
TAX_EXCLUDED = re.compile(r"\b(?:excl|exclud|ex\.? |plus|not incl|net of|without|before)|\+")
TAX_INCLUDED = re.compile(r"\bincl")
PAYMENT = re.compile(r"\b(?:payment|terms|net \d+|pay)\b")
CREDIT = re.compile(r"\bnet\s*(\d+)|(\d+)\s*days")
UPFRONT = re.compile(r"\b(?:upfront|up front|advance|prepa|deposit|with order|on order|pro[- ]?forma)")
WARRANTY = re.compile(r"\b(?:warranty|guarantee)")
NO_WARRANTY = re.compile(r"\bno (?:warranty|guarantee)")
FEE = re.compile(r"\b(?:fee|surcharge|handling|set-?up|admin charge)\b")
TOTAL = re.compile(r"\b(?:sub-?total|total|amount due)\b")
PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
DURATION = re.compile(
    rf"({NUMBER})(?:\s*(?:-|–|to)\s*({NUMBER}))?\s*(working |business )?(day|week|month)s?", re.I
)
ORDERED = re.compile(rf"\s*(?:\d+[.)]\s+)?(\d{{1,9}})\s*(?:x\s*)?{CONTAINER}\b", re.I)
MINIMUM = re.compile(rf"\bmin(?:imum)?\.?\s*(?:order\s*)?(?:qty|quantity|of)?\s*({NUMBER})", re.I)
PER_UNIT = re.compile(rf"(?:\bper\b|/)\s*((?:{NUMBER}\s*)?[A-Za-z]*)\s*(?:[,;(].*)?$")


@dataclass(frozen=True)
class Line:
    text: str
    low: str
    dollar: str
    amounts: list[Money]
    percent: Decimal | None

    @classmethod
    def of(cls, text: str, dollar: str) -> Line:
        percents = [p for m in PERCENT.finditer(text) if (p := to_number(m[1])) <= 100]
        low = text.lower().replace("’", "'")
        return cls(text, low, dollar, find_money(text, dollar), percents[0] if percents else None)

    @property
    def cash(self) -> Decimal | None:
        return self.amounts[-1].amount if self.amounts else None


def read_quote(text: str) -> Quote:
    quote, dollar = Quote(), dollar_of(text)
    for raw in text.splitlines():
        clean = raw.strip(" \t-*•|")
        if len(clean) > MAX_LINE:
            _note(quote, "line too long for the built-in reader, not read", clean[:200])
        elif clean:
            _read_line(quote, Line.of(clean, dollar))
    return quote


def _read_line(quote: Quote, line: Line) -> None:
    currencies = [m.currency for m in line.amounts if m.currency] or named_currencies(line.text)
    _see_currencies(quote, currencies)
    if WATCH.search(line.low):
        _note(quote, "contract term", line.text)
    if any(is_unclear(line.text, m) for m in line.amounts):
        _note(quote, "an amount here can be read in two ways, check it", line.text)
    for rule in RULES:
        if rule(quote, line):
            return


def _see_currencies(quote: Quote, currencies: list[str]) -> None:
    for currency in currencies:
        quote.currency = quote.currency or currency
        if currency not in (quote.currency, *quote.other_currencies):
            quote.other_currencies.append(currency)


def _note(quote: Quote, text: str, evidence: str) -> None:
    if len(quote.watch) < MAX_NOTES:
        quote.watch.append(Note(text=text, evidence=evidence))


def _put(quote: Quote, line: Line, kind: TermKind, value: Decimal | int) -> None:
    quote.terms.setdefault(kind, Term(value=Decimal(value), evidence=line.text))


def _lead_time(quote: Quote, line: Line) -> bool:
    if line.amounts or not (LEAD.match(line.low) or "lead time" in line.low or "lead-time" in line.low):
        return False
    if (days := _days(line.text)) is not None:
        _put(quote, line, "lead_days", days)
    elif "stock" in line.low:
        _note(quote, "lead time has no number", line.text)
    return True


def _days(text: str) -> Decimal | None:
    m = DURATION.search(text)
    if not m:
        return None
    days = to_number(m[2] or m[1]) * {"day": 1, "week": 7, "month": 30}[m[4].lower()]  # A range counts as its slow end.
    if days > MAX_DAYS:
        return None
    return (days * 7 / 5).quantize(Decimal(1), ROUND_HALF_UP) if m[3] else days


def is_free_delivery(low: str) -> bool:
    return bool(FREE.search(low) or INCLUDED.search(low)) and not NOT_INCLUDED.search(low)


def _delivery(quote: Quote, line: Line) -> bool:
    if not DELIVERY.search(line.low):
        return False
    over = OVER.search(line.low)
    if FREE.search(line.low) and over and line.amounts:
        before, after = (find_money(t, line.dollar) for t in (line.text[: over.start()], line.text[over.end() :]))
        if after:
            _put(quote, line, "free_delivery_over", after[0].amount)
        if charges := before or after[1:]:  # “free over $200, otherwise $12”
            _put(quote, line, "delivery", charges[-1].amount)
    elif FREE.search(line.low) or (not line.amounts and is_free_delivery(line.low)):
        _put(quote, line, "delivery", 0)
    elif line.cash is not None:
        _put(quote, line, "delivery", line.cash)
    else:
        _note(quote, "delivery charge has no amount", line.text)
    return True


def _minimum_order(quote: Quote, line: Line) -> bool:
    phrase = MIN_ORDER.search(line.low)
    value = last_money(line.text[phrase.end() :], line.dollar) if phrase else None
    if value is None:  # “$7.90 per box, minimum order 10 boxes” is an item.
        return False
    _put(quote, line, "min_order", value.amount)
    return True


def _discount(quote: Quote, line: Line) -> bool:
    if "discount" not in line.low or line.percent is None:
        return False
    if EARLY_PAYMENT.search(line.low):
        _note(quote, "early-payment discount, not included in the total", line.text)
        return True
    _put(quote, line, "discount_pct", line.percent)
    if line.cash is not None:
        _put(quote, line, "discount_over", line.cash)
    return True


def _tax(quote: Quote, line: Line) -> bool:
    if not TAX.search(line.low) or TAX_NUMBER.search(line.low):
        return False
    if line.percent is not None:
        _put(quote, line, "tax_pct", line.percent)
    if quote.tax is None and TAX_EXCLUDED.search(line.low):
        quote.tax = TaxWording(included=False, evidence=line.text)
    elif quote.tax is None and TAX_INCLUDED.search(line.low):
        quote.tax = TaxWording(included=True, evidence=line.text)
    return True


def _payment(quote: Quote, line: Line) -> bool:
    if line.amounts or not PAYMENT.search(line.low):
        return False
    credit = CREDIT.search(line.low)
    if UPFRONT.search(line.low):
        _put(quote, line, "payment_days", 0)
        if credit:
            _note(quote, "part is paid up front, so no credit was counted", line.text)
    elif credit and (days := Decimal(credit[1] or credit[2])) <= MAX_DAYS:
        _put(quote, line, "payment_days", days)
    return True


def _warranty(quote: Quote, line: Line) -> bool:
    if not WARRANTY.search(line.low):
        return False
    if m := re.search(r"(\d{1,4})[ -]*(month|year|day)", line.low):
        months = Decimal(m[1]) * {"month": 1, "year": 12, "day": 1}[m[2]] / (30 if m[2] == "day" else 1)
        _put(quote, line, "warranty_months", months.quantize(Decimal("0.1"), ROUND_HALF_UP))
    elif NO_WARRANTY.search(line.low):
        _put(quote, line, "warranty_months", 0)
    return True


def _fee(quote: Quote, line: Line) -> bool:
    if not FEE.search(line.low):
        return False
    if line.cash is None:
        _note(quote, "extra charge has no amount", line.text)
        return True
    if len(quote.fees) < MAX_NOTES:
        name = re.split(r"[:$€£\d]", line.text)[0].strip(" -:") or "Fee"
        quote.fees.append(Fee(name=name[:120], amount=line.cash, evidence=line.text))
    if re.match(r"\s*(?:per\b|/|each\b)", line.text[line.amounts[-1].end :], re.I):
        _note(quote, "this charge repeats, but it was counted once", line.text)
    return True


def _item(quote: Quote, line: Line) -> bool:
    if not line.amounts or TOTAL.search(line.low):
        return False
    if len(quote.items) == MAX_ITEMS:
        _note(quote, f"only the first {MAX_ITEMS} items were read", line.text)
        return True
    price = price_in(line.text, line.amounts)
    if len(line.amounts) > 1:
        _note(quote, f"several amounts on one line, {price.amount:f} was used as the price of one pack", line.text)
    elif (ordered := ORDERED.match(line.text)) and int(ordered[1]) > 1 and not UNIT_PRICE.match(line.text, price.end):
        _note(quote, f"{price.amount:f} was used as the price of one pack, check that it is not a total", line.text)
    per = PER_UNIT.search(line.text)
    unit = per[1] if per and not re.fullmatch(CONTAINER, per[1].strip(), re.I) else None
    size = parse_pack(MONEY.sub(" ", line.text), unit)
    minimum = MINIMUM.search(MONEY.sub(" ", line.text))
    packs = int(to_number(minimum[1])) if minimum else 1
    quote.items.append(Item(
        description=re.split(r"\s[-–|@]\s|[,:|]", line.text)[0].strip()[:200],
        dimension=size.dimension if size else None,
        pack_size=size.amount if size else None,
        price=price.amount,
        min_packs=packs if 1 <= packs <= MAX_MINIMUM else 1,
        evidence=line.text,
    ))
    return True


RULES: tuple[Callable[[Quote, Line], bool], ...] = (
    _lead_time, _delivery, _minimum_order, _discount, _tax, _payment, _warranty, _fee, _item,
)
