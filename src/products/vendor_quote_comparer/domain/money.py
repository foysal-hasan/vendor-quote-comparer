"""Finds amounts of money in a line of text."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal, NamedTuple, get_args

from .units import NUMBER, to_number

type Currency = Literal[
    "USD", "EUR", "GBP", "CAD", "AUD", "NZD", "SGD", "HKD", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "RON",
    "TRY", "JPY", "CNY", "INR", "BDT", "PKR", "AED", "SAR", "ZAR", "BRL", "MXN",
]
CURRENCIES: tuple[str, ...] = get_args(Currency.__value__)
DOLLARS = {"USD", "CAD", "AUD", "NZD", "SGD", "HKD"}
SYMBOLS = {
    "US$": "USD", "CA$": "CAD", "C$": "CAD", "AU$": "AUD", "A$": "AUD", "NZ$": "NZD", "HK$": "HKD", "S$": "SGD",
    "€": "EUR", "£": "GBP", "₹": "INR", "৳": "BDT",
}
MAX_AMOUNT = Decimal(10) ** 9

_CODE = rf"(?:{'|'.join(CURRENCIES)}|usd|eur|gbp|Usd|Eur|Gbp)"
_SYMBOL = "|".join(map(re.escape, [*SYMBOLS, "$"]))
_SPACED = r"\d{1,3}(?: \d{3})+[.,]\d{2}(?!\d)"  # “EUR 1 250,00”: only clear when the currency comes first.
MONEY = re.compile(
    rf"(?<![A-Za-z])({_CODE}|{_SYMBOL})\s*({_SPACED}|{NUMBER})(?=(?:\s*({_CODE})\b)?)|({NUMBER})\s*({_CODE}\b|€|£)"
)
BARE = re.compile(r"(?<![\w.,])\d+(?:[.,]\d{3})*[.,]\d{2}(?![\d%]|[.,]\d)")
CODE = re.compile(rf"\b(?:{'|'.join(CURRENCIES)})\b")
UNIT_PRICE = re.compile(r"\s*(?:per\b|/|each\b|ea\b|an?\b)", re.I)
COUNT = re.compile(rf"(?<![\w.,]){NUMBER}(?!\w)")
TWO_READINGS = re.compile(r"(?<!\d)[1-9]\d{0,2}\.\d{3}(?!\d)")


class Money(NamedTuple):
    amount: Decimal
    currency: str | None
    start: int
    end: int


def named_currencies(text: str) -> list[str]:
    return list(dict.fromkeys(CODE.findall(text)))


def dollar_of(text: str) -> str:
    """“$” means US dollars unless the text names one other dollar."""
    named = DOLLARS & set(named_currencies(text))
    return named.pop() if len(named) == 1 else "USD"


def find_money(text: str, dollar: str = "USD") -> list[Money]:
    found = []
    for m in MONEY.finditer(text):
        sign = (m[3] if m[1] == "$" else None) or m[1] or m[5]
        currency = dollar if sign == "$" else SYMBOLS.get(sign, sign.upper())
        found.append(Money(to_number(m[2] or m[4]), currency, m.start(), m.end()))
    found = found or [Money(to_number(m[0]), None, m.start(), m.end()) for m in BARE.finditer(text)]
    return [m for m in found if m.amount <= MAX_AMOUNT]


def last_money(text: str, dollar: str = "USD") -> Money | None:
    found = find_money(text, dollar)
    return found[-1] if found else None


def price_in(text: str, found: list[Money]) -> Money:
    """In “50 boxes at $7.90 each, $395.00” the price is the amount followed by “each”. Without that word, it is the
    amount that gives the last one when multiplied by a number on the line."""
    if stated := next((m for m in found if UNIT_PRICE.match(text, m.end)), None):
        return stated
    total, counts = found[-1].amount, {to_number(n) for n in COUNT.findall(text)}
    return next((m for m in found[:-1] if m.amount and total / m.amount in counts), found[-1])


def is_unclear(text: str, money: Money) -> bool:
    """“1.250” can be 1250 or 1.25, and “1 250.00” may have lost its first digits."""
    before, amount = text[max(money.start - 2, 0) : money.start], text[money.start : money.end]
    split = re.fullmatch(r"\d ", before) and re.match(r"\d{3}[.,]\d{2}(?!\d)", amount)
    return bool(split or TWO_READINGS.search(amount))
