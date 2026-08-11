"""searchpro-py-demo: Python re-implementation of the Search-Pro
Text-to-SQL trust pipeline (mock schema only)."""

from .cli import run_pipeline
from .executor import Executor, QueryResult, pivot_crosstab
from .planner import (
    AnthropicPlanner,
    Planner,
    PlannerUnavailable,
    RuleBasedPlanner,
    SemanticPlan,
    build_planner,
)
from .renderer import RenderError, render
from .schema import MOCK_CATALOG, SchemaCatalog
from .trace import QueryTrace
from .validator import ValidationResult, validate_plan, validate_sql

__version__ = "0.1.0"

__all__ = [
    "AnthropicPlanner",
    "Executor",
    "MOCK_CATALOG",
    "Planner",
    "PlannerUnavailable",
    "QueryResult",
    "QueryTrace",
    "RenderError",
    "RuleBasedPlanner",
    "SchemaCatalog",
    "SemanticPlan",
    "ValidationResult",
    "build_planner",
    "pivot_crosstab",
    "render",
    "run_pipeline",
    "validate_plan",
    "validate_sql",
]
