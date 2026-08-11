"""SemanticPlan -> SQL.

Core principle carried over from the original pipeline: the LLM never writes
SQL. SQL is rendered here, deterministically, from a validated plan.
"""

from __future__ import annotations

from .planner import SemanticPlan
from .schema import MOCK_CATALOG, SchemaCatalog

ROW_LIMIT = 500

_ALIAS = {"mock_entities": "e", "mock_observations": "o"}

# measure -> (SQL expression, output column name, table required by the expression)
MEASURES: dict[str, tuple[str, str, str]] = {
    "count_observations": ("COUNT(o.observation_id)", "observation_count", "mock_observations"),
    "count_entities": ("COUNT(DISTINCT e.entity_id)", "entity_count", "mock_entities"),
}


class RenderError(ValueError):
    """Fail loud: an unrenderable plan is an error, not an empty string."""


def _resolve(column: str, catalog: SchemaCatalog) -> str:
    tables = catalog.tables_with_column(column)
    if not tables:
        raise RenderError(f"Unknown column in plan: {column!r}")
    # entity_id exists in both tables; prefer the entity side.
    table = "mock_entities" if "mock_entities" in tables else tables[0]
    return f"{_ALIAS[table]}.{column}"


def _table_of(qualified: str) -> str:
    alias = qualified.split(".", 1)[0]
    return {v: k for k, v in _ALIAS.items()}[alias]


def render(plan: SemanticPlan, catalog: SchemaCatalog = MOCK_CATALOG) -> str:
    if plan.shape not in ("grouped", "crosstab"):
        raise RenderError(f"Plan shape {plan.shape!r} is not renderable.")
    if not plan.measure:
        raise RenderError("Plan has no measure.")
    if plan.measure not in MEASURES:
        raise RenderError(
            f"Unknown measure {plan.measure!r}. Known: {', '.join(sorted(MEASURES))}"
        )

    axes = list(plan.row_axes) + list(plan.column_axes)
    qualified_axes = [_resolve(a, catalog) for a in axes]
    expr, out_name, measure_table = MEASURES[plan.measure]

    needed = {measure_table}
    needed.update(_table_of(qa) for qa in qualified_axes)
    for col in plan.filter:
        needed.add(_table_of(_resolve(col, catalog)))

    if needed == {"mock_entities"}:
        from_clause = "FROM mock_entities e"
    elif needed == {"mock_observations"}:
        from_clause = "FROM mock_observations o"
    else:
        from_clause = (
            "FROM mock_entities e\n"
            "JOIN mock_observations o ON o.entity_id = e.entity_id"
        )

    select_items = qualified_axes + [f"{expr} AS {out_name}"]
    sql = f"SELECT {', '.join(select_items)}\n{from_clause}"

    if plan.filter:
        conditions = []
        for col, value in plan.filter.items():
            safe = str(value).replace("'", "''")
            conditions.append(f"{_resolve(col, catalog)} = '{safe}'")
        sql += "\nWHERE " + " AND ".join(conditions)

    if qualified_axes:
        sql += "\nGROUP BY " + ", ".join(qualified_axes)
        sql += "\nORDER BY " + ", ".join(qualified_axes)

    sql += f"\nLIMIT {ROW_LIMIT}"
    return sql
