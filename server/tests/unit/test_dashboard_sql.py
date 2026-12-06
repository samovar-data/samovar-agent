import json
from datetime import date

import pytest

from samovar_agent.dashboards.rules import size_bytes
from samovar_agent.dashboards.sql_text import (
    fill_dates,
    no_filter_chosen,
    period_dates,
    reads_dataset,
)
from samovar_agent.domain.errors import DashboardRejected
from tests.sql_files import cases, sql

DATES = period_dates(date(2026, 10, 21), 7)


def test_period_ends_on_the_given_day_and_the_previous_period_is_as_long() -> None:
    assert [str(DATES[name]) for name in ("from", "to", "prev_from", "prev_to")] == [
        "2026-10-15",
        "2026-10-21",
        "2026-10-08",
        "2026-10-14",
    ]


def test_date_placeholders_become_whole_date_literals() -> None:
    assert fill_dates("dt BETWEEN {from} AND {to}", DATES) == "dt BETWEEN DATE '2026-10-15' AND DATE '2026-10-21'"


@pytest.mark.parametrize("text", ["dt = DATE '2026-10-01'", "dt > '2026-10-01'"])
def test_a_date_the_author_wrote_is_refused_with_a_domain_error(text: str) -> None:
    with pytest.raises(DashboardRejected, match="own dates"):
        fill_dates(text, DATES)


def test_filter_placeholders_are_true_when_nothing_is_chosen_and_text_or_comments_are_left_alone() -> None:
    out = no_filter_chosen(sql("dashboard-text"))
    assert "'{a:b}'" in out and "-- {c:d}" in out and "WHERE TRUE AND {from}" in out


@pytest.mark.parametrize(("label", "text"), cases("dashboard-reads"))
def test_a_dataset_is_read_as_a_whole_name_in_code_only(label: str, text: str) -> None:
    assert reads_dataset(text, "ds_a") == label.startswith("yes")


def test_a_closing_semicolon_is_cut_in_the_one_place_that_fills_the_dates() -> None:
    assert fill_dates(sql("dashboard-constant") + " ;\n", DATES) == sql("dashboard-constant")


def test_the_size_counts_empty_filters_and_tabs_but_not_an_empty_datasets_like_the_platform() -> None:
    widget = {"id": "a", "title": "t", "kind": "table", "sql": sql("dashboard-constant")}
    bare = {"version": 1, "title": "t", "period_days": 7, "widgets": [widget]}
    assert size_bytes(bare) == size_bytes({**bare, "filters": [], "tabs": [], "datasets": []})
    assert size_bytes({**bare, "datasets": [{"id": "ds_a", "sql": sql("dashboard-constant")}]}) > size_bytes(bare)
    written = (
        '{"filters":[],"tabs":[],"version":1,"title":"t","period_days":7,"widgets":[{"id":"a","title":"t",'
        '"kind":"table","sql":SQL,"x":null,"y":[],"series":null,"stacked":false,"good":null,"tab":null,'
        '"lines":[],"right_axis":[],"percent":false}]}'
    )
    assert size_bytes(bare) == len(written.replace("SQL", json.dumps(sql("dashboard-constant"))))


def test_a_semicolon_before_a_trailing_comment_is_cut_too() -> None:
    assert fill_dates(sql("dashboard-semicolon-comment"), DATES) == sql("dashboard-constant") + " -- the end"
