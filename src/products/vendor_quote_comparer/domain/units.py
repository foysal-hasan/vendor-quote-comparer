"""Numbers as vendors write them, and pack sizes in base units."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import NamedTuple

CONTAINER = (
    r"(?:box|boxes|carton|cartons|case|cases|pack|packs|packet|packets|bag|bags|bottle|bottles|drum|drums|roll|rolls"
    r"|tin|tins|tub|tubs|pallet|pallets|sack|sacks|can|cans|jar|jars|set|sets)"
)
NUMBER = r"\d+(?:['’\u00a0\u202f]\d{3})*(?:[.,]\d+)*"
MAX_PACK = Decimal(10) ** 12

# Factor to the base unit of each dimension: g, ml, mm and one piece.
DIMENSIONS: dict[str, dict[str, str]] = {
    "mass": {
        "g": "1", "gram": "1", "grams": "1", "kg": "1000", "kilo": "1000", "kilos": "1000", "t": "1000000",
        "tonne": "1000000", "lb": "453.59237", "lbs": "453.59237", "oz": "28.349523125",
    },
    "volume": {
        "ml": "1", "cl": "10", "l": "1000", "lt": "1000", "litre": "1000", "litres": "1000", "liter": "1000",
        "liters": "1000",
    },
    "length": {
        "mm": "1", "cm": "10", "m": "1000", "metre": "1000", "metres": "1000", "meter": "1000", "meters": "1000",
        "ft": "304.8", "in": "25.4",
    },
    "count": {
        "each": "1", "ea": "1", "pc": "1", "pcs": "1", "piece": "1", "pieces": "1", "unit": "1", "units": "1",
        "sheet": "1", "sheets": "1", "pair": "2", "pairs": "2", "dozen": "12", "ream": "500", "reams": "500",
    },
}
UNITS = {unit: (name, Decimal(factor)) for name, units in DIMENSIONS.items() for unit, factor in units.items()}
UNIT = "(?:" + "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True)) + r")\b"
SINGLE = {"each", "ea", "unit", "pc"}

PRICE_UNIT = re.compile(rf"({NUMBER})?\s*({UNIT})?", re.I)
MULTIPACK = re.compile(rf"({NUMBER})\s*[x×]\s*({NUMBER})\s*({UNIT})", re.I)
PACK_OF = re.compile(rf"{CONTAINER}\s*(?:of|x|\()\s*({NUMBER})\s*({UNIT})?", re.I)
PER_PACK = re.compile(rf"({NUMBER})\s*({UNIT})?\s*(?:per|/|a)\s*{CONTAINER}", re.I)
AMOUNT = re.compile(rf"(?<![\w.])({NUMBER})\s*({UNIT})", re.I)


class Size(NamedTuple):
    dimension: str
    amount: Decimal


def to_number(text: str) -> Decimal:
    """Read `1,250.50`, `1.250,50` and `1,5`. The last separator is the decimal one, unless it groups thousands."""
    digits = re.sub(r"['’\s]", "", text)
    last = max(digits.rfind(","), digits.rfind("."))
    if last < 0:
        return Decimal(digits)
    mark, head, tail = digits[last], digits[:last], digits[last + 1 :]
    grouped = mark == "," and "." not in head and len(tail) == 3 and head != "0"
    if mark in head or grouped:
        return Decimal(re.sub(r"[.,]", "", digits))
    return Decimal(f"{re.sub(r'[.,]', '', head)}.{tail}")


def to_base(amount: Decimal, unit: str) -> Size:
    if unit.lower() not in UNITS:
        raise ValueError(f"The unit “{unit}” is not known. Use one of: {', '.join(UNITS)}.")
    dimension, factor = UNITS[unit.lower()]
    return Size(dimension, amount * factor)


def parse_pack(text: str, price_unit: str | None = None) -> Size | None:
    """Size of the thing the price buys. None when the text does not say."""
    size = _size(text)
    if price_unit and (m := PRICE_UNIT.fullmatch(price_unit.strip())) and (m[1] or m[2]):
        if not (m[2] and m[2].lower() in SINGLE and size):
            size = to_base(to_number(m[1]) if m[1] else Decimal(1), m[2] or "each")
    return size if size and size.amount <= MAX_PACK else None


def _size(text: str) -> Size | None:
    if m := MULTIPACK.search(text):
        return to_base(to_number(m[1]) * to_number(m[2]), m[3])
    if m := PACK_OF.search(text) or PER_PACK.search(text):
        return to_base(to_number(m[1]), m[2] or "each")
    if m := AMOUNT.search(text):
        return to_base(to_number(m[1]), m[2])
    return None


def show(number: Decimal) -> str:
    """Without trailing zeros or an exponent."""
    text = f"{number:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text
