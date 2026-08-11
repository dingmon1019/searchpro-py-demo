"""SQLite in-memory execution over the seeded mock schema."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from .schema import MOCK_SCHEMA_SQL

ZERO_ROW_WARNING = (
    "ZERO_ROWS: the query returned no rows. An empty result can be misleading -- "
    "verify the filters against the actual data before concluding 'there is no data'."
)


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple]
    row_count: int
    warnings: list[str] = field(default_factory=list)


class Executor:
    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:")
        self._conn.executescript(MOCK_SCHEMA_SQL)

    def run(self, sql: str) -> QueryResult:
        cursor = self._conn.execute(sql)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        rows = [tuple(r) for r in cursor.fetchall()]
        warnings = [ZERO_ROW_WARNING] if not rows else []
        return QueryResult(columns=columns, rows=rows, row_count=len(rows), warnings=warnings)

    def close(self) -> None:
        self._conn.close()


def pivot_crosstab(
    result: QueryResult, row_axes: list[str], column_axis: str, value_column: str
) -> QueryResult:
    """Turn a long GROUP BY result into a wide crosstab (missing cells -> 0)."""
    col_idx = {name: i for i, name in enumerate(result.columns)}
    for needed in list(row_axes) + [column_axis, value_column]:
        if needed not in col_idx:
            raise ValueError(f"Column {needed!r} not present in result: {result.columns}")

    col_values = sorted({row[col_idx[column_axis]] for row in result.rows})
    grid: dict[tuple, dict] = {}
    order: list[tuple] = []
    for row in result.rows:
        key = tuple(row[col_idx[a]] for a in row_axes)
        if key not in grid:
            grid[key] = {}
            order.append(key)
        grid[key][row[col_idx[column_axis]]] = row[col_idx[value_column]]

    columns = list(row_axes) + [str(v) for v in col_values]
    rows = [key + tuple(grid[key].get(v, 0) for v in col_values) for key in order]
    warnings = [ZERO_ROW_WARNING] if not rows else []
    return QueryResult(columns=columns, rows=rows, row_count=len(rows), warnings=warnings)
