# Changelog

## 0.3.2 (2026-12-16)

- Charts: the pinned chart library is samovar-chart 0.2.1. Numbers on the value axes and in the tooltips are in Russian
  format, as on the platform (`1,5 тыс.` instead of `1,500`, percent with ` %`); the ChartSpec, payload and theme schemas
  are unchanged.

## 0.3.1 (2026-12-16)

- Demo mode works again: the cloud.ru bucket `samovar-demo` is gone, so the pinned snapshot is now the one of the public
  SQL demo on the site (sha256 392771c8..., 60 days, Yandex Metrika, amoCRM, a Google file and Huntflow) from
  Yandex Object Storage (`samovar-demo-2b5028.storage.yandexcloud.net`). The storage keeps it only gzipped
  (`<sha256>.duckdb.gz`): the plugin unpacks it in memory, refuses more than 32 MB unpacked and checks the sha256 of the
  unpacked bytes. The data in demo mode differs from 0.3.0 (60 instead of 120 days, two more sources).
  The expected rows of `evals/demo.json` are recomputed for snapshot 392771c8 (the SQL files are unchanged). Older plugin versions can no longer download the demo.

## 0.3.0 (2026-12-16)

- `make_chart`: new kinds `pie`, `donut`, `combo`, `funnel`, `heatmap`, `waterfall` and the fields `lines` (combo),
  `right_axis` (line, area, bar, combo) and `percent` (with `stacked`, for bar, barh, area), with the platform's rules
  (funnel, heatmap and waterfall take exactly one y; the heatmap needs `series`, the other two refuse it; they are not
  `stacked`). The pinned chart library is samovar-chart 0.2.0, now served from Yandex Object Storage (`storage.yandexcloud.net`): the cloud.ru bucket of earlier versions is gone, so `setup` of older plugin versions can no longer download the library.
- `make_dashboard`: the copies of the platform's shared cases and schema are taken from samovar-data 75439541; the
  plugin refuses `goal` outside `number` and the one-y, series and stacked rules of `funnel`, `heatmap` and
  `waterfall`, and checks their results (funnel and waterfall: one y, no series; heatmap: one y and a series).
- The `samovar-analyst` skill tells the model about the new kinds and `goal`.

## 0.2.1 (2026-12-07)

- `make_dashboard`: the plugin refuses a widget whose `span` is over the `columns` of the grid (6 when not written), as the
  platform does on write; the copy of the shared examples and of the schema has the grid (`columns`, `span`).

## 0.2.0 (2026-12-06)

- `make_dashboard`: the model hands in a dashboard in the platform's format (`DashboardSpec`); the plugin checks its
  form against the platform's JSON Schema (`GET /api/v1/public/dashboard-schema`, once per process, same host as the
  catalog), the cross rules,
  and runs every widget, filter list and dataset query through the SQL guard and the engine for the default period;
  results are matched with the widget kind and axes. Only a fully passing dashboard is written, as an import file
  `{"format": "samovar-dashboard", "version": 1, "spec": ...}` for the cabinet's "Import from file". Nothing is saved
  to the platform. The schema address comes only from the platform URL; a schema that is missing or unusable is a clear refusal. The `samovar-analyst` skill and the server instructions
  explain when and how to build a dashboard.
- Versioned (SCD2) tables without a day column, such as Google Sheets: the SQL guard asks for no day bounds on
  detail views the catalog lists without a `dt` day column (views only in the mapping still need `dt`); the `*_current` views are ordinary catalog views. The
  analyst skill and the server instructions explain versions (`_version_at`, `deleted`, the state at a moment).
- Demo mode (`SAMOVAR_DATA_MODE=demo`, plugin option "Data: platform or demo"): no key and no registration. The plugin
  downloads a public snapshot of synthetic Samovar Data (a made-up tea shop: Yandex Metrika and amoCRM, 120 days) from
  `samovar-demo.s3.cloud.ru`, checks its pinned sha256 before use, caches it in the plugin data folder, and moves its
  dates so that the latest day is yesterday in the data's timezone. Tool results carry `data_mode`; in demo mode
  `describe_data` adds a "DEMO DATA" note and the skills tell the user the data is synthetic.
- Evals over the demo snapshot (four Metrika + amoCRM questions, run when `SAMOVAR_DEMO_SNAPSHOT` points to the file).

## 0.1.0 (unreleased)

- Specification: JSON Schemas of the catalog fields the agent reads and of the MCP tools, generated from their
  sources; an example catalog (a copy of the platform's `/api/v1/catalog`).
- Local stdio MCP server `samovar-agent` (Python 3.12, uv): `describe_data`, `run_query`, `make_chart`, `export`,
  `status`; DuckDB 1.5.4 locked down (no autoinstall, file and network access limited to the tenant data,
  configuration locked); SQL guard on DuckDB's parser (one SELECT, known views only, bounded day windows on the
  detail layer with DATE literals); interactive charts as self-contained HTML; CSV, JSON and XLSX exports with the
  SQL; tool output, errors and logs redacted.
- Data access with the client's own read-only S3 key from the cabinet: the mapping of the views and the Iceberg
  tables of the bucket are read directly, without a platform call.
- Table descriptions from the platform's public catalog (Yandex Metrika and amoCRM), the same document the cabinet
  shows; no domain facts in the skills.
- `samovar-agent setup`: pinned DuckDB extensions (httpfs, avro, iceberg) and the pinned samovar-chart library, both
  verified by sha256.
- Charts come from the separate samovar-chart library (pinned published version 0.1.1, Apache ECharts inside); the
  plugin keeps no chart code and validates payloads against the library's schema. The site theme is bundled.
- Claude Code plugin: manifest, local marketplace, MCP configuration, `samovar-analyst` and `samovar-setup` skills.
- Evals: deterministic synthetic tenant (Metrika and amoCRM) and 46 questions (answers, honest refusals, guard
  rejections).
