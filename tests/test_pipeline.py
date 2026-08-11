"""Happy-path and no-silent-fallback tests (guards against silent failures:
we assert exact values, not just 'no exception')."""

import pytest

from searchpro.cli import run_pipeline
from searchpro.planner import PlannerUnavailable, RuleBasedPlanner, build_planner


def test_grouped_count_by_region_exact_values():
    trace = run_pipeline("How many observations are there by region?", planner=RuleBasedPlanner())
    assert trace.status == "ANSWERED"
    assert trace.plan_validation.ok and trace.sql_validation.ok
    assert trace.result.columns == ["region_name", "observation_count"]
    assert trace.result.rows == [("North", 2), ("South", 2), ("West", 1)]


def test_filtered_count():
    trace = run_pipeline(
        "How many observations are there by region in the North?", planner=RuleBasedPlanner()
    )
    assert trace.status == "ANSWERED"
    assert trace.result.rows == [("North", 2)]


def test_crosstab_entities_region_by_topic():
    trace = run_pipeline(
        "Crosstab of entities by region across topic", planner=RuleBasedPlanner()
    )
    assert trace.status == "ANSWERED"
    assert trace.plan.shape == "crosstab"
    assert trace.result.columns == ["region_name", "Awareness", "Retention", "Usage"]
    assert trace.result.rows == [
        ("North", 2, 0, 0),
        ("South", 0, 0, 2),
        ("West", 0, 1, 0),
    ]


def test_no_silent_fallback(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    planner, note = build_planner("auto")
    assert planner.name == "rule-based"
    assert "fallback" in note and "unavailable" in note  # reason is disclosed

    with pytest.raises(PlannerUnavailable):
        build_planner("anthropic")  # explicit request: fail loud, never fall back


def test_trace_is_complete_and_serializable():
    trace = run_pipeline("How many observations are there by region?", planner=RuleBasedPlanner())
    text = trace.to_text()
    for marker in ("[1] question", "[2] planner", "[3] plan", "[5] sql", "[7] result", "[*] status"):
        assert marker in text
    data = trace.to_dict()
    assert data["sql"] and data["result"]["row_count"] == 3
    assert trace.to_json()
