"""Validation gates.

Two gates, both fail-loud:
- validate_plan: schema grounding at the plan level (before rendering)
- validate_sql: read-only enforcement + identifier grounding on the final SQL
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .planner import SHAPES, SemanticPlan
from .renderer import MEASURES
from .schema import MOCK_CATALOG, SchemaCatalog


@dataclass
class ValidationResult:
    ok: bool
    code: str  # "OK" or the first failure code
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        if self.ok:
            return "OK"
        return f"{self.code}: " + "; ".join(self.errors)


_FORBIDDEN_TOKENS = (
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "TRUNCATE",
    "REPLACE", "MERGE", "GRANT", "REVOKE", "ATTACH", "DETACH", "PRAGMA",
    "VACUUM", "REINDEX", "EXEC",
)

_SQL_KEYWORDS = {
    "SELECT", "FROM", "WHERE", "GROUP", "BY", "ORDER", "ASC", "DESC",
    "LIMIT", "OFFSET", "JOIN", "INNER", "LEFT", "RIGHT", "OUTER", "FULL",
    "CROSS", "ON", "AS", "AND", "OR", "NOT", "IN", "IS", "NULL", "LIKE",
    "BETWEEN", "EXISTS", "CASE", "WHEN", "THEN", "ELSE", "END", "HAVING",
    "WITH", "UNION", "ALL", "INTERSECT", "EXCEPT", "CAST", "COUNT", "SUM",
    "AVG", "MIN", "MAX", "DISTINCT",
}

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")
_FROM_JOIN = re.compile(
    r"\b(?:from|join)\s+([A-Za-z_]\w*)(?:\s+(?:as\s+)?([A-Za-z_]\w*))?", re.I
)
_AS_ALIAS = re.compile(r"\bas\s+([A-Za-z_]\w*)", re.I)


def validate_plan(plan: SemanticPlan, catalog: SchemaCatalog = MOCK_CATALOG) -> ValidationResult:
    errors: list[str] = []
    code = "OK"

    def fail(new_code: str, message: str) -> None:
        nonlocal code
        if code == "OK":
            code = new_code
        errors.append(message)

    if plan.shape not in SHAPES:
        fail("INVALID_SHAPE", f"Unknown shape {plan.shape!r}")
        return ValidationResult(False, code, errors)

    if plan.shape in ("clarify", "reject"):
        return ValidationResult(True, "OK")

    known = catalog.all_columns()
    for col in list(plan.row_axes) + list(plan.column_axes):
        if col not in known:
            fail("UNKNOWN_COLUMN", f"Plan references non-existent column {col!r} (hallucinated schema)")
    for col in plan.filter:
        if col not in known:
            fail("UNKNOWN_COLUMN", f"Plan filters on non-existent column {col!r}")

    if not plan.measure:
        fail("MISSING_MEASURE", "grouped/crosstab plan requires a measure")
    elif plan.measure not in MEASURES:
        fail(
            "UNKNOWN_MEASURE",
            f"Unknown measure {plan.measure!r} (aggregation error). Known: {', '.join(sorted(MEASURES))}",
        )

    if plan.shape == "crosstab" and (not plan.row_axes or not plan.column_axes):
        fail("INVALID_SHAPE", "crosstab requires at least one row axis and one column axis")

    return ValidationResult(not errors, code, errors)


def validate_sql(sql: str, catalog: SchemaCatalog = MOCK_CATALOG) -> ValidationResult:
    errors: list[str] = []
    code = "OK"

    def fail(new_code: str, message: str) -> None:
        nonlocal code
        if code == "OK":
            code = new_code
        errors.append(message)

    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        fail("NOT_SELECT", "Empty SQL")
        return ValidationResult(False, code, errors)

    cleaned = _STRING_LITERAL.sub("''", text)

    if ";" in cleaned:
        fail("MULTI_STATEMENT", "Multiple SQL statements are not allowed")

    for token in _FORBIDDEN_TOKENS:
        if re.search(rf"\b{token}\b", cleaned, re.I):
            fail("MUTATION_TOKEN", f"Forbidden token {token!r} (read-only gate)")

    first_word = _IDENTIFIER.match(cleaned)
    if not first_word or first_word.group(0).upper() not in ("SELECT", "WITH"):
        fail("NOT_SELECT", "Only SELECT / WITH...SELECT statements are allowed (read-only gate)")

    # --- identifier grounding ---
    allowed: set[str] = set()
    for table, cols in catalog.tables.items():
        allowed.add(table)
        allowed.update(cols)

    for m in _FROM_JOIN.finditer(cleaned):
        table, alias = m.group(1), m.group(2)
        if not catalog.has_table(table):
            fail("UNKNOWN_TABLE", f"Unknown table {table!r} (not in schema catalog)")
        allowed.add(table.lower())
        if alias and alias.upper() not in _SQL_KEYWORDS:
            allowed.add(alias.lower())

    for m in _AS_ALIAS.finditer(cleaned):
        allowed.add(m.group(1).lower())

    for token in _IDENTIFIER.findall(cleaned):
        if token.upper() in _SQL_KEYWORDS:
            continue
        if token.lower() not in allowed:
            fail("UNKNOWN_COLUMN", f"Unknown identifier {token!r} (not grounded in schema catalog)")

    return ValidationResult(not errors, code, errors)
