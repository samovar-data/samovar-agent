"""The analyst tools: describe the data, run a guarded query, chart it, export it, report status."""

import functools
import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from samovar_agent.charts.dist import ChartLibrary
from samovar_agent.charts.page import ChartPage, column_kind
from samovar_agent.dashboards.rules import result_errors, spec_errors
from samovar_agent.dashboards.sql_text import (
    fill_dates,
    no_filter_chosen,
    period_dates,
    reads_dataset,
)
from samovar_agent.domain.catalog import Catalog
from samovar_agent.domain.chart import ChartSpec, ColumnKind
from samovar_agent.domain.dashboard import DashboardSchema
from samovar_agent.domain.errors import DashboardRejected, SamovarError, UpstreamError
from samovar_agent.domain.result import StoredResult
from samovar_agent.domain.tools import (
    DashboardPart,
    DescribeDataOutput,
    ExportFormat,
    ExportOutput,
    MakeChartOutput,
    MakeDashboardOutput,
    ResultColumn,
    RunQueryOutput,
    SessionStatus,
    StatusOutput,
    TableSummary,
)
from samovar_agent.domain.values import json_value
from samovar_agent.engine.duckdb_engine import RawResult
from samovar_agent.engine.queries import Queries
from samovar_agent.engine.sql_template import Identifier, Statement, render
from samovar_agent.export.writers import Writer
from samovar_agent.extensions.installer import ExtensionInstaller
from samovar_agent.guard.sql_guard import GuardPolicy, SqlGuard
from samovar_agent.ports.clock import Clock
from samovar_agent.service.data_access import DataAccess
from samovar_agent.service.data_day import DataDay
from samovar_agent.service.document_cache import DocumentCache
from samovar_agent.service.filenames import output_name
from samovar_agent.service.results import ResultStore
from samovar_agent.settings import DataMode, Limits

FILE_FORMAT = "samovar-dashboard"
DATASET_ROWS_MAX = 1_000_000  # the cabinet makes no dataset over it
ERRORS_SHOWN = 40
IMPORT_STEPS = (
    'In the Samovar Data cabinet open AI analyst, Dashboards, "Импорт из файла" and pick this file; the plugin does '
    "not save the dashboard itself."
)
DEMO_MARK = "DEMO DATA"
DEMO_NOTE = (
    f"{DEMO_MARK}: synthetic sample data of a made-up tea shop, not the user's own; dates are moved so that the "
    "latest day is yesterday. Say so in every answer."
)


@dataclass(frozen=True)
class ServiceConfig:
    agent_version: str
    duckdb_version: str
    platform: str
    catalog_url: str
    output_dir: Path
    limits: Limits
    key_configured: bool
    needs_extensions: bool
    setup_command: str


