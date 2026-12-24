import csv
import io
import time
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from products.vendor_quote_comparer.domain.ai_reading import AiItem, AiQuote, AiTerm, check_ai_quote
from products.vendor_quote_comparer.domain.comparison import (
    Evaluation,
    Need,
    Ranking,
    Rate,
    Settings,
    Weights,
    evaluate,
    rank,
)
from products.vendor_quote_comparer.domain.export import to_csv
from products.vendor_quote_comparer.domain.quotes import Quote
from products.vendor_quote_comparer.domain.reading import read_quote
from products.vendor_quote_comparer.domain.units import parse_pack, to_number

TODAY = date(2026, 12, 24)
QUOTES = {
    "Budget Direct": """Budget Direct (synthetic example)
Nitrile gloves: $0.062 per each, minimum 10000
Copier paper A4, box of 2500 sheets, $18.90
Floor cleaner concentrate, case of 4 x 5 L, $46.00 per case
Handling fee: $35.00
Freight charged at cost
Payment: in advance
Delivery within 3 weeks
Contract renews automatically each year""",
    "Euroclean": """Euroclean BV offer (synthetic example)
Nitrile gloves, carton of 1000 pcs, EUR 68.00
A4 paper, pallet of 200 reams, EUR 640.00
Floor cleaner, 10 L drum, EUR 21.50
Shipping included
All prices incl. 21% VAT
Payment terms: Net 60
Lead time: 2 weeks
Guarantee: 2 years""",
    "Northgate": """Northgate Supplies - quotation (synthetic example)
Nitrile gloves, blue, box of 100 each - $7.90 per box
A4 paper 80gsm, carton of 5 reams - $21.50 per carton
Floor cleaner, 5 L bottle - $14.20 each
Delivery: $65.00, free over $1,500.00
Prices exclude VAT at 20%
Payment terms: Net 30
Lead time: 3-5 working days
Warranty: 12 months on faulty goods""",
}
NEEDS = [
    Need(name="Nitrile gloves", quantity=Decimal(5000), unit="each"),
    Need(name="A4 paper", quantity=Decimal(40), unit="ream"),
    Need(name="Floor cleaner", quantity=Decimal(60), unit="L"),
]
EURO = Settings(rates={"EUR": Rate(rate=Decimal("1.1"), as_of=date(2026, 12, 20))})


def widgets(quantity: int) -> list[Need]:
    return [Need(name="Widget", quantity=Decimal(quantity), unit="each")]


def cost(text: str, quantity: int = 10, settings: Settings | None = None) -> Evaluation:
    return evaluate("V", read_quote(text), widgets(quantity), "USD", settings or Settings(), TODAY)


@pytest.mark.parametrize(("text", "number"), [
    ("1,250.50", "1250.50"), ("1.250,50", "1250.50"), ("1,50", "1.50"), ("10,000", "10000"), ("0,062", "0.062"),
    ("0.062", "0.062"), ("1,00,000", "100000"), ("1.234.567", "1234567"), ("1'250.00", "1250.00"), ("7", "7"),
])
def test_numbers_with_a_comma_or_a_point(text: str, number: str) -> None:
    assert to_number(text) == Decimal(number)


@pytest.mark.parametrize(("text", "unit", "expected"), [
    ("box of 100 each", None, ("count", 100)), ("case of 4 x 5 L", None, ("volume", 20000)),
    ("10 L drum", None, ("volume", 10000)), ("carton of 5 reams", None, ("count", 2500)),
    ("rice", "kg", ("mass", 1000)), ("screws", "100", ("count", 100)), ("5 L bottle", "each", ("volume", 5000)),
    ("mystery crate", None, None),
])
def test_pack_sizes(text: str, unit: str | None, expected: tuple[str, int] | None) -> None:
    assert parse_pack(text, unit) == expected


def test_terms_are_read_with_evidence() -> None:
    quote = read_quote(QUOTES["Northgate"])
    assert {k: t.value for k, t in quote.terms.items()} == {
        "delivery": 65, "free_delivery_over": 1500, "tax_pct": 20, "payment_days": 30, "lead_days": 7,
        "warranty_months": 12,
    }
    assert quote.tax and not quote.tax.included
    assert all(t.evidence in QUOTES["Northgate"] for t in quote.terms.values())
    assert [i.price for i in quote.items] == [Decimal("7.90"), Decimal("21.50"), Decimal("14.20")]


@pytest.mark.parametrize(("line", "charge"), [
    ("Delivery is not included, $45.00", "45"), ("Delivery $50.00, VAT included", "50"), ("Shipping included", "0"),
    ("Free delivery", "0"), ("Delivery not included", None), ("Freight charged at cost", None),
])
def test_delivery_is_free_only_when_the_quote_says_so(line: str, charge: str | None) -> None:
    term = read_quote(line).terms.get("delivery")
    assert (term.value if term else None) == (Decimal(charge) if charge else None)


