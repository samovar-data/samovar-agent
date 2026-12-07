"""What the plugin checks about a dashboard specification itself: the form against the platform's JSON Schema, then the
rules a schema cannot say, only as far as the model needs a clear error (the platform checks again on import).
Limits that are in the schema (counts, lengths) are checked by it; the two that are not are named here."""

import json
import re
from collections import Counter
from collections.abc import Iterator
from typing import Any

from jsonschema import Draft202012Validator, validators  # type: ignore[import-untyped]  # jsonschema has no types
from jsonschema.exceptions import (  # type: ignore[import-untyped]  # jsonschema has no types
    ValidationError,
)
from referencing.exceptions import Unresolvable

from samovar_agent.dashboards.sql_text import (
    DATES,
    FILTER_COLUMN,
    OWN_DATE,
    filter_uses,
    hidden_filter_uses,
    raw_filter_uses,
    reads_dataset,
    utf16_length,
)
from samovar_agent.domain.errors import UpstreamError

WIDGETS_MAX = 8  # without tabs, and on one tab (the schema holds only the 16 of all tabs together)
SPEC_MAX_BYTES = 32 * 1024
COLUMNS_DEFAULT = 6  # the grid of a specification that does not write `columns`
PERIODS = (7, 30, 90)  # the schema has period_days as a plain integer
PERCENT_KINDS = ("bar", "barh", "area")
RIGHT_AXIS_KINDS = ("line", "area", "bar", "combo")
WIDGET_DEFAULTS: dict[str, Any] = {
    "x": None,
    "y": [],
    "series": None,
    "stacked": False,
    "good": None,
    "tab": None,
    "lines": [],
    "right_axis": [],
    "percent": False,
}

Spec = dict[str, Any]


