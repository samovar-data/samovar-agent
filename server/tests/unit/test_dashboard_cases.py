"""The platform's shared cases of the dashboard specification rules (`tests/fixtures/dashboard-cases.json`, a copy made
by scripts/dashboard_schema_fixture.py from samovar-data): the plugin takes or refuses each one by the rule of the case.
The platform's server and the cabinet read the same file. A case the plugin is known to get wrong lists it in
`known_gaps`; for that side the test asserts the wrong verdict, so closing the gap turns it red. `cabinet_cleans` (see
`notes` in the file) concerns the cabinet alone and is ignored here."""

import json
from pathlib import Path
from typing import Any

import pytest

from samovar_agent.dashboards.rules import spec_errors
from tests.conftest import SCHEMA

CASES = Path(__file__).resolve().parents[1] / "fixtures" / "dashboard-cases.json"
FILE: dict[str, Any] = json.loads(CASES.read_text(encoding="utf-8"))
SCHEMA_DOC: dict[str, Any] = json.loads(SCHEMA.read_text(encoding="utf-8"))
SIDE = "plugin"

# Rule code -> a text of this side's error that tells the rule (the error text itself is not compared between sides).
MARKERS = {
    "schema_version": "version: ",
    "schema_kind": "widgets[0].kind: ",
    "schema_extra_field": "Additional properties",
    "schema_id_pattern": "filters[0].id: ",
    "schema_dataset_id": "datasets[0].id: ",
    "schema_widgets_total_max": "widgets: ",
    "schema_tabs_max": "tabs: ",
    "schema_filters_max": "filters: ",
    "schema_datasets_max": "datasets: ",
    "period_allowed": "period_days is one of",
    "widget_ids_unique": "widget id 'w1' is used more than once",
    "filter_ids_unique": "filter id 'stage' is used more than once",
    "dataset_ids_unique": "dataset id 'ds_a' is used more than once",
    "tab_ids_unique": "tab id 't1' is used more than once",
    "widget_without_tab": "needs tab, one of",
    "tabs_not_declared": "no tabs are declared",
    "tab_without_widget": "has no widget",
    "widgets_max_untabbed": "widgets without tabs",
    "tab_widgets_max": "widgets: at most 8",
    "spec_size": "the specification is over 32 KB",
    "filter_id_is_date": "must not be one of",
    "filter_undeclared": "no filter stage is declared",
    "filter_column_shape": "the column is like status_id",
    "filter_unused": "is used by no widget as",
    "placeholder_in_quotes": "stands inside quotes or a comment",
    "filter_options_placeholder": "options_sql takes only the dates",
    "dataset_placeholder": "takes no list placeholder",
    "dataset_unused": "is read by no widget",
    "dataset_reads_dataset": "must not read a dataset",
    "good_kind": "good is only for the number kind",
    "lines_not_in_y": "lines must be columns listed in y",
    "right_axis_not_in_y": "right_axis must be columns listed in y",
    "lines_kind": "lines is only for the combo kind",
    "right_axis_kind": "right_axis is only for the line, area, bar and combo kinds",
    "percent_conditions": "percent is only with stacked",
    "percent_right_axis": "percent and right_axis do not go together",
    "combo_two_y": "combo needs at least two columns in y",
    "schema_columns_range": "columns: 13",
    "schema_span_range": ".span: ",
    "span_over_columns": "columns of the grid",
    "goal_kind": "goal is only for the number kind",
    "schema_goal_finite": "goal: ",
    "one_y_kinds": "need exactly one column in y",
    "series_of_kind": "series is a must for the heatmap",
    "stacked_kind": "stacked is not for the funnel",
    "column_name_length": "is a column name of 1 to 100",
}


def gap_of_this_side(case: dict[str, Any]) -> bool:
    return SIDE in case.get("known_gaps", [])


def test_the_table_has_a_marker_for_each_rule_this_side_refuses_and_only_for_those() -> None:
    refused = {case["rule"] for case in FILE["cases"] if not case["accept"] and not gap_of_this_side(case)}
    assert refused == set(MARKERS) <= set(FILE["rules"])
    assert {case["rule"] for case in FILE["cases"] if not case["accept"]} == set(FILE["rules"])


@pytest.mark.parametrize("case", FILE["cases"], ids=lambda case: case["name"])
def test_the_plugin_takes_or_refuses_a_shared_specification_by_the_rule_of_the_case(case: dict[str, Any]) -> None:
    errors = spec_errors(case["spec"], SCHEMA_DOC)
    if gap_of_this_side(case):
        assert (errors == []) == (not case["accept"]), f"gap closed: remove the side from known_gaps of {case['name']}"
    elif case["accept"]:
        assert errors == []
    else:
        assert any(MARKERS[case["rule"]] in error for error in errors), errors


@pytest.mark.parametrize("sql", ["dt >= DATE '2026-01-01'", "dt >= '2026-01-01'", "dt >= date  '2026-01-01'"])
def test_the_plugin_refuses_a_date_the_author_wrote_in_a_widget_sql_though_the_platform_takes_it(sql: str) -> None:
    """The plugin's own rule, not the platform's: such a date would not move with the period and fails when run."""
    widget = {"id": "w1", "title": "Визиты", "kind": "number", "sql": f"value of t where {sql}"}
    spec = {"version": 1, "title": "Трафик", "period_days": 30, "widgets": [widget]}
    assert any("own dates in sql are not allowed" in error for error in spec_errors(spec, SCHEMA_DOC))
