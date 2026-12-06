"""Writes the test fixture `server/tests/fixtures/dashboard-schema.json` from the platform's `openapi.json`.

Offline twin of the platform's GET /api/v1/public/dashboard-schema (the same document but for `default: null`
annotations): the `DashboardSpec` of the frontend's copy of the OpenAPI document made standalone:
`#/components/schemas/X` becomes `#/$defs/X`, `DashboardSpec` is the root.

    python3 scripts/dashboard_schema_fixture.py <samovar-data>/frontend/app/src/api/openapi.json <commit>
"""

import json
import sys
from pathlib import Path
from typing import Any

NAMES = ("DashboardSpec", "DashboardWidget", "DashboardFilter", "DashboardTab", "DashboardDataset", "WidgetKind")
TARGET = Path(__file__).resolve().parents[1] / "server" / "tests" / "fixtures" / "dashboard-schema.json"


def standalone(openapi: dict[str, Any], commit: str) -> dict[str, Any]:
    schemas = openapi["components"]["schemas"]
    text = json.dumps({name: schemas[name] for name in NAMES}).replace("#/components/schemas/", "#/$defs/")
    defs: dict[str, Any] = json.loads(text)
    root: dict[str, Any] = defs.pop("DashboardSpec")
    root["$defs"] = defs
    root["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    root["$comment"] = (
        f"Test fixture, not the platform's answer: made by scripts/dashboard_schema_fixture.py from "
        f"frontend/app/src/api/openapi.json of samovar-data at {commit}."
    )
    return root


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    openapi = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    TARGET.write_text(
        json.dumps(standalone(openapi, argv[2]), ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
