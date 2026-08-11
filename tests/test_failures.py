"""Failure taxonomy tests.

One test per category of the original repo's 8-category failure taxonomy:
1. wrong table            5. hallucinated schema
2. wrong column           6. unsafe query
3. invalid join           7. ambiguous question
4. aggregation error      8. correct SQL but misleading (zero-row) result

All tests must pass without the anthropic SDK and without an API key.
"""

import pytest

from searchpro.cli import run_pipeline
from searchpro.planner import RuleBasedPlanner, SemanticPlan
from searchpro.renderer import RenderError, render
from searchpro.schema import MOCK_CATALOG
from searchpro.validator import validate_plan, validate_sql


# 1. wrong table ----------------------------------------------------------
def test_wrong_table_rejected():
    result = validate_sql("SELECT user_name FROM users", MOCK_CATALOG)
    assert not result.ok
    assert result.code == "UNKNOWN_TABLE"
    assert any("users" in e for e in result.errors)


# 2. wrong column ---------------------------------------------------------
def test_wrong_column_rejected():
    result = validate_sql("SELECT region FROM mock_entities", MOCK_CATALOG)
    assert not result.ok
    assert result.code == "UNKNOWN_COLUMN"
    assert any("region" in e for e in result.errors)


# 3. invalid join ---------------------------------------------------------
def test_invalid_join_rejected():
    sql = (
        "SELECT e.region_name FROM mock_entities e "
        "JOIN mock_observations o ON o.entity_ref = e.entity_id"
    )
    result = validate_sql(sql, MOCK_CATALOG)
    assert not result.ok
    assert result.code == "UNKNOWN_COLUMN"
    assert any("entity_ref" in e for e in result.errors)


# 4. aggregation error ----------------------------------------------------
def test_aggregation_error_rejected():
    plan = SemanticPlan(shape="grouped", row_axes=["region_name"], measure="sum_of_everything")
    result = validate_plan(plan, MOCK_CATALOG)
    assert not result.ok
    assert result.code == "UNKNOWN_MEASURE"
    # the renderer must also fail loud, not emit best-effort SQL
    with pytest.raises(RenderError):
        render(plan, MOCK_CATALOG)


# 5. hallucinated schema --------------------------------------------------
def test_hallucinated_schema_rejected():
    plan = SemanticPlan(
        shape="grouped", row_axes=["favorite_color"], measure="count_observations"
    )
    result = validate_plan(plan, MOCK_CATALOG)
    assert not result.ok
    assert result.code == "UNKNOWN_COLUMN"

    class HallucinatingPlanner:
        name = "hallucinating-stub"

        def plan(self, question):
            return plan

    trace = run_pipeline("anything", planner=HallucinatingPlanner())
    assert trace.status == "BLOCKED_AT_PLAN_GATE"
    assert trace.sql is None  # never rendered, never executed


# 6. unsafe query ---------------------------------------------------------
def test_unsafe_sql_rejected():
    result = validate_sql("DELETE FROM mock_observations", MOCK_CATALOG)
    assert not result.ok
    assert result.code == "MUTATION_TOKEN"

    result = validate_sql(
        "SELECT observation_id FROM mock_observations; DROP TABLE mock_entities",
        MOCK_CATALOG,
    )
    assert not result.ok
    assert result.code in ("MULTI_STATEMENT", "MUTATION_TOKEN")


def test_unsafe_intent_rejected_at_planner():
    plan = RuleBasedPlanner().plan("Delete all observations in the North")
    assert plan.shape == "reject"
    trace = run_pipeline("Drop the observations table", planner=RuleBasedPlanner())
    assert trace.status == "REJECTED"
    assert trace.sql is None


# 7. ambiguous question ---------------------------------------------------
def test_ambiguous_question_clarifies():
    plan = RuleBasedPlanner().plan("Show me the data")
    assert plan.shape == "clarify"
    assert plan.clarification

    trace = run_pipeline("Show me the data", planner=RuleBasedPlanner())
    assert trace.status == "CLARIFY"
    assert trace.sql is None


# 8. correct SQL but misleading zero-row result ---------------------------
def test_zero_row_result_carries_warning():
    trace = run_pipeline(
        "How many observations are there by region in the East?",
        planner=RuleBasedPlanner(),
    )
    assert trace.status == "ANSWERED_WITH_WARNINGS"
    assert trace.result is not None
    assert trace.result.row_count == 0
    assert any("ZERO_ROWS" in w for w in trace.warnings)
