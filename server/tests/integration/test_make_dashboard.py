import asyncio
import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]  # jsonschema ships no type information
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult

from samovar_agent.adapters.document_source import FileDocumentSource, HttpDocumentSource
from samovar_agent.composition import Application
from samovar_agent.dashboards import rules
from samovar_agent.domain import chart
from samovar_agent.domain.dashboard import DashboardSchema
from samovar_agent.ports.http import HttpResponse
from samovar_agent.settings import DataMode
from samovar_dev.tenant_fixture import CATALOG
from tests.conftest import SCHEMA, build_app, fixture_settings, make_settings
from tests.fakes.demo_snapshot import build_snapshot, served
from tests.fakes.http import FakeHttpClient
from tests.sql_files import cases, sql

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SCHEMA_DOC = json.loads(SCHEMA.read_text(encoding="utf-8"))
GOOD: dict[str, Any] = json.loads((FIXTURES / "dashboard-spec.json").read_text(encoding="utf-8"))
API_URL = "https://platform.example"
SCHEMA_URL = API_URL + "/api/v1/public/dashboard-schema"


def run(app: Application, spec: dict[str, Any]) -> CallToolResult:
    result = asyncio.run(app.server.call_tool("make_dashboard", {"spec": spec}))
    assert isinstance(result, CallToolResult)
    return result


def call(app: Application, spec: dict[str, Any]) -> dict[str, Any]:
    result = run(app, spec)
    assert not result.is_error, result
    assert isinstance(result.structured_content, dict)
    return result.structured_content


def refusal(app: Application, spec: dict[str, Any]) -> str:
    with pytest.raises(ToolError) as caught:
        run(app, spec)
    assert not list((app.settings.output_dir).glob("*.json")), "a refused dashboard must not write a file"
    return str(caught.value)


def variant(label: str) -> str:
    return dict(cases("dashboard-variants"))[label]


def schema_source(tmp_path: Path, schema: Any) -> FileDocumentSource[DashboardSchema]:
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(schema), encoding="utf-8")
    return FileDocumentSource(path, DashboardSchema)


def changed(**widget: Any) -> dict[str, Any]:
    spec = deepcopy(GOOD)
    spec["widgets"][1].update(widget)
    return spec


def test_a_good_dashboard_is_run_and_written_as_an_import_file_that_fits_the_schema_fixture(
    app: Application,
) -> None:
    answer = call(app, GOOD)
    assert (answer["period_from"], answer["period_to"]) == ("2026-10-15", "2026-10-21")
    parts = {(part["kind"], part["id"]): part for part in answer["parts"]}
    assert parts[("dataset", "ds_traffic")]["rows"] == 165 and parts[("filter", "device")]["rows"] == 3
    assert parts[("widget", "visits")]["rows"] == 1 and parts[("widget", "by_day")]["rows"] == 7
    written = json.loads(Path(answer["path"]).read_text(encoding="utf-8"))
    assert written == {"format": "samovar-dashboard", "version": 1, "spec": GOOD}
    Draft202012Validator(SCHEMA_DOC).validate(written["spec"])
    assert "Импорт из файла" in answer["import_steps"] and answer["data_mode"] == "fixture"


def test_a_wrong_form_is_refused_by_the_platform_schema_with_the_place_of_each_problem(app: Application) -> None:
    spec = changed(kind="radar", colour="red")
    message = refusal(app, spec)
    assert "widgets[1].kind" in message and "colour" in message


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda s: s["widgets"].append({**s["widgets"][0]}), "widget id 'visits' is used more than once"),
        (lambda s: s.pop("filters"), "uses {device:device}, but no filter device is declared"),
        (
            lambda s: [w.update(sql=sql("dashboard-constant")) for w in s["widgets"][:2]],
            "dataset ds_traffic is read by no widget",
        ),
        (lambda s: s["widgets"][1].update(tab="main"), "has a tab, but no tabs are declared"),
        (lambda s: s["widgets"][1].update(sql=sql("dashboard-own-date")), "own dates"),
        (
            lambda s: s["widgets"][0].update(good=None, kind="table", y=["visits"], lines=["visits"]),
            "only for the combo",
        ),
        (lambda s: s.update(period_days=14), "period_days is one of 7, 30, 90"),
        (lambda s: s["widgets"][1].update(good="up"), "good is only for the number kind"),
        (lambda s: s["widgets"][1].update(right_axis=["other"]), "right_axis must be columns listed in y"),
        (lambda s: s["widgets"][1].update(percent=True), "percent is only with stacked"),
        (lambda s: s.update(tabs=[{"id": "t1", "title": "1"}, {"id": "t2", "title": "2"}]), "needs tab, one of t1, t2"),
        (lambda s: s["datasets"].append({"id": "ds_b", "sql": variant("reads dataset")}), "must not read a dataset"),
        (
            lambda s: s["widgets"][1].update(sql=variant("filter placeholder in a comment")),
            "inside quotes or a comment",
        ),
        (lambda s: s["filters"][0].update(options_sql=variant("placeholder in options")), "options_sql takes only"),
        (lambda s: s["datasets"][0].update(sql=variant("placeholder in a dataset comment")), "sql takes no list"),
        (lambda s: s["widgets"][1].update(x=""), "x is a column name of 1 to 100 characters"),
        (lambda s: s["widgets"][1].update(y=[""]), "y is a column name of 1 to 100 characters"),
        (lambda s: s["widgets"][1].update(y=["я" * 101]), "y is a column name of 1 to 100 characters"),
        (lambda s: s["widgets"][1].update(tab="t1\n"), "is not valid under any"),
        (lambda s: s["datasets"][0].update(id="ds_traffic\n"), "does not match"),
        (lambda s: s["widgets"][1].update(sql="-- " + "\U0001f600" * 1001), "is longer than 2000 characters"),
    ],
)
def test_problems_found_by_the_schema_or_the_plugin_rules_are_refused_with_a_clear_message(
    app: Application, mutate: Any, expected: str
) -> None:
    candidate = deepcopy(GOOD)
    mutate(candidate)
    assert expected in refusal(app, candidate)


