"""Question -> SemanticPlan.

The LLM (or the rule engine) never writes SQL. It only emits a SemanticPlan,
which is rendered to SQL server-side and validated before execution.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from .schema import MOCK_CATALOG, SchemaCatalog

SHAPES = ("grouped", "crosstab", "clarify", "reject")

KNOWN_MEASURES = ("count_observations", "count_entities")


@dataclass
class SemanticPlan:
    shape: str  # grouped | crosstab | clarify | reject
    row_axes: list[str] = field(default_factory=list)
    column_axes: list[str] = field(default_factory=list)
    measure: str | None = None
    filter: dict[str, str] = field(default_factory=dict)
    clarification: str | None = None  # set when shape == "clarify"
    reason: str | None = None  # set when shape == "reject"


@runtime_checkable
class Planner(Protocol):
    name: str

    def plan(self, question: str) -> SemanticPlan: ...


class PlannerUnavailable(RuntimeError):
    """Raised when a planner cannot run in this environment (no key / no SDK)."""


# ---------------------------------------------------------------- rule-based

_MUTATION_INTENT = re.compile(
    r"\b(delete|drop|remove|truncate|insert|update|alter|wipe|erase)\b", re.I
)

_AXIS_KEYWORDS: tuple[tuple[str, str], ...] = (
    (r"\bregions?\b", "region_name"),
    (r"\bages?\b|\bage bands?\b", "age_band"),
    (r"\bsegments?\b", "segment_label"),
    (r"\btopics?\b", "topic_name"),
    (r"\bitems?\b", "item_name"),
    (r"\bmonths?\b|\bmonthly\b", "observed_month"),
    (r"\bresponses?\b", "response_value"),
)

_CROSSTAB = re.compile(r"\bcross[- ]?tab\b|\bcrosstab\b|\bpivot\b|\bacross\b", re.I)
_COUNT_INTENT = re.compile(r"\bhow many\b|\bcount\b|\bnumber of\b|\btotal\b", re.I)
_ENTITY_NOUN = re.compile(r"\bentit(?:y|ies)\b|\brespondents?\b|\bpeople\b", re.I)

_REGION_FILTER = re.compile(r"\bin\s+(?:the\s+)?(north|south|east|west)\b", re.I)
_TOPIC_FILTER = re.compile(r"\bfor\s+(?:topic\s+)?(awareness|usage|retention)\b", re.I)


class RuleBasedPlanner:
    """Deterministic keyword planner. No API required."""

    name = "rule-based"

    def __init__(self, catalog: SchemaCatalog = MOCK_CATALOG):
        self.catalog = catalog

    def plan(self, question: str) -> SemanticPlan:
        q = question.strip()
        if not q:
            return SemanticPlan(
                shape="clarify",
                clarification="Empty question. Ask e.g. 'How many observations are there by region?'",
            )

        if _MUTATION_INTENT.search(q):
            return SemanticPlan(
                shape="reject",
                reason="Mutation intent detected. This pipeline is read-only by contract.",
            )

        # axes, ordered by their position in the question
        found: list[tuple[int, str]] = []
        for pattern, column in _AXIS_KEYWORDS:
            m = re.search(pattern, q, re.I)
            if m:
                found.append((m.start(), column))
        axes = [col for _, col in sorted(found)]

        # measure
        measure: str | None = None
        if _ENTITY_NOUN.search(q):
            measure = "count_entities"
        elif _COUNT_INTENT.search(q) or re.search(r"\bobservations?\b", q, re.I):
            measure = "count_observations"

        # filters
        filters: dict[str, str] = {}
        m = _REGION_FILTER.search(q)
        if m:
            filters["region_name"] = m.group(1).capitalize()
        m = _TOPIC_FILTER.search(q)
        if m:
            filters["topic_name"] = m.group(1).capitalize()

        if measure is None and not axes:
            return SemanticPlan(
                shape="clarify",
                clarification=(
                    "Could not identify a measure or an axis. "
                    "Try: 'How many observations are there by region?' or "
                    "'Crosstab of entities by region across topic'."
                ),
            )
        if measure is None:
            return SemanticPlan(
                shape="clarify",
                clarification=(
                    f"Axis detected ({', '.join(axes)}) but no measure. "
                    "Did you mean a count of observations or of entities?"
                ),
            )

        if _CROSSTAB.search(q):
            if len(axes) < 2:
                return SemanticPlan(
                    shape="clarify",
                    clarification="A crosstab needs two axes, e.g. 'by region across topic'.",
                )
            return SemanticPlan(
                shape="crosstab",
                row_axes=[axes[0]],
                column_axes=[axes[1]],
                measure=measure,
                filter=filters,
            )

        return SemanticPlan(shape="grouped", row_axes=axes, measure=measure, filter=filters)


# ---------------------------------------------------------------- anthropic

_PLAN_TOOL_NAME = "emit_semantic_plan"


class AnthropicPlanner:
    """LLM planner. Forces SemanticPlan JSON via strict tool use.

    Requires the `anthropic` SDK and ANTHROPIC_API_KEY. If either is missing,
    __init__ raises PlannerUnavailable with the exact reason -- the caller
    decides whether to fall back, and the reason is recorded in the trace
    (no silent fallback).
    """

    name = "anthropic"

    def __init__(self, catalog: SchemaCatalog = MOCK_CATALOG, model: str = "claude-opus-4-6"):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise PlannerUnavailable(
                "ANTHROPIC_API_KEY is not set. Set it to enable the LLM planner."
            )
        try:
            import anthropic
        except ImportError as exc:
            raise PlannerUnavailable(
                "anthropic SDK is not installed. Run: pip install 'searchpro-py-demo[llm]'"
            ) from exc
        self.catalog = catalog
        self.model = model
        self._client = anthropic.Anthropic()

    def _tool_schema(self) -> dict:
        columns = sorted(self.catalog.all_columns())
        return {
            "name": _PLAN_TOOL_NAME,
            "description": (
                "Emit the semantic plan for the user's analytics question. "
                "Never write SQL. Use clarify when the question is ambiguous, "
                "reject when it asks for anything other than read-only analytics."
            ),
            "strict": True,
            "input_schema": {
                "type": "object",
                "properties": {
                    "shape": {"type": "string", "enum": list(SHAPES)},
                    "row_axes": {"type": "array", "items": {"type": "string", "enum": columns}},
                    "column_axes": {"type": "array", "items": {"type": "string", "enum": columns}},
                    "measure": {
                        "type": ["string", "null"],
                        "enum": list(KNOWN_MEASURES) + [None],
                    },
                    "filter": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                    },
                    "clarification": {"type": ["string", "null"]},
                    "reason": {"type": ["string", "null"]},
                },
                "required": ["shape", "row_axes", "column_axes", "measure", "filter"],
                "additionalProperties": False,
            },
        }

    def plan(self, question: str) -> SemanticPlan:
        response = self._client.messages.create(
            model=self.model,
            max_tokens=2048,
            system=(
                "You convert analytics questions into semantic plans over this schema:\n"
                f"{self.catalog.describe()}\n"
                "You never write SQL. You only call the tool."
            ),
            tools=[self._tool_schema()],
            tool_choice={"type": "tool", "name": _PLAN_TOOL_NAME},
            messages=[{"role": "user", "content": question}],
        )
        block = next(b for b in response.content if b.type == "tool_use")
        data = dict(block.input)
        return SemanticPlan(
            shape=data.get("shape", "clarify"),
            row_axes=list(data.get("row_axes") or []),
            column_axes=list(data.get("column_axes") or []),
            measure=data.get("measure"),
            filter=dict(data.get("filter") or {}),
            clarification=data.get("clarification"),
            reason=data.get("reason"),
        )


# ---------------------------------------------------------------- factory


def build_planner(preference: str = "auto") -> tuple[Planner, str]:
    """Return (planner, note). The note says which planner was chosen and why,
    and is always shown in the trace -- silent fallback is forbidden."""
    if preference == "rule":
        return RuleBasedPlanner(), "RuleBasedPlanner (explicitly requested)"
    if preference == "anthropic":
        planner = AnthropicPlanner()  # raises PlannerUnavailable, no fallback
        return planner, f"AnthropicPlanner (model={planner.model}, explicitly requested)"
    # auto
    try:
        planner = AnthropicPlanner()
        return planner, f"AnthropicPlanner (model={planner.model}, ANTHROPIC_API_KEY found)"
    except PlannerUnavailable as exc:
        return RuleBasedPlanner(), f"RuleBasedPlanner (fallback -- AnthropicPlanner unavailable: {exc})"
