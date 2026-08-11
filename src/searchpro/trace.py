"""QueryTrace: the human-verifiable record of the whole pipeline.

Every answer carries its full derivation: question -> planner -> plan ->
plan validation -> SQL -> SQL validation -> execution. A human can audit
each step instead of trusting an opaque answer.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field

from .executor import QueryResult
from .planner import SemanticPlan
from .validator import ValidationResult


def _format_table(columns: list[str], rows: list[tuple]) -> str:
    if not columns:
        return "(no columns)"
    cells = [[str(c) for c in columns]] + [[str(v) for v in row] for row in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(columns))]
    line = "-+-".join("-" * w for w in widths)
    out = [" | ".join(c.ljust(w) for c, w in zip(cells[0], widths)), line]
    out += [" | ".join(c.ljust(w) for c, w in zip(row, widths)) for row in cells[1:]]
    return "\n".join(out)


@dataclass
class QueryTrace:
    question: str
    planner_name: str = ""
    planner_note: str = ""
    plan: SemanticPlan | None = None
    plan_validation: ValidationResult | None = None
    sql: str | None = None
    sql_validation: ValidationResult | None = None
    result: QueryResult | None = None
    status: str = "PENDING"
    error: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_text(self) -> str:
        sep = "=" * 64
        lines = [
            sep,
            "SEARCH-PRO PY DEMO -- QUERY TRACE",
            sep,
            f"[1] question   : {self.question}",
            f"[2] planner    : {self.planner_name}",
            f"    note       : {self.planner_note}",
        ]
        if self.plan is not None:
            p = self.plan
            lines.append(f"[3] plan       : shape={p.shape}")
            if p.shape in ("grouped", "crosstab"):
                lines.append(f"    row_axes   : {p.row_axes}")
                if p.column_axes:
                    lines.append(f"    column_axes: {p.column_axes}")
                lines.append(f"    measure    : {p.measure}")
                lines.append(f"    filter     : {p.filter}")
            if p.clarification:
                lines.append(f"    clarify    : {p.clarification}")
            if p.reason:
                lines.append(f"    reason     : {p.reason}")
        if self.plan_validation is not None:
            lines.append(f"[4] plan gate  : {self.plan_validation}")
        if self.sql is not None:
            lines.append("[5] sql        :")
            lines += [f"    {row}" for row in self.sql.splitlines()]
        if self.sql_validation is not None:
            lines.append(f"[6] sql gate   : {self.sql_validation}")
        if self.result is not None:
            lines.append(f"[7] result     : {self.result.row_count} row(s)")
            table = _format_table(self.result.columns, self.result.rows)
            lines += [f"    {row}" for row in table.splitlines()]
        for w in self.warnings:
            lines.append(f"[!] warning    : {w}")
        if self.error:
            lines.append(f"[!] error      : {self.error}")
        lines.append(f"[*] status     : {self.status}")
        lines.append(sep)
        return "\n".join(lines)

    def to_dict(self) -> dict:
        def conv(value):
            if dataclasses.is_dataclass(value) and not isinstance(value, type):
                return dataclasses.asdict(value)
            return value

        return {
            "question": self.question,
            "planner": self.planner_name,
            "planner_note": self.planner_note,
            "plan": conv(self.plan),
            "plan_validation": conv(self.plan_validation),
            "sql": self.sql,
            "sql_validation": conv(self.sql_validation),
            "result": conv(self.result),
            "warnings": self.warnings,
            "error": self.error,
            "status": self.status,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