class AnalystService:
    def __init__(
        self,
        config: ServiceConfig,
        catalog: DocumentCache[Catalog],
        dashboard_schema: DocumentCache[DashboardSchema],
        data_day: DataDay,
        data: DataAccess,
        guard: SqlGuard,
        results: ResultStore,
        charts: ChartPage,
        writers: Mapping[ExportFormat, Writer],
        extensions: ExtensionInstaller,
        queries: Queries,
        chart_library: ChartLibrary,
        clock: Clock,
        new_id: Callable[[], str],
    ) -> None:
        self._config = config
        self._catalog = catalog
        self._dashboard_schema = dashboard_schema
        self._data_day = data_day
        self._data = data
        self._guard = guard
        self._results = results
        self._charts = charts
        self._writers = writers
        self._extensions = extensions
        self._queries = queries
        self._chart_library = chart_library
        self._clock = clock
        self._new_id = new_id
        # MCP runs sync tools in worker threads; one DuckDB connection and the caches are used one call at a time.
        self._lock = threading.RLock()

    def catalog(self) -> Catalog:
        return self._catalog()

    def secrets(self) -> tuple[str, ...]:
        return self._data.secrets()

    def describe_data(self, table: str | None = None) -> DescribeDataOutput:
        with self._lock:
            catalog = self.catalog()
            detail = None
            if table is not None:
                detail = catalog.table(table)
                if detail is None:
                    raise SamovarError(f"No table {table!r} in the catalog; call describe_data without arguments.")
            try:
                views = set(self._data.engine().views())
                access = "ok"
            except SamovarError as error:
                views, access = set(), str(error)
            zone = self._data_day.zone()
            return DescribeDataOutput(
                catalog_version=catalog.catalog_version,
                today=self._data_day.today(),
                timezone=zone.name,
                sources=catalog.sources,
                problems=list(zone.problems),
                notes=[
                    f"{source.title} ({source.code}): dt is the day in this source's own timezone, see each "
                    f"table's day_rule; `today` is the day in {zone.name}."
                    for source in catalog.sources
                ]
                + ([DEMO_NOTE] if self._is_demo else []),
                data_mode=self._data.mode,
                data_access=access,
                layers=catalog.layers,
                tables=[
                    TableSummary(
                        id=item.id,
                        layer=item.layer.value,
                        view=item.view,
                        title=item.title,
                        purpose=item.purpose,
                        available=item.view in views,
                    )
                    for item in catalog.tables
                ],
                excluded=catalog.excluded,
                detail=detail,
            )

    def run_query(self, sql: str, purpose: str) -> RunQueryOutput:
        with self._lock:
            catalog = self.catalog()
            engine = self._data.engine()
            accepted = self._guard.check(sql, self._policy(catalog, engine.views()))
            raw = engine.query(accepted.sql, self._config.limits.max_rows)
            result = StoredResult(
                query_id=self._new_id(),
                sql=accepted.sql,
                purpose=purpose,
                columns=raw.columns,
                rows=tuple(tuple(json_value(value) for value in row) for row in raw.rows),
                truncated=raw.truncated,
                catalog_version=catalog.catalog_version,
                created_at=self._clock.now(),
            )
            self._results.put(result)
            return RunQueryOutput(
                query_id=result.query_id,
                sql=result.sql,
                purpose=purpose,
                columns=[ResultColumn(name=name, type=kind) for name, kind in result.columns],
                rows=[list(row) for row in result.rows],
                row_count=len(result.rows),
                truncated=result.truncated,
                elapsed_ms=raw.elapsed_ms,
                catalog_version=result.catalog_version,
                data_mode=self._data.mode,
            )

    def make_chart(self, query_id: str, spec: ChartSpec) -> MakeChartOutput:
        with self._lock:
            result = self._results.get(query_id)
            path = self._output_path(spec.title, query_id, "chart").with_suffix(".html")
            self._charts.write(spec, result, footer(result, self._is_demo), path)
            return MakeChartOutput(query_id=query_id, path=str(path), data_mode=self._data.mode)

    def make_dashboard(self, spec: dict[str, Any]) -> MakeDashboardOutput:
        """Checks the specification the way the cabinet will (form by the platform's schema, cross rules, every query
        through the guard and the engine for the default period) and writes the export file only when all is well."""
        with self._lock:
            try:
                schema = self._dashboard_schema().root
            except UpstreamError as error:
                raise UpstreamError(f"The dashboard schema is unavailable or wrong: {error}") from error
            errors = spec_errors(spec, schema)
            if errors:
                raise rejected(errors)
            # shortcut: the period ends yesterday; the cabinet ends it on the last loaded day of the tables read,
            # so for a lagging source this check sees fewer rows than the cabinet, not an error.
            dates = period_dates(self._data_day.today() - timedelta(days=1), spec["period_days"])
            parts, errors = self._run_parts(spec, dates)
            if errors:
                raise rejected(errors)
            path = self._output_path(spec["title"], self._new_id(), "dashboard").with_suffix(".json")
            file = {"format": FILE_FORMAT, "version": 1, "spec": spec}
            path.write_text(json.dumps(file, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return MakeDashboardOutput(
                path=str(path),
                title=spec["title"],
                period_from=dates["from"],
                period_to=dates["to"],
                parts=parts,
                import_steps=IMPORT_STEPS,
                catalog_version=self.catalog().catalog_version,
                data_mode=self._data.mode,
            )

    def _run_parts(self, spec: dict[str, Any], dates: dict[str, date]) -> tuple[list[DashboardPart], list[str]]:
        parts: list[DashboardPart] = []
        errors: list[str] = []

        def record(kind: str, part_id: str, checked: tuple[DashboardPart | None, list[str]]) -> None:
            part, problems = checked
            errors.extend(f"{kind} {part_id}: {problem}" for problem in problems)
            if part is not None:
                parts.append(part)

        datasets = {item["id"]: fill_dates(item["sql"], dates) for item in spec.get("datasets", [])}
        sound: set[str] = set()
        for name, sql in datasets.items():
            checked = self._check_dataset(name, sql)
            record("dataset", name, checked)
            if not checked[1]:
                sound.add(name)
        for item in spec.get("filters", []):
            sql = fill_dates(item["options_sql"], dates)
            record("filter", item["id"], self._check_part("filter", item["id"], sql, filter_options))
        for widget in spec["widgets"]:
            read = [name for name in datasets if reads_dataset(widget["sql"], name)]
            if not set(read) <= sound:
                failed = ", ".join(sorted(set(read) - sound))
                record("widget", widget["id"], (None, [f"reads a dataset that failed ({failed})"]))
                continue
            sql = no_filter_chosen(fill_dates(widget["sql"], dates))
            if read:
                ctes = ",\n".join(
                    render(self._queries.dataset_cte, {"name": Identifier(name), "query": Statement(datasets[name])})
                    for name in read
                )
                sql = render(self._queries.with_datasets, {"datasets": Statement(ctes), "query": Statement(sql)})
            fits = functools.partial(_widget_result_errors, widget)
            record("widget", widget["id"], self._check_part("widget", widget["id"], sql, fits))
        return parts, errors

    def _check_dataset(self, name: str, sql: str) -> tuple[DashboardPart | None, list[str]]:
        try:
            counted = self._run(render(self._queries.dataset_count, {"query": Statement(sql)}))
        except SamovarError as error:
            return None, [str(error)]
        rows = int(counted.rows[0][0])
        part = DashboardPart(kind="dataset", id=name, rows=rows, truncated=False, columns=[])
        return part, ([f"{rows} rows, the cabinet makes at most {DATASET_ROWS_MAX}"] if rows > DATASET_ROWS_MAX else [])

    def _check_part(
        self, kind: str, part_id: str, sql: str, fits: Callable[[RawResult], list[str]]
    ) -> tuple[DashboardPart | None, list[str]]:
        try:
            raw = self._run(sql)
        except SamovarError as error:
            return None, [str(error)]
        part = DashboardPart(
            kind=kind, id=part_id, rows=len(raw.rows), truncated=raw.truncated, columns=[c for c, _ in raw.columns]
        )
        return part, fits(raw)

    def _run(self, sql: str) -> RawResult:
        """One statement through the same guard and engine as `run_query` (nothing is stored)."""
        engine = self._data.engine()
        accepted = self._guard.check(sql, self._policy(self.catalog(), engine.views()))
        return engine.query(accepted.sql, self._config.limits.max_rows)

    def export(self, query_id: str, export_format: ExportFormat) -> ExportOutput:
        with self._lock:
            stored = self._results.get(query_id)
            raw = self._data.engine().query(stored.sql, self._config.limits.export_max_rows)
            base = self._output_path(stored.purpose, query_id, "export")
            path = base.with_suffix("." + export_format.value)
            rows = [[json_value(value) for value in row] for row in raw.rows]
            self._writers[export_format](path, [name for name, _ in raw.columns], rows)
            sql_path = base.with_suffix(".sql")
            sql_path.write_text(sql_file(stored, self._is_demo), encoding="utf-8")
            return ExportOutput(
                query_id=query_id,
                path=str(path),
                sql_path=str(sql_path),
                row_count=len(rows),
                truncated=raw.truncated,
                data_mode=self._data.mode,
            )

    def status(self) -> StatusOutput:
        with self._lock:
            extensions = self._extensions.status()
            zone = self._data_day.zone()
            problems: list[str] = list(zone.problems)
            access = self._data.problem()
            if access is not None:
                problems.append(access)
            missing = [item.name for item in extensions if not item.installed]
            if self._config.needs_extensions and missing:
                problems.append(
                    f"DuckDB extensions not installed ({', '.join(missing)}): run `{self._config.setup_command}`."
                )
            chart_library = self._chart_library.status()
            if not chart_library.installed:
                problems.append(
                    f"Chart library {chart_library.name} {chart_library.version} is not installed: "
                    f"run `{self._config.setup_command}`."
                )
            return StatusOutput(
                agent_version=self._config.agent_version,
                duckdb_version=self._config.duckdb_version,
                platform=self._config.platform,
                key_configured=self._config.key_configured,
                catalog_url=self._config.catalog_url,
                catalog_version=self._catalog.loaded.catalog_version if self._catalog.loaded else None,
                today=self._data_day.today(),
                timezone=zone.name,
                extensions=extensions,
                chart_library=chart_library,
                session=SessionStatus(mode=self._data.mode, open=self._data.session is not None),
                output_dir=str(self._config.output_dir),
                setup_command=self._config.setup_command,
                problems=problems,
            )

    def _policy(self, catalog: Catalog, views: tuple[str, ...]) -> GuardPolicy:
        return GuardPolicy(
            window_days=self._config.limits.dds_window_days,
            date_columns=catalog.date_columns(),
            views=catalog.views() | frozenset(views),
        )

    @property
    def _is_demo(self) -> bool:
        return self._data.mode == DataMode.DEMO

    def _output_path(self, title: str, query_id: str, fallback: str) -> Path:
        self._config.output_dir.mkdir(parents=True, exist_ok=True)
        return self._config.output_dir / output_name(title, query_id, fallback)


def rejected(errors: list[str]) -> DashboardRejected:
    shown = errors[:ERRORS_SHOWN] + (
        [f"... and {len(errors) - ERRORS_SHOWN} more"] if len(errors) > ERRORS_SHOWN else []
    )
    return DashboardRejected("The dashboard was not written:\n" + "\n".join(f"- {line}" for line in shown))


def _widget_result_errors(widget: dict[str, Any], raw: RawResult) -> list[str]:
    return result_errors(widget, _numeric(raw))


def _numeric(raw: RawResult) -> dict[str, bool]:
    return {name: column_kind(kind) is ColumnKind.NUMBER for name, kind in raw.columns}


def filter_options(raw: RawResult) -> list[str]:
    """A filter's options_sql returns a `value` column (text or integer, the cabinet drops NULLs)."""
    return [] if any(name == "value" for name, _ in raw.columns) else ["options_sql has to return a column named value"]


def footer(result: StoredResult, demo: bool) -> str:
    created = f"{result.created_at:%Y-%m-%d %H:%M %Z}"
    mark = f"{DEMO_MARK} · " if demo else ""
    return f"{mark}Samovar Data · catalog {result.catalog_version} · query {result.query_id[:8]} · {created}"


def sql_file(result: StoredResult, demo: bool) -> str:
    header = ([f"-- {DEMO_MARK}: synthetic sample data, not the user's own"] if demo else []) + [
        "-- " + " ".join(result.purpose.split()),
        f"-- catalog {result.catalog_version}; query {result.query_id}; {result.created_at.isoformat()}",
    ]
    return "\n".join(header) + "\n" + result.sql.rstrip() + ";\n"