def test_a_specification_over_the_size_limit_is_refused(app: Application) -> None:
    padding = sql("dashboard-padding") + " " + "я" * 1900
    widgets = [
        {"id": f"w{i}", "title": "w", "kind": "table", "sql": padding, "tab": "t1" if i < 8 else "t2"}
        for i in range(16)
    ]
    spec = {
        "version": 1,
        "title": "Big",
        "period_days": 7,
        "tabs": [{"id": "t1", "title": "1"}, {"id": "t2", "title": "2"}],
    }
    assert "the specification is over 32 KB" in refusal(app, {**spec, "widgets": widgets})


@pytest.mark.parametrize(("label", "statement"), cases("dashboard-widgets"))
def test_a_widget_query_that_breaks_the_query_rules_or_fails_is_refused_by_widget(
    app: Application, label: str, statement: str
) -> None:
    message = refusal(app, changed(sql=statement))
    assert "widget by_day:" in message, label


def test_a_result_that_does_not_fit_the_widget_kind_is_refused(app: Application) -> None:
    message = refusal(app, changed(sql=sql("dashboard-text-column"), y=["device"], x="dt"))
    assert "widget by_day: y is one to six numeric columns" in message


def test_a_missing_axis_column_is_named_with_the_columns_there_are(app: Application) -> None:
    message = refusal(app, changed(x="day"))
    assert "x 'day' is not a column of the result; columns: dt, visits" in message


def test_a_dataset_over_a_million_rows_is_refused(app: Application) -> None:
    spec = deepcopy(GOOD)
    spec["datasets"][0]["sql"] = sql("dashboard-big-dataset")
    message = refusal(app, spec)
    assert "dataset ds_traffic: 1500000 rows" in message and "reads a dataset that failed" in message


def over_http(fixture_dir: Path, tmp_path: Path, http: FakeHttpClient) -> Application:
    settings = replace(fixture_settings(fixture_dir, tmp_path), catalog_url=API_URL + "/api/v1/catalog")
    return build_app(settings, http=http, schema_over_http=True)


def test_the_schema_is_read_once_from_the_host_of_the_catalog_and_the_check_runs_with_it(
    fixture_dir: Path, tmp_path: Path
) -> None:
    http = FakeHttpClient(
        {
            ("GET", SCHEMA_URL): HttpResponse(200, SCHEMA.read_bytes()),
            ("GET", API_URL + "/api/v1/catalog"): HttpResponse(200, CATALOG.read_bytes()),
        }
    )
    app = over_http(fixture_dir, tmp_path, http)
    call(app, GOOD)
    call(app, GOOD)
    assert [request.url for request in http.requests].count(SCHEMA_URL) == 1
    assert {request.url.split("/api/")[0] for request in http.requests} == {API_URL}


def test_without_the_schema_route_the_tool_says_so_writes_nothing_and_asks_again_next_time(
    fixture_dir: Path, tmp_path: Path
) -> None:
    http = FakeHttpClient()
    app = over_http(fixture_dir, tmp_path, http)
    for _ in range(2):
        message = refusal(app, GOOD)
        assert "dashboard schema is unavailable or wrong" in message and "HTTP 404" in message
    assert len(http.requests) == 2


