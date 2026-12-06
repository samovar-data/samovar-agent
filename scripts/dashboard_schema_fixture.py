"""Writes the test fixtures from the platform (samovar-data): `server/tests/fixtures/dashboard-schema.json` from its
`openapi.json`, and `dashboard-cases.json`, a copy of `backend/tests/fixtures/dashboard_cases.json` (the shared cases of
the specification rules) with the platform's commit.

Offline twin of the platform's GET /api/v1/public/dashboard-schema (the same document but for `default: null`
annotations): the `DashboardSpec` of the frontend's copy of the OpenAPI document made standalone:
`#/components/schemas/X` becomes `#/$defs/X`, `DashboardSpec` is the root.

    python3 scripts/dashboard_schema_fixture.py <samovar-data> <commit>
    python3 scripts/dashboard_schema_fixture.py --check <samovar-data>   # the cases copy equals the platform's file
"""

import json
import sys
from pathlib import Path
from typing import Any

NAMES = ("DashboardSpec", "DashboardWidget", "DashboardFilter", "DashboardTab", "DashboardDataset", "WidgetKind")
FIXTURES = Path(__file__).resolve().parents[1] / "server" / "tests" / "fixtures"
TARGET = FIXTURES / "dashboard-schema.json"
CASES = FIXTURES / "dashboard-cases.json"
OPENAPI = Path("frontend/app/src/api/openapi.json")
PLATFORM_CASES = Path("backend/tests/fixtures/dashboard_cases.json")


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


def read(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def check(platform: Path) -> int:
    """The copy of the cases is the platform's file as it is now (the commit it was copied at is not compared)."""
    if not (platform / PLATFORM_CASES).is_file():
        print(f"{platform / PLATFORM_CASES} is missing: was the platform's file renamed or removed?")
        return 1
    copy = read(CASES)
    copy.pop("platform_commit", None)
    if copy == read(platform / PLATFORM_CASES):
        return 0
    print(f"{CASES} differs from {platform / PLATFORM_CASES}: run scripts/dashboard_schema_fixture.py")
    return 1


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--check":
        return check(Path(argv[2]))
    if len(argv) != 3:
        print(__doc__)
        return 2
    platform = Path(argv[1])
    TARGET.write_text(
        json.dumps(standalone(read(platform / OPENAPI), argv[2]), ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    cases = {"platform_commit": argv[2], **read(platform / PLATFORM_CASES)}
    CASES.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
