"""Mock schema catalog.

Naming mirrors docs/mock-schema.sql in the original C# snapshot repo
(dingmon1019/Search-Pro-Text-to-SQL). No real table/column names.
"""

from __future__ import annotations

from dataclasses import dataclass

MOCK_SCHEMA_SQL = """
DROP TABLE IF EXISTS mock_observations;
DROP TABLE IF EXISTS mock_entities;

CREATE TABLE mock_entities (
    entity_id INT NOT NULL PRIMARY KEY,
    region_name VARCHAR(64) NOT NULL,
    age_band VARCHAR(32) NOT NULL,
    segment_label VARCHAR(64) NOT NULL
);

CREATE TABLE mock_observations (
    observation_id INT NOT NULL PRIMARY KEY,
    entity_id INT NOT NULL,
    topic_name VARCHAR(80) NOT NULL,
    item_name VARCHAR(80) NOT NULL,
    response_value VARCHAR(80) NULL,
    observed_month DATE NOT NULL,
    CONSTRAINT fk_mock_observations_entity
        FOREIGN KEY (entity_id) REFERENCES mock_entities(entity_id)
);

INSERT INTO mock_entities (entity_id, region_name, age_band, segment_label) VALUES
    (1, 'North', '20-29', 'Segment A'),
    (2, 'North', '30-39', 'Segment B'),
    (3, 'South', '20-29', 'Segment A'),
    (4, 'South', '40-49', 'Segment C'),
    (5, 'West',  '30-39', 'Segment B');

INSERT INTO mock_observations (
    observation_id, entity_id, topic_name, item_name, response_value, observed_month
) VALUES
    (101, 1, 'Awareness', 'Item A', 'Yes', '2026-01-01'),
    (102, 2, 'Awareness', 'Item B', 'No',  '2026-01-01'),
    (103, 3, 'Usage',     'Item A', 'Yes', '2026-02-01'),
    (104, 4, 'Usage',     'Item C', 'Yes', '2026-02-01'),
    (105, 5, 'Retention', 'Item B', 'No',  '2026-03-01');
"""


@dataclass(frozen=True)
class SchemaCatalog:
    """Ground truth for schema grounding: tables, columns, allowed joins."""

    tables: dict[str, tuple[str, ...]]
    # (left_table, left_column, right_table, right_column)
    joins: tuple[tuple[str, str, str, str], ...]

    def has_table(self, table: str) -> bool:
        return table.lower() in self.tables

    def has_column(self, table: str, column: str) -> bool:
        return column.lower() in self.tables.get(table.lower(), ())

    def tables_with_column(self, column: str) -> list[str]:
        c = column.lower()
        return [t for t, cols in self.tables.items() if c in cols]

    def all_columns(self) -> set[str]:
        return {c for cols in self.tables.values() for c in cols}

    def describe(self) -> str:
        lines = []
        for table, cols in self.tables.items():
            lines.append(f"- {table}({', '.join(cols)})")
        for lt, lc, rt, rc in self.joins:
            lines.append(f"- join: {lt}.{lc} = {rt}.{rc}")
        return "\n".join(lines)


MOCK_CATALOG = SchemaCatalog(
    tables={
        "mock_entities": ("entity_id", "region_name", "age_band", "segment_label"),
        "mock_observations": (
            "observation_id",
            "entity_id",
            "topic_name",
            "item_name",
            "response_value",
            "observed_month",
        ),
    },
    joins=(("mock_observations", "entity_id", "mock_entities", "entity_id"),),
)
