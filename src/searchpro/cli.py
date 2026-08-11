"""Pipeline orchestration + CLI entry point.

Usage:
    python -m searchpro "How many observations are there by region?"
    python -m searchpro --planner rule --json "Crosstab of entities by region across topic"
"""

from __future__ import annotations

import argparse
import sqlite3
import sys

from .executor import Executor, pivot_crosstab
from .planner import Planner, PlannerUnavailable, build_planner
from .renderer import MEASURES, RenderError, render
from .schema import MOCK_CATALOG, SchemaCatalog
from .trace import QueryTrace
from .validator import validate_plan, validate_sql


def run_pipeline(
    question: str,
    planner: Planner | None = None,
    planner_note: str = "",
    catalog: SchemaCatalog = MOCK_CATALOG,
    executor: Executor | None = None,
) -> QueryTrace:
    if planner is None:
        planner, planner_note = build_planner("auto")

    trace = QueryTrace(
        question=question,
        planner_name=planner.name,
        planner_note=planner_note or f"{planner.name} (caller-supplied)",
    )

    # [1] plan
    plan = planner.plan(question)
    trace.plan = plan

    if plan.shape == "clarify":
        trace.status = "CLARIFY"
        return trace
    if plan.shape == "reject":
        trace.status = "REJECTED"
        return trace

    # [2] plan gate (schema grounding)
    trace.plan_validation = validate_plan(plan, catalog)
    if not trace.plan_validation.ok:
        trace.status = "BLOCKED_AT_PLAN_GATE"
        return trace

    # [3] render (the LLM never writes SQL -- this module does)
    try:
        trace.sql = render(plan, catalog)
    except RenderError as exc:
        trace.error = str(exc)
        trace.status = "RENDER_ERROR"
        return trace

    # [4] sql gate (read-only + identifier grounding)
    trace.sql_validation = validate_sql(trace.sql, catalog)
    if not trace.sql_validation.ok:
        trace.status = "BLOCKED_AT_SQL_GATE"
        return trace

    # [5] execute
    own_executor = executor is None
    executor = executor or Executor()
    try:
        result = executor.run(trace.sql)
        if plan.shape == "crosstab":
            value_column = MEASURES[plan.measure][1]
            result = pivot_crosstab(result, plan.row_axes, plan.column_axes[0], value_column)
        trace.result = result
        trace.warnings.extend(result.warnings)
        trace.status = "ANSWERED_WITH_WARNINGS" if trace.warnings else "ANSWERED"
    except sqlite3.Error as exc:
        trace.error = f"sqlite3.{type(exc).__name__}: {exc}"
        trace.status = "EXECUTION_ERROR"
    finally:
        if own_executor:
            executor.close()
    return trace


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="searchpro",
        description="Search-Pro trust-pipeline demo: question -> plan -> SQL -> gates -> result -> trace",
    )
    parser.add_argument("question", help="natural-language analytics question")
    parser.add_argument(
        "--planner",
        choices=("auto", "rule", "anthropic"),
        default="auto",
        help="auto: Anthropic if available, else rule-based (fallback is always disclosed in the trace)",
    )
    parser.add_argument("--json", action="store_true", help="print the trace as JSON")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    try:
        planner, note = build_planner(args.planner)
    except PlannerUnavailable as exc:
        print(f"planner unavailable: {exc}", file=sys.stderr)
        return 2

    trace = run_pipeline(args.question, planner=planner, planner_note=note)
    print(trace.to_json() if args.json else trace.to_text())
    return 0 if trace.status.startswith("ANSWERED") or trace.status == "CLARIFY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
