"""The chart kinds of samovar-chart 0.2.0 and the dashboard widget results of the new kinds."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from samovar_agent.charts.page import ChartPage
from samovar_agent.charts.theme import bundled_theme
from samovar_agent.dashboards.rules import result_errors
from samovar_agent.domain.chart import ChartKind, ChartSpec
from samovar_agent.domain.result import StoredResult
from tests.unit.test_chart_page import RESULT, library

NEW_SPECS: dict[str, dict[str, Any]] = {
    "pie": {"x": "source", "y": ["visits"]},
    "donut": {"x": "source", "y": ["visits"]},
    "combo": {"x": "dt", "y": ["visits", "share"], "lines": ["share"], "right_axis": ["share"]},
    "funnel": {"x": "source", "y": ["visits"]},
    "heatmap": {"x": "dt", "y": ["visits"], "series": "source"},
    "waterfall": {"x": "source", "y": ["visits"]},
    "percent": {"kind": "bar", "x": "dt", "y": ["visits"], "series": "source", "stacked": True, "percent": True},
}


WIDE = StoredResult(
    **{
        **RESULT.__dict__,
        "columns": (*RESULT.columns, ("share", "DOUBLE")),
        "rows": tuple((*r, 0.5) for r in RESULT.rows),
    }
)


def make(**fields: Any) -> ChartSpec:
    return ChartSpec.model_validate({"title": "t", **fields})


@pytest.mark.parametrize("name", NEW_SPECS)
def test_a_page_is_made_for_each_new_kind_and_field_and_passes_the_library_schema(tmp_path: Path, name: str) -> None:
    fields = {"kind": name, **NEW_SPECS[name]}
    spec = make(**fields)
    builder = ChartPage(library(tmp_path).bundle, bundled_theme)
    text = builder.write(spec, WIDE, "footer", tmp_path / "chart.html").read_text(encoding="utf-8")
    assert f'"kind":"{spec.kind.value}"' in text.replace(" ", "")


def test_the_chart_kinds_are_the_ten_of_the_library() -> None:
    assert {kind.value for kind in ChartKind} == {
        "line", "bar", "barh", "area", "scatter", "pie", "donut", "combo", "funnel", "heatmap", "waterfall",
    }  # fmt: skip


@pytest.mark.parametrize(
    "fields, text",
    [
        ({"kind": "pie", "x": "a", "y": ["b", "c"]}, "pie and donut need exactly one column"),
        ({"kind": "donut", "x": "a", "y": ["b"], "series": "c"}, "pie and donut need exactly one column"),
        ({"kind": "combo", "x": "a", "y": ["b", "c"], "series": "d"}, "combo does not take series"),
        ({"kind": "funnel", "x": "a", "y": ["b", "c"]}, "exactly one column in y"),
        ({"kind": "waterfall", "x": "a", "y": ["b"], "series": "c"}, "series is a must for the heatmap"),
        ({"kind": "heatmap", "x": "a", "y": ["b"]}, "series is a must for the heatmap"),
        ({"kind": "funnel", "x": "a", "y": ["b"], "stacked": True}, "stacked is not for the funnel"),
        ({"kind": "line", "x": "a", "y": ["b"], "lines": ["b"]}, "lines is only for the combo kind"),
        ({"kind": "combo", "x": "a", "y": ["b"]}, "combo needs at least two columns"),
        ({"kind": "scatter", "x": "a", "y": ["b"], "right_axis": ["b"]}, "right_axis is only for"),
        ({"kind": "bar", "x": "a", "y": ["b"], "percent": True}, "percent is only with stacked"),
        ({"kind": "line", "x": "a", "y": ["b"], "stacked": True, "percent": True}, "percent is only with stacked"),
        ({"kind": "bar", "x": "a", "y": ["b"], "right_axis": ["c"]}, "right_axis must be columns listed in y"),
        (
            {"kind": "bar", "x": "a", "y": ["b"], "stacked": True, "percent": True, "right_axis": ["b"]},
            "percent and right_axis do not go together",
        ),
    ],
)
def test_make_chart_refuses_the_field_combinations_the_platform_refuses(fields: dict[str, Any], text: str) -> None:
    with pytest.raises(ValidationError, match=text):
        make(**fields)


@pytest.mark.parametrize(
    "widget, columns, ok",
    [
        ({"kind": "funnel", "x": "stage", "y": ["n"]}, {"stage": False, "n": True}, True),
        ({"kind": "funnel", "x": "stage", "y": ["n"]}, {"stage": False, "n": False}, False),
        ({"kind": "waterfall", "x": "step", "y": ["delta"]}, {"step": False, "delta": True}, True),
        ({"kind": "heatmap", "x": "day", "y": ["n"], "series": "hour"}, {"day": False, "hour": False, "n": True}, True),
        ({"kind": "heatmap", "x": "day", "y": ["n"], "series": "hour"}, {"day": False, "n": True}, False),
        ({"kind": "heatmap", "x": "day", "y": ["n"]}, {"day": False, "n": True}, False),
        (
            {"kind": "waterfall", "x": "step", "y": ["delta"], "series": "n"},
            {"step": False, "delta": True, "n": True},
            False,
        ),
    ],
)
def test_the_result_of_a_funnel_heatmap_or_waterfall_widget_is_checked_against_its_axes(
    widget: dict[str, Any], columns: dict[str, bool], ok: bool
) -> None:
    assert (result_errors(widget, columns) == []) is ok