def test_an_item_with_a_minimum_quantity_stays_an_item() -> None:
    quote = read_quote("Widget, box of 10, $7.90 per box, minimum order 1,000 boxes\nMinimum order $50.00")
    assert [(i.price, i.min_packs) for i in quote.items] == [(Decimal("7.90"), 1000)]
    assert quote.terms["min_order"].value == 50


def test_the_unit_price_wins_over_the_line_total() -> None:
    quote = read_quote("Widget, box of 100 each, $7.90 per box, 50 boxes $395.00")
    assert quote.items[0].price == Decimal("7.90") and "several amounts" in quote.watch[0].text


@pytest.mark.parametrize(("line", "price", "size"), [
    ("50 boxes Nitrile gloves, box of 100   $7.90   $395.00", "7.90", 100),
    ("1,000 boxes gloves, box of 100   $2.00   $2,000.00", "2.00", 100),
    ("8 cartons of A4 paper 80 g, 5 reams per carton   $21.50   $172.00", "21.50", 2500),
])
def test_a_table_row_gives_the_unit_price_and_not_the_line_total(line: str, price: str, size: int) -> None:
    [item] = read_quote(line).items
    assert (item.price, item.dimension, item.pack_size) == (Decimal(price), "count", size)


def test_a_single_amount_after_a_quantity_may_be_a_total() -> None:
    assert "not a total" in read_quote("50 boxes of gloves, 100 per box, $395.00").watch[0].text
    assert read_quote("50 boxes of gloves, 100 per box, $7.90 each").watch == []


def test_free_delivery_with_a_charge_after_the_threshold() -> None:
    terms = read_quote("Delivery free on orders over $200, otherwise $12").terms
    assert (terms["free_delivery_over"].value, terms["delivery"].value) == (200, 12)


def test_net_of_tax_means_tax_is_not_included() -> None:
    tax = read_quote("Prices are net of VAT").tax
    assert tax and not tax.included


def test_a_similar_product_is_not_taken_for_the_right_one() -> None:
    text = "Toilet cleaner, 5 L bottle, $6.00\nFloor cleaner, 5 L bottle, $14.20\nPallet charge: $20.00"
    result = evaluate("V", read_quote(text), NEEDS[2:], "USD", Settings(), TODAY)
    assert result.lines[0].pack_price == Decimal("14.20")
    unused = next(f for f in result.flags if "not in the total" in f)
    assert "Pallet charge: $20.00" in unused and "Toilet" in unused and "Floor" not in unused
    only_similar = evaluate("V", read_quote(text.splitlines()[0]), NEEDS[2:], "USD", Settings(), TODAY)
    assert any("only some of these words" in f for f in only_similar.flags)


def test_decimal_commas_and_other_dollars() -> None:
    quote = read_quote("Widget, box of 10, EUR 1.250,00")
    assert quote.items[0].price == 1250 and quote.currency == "EUR"
    assert read_quote("Widget, box of 10, EUR 1 250,00").items[0].price == 1250
    assert read_quote("Prices in CAD\nWidget, box of 10, $5.00").currency == "CAD"
    assert read_quote("Widget, box of 10, $5.00 AUD").currency == "AUD"
    assert "two ways" in read_quote("Widget, box of 10, EUR 1.250").watch[0].text


def test_a_staged_payment_counts_as_no_credit() -> None:
    quote = read_quote("Payment: 50% upfront, balance in 30 days")
    assert quote.terms["payment_days"].value == 0 and "part is paid up front" in quote.watch[0].text


def test_unknowns_are_flagged_not_free() -> None:
    result = evaluate("B", read_quote(QUOTES["Budget Direct"]), NEEDS, "USD", Settings(), TODAY)
    flags = " ".join(result.flags)
    assert "Delivery charge is not stated" in flags and "Warranty not stated" in flags and "renews" in flags
    assert next(x for x in result.lines if x.need == "Nitrile gloves").packs == 10000


def test_tax_and_currency_are_put_on_one_basis() -> None:
    settings = Settings(rates={"EUR": Rate(rate=Decimal(2), as_of=date(2026, 12, 1))})
    result = cost("Widget, box of 10 each, EUR 121.00\nPrices incl. 21% VAT\nDelivery free", settings=settings)
    assert result.total == 200 and result.comparable
    assert "your rate for 2026-12-01. It is 23 days old" in " ".join(result.flags)


def test_without_a_rate_or_with_two_currencies_a_quote_is_not_ranked() -> None:
    result = cost("Widget, box of 10 each, EUR 121.00")
    assert not result.comparable and result.currency == "EUR" and "No exchange rate for EUR" in " ".join(result.flags)
    mixed = cost("Widget, box of 10 each, $12.00\nDelivery EUR 5.00")
    assert not mixed.comparable and "mixes currencies (USD, EUR)" in " ".join(mixed.flags)