@pytest.mark.parametrize("schema", [{"type": 5}, {"$ref": "#"}, {"$ref": "#/$defs/missing"}, {}, {"properties": []}])
def test_a_schema_that_is_not_usable_is_a_refusal_naming_the_schema_not_an_internal_error(
    app: Application, tmp_path: Path, fixture_dir: Path, schema: Any
) -> None:
    broken = build_app(fixture_settings(fixture_dir, tmp_path / "x"), schema_source=schema_source(tmp_path, schema))
    message = refusal(broken, {"version": 1})
    assert "dashboard schema is unavailable or wrong" in message and "Internal error" not in message


@pytest.mark.parametrize("period", [None, "7", 10**9])
def test_a_wrong_period_days_is_listed_as_an_error_not_an_internal_failure(app: Application, period: Any) -> None:
    spec = deepcopy(GOOD)
    spec.pop("period_days")
    if period is not None:
        spec["period_days"] = period
    message = refusal(app, spec)
    assert "period_days" in message and "Internal error" not in message


def test_the_http_port_of_the_schema_is_used_as_given(app: Application) -> None:
    http = FakeHttpClient({("GET", SCHEMA_URL): HttpResponse(200, SCHEMA.read_bytes())})
    assert HttpDocumentSource(http, SCHEMA_URL, DashboardSchema).load().root["title"] == "DashboardSpec"


def test_the_limits_of_the_plugin_agree_with_the_platform_schema() -> None:
    properties = SCHEMA_DOC["properties"]
    assert [properties[name]["maxItems"] for name in ("widgets", "tabs", "filters", "datasets")] == [16, 6, 20, 4]
    assert f"До {rules.WIDGETS_MAX} без вкладок" in properties["widgets"]["description"]
    widget = SCHEMA_DOC["$defs"]["DashboardWidget"]["properties"]
    assert all(kind.value in widget["right_axis"]["description"] for kind in chart.RIGHT_AXIS_KINDS)
    assert all(kind.value in widget["percent"]["description"] for kind in chart.PERCENT_KINDS)
    assert (
        "platform" not in SCHEMA_DOC.get("$comment", "").lower() or "dashboard_schema_fixture" in SCHEMA_DOC["$comment"]
    )
    assert ", ".join(map(str, rules.PERIODS)) in properties["period_days"]["description"]


def test_demo_data_gives_a_checked_dashboard_marked_demo(tmp_path: Path) -> None:
    pin, body = build_snapshot(tmp_path)
    http = FakeHttpClient({("GET", pin.url): HttpResponse(200, served(body))})
    app = build_app(make_settings(tmp_path, DataMode.DEMO), http=http, demo_pin=pin)
    spec = {
        "version": 1,
        "title": "Demo",
        "period_days": 7,
        "widgets": [{"id": "days", "title": "Days", "kind": "table", "sql": sql("dashboard-demo")}],
    }
    answer = call(app, spec)
    assert answer["data_mode"] == "demo" and answer["parts"][0]["id"] == "days"


def test_tabs_with_one_empty_tab_are_refused(app: Application) -> None:
    spec = deepcopy(GOOD)
    spec["tabs"] = [{"id": "t1", "title": "1"}, {"id": "t2", "title": "2"}]
    for widget in spec["widgets"]:
        widget["tab"] = "t1"
    assert "tab t2 has no widget" in refusal(app, spec)


def test_a_number_whose_value_is_not_numeric_is_refused(app: Application) -> None:
    spec = deepcopy(GOOD)
    spec["widgets"][0].update(sql=variant("device"), y=["device"])
    assert "widget visits: the value (device) is not a numeric column" in refusal(app, spec)


def test_a_filter_list_without_a_value_column_is_refused(app: Application) -> None:
    spec = deepcopy(GOOD)
    spec["filters"][0]["options_sql"] = variant("n")
    assert "filter device: options_sql has to return a column named value" in refusal(app, spec)


def test_a_dataset_ending_with_a_semicolon_works_for_the_widgets_that_read_it(app: Application) -> None:
    spec = deepcopy(GOOD)
    spec["datasets"][0]["sql"] = variant("semicolon")
    spec["widgets"][1]["sql"] += ";"
    assert call(app, spec)["parts"][0]["rows"] == 165


def test_a_schema_that_is_not_a_schema_is_not_kept_and_the_next_call_asks_again(
    fixture_dir: Path, tmp_path: Path
) -> None:
    source = schema_source(tmp_path, {"type": 5})
    app = build_app(fixture_settings(fixture_dir, tmp_path / "x"), schema_source=source)
    assert "dashboard schema is unavailable or wrong" in refusal(app, GOOD)
    schema_source(tmp_path, SCHEMA_DOC)  # the same file, now a good schema
    assert call(app, GOOD)["title"] == GOOD["title"]
