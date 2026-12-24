"""The comparison as CSV."""

from __future__ import annotations

from foundation.domain.files import Cell, write_table

from .comparison import Ranking

COLUMNS = ("vendor", "rank", "score", "line", "amount", "currency", "evidence")


def to_csv(ranking: Ranking) -> str:
    rows: list[tuple[Cell, ...]] = [COLUMNS]
    for row in [*ranking.ranked, *ranking.not_ranked]:
        amounts = [(x.need, x.cost, x.evidence) for x in row.lines]
        amounts += [(s.label, s.amount, s.evidence or "") for s in row.steps]
        rows += [
            (row.vendor, row.rank or "not ranked", row.score, label, amount, row.currency, evidence)
            for label, amount, evidence in amounts
        ]
    return write_table(rows)
