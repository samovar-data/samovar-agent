"""ChartSpec (what the model asks for) and ChartPayload (what the shared JS module `samovar-chart` draws).

The contract belongs to the samovar-chart library (its `chartspec`, `chart-payload` and `theme` schemas, checked
by `samovar_dev.chart_contract`); these models mirror it for the MCP tool schema. The plugin only validates a spec
against the result and assembles the payload; drawing is the library's job.
"""

from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from samovar_agent.domain.theme import Theme


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ChartKind(StrEnum):
    LINE = "line"
    BAR = "bar"
    BARH = "barh"
    AREA = "area"
    SCATTER = "scatter"
    PIE = "pie"
    DONUT = "donut"
    COMBO = "combo"
    FUNNEL = "funnel"
    HEATMAP = "heatmap"
    WATERFALL = "waterfall"


class ColumnKind(StrEnum):
    NUMBER = "number"
    TIME = "time"
    TEXT = "text"


# The kind rules of the platform's dashboard widget (DashboardWidget in samovar-data); make_dashboard uses the same.
RIGHT_AXIS_KINDS = frozenset({ChartKind.LINE, ChartKind.AREA, ChartKind.BAR, ChartKind.COMBO})
PERCENT_KINDS = frozenset({ChartKind.BAR, ChartKind.BARH, ChartKind.AREA})
ONE_Y_KINDS = frozenset({ChartKind.FUNNEL, ChartKind.HEATMAP, ChartKind.WATERFALL})
NO_SERIES_KINDS = frozenset({ChartKind.PIE, ChartKind.DONUT})  # the library's rule, not the platform's (see ChartSpec)


def kind_errors(
    kind: str,
    y: list[str],
    series: str | None,
    stacked: bool,
    lines: list[str],
    right_axis: list[str],
    percent: bool,
) -> list[str]:
    """What the fields of a chart or a dashboard widget must satisfy for its kind (the platform's rules)."""
    errors = [
        f"{name} must be columns listed in y"
        for name, picked in (("lines", lines), ("right_axis", right_axis))
        if not set(picked) <= set(y)
    ]
    if lines and kind != ChartKind.COMBO:
        errors.append("lines is only for the combo kind")
    if right_axis and kind not in RIGHT_AXIS_KINDS:
        errors.append("right_axis is only for the line, area, bar and combo kinds")
    if percent and not (stacked and kind in PERCENT_KINDS):
        errors.append("percent is only with stacked, for the bar, barh and area kinds")
    if percent and right_axis:
        errors.append("percent and right_axis do not go together")
    if kind == ChartKind.COMBO and len(y) < 2:
        errors.append("combo needs at least two columns in y")
    if kind in ONE_Y_KINDS:
        if len(y) != 1:
            errors.append("funnel, heatmap and waterfall need exactly one column in y")
        if (series is None) != (kind != ChartKind.HEATMAP):
            errors.append("series is a must for the heatmap and is not for the funnel and waterfall")
        if stacked:
            errors.append("stacked is not for the funnel, heatmap and waterfall kinds")
    return errors


class ChartSpec(Frozen):
    kind: ChartKind
    title: str = Field(max_length=200)
    x: str = Field(
        description="Result column on the x axis (categories for bar charts, slices of pie and donut, stages of "
        "funnel, steps of waterfall, columns of heatmap)."
    )
    y: list[str] = Field(
        min_length=1,
        max_length=6,
        description="Numeric result columns, one series each. Exactly one for pie, donut, funnel, heatmap and "
        "waterfall, two or more for combo.",
    )
    series: str | None = Field(
        default=None,
        description="Optional column whose values split a single y column into several series. Required for heatmap "
        "(its rows), not allowed for pie, donut, funnel, waterfall and combo.",
    )
    x_title: str | None = None
    y_title: str | None = None
    stacked: bool = False
    lines: list[str] = Field(
        default=[], max_length=6, description="Only for combo: which of y are drawn as lines, the others as bars."
    )
    right_axis: list[str] = Field(
        default=[],
        max_length=6,
        description="Which of y go to the right axis; for line, area, bar and combo with two or more y (the others "
        "stay on the left).",
    )
    percent: bool = Field(
        default=False, description="Shares of 100 %: only together with stacked, for bar, barh and area."
    )
    labels: dict[str, Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=dict,
        max_length=20,
        description="Human labels by result column name (legend, axes, table header), set by the agent. Without a "
        "label the column name is shown.",
    )

    @model_validator(mode="after")
    def fields_fit_the_kind(self) -> "ChartSpec":
        errors = kind_errors(self.kind, self.y, self.series, self.stacked, self.lines, self.right_axis, self.percent)
        if self.kind in NO_SERIES_KINDS and (len(self.y) != 1 or self.series is not None):
            errors.append("pie and donut need exactly one column in y and no series")
        if self.kind is ChartKind.COMBO and self.series is not None:
            errors.append("combo does not take series: list its columns in y")
        if errors:
            raise ValueError("; ".join(errors))
        return self


class ChartColumn(Frozen):
    name: str
    type: str = Field(description="DuckDB type of the result column.")
    kind: ColumnKind
    label: str = Field(description="Human label: the agent's label for the column, or the column name.")


class ChartData(Frozen):
    columns: list[ChartColumn]
    rows: list[list[Any]]


class ChartPayload(Frozen):
    spec: ChartSpec
    data: ChartData
    theme: Theme
    footer: str = Field(description="Provenance line: catalog version, query id, time.")