def _pattern(validator: Any, pattern: str, instance: Any, schema: Any) -> Iterator[Any]:
    """The whole value must match (pydantic's patterns): `$` of Python's `re.search` also takes a trailing newline."""
    if validator.is_type(instance, "string") and not re.fullmatch(pattern, instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


def _max_length(validator: Any, limit: int, instance: Any, schema: Any) -> Iterator[Any]:
    """Lengths as the cabinet counts them (UTF-16 units)."""
    if validator.is_type(instance, "string") and utf16_length(instance) > limit:
        yield ValidationError(f"{instance[:40]!r} is longer than {limit} characters")


PlatformValidator = validators.extend(Draft202012Validator, {"pattern": _pattern, "maxLength": _max_length})
SCHEMA_UNUSABLE = (Unresolvable, RecursionError)  # `$ref` the schema cannot resolve, or one that loops
REQUIRED_KEYS = {
    "widgets": ("id", "title", "kind", "sql"),
    "filters": ("id", "title", "options_sql"),
    "datasets": ("id", "sql"),
    "tabs": ("id", "title"),
}


def spec_errors(spec: Spec, schema: dict[str, Any]) -> list[str]:
    """Every problem of the specification: its form against the schema, and, when the form is right, the rules a schema
    cannot say. A schema that is not a usable schema of this format is a failure of the platform, not of the model."""
    unusable = UpstreamError("The dashboard schema is unavailable or wrong: it leaves out what a dashboard needs.")
    try:
        found = sorted(
            PlatformValidator(schema).iter_errors(spec), key=lambda error: list(map(str, error.absolute_path))
        )
    except SCHEMA_UNUSABLE as error:
        raise UpstreamError(
            f"The dashboard schema is unavailable or wrong ({type(error).__name__}): update the plugin or try later."
        ) from error
    if found:
        return [f"{_where(error.absolute_path)}: {error.message}" for error in found]
    if not _has_required(spec):
        raise unusable  # a schema too permissive for the rules below; any other error in them is a bug, logged
    return cross_errors(spec)


def _has_required(spec: Spec) -> bool:
    if not all(name in spec for name in ("version", "title", "period_days", "widgets")):
        return False
    for name, keys in REQUIRED_KEYS.items():
        items = spec.get(name, [])
        if not isinstance(items, list) or not all(
            isinstance(item, dict) and all(k in item for k in keys) for item in items
        ):
            return False
    return True


def _where(path: Any) -> str:
    return "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in path).lstrip(".") or "spec"


def size_bytes(spec: Spec) -> int:
    """The size as the platform counts it: the specification with its empty fields written out (an empty `datasets`
    is not counted)."""
    full = {
        "filters": [],
        "tabs": [],
        **{key: value for key, value in spec.items() if key != "datasets" or value},
        "widgets": [{**WIDGET_DEFAULTS, **widget} for widget in spec["widgets"]],
    }
    return len(json.dumps(full, separators=(",", ":"), ensure_ascii=False).encode())


def cross_errors(spec: Spec) -> list[str]:
    """The rules of a specification whose form is right."""
    errors: list[str] = []
    widgets, filters, datasets = spec["widgets"], spec.get("filters", []), spec.get("datasets", [])
    tabs = [tab["id"] for tab in spec.get("tabs", [])]
    for name, items in (("widget", widgets), ("filter", filters), ("tab", spec.get("tabs", [])), ("dataset", datasets)):
        for item_id, count in Counter(item["id"] for item in items).items():
            if count > 1:
                errors.append(f"{name} id {item_id!r} is used more than once")
    if spec["period_days"] not in PERIODS:
        errors.append(f"period_days is one of {', '.join(map(str, PERIODS))}")
    columns = spec.get("columns", COLUMNS_DEFAULT)
    errors += [
        f"widget {w['id']}: span {w['span']} is over the {columns} columns of the grid"
        for w in widgets
        if (w.get("span") or 0) > columns
    ]
    errors += _tab_errors(widgets, tabs)
    for widget in widgets:
        errors += [f"widget {widget['id']}: {text}" for text in _widget_errors(widget)]
    errors += _placeholder_errors(widgets, filters, datasets)
    for part, sql in _all_sql(spec):
        if OWN_DATE.search(sql):
            errors.append(f"{part}: own dates in sql are not allowed, write {', '.join('{' + d + '}' for d in DATES)}")
    if size_bytes(spec) > SPEC_MAX_BYTES:
        errors.append(f"the specification is over {SPEC_MAX_BYTES // 1024} KB: fewer widgets or shorter queries")
    return errors


def _all_sql(spec: Spec) -> list[tuple[str, str]]:
    return (
        [(f"widget {w['id']}", w["sql"]) for w in spec["widgets"]]
        + [(f"filter {f['id']}", f["options_sql"]) for f in spec.get("filters", [])]
        + [(f"dataset {d['id']}", d["sql"]) for d in spec.get("datasets", [])]
    )


def _tab_errors(widgets: list[Spec], tabs: list[str]) -> list[str]:
    if not tabs:
        errors = [f"widget {w['id']} has a tab, but no tabs are declared" for w in widgets if w.get("tab")]
        if len(widgets) > WIDGETS_MAX:
            errors.append(f"at most {WIDGETS_MAX} widgets without tabs; split them into tabs (up to 16 in all)")
        return errors
    errors = [f"widget {w['id']} needs tab, one of {', '.join(tabs)}" for w in widgets if w.get("tab") not in tabs]
    counts = Counter(w.get("tab") for w in widgets)
    errors += [f"tab {tab} has no widget" for tab in tabs if counts[tab] == 0]
    errors += [
        f"tab {tab} has {counts[tab]} widgets: at most {WIDGETS_MAX}" for tab in tabs if counts[tab] > WIDGETS_MAX
    ]
    return errors


def _widget_errors(widget: Spec) -> list[str]:
    kind, y = widget["kind"], widget.get("y", [])
    errors = [
        f"{name} is a column name of 1 to 100 characters"
        for name, value in (("x", widget.get("x")), ("series", widget.get("series")), *(("y", item) for item in y))
        if value is not None and not 1 <= utf16_length(value) <= 100
    ]
    if widget.get("good") is not None and kind != "number":
        errors.append("good is only for the number kind")
    for name in ("lines", "right_axis"):
        if not set(widget.get(name, [])) <= set(y):
            errors.append(f"{name} must be columns listed in y")
    if widget.get("lines") and kind != "combo":
        errors.append("lines is only for the combo kind")
    if widget.get("right_axis") and kind not in RIGHT_AXIS_KINDS:
        errors.append("right_axis is only for the line, area, bar and combo kinds")
    if widget.get("percent") and not (widget.get("stacked") and kind in PERCENT_KINDS):
        errors.append("percent is only with stacked, for the bar, barh and area kinds")
    if widget.get("percent") and widget.get("right_axis"):
        errors.append("percent and right_axis do not go together")
    if kind == "combo" and len(y) < 2:
        errors.append("combo needs at least two columns in y")
    return errors


def _placeholder_errors(widgets: list[Spec], filters: list[Spec], datasets: list[Spec]) -> list[str]:
    declared = [f["id"] for f in filters]
    dataset_ids = [d["id"] for d in datasets]
    errors = [f"filter {i} must not be one of {', '.join(DATES)}" for i in declared if i in DATES]
    for f in filters:
        if raw_filter_uses(f["options_sql"]):
            errors.append(f"filter {f['id']}: options_sql takes only the dates, not a list placeholder {{id:column}}")
    for d in datasets:
        if raw_filter_uses(d["sql"]):
            errors.append(f"dataset {d['id']}: sql takes no list placeholder {{id:column}}")
        read = next((other for other in dataset_ids if reads_dataset(d["sql"], other)), None)
        if read:
            errors.append(f"dataset {d['id']} must not read a dataset ({read}): it reads the tables")
        if not any(reads_dataset(w["sql"], d["id"]) for w in widgets):
            errors.append(f"dataset {d['id']} is read by no widget: drop it or read it with FROM {d['id']}")
    used: set[str] = set()
    for w in widgets:
        for match in hidden_filter_uses(w["sql"]):
            if match.group(1) in declared:
                errors.append(
                    f"widget {w['id']}: {match.group(0)} stands inside quotes or a comment; write it in the code"
                )
        for match in filter_uses(w["sql"]):
            name, column = match.group(1), match.group(2)
            if name not in declared:
                errors.append(f"widget {w['id']} uses {{{name}:{column}}}, but no filter {name} is declared")
            elif not FILTER_COLUMN.fullmatch(column):
                errors.append(f"widget {w['id']}: in {{{name}:{column}}} the column is like status_id or l.status_id")
            used.add(name)
    errors += [f"filter {i} is used by no widget as {{{i}:column}}" for i in declared if i not in used]
    return errors


def result_errors(widget: Spec, columns: dict[str, bool]) -> list[str]:
    """Whether the widget's result has what its kind draws; `columns` maps a result column to "is numeric"."""
    kind, y = widget["kind"], widget.get("y", [])
    if kind == "table":
        return []
    if kind == "number":
        value = y[0] if y else next(iter(columns), None)
        if value is None or not columns.get(value):
            return [f"the value ({value or 'y[0]'}) is not a numeric column of the result; columns: {_names(columns)}"]
        return []
    x, series = widget.get("x"), widget.get("series")
    if x not in columns:
        return [f"x {x!r} is not a column of the result; columns: {_names(columns)}"]
    missing = [name for name in [*y, *([series] if series else [])] if name not in columns]
    if missing:
        return [f"no column {', '.join(missing)} in the result; columns: {_names(columns)}"]
    if not y or len(y) > 6 or not all(columns[name] for name in y) or x in y:
        return ["y is one to six numeric columns of the result, other than x"]
    if series and (series == x or series in y):
        return ["series is a column of the result other than x and y"]
    if kind == "scatter" and not columns[x]:
        return ["scatter needs a numeric x"]
    if kind in ("pie", "donut") and (len(y) != 1 or series):
        return [f"{kind} takes one y and no series"]
    return []


def _names(columns: dict[str, bool]) -> str:
    return ", ".join(columns) or "none"