def test_discount_minimum_order_and_whole_packs() -> None:
    text = "Widget, box of 10 each, $10.00\nDiscount 10% over $100.00\nMinimum order $50.00\nDelivery: $5.00"
    assert cost(text, 11).total == 55
    assert cost(text, 100).total == 95


def test_incomplete_or_wrong_dimension_is_not_ranked() -> None:
    quote = read_quote("Floor cleaner, 5 kg tub, $4.00\nNitrile gloves $3.00")
    result = rank(NEEDS, [("X", quote)], "USD", Settings(), TODAY)
    why = {m.need: m.why for m in result.not_ranked[0].missing}
    assert not result.ranked
    assert "sold by mass" in why["Floor cleaner"] and "pack size is not stated" in why["Nitrile gloves"]


def ranked(settings: Settings) -> Ranking:
    return rank(NEEDS, [(k, read_quote(v)) for k, v in QUOTES.items()], "USD", settings, TODAY)


def test_ranking_and_weight_check() -> None:
    result = ranked(EURO)
    assert (result.ranked[0].vendor, result.ranked[0].total) == ("Northgate", Decimal("797.12"))
    assert [r.rank for r in result.ranked] == [1, 2, 3] and result.ranked[0].score == Decimal("87.5")
    assert result.stability and result.stability.tests == 8
    assert "Euroclean wins if the payment weight is doubled" in result.stability.changed
    only_warranty = Weights(cost=0, lead_time=0, warranty=1, payment=0)
    assert ranked(EURO.model_copy(update={"weights": only_warranty})).ranked[0].vendor == "Euroclean"
    with pytest.raises(ValidationError):
        Weights(cost=0, lead_time=0, warranty=0, payment=0)


EMAIL = (
    "Hi! We can do the gloves at $8 a box, there are 100 in each box. "
    "Drop-off is on us. We need three weeks (3 weeks)."
)
GLOVES = AiItem(
    description="Gloves", need="Nitrile gloves", price=8, pack_amount=100, pack_unit="each", min_packs=None,
    source_quote="gloves at $8 a box, there are 100 in each box",
)


def check(text: str, *found: AiItem | AiTerm) -> Quote:
    items, terms = [f for f in found if isinstance(f, AiItem)], [f for f in found if isinstance(f, AiTerm)]
    return check_ai_quote(AiQuote(items=items, terms=terms), text, ["Nitrile gloves"], read_quote(text))


def term(kind: str, value: float, source: str) -> AiTerm:
    return AiTerm(kind=kind, label=kind, value=value, source_quote=source)


def test_ai_facts_are_checked_against_the_quote() -> None:
    quote = check(
        EMAIL, GLOVES, GLOVES.model_copy(update={"price": 7}), GLOVES.model_copy(update={"source_quote": "for $8"}),
        term("lead_days", 21, "We need three weeks (3 weeks)"), term("payment_days", 30, "Drop-off is on us"),
    )
    assert [(i.pack_size, i.need) for i in quote.items] == [(100, "Nitrile gloves")]
    assert quote.terms["lead_days"].value == 21 and "payment_days" not in quote.terms
    assert len(quote.rejected) == 3


def test_the_ai_cannot_cut_numbers_or_invent_free_delivery() -> None:
    text = "Gloves cost $79.00 a box. Delivery is not included."
    cut = GLOVES.model_copy(update={"price": 9, "source_quote": "9.00 a box", "pack_amount": None})
    quote = check(text, cut, term("delivery", 0, "Delivery is not included"), term("tax_pct", 0, "Gloves cost"))
    assert quote.items == [] and quote.terms == {} and len(quote.rejected) == 3


def test_csv_never_starts_a_formula() -> None:
    needs = [Need(name="@rice", quantity=Decimal(1), unit="kg")]
    quotes = [(" =1+1", read_quote("rice, 1 kg bag, $2.00")), ("+cmd", read_quote("-rice, 1 kg bag, $2.00"))]
    rows = list(csv.reader(io.StringIO(to_csv(rank(needs, quotes, "USD", Settings(), TODAY)))))
    assert {r[0] for r in rows[1:]} == {"' =1+1", "'+cmd"} and rows[1][3] == "'@rice"
    assert all(cell != "'" for row in rows for cell in row)


@pytest.mark.parametrize("text", [
    "if " * 16_000, "9" * 50_000, "\n".join(["delivery if if if vat " * 40] * 55), "1,1 " * 12_000,
    "\n".join(["w, box of 9 each, $1.00"] * 2000), f"Widget, box of {'9' * 900} each, ${'9' * 50}.00",
])
def test_hostile_text_is_read_quickly(text: str) -> None:
    started = time.process_time()
    quote = read_quote(text)
    rank([Need(name=f"w {i}", quantity=Decimal("999999999.9999"), unit="t") for i in range(50)], [("V", quote)],
         "USD", Settings(), TODAY)
    assert time.process_time() - started < 3
