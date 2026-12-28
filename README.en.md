<p align="right">
  <a href="https://github.com/emmy470/recon-diff/blob/main/README.md">简体中文</a> |
  <a href="https://github.com/emmy470/recon-diff/blob/main/README.en.md">English</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/emmy470/recon-diff/main/assets/logo.svg" width="112" alt="recon-diff logo">
</p>

# recon-diff · report reconciliation and diff attribution

**When two reports disagree, align them by key, explain what differs and why with 7 candidate attribution rules, and produce audit-ready reports locally.**

[![CI](https://github.com/emmy470/recon-diff/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emmy470/recon-diff/actions/workflows/ci.yml?query=branch%3Amain)
[![PyPI](https://img.shields.io/pypi/v/recon-diff.svg)](https://pypi.org/project/recon-diff/)
[![Release](https://img.shields.io/github/v/release/emmy470/recon-diff)](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![License Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-20765C.svg)](https://github.com/emmy470/recon-diff/blob/main/LICENSE)

> **Status: v0.5.1 is published on PyPI and GitHub Releases.** The core library, CLI, desktop GUI, and periodic reconciliation are available: config validation and CSV / TSV / XLSX readers (table data blocks are detected by default, skipping leading blank rows / columns and title or note rows), read-only Parquet and DuckDB table / view readers (`recon-diff[duckdb]`), key normalization with exact / fuzzy matching, tolerance-aware comparison and the diff engine, a streaming exact-key engine for large files (`engine: auto | memory | stream` or `--stream/--no-stream`; fuzzy keys and XLSX stay on the in-memory path), the attribution engine with all 7 rules plus a custom rule plugin API, the four-format report layer (terminal summary, Markdown, single-file HTML, Excel diff workbook, and `diff-result.json`), the `compare` / `explain` / `init` / `multi` / `baseline` / `weekly` / `batch` / `gui` subcommands with exit codes `0` / `1` / `2`, multi-party reconciliation (including same-position block comparison) / baseline comparison / weekly reports / batch reconciliation, a multi-mode Tkinter desktop workspace and standalone executables for Windows / Linux / macOS (no Python required, no console window on Windows), 5 standalone examples, 20 reproducible synthetic benchmarks, and a composite GitHub Action (`compare` / `multi` / `baseline` / `weekly` / `batch` + job summary + report artifacts + PR comment; see the [Roadmap](#roadmap)).
> Install with `pipx install recon-diff` ([PyPI project page](https://pypi.org/project/recon-diff/)); for Parquet / DuckDB / streaming install `pip install "recon-diff[duckdb]"` (with pipx use `pipx inject recon-diff duckdb`); desktop builds: [docs/desktop.md](docs/desktop.md); multi-party / baseline / weekly / data-block workflows: [docs/workflows.en.md](docs/workflows.en.md); plugin development: [docs/plugins.en.md](docs/plugins.en.md); release records: [GitHub Release v0.5.1](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1).
> **v0.5.1** reports invalid XLSX headers with the affected party, sheet and block coordinates. CSV and TSV use the same header rules in all engines. Run `recon-diff gui --self-test` to check the desktop workflow. Upgrade with `pipx upgrade recon-diff`. [Release notes](CHANGELOG.md)

> Two reports differ by 160k, and most of the time the system is not broken — the definitions are.
> `recon-diff` reads two CSV / Excel exports, aligns rows by key, and checks candidate explanations such as time windows, filter conditions, duplicate keys, currency, and rounding. In 30 seconds you get a report of where the 160k went and why.
> **Reconciliation goes from two days of manual work to a 30-minute conclusion.**

## Install

Requires Python 3.11 or newer. Install into an isolated environment with pipx (recommended) or uv:

```shell
pipx install recon-diff
recon-diff --version
```

Or with uv:

```shell
uv tool install recon-diff
```

You can also install into the current environment with `pip install recon-diff`; install `pip install "recon-diff[fuzzy]"` if you need fuzzy key matching; v0.2 Parquet / DuckDB reading and streaming require the extra `pip install "recon-diff[duckdb]"` (with pipx use `pipx inject recon-diff duckdb`).

From source (Windows PowerShell):

```powershell
git clone https://github.com/emmy470/recon-diff.git
cd recon-diff
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\recon-diff.exe --version
```

On macOS / Linux, replace the last two lines with `source .venv/bin/activate`, `pip install -e ".[dev]"`, and `recon-diff --version`.
Fuzzy key matching depends on `rapidfuzz`, which is included in `[dev]`; at runtime install it on demand with `pip install "recon-diff[fuzzy]"`.

### Desktop builds (Windows / Linux / macOS, no Python required)

Prefer not to install Python, or prefer a graphical workflow? Download the standalone build for your platform from [GitHub Releases](https://github.com/emmy470/recon-diff/releases) (Windows x64 `recon-diff-<version>-windows-x86_64-gui.exe`, Linux x64 `-linux-x86_64-gui.tar.gz`, macOS `-macos-arm64-gui.tar.gz` / `-macos-x86_64-gui.tar.gz`) and open it directly — the Windows build uses the GUI subsystem and **never opens a black console window**.

Run `recon-diff gui` to open the desktop workspace. Use `--left`, `--right` and `--config` to prefill paths. Click “开始对账” (Run reconciliation) to inspect the total delta, attributions and evidence for each difference, then export the four report files or open the HTML report.

**Development build (`main`, not in v0.5.1):** In two-table or multi-party mode, select a file and click “表格预览” (Preview tables). No key is required. Switch worksheets to inspect block ranges, column names, row counts, sample rows and errors. After installing from source, try the [daily report example](examples/blocks-recon/README.md) from the repository root:

```shell
recon-diff gui --left examples/blocks-recon/left.xlsx --right examples/blocks-recon/right.xlsx
```

`recon-diff gui --check-runtime` checks Tk and prints its version. `recon-diff gui --self-test` runs the same reconciliation and export checks as the standalone desktop app using built-in examples. Both checks require a display and exit automatically with code `0` on success or `2` and a diagnostic on failure. [Desktop checks](docs/desktop.md#桌面自检)

Platform requirements, SHA-256 verification, first-launch notes for Windows SmartScreen / macOS Gatekeeper, and building all three packages from source with `pip install ".[exe]"` plus `python scripts/build-desktop.py` are documented in [docs/desktop.md](docs/desktop.md) (Simplified Chinese).

## Quick start

> The commands below run as shown (Windows PowerShell uses a backtick `` ` `` for line continuation; on macOS / Linux use `\`).

```powershell
# 1) Generate a commented reconciliation config template (declare definitions in YAML)
recon-diff init --output recon-diff.yaml

# 2) Reconcile two reports: terminal summary + four output files
recon-diff compare `
  --left   examples/gmv-recon/left.csv `
  --right  examples/gmv-recon/right.csv `
  --config examples/gmv-recon/config.yaml `
  --out out/gmv-recon

# 3) Re-run attribution on an existing diff-result.json (add --config to override settings)
recon-diff explain --diff-result out/gmv-recon/diff-result.json --format md
```

Expected result for `gmv-recon`: 4 `REFUNDED` orders exist on the left and are missing on the right (`-3000.00`, attributed to `filter_membership`); 2 USD / CNY rows match after converting at `1 USD = 7.1 CNY` (raw-currency difference `-1830.00`, attributed to `currency`). Net difference `-4830.00`, residual `0.00`, exit code `1` (differences found). The second example, `orders-recon`, demonstrates different value column names and one-to-many grain attribution (`grain`); see [examples/benchmarks/README.md](examples/benchmarks/README.md) for the expectations of all 20 benchmark cases.

| Exit code | Meaning |
|---|---|
| `0` | No differences, or all differences within tolerance |
| `1` | Differences found (usable as a CI gate) |
| `2` | Configuration or input error (config file, arguments, CSV / TSV / XLSX reading, etc.) |

All three subcommands are wired to the library: `compare` reconciles and attributes (and writes the four artifacts with `--out DIR`), `explain` re-runs attribution on an existing `diff-result.json`, and `init` generates the commented config template; configuration or input errors print a Chinese message and exit with code `2`. The Python API is available too: `recon_diff.config.load_config`, `recon_diff.compare.run_compare`, `recon_diff.explain.explain_run`, `recon_diff.report.build_report`, and `recon_diff.io.writers.write_reports`.

## What it solves

| # | Before | After |
|---|---|---|
| 1 | BI GMV was 12.03M yesterday, the warehouse says 11.87M — a 160k gap that takes half a day to two days to trace | `recon-diff compare` aligns rows by key and pinpoints the added / removed / changed rows |
| 2 | Root causes are guesswork: time window, status filters, FX rates, duplicate keys, grain, rounding, late-arriving data | 7 candidate attribution rules ranked by explained amount, each with amount contribution, evidence rows, confidence, and a verification hint; whatever cannot be explained is listed explicitly instead of forced |
| 3 | Conclusions live in chat logs and personal spreadsheets — not reusable, not versioned | Terminal summary + Markdown report + Excel diff workbook (highlighted diff rows + attribution sheet) + single-file HTML (zero external dependencies): one result, four outputs |

## Core commands

| Command | Purpose | Key options |
|---|---|---|
| `recon-diff compare` | Read both reports, align by key, diff and attribute | `--left` `--right` `--config` `--key` `--value` `--left-table` `--right-table` `--left-block` `--right-block` `--stream/--no-stream` `--abs-tolerance` `--rel-tolerance` `--null-equal` `--key-mode exact\|fuzzy` `--trim` `--ignore-case` `--normalize-width` `--format text\|md\|json` `--out DIR` `--no-explain` |
| `recon-diff explain` | Re-run attribution on an existing `diff-result.json` with a different config | `--diff-result FILE` `--config FILE` `--format text\|md\|json` `--out DIR` |
| `recon-diff init` | Generate a `recon-diff.yaml` config template | `--output FILE` (default `recon-diff.yaml`) `--force` |
| `recon-diff multi` | Cross-check A/B/C (or more) reports by key: pairwise difference matrix and per-key consistency issues | `--input NAME=PATH` (repeatable) `--key` `--value` `--table NAME=TABLE` `--sheet NAME=SHEET` `--block NAME=VALUE` `--by-block` `--block-key ANCHOR=COLS` `--block-value ANCHOR=COLS` `--abs-tolerance` `--rel-tolerance` `--null-equal` `--trim` `--ignore-case` `--normalize-width` `--format text\|md\|json` `--out DIR` |
| `recon-diff baseline` | Compare previous / current `diff-result.json` files: new, resolved, and persistent differences plus rule contribution changes | `--previous FILE` `--current FILE` `--format text\|md\|json` `--out DIR` |
| `recon-diff weekly` | Aggregate multiple `diff-result.json` snapshots into a weekly report: per-snapshot overview, adjacent-period changes, latest new items, recurring items, and rule totals | `--input LABEL=PATH` (repeatable) `--dir DIR` `--format text\|md\|json` `--out DIR` |
| `recon-diff batch` | Run multiple `compare` / `multi` tasks from one YAML file and summarize results, exit codes, and artifacts | `--file FILE` (`-f`) `--out DIR` `--fail-fast` `--format text\|md\|json` |
| `recon-diff gui` | Open the desktop window (Tkinter single-window workspace) | `--left` `--right` `--config` `--check-runtime` `--self-test` |

`--format` only affects standard output (`text` terminal summary, `md` Markdown, `json` the complete `diff-result.json`-shaped payload), while `--out DIR` always writes the four files. `--null-equal` / `--no-null-equal` keep the config or default when omitted and override it when passed explicitly.

`compare` supports `--stream` / `--no-stream` to override `engine` and `--left-table` / `--right-table` to select a table or view in `.duckdb` / `.ddb`. With `engine: auto`, streaming starts when both inputs support streaming, both block selectors are `auto`, keys are exact, the files total at least 32 MiB, and `duckdb` is installed. Fuzzy keys and XLSX use the in-memory engine.

All three engine settings use the same CSV / TSV header detection and field checks. They recognize headers such as `B4` below a single-cell title even when the exporter pads the title with delimiters. They preserve quoted line breaks and check that leading and trailing columns are empty before discarding them. Try the [CSV and TSV example](examples/blocks-recon/README.md).

v0.4 adds `multi`, `baseline`, and `weekly`: `multi` accepts two or more reports via `--input NAME=PATH` and produces a pairwise difference matrix plus an "agree / missing / conflict" issue list; `baseline` compares two `diff-result.json` snapshots via `--previous` / `--current` using stable item identities and reports new / resolved / persistent differences plus rule contribution changes (exit 0 = no new differences, 1 = new differences); `weekly` aggregates two or more `diff-result.json` snapshots via repeatable `--input LABEL=PATH` or `--dir DIR`, reporting adjacent-period new / resolved / persistent changes, latest new items, recurring keys, and attribution rule totals (exit 0 = no new differences during the period, 1 = new differences appeared during the period). `--out DIR` writes `multi-report.*` / `multi-result.json`, `baseline-report.*` / `baseline-result.json`, or `weekly-report.*` / `weekly-result.json`. See [docs/workflows.en.md](docs/workflows.en.md) for usage, definitions, and exit codes.

v0.5 adds smart table data-block detection: XLSX / CSV / TSV inputs automatically skip leading blank rows / columns and title or note rows, locate the first data block, and record its absolute coordinates (for example `B4`). `compare` selects blocks with `--left-block` / `--right-block` (or `left.block` / `right.block`): `auto` / `none` / an index / an A1 coordinate. `multi --by-block` aligns blocks across parties by identical coordinates, `--block-key F4=sku` / `--block-value F4=qty` override columns per block, and unmatched blocks are reported separately. See [examples/blocks-recon](examples/blocks-recon/README.md) (Simplified Chinese). v0.5.1 fixes missed comparisons in same-position reconciliation: a region that contains data but has an invalid header (blank or duplicate column names) now fails with exit code `2`, naming the party, worksheet, and block coordinates.

v0.5.0 introduced `recon-diff batch`: one YAML file defines multiple `compare` / `multi` tasks, runs them in order, writes `batch-report.md` / `batch-report.html` / `batch-result.json`, continues after failures by default, and skips remaining tasks with `--fail-fast`. It also adds a custom attribution rule plugin API: third-party packages expose rules through the `recon_diff.rules` entry point, users opt in explicitly with `explain.plugins` and select them in `explain.rules`, and plugins share ranking, claim de-duplication, `top_k`, explained ratio and residual semantics with built-in rules; no third-party plugin is loaded by default. See [docs/plugins.en.md](docs/plugins.en.md) for the protocol, example and development steps. v0.5.0 also extended the GitHub Action and desktop app: the Action supports `multi` / `baseline` / `weekly` / `batch` via `command` and exposes data-block inputs (`left_block` / `right_block` / `blocks` / `by_block` / `block_key` / `block_value`); the desktop app adds a mode selector (compare / multi / baseline / weekly), compare block selectors, same-position multi-party reconciliation, a report-text tab, and three-file exports per mode, with `--self-test` covering these flows. See [docs/github-action.md](docs/github-action.md) and [docs/desktop.md](docs/desktop.md).

## Attribution rules

The seven rules only claim differences they can explain. Candidates are ranked by explained amount in descending order; each diff item is counted by the first rule that claims it, and overlaps are recorded in `rule_notes` without double counting.

| Rule | How it decides | Claims | Status |
|---|---|---|---|
| `filter_membership` | Diff rows concentrate on one value of a low-cardinality categorical column (share ≥ `min_share`) that barely appears on the other side (≤ 2%) | removed / added | Implemented (D6) |
| `time_window` | Removed / added rows concentrate in one hour, or fall within ±`boundary_minutes` of the 00:00 day boundary; or changed rows share a uniform non-zero time shift | removed / added / changed | Implemented (D6) |
| `currency` | Changed rows have different currencies on each side, and all value columns match after converting to `base_currency` with `exchange_rates` | changed | Implemented (D7) |
| `dedup_key` | One side has more rows for the same key, and the extra rows are exact duplicates | removed / added | Implemented (D7) |
| `grain` | Both sides have rows for the same key but different row counts (e.g. one row vs many) with no exact duplicates, and the main amount totals match | removed / added | Implemented (D7) |
| `rounding` | Every value column of each changed row differs by at most `rounding_cap` (default `max(0.5, 20 × abs_tolerance)`) | changed | Implemented (D7) |
| `late_arrival` | Removed / added row timestamps are later than the configured `cutoff` | removed / added | Implemented (D7) |

Definitions:

- **Explained amount** `explained_amount`: sum of absolute main-amount deltas of the items claimed by accepted attributions; `explained_net_amount` is the corresponding signed sum.
- **Explained ratio / confidence** `explained_ratio`: `explained_amount / total_abs_delta`, clamped to `[0, 1]`.
- **Residual** `residual_abs` / `residual_net` / `residual_item_ids`: whatever no rule claimed is listed explicitly, never forced into an explanation.
- Attribution means "candidate explanation + evidence + verification hint", not an automatic verdict. Declaring time columns, time zones, currency columns, filters, and a cutoff in the config improves accuracy.

## Configuration example

`recon-diff.yaml` (same shape as the template generated by `recon-diff init`; see [docs/config.md](docs/config.md) for every field, default, and constraint — currently in Simplified Chinese):

```yaml
version: 1
engine: auto

left:
  name: "BI 导出"
  file: bi_export.csv
  time_column: created_at
  timezone: Asia/Shanghai
  filters:
    - "status in ('PAID','SHIPPED','REFUNDED')"
  currency_column: currency
  value_columns: [amount]

right:
  name: "数仓 ADS"
  file: ads_export.xlsx
  sheet: ads_gmv
  time_column: pay_time
  timezone: Asia/Shanghai
  filters:
    - "status in ('PAID','SHIPPED')"
  currency_column: currency
  value_columns: [pay_amount]

key:
  columns: [order_id]
  mode: exact
  normalize: [trim, width, case]

comparison:
  abs_tolerance: 0.01
  rel_tolerance: 0.0
  pct_tolerance: 0.0
  null_equal: false
  decimal_places: 2

explain:
  rules: [time_window, filter_membership, currency, dedup_key, grain, rounding, late_arrival]
  top_k: 10
  cutoff: "2026-11-01 23:59:00"
  base_currency: CNY
  exchange_rates:
    USD: 7.1
    EUR: 7.8
  min_share: 0.6
  rounding_cap: 0.5
  boundary_minutes: 15
```

A minimal config only needs the key:

```yaml
version: 1
key:
  columns: [order_id]
```

Unknown fields are rejected at every level: a misspelled field name fails with the offending field path instead of silently falling back to a default. Precedence is **explicit CLI options > config file > built-in defaults**.

## Outputs and reports

`compare --out DIR` and `explain --out DIR` write four artifacts (via `recon_diff.io.writers.write_reports(out_dir, view)`; one `ReportView` rendered four ways):

| File | Content |
|---|---|
| `report.md` | Markdown report: summary, diff list, attribution, residual, verification hints |
| `report.html` | Single-file HTML with inline styles and zero external dependencies — ready to share or archive |
| `diff.xlsx` | Excel diff workbook: highlighted diff rows + attribution sheet |
| `diff-result.json` | Machine-readable diff and attribution result; also the input to `recon-diff explain` |

All four artifacts share one `ReportView`, so the summary, metrics, attribution entries and amounts, residual, and diff list are identical across formats: HTML is a single file with inline styles, no scripts, and zero external references; the Excel workbook contains "概览", "归因", "残差", "差异明细" (colour-coded by added / removed / changed) and "变更列" sheets, and guards text starting with `=` against formula injection. The top-level fields of `diff-result.json` are `schema_version` (currently `1`), `tool`, `tool_version`, `diff_result`, `explain_context`, and `attribution` (`null` when attribution was not run); `recon-diff explain` reads it to re-run attribution without re-reading the source tables.

## Examples

- [examples/gmv-recon](examples/gmv-recon/README.md): GMV reconciliation demonstrating mixed `filter_membership` (refund rows filtered out) and `currency` (USD / CNY conversion) attribution; 4 removed rows, 2 changed rows, net difference `-4830.00`, residual `0.00`.
- [examples/orders-recon](examples/orders-recon/README.md): order summary versus line-item detail, demonstrating different value column names (`order_amount` vs `line_amount`) and one-to-many `grain` attribution; net difference `0.00`, absolute difference `3200.00`.
- [examples/blocks-recon](examples/blocks-recon/README.md): non-A1 table blocks (title row, leading blank columns, two blocks side by side) demonstrating automatic detection, `--left-block` / `--right-block` coordinate selection, and `multi --by-block` same-position comparison.
- [examples/batch-recon](examples/batch-recon/README.md): batch reconciliation example chaining four `compare` / `multi` tasks (identical benchmark, attributed differences, and same-position block comparison).
- All examples use fully synthetic virtual orders with no real company data; run the `recon-diff` command in each README to reproduce the reports.

## Synthetic benchmarks

[examples/benchmarks](examples/benchmarks/README.md) contains 20 programmatically generated reconciliation cases (`case-01` to `case-20`, all virtual orders, no real company data). They cover all 7 attribution rules, mixed attributions, identical inputs, unexplained differences (false-positive guard), and fuzzy key matching. Each case ships `left.csv`, `right.csv`, `config.yaml`, and a `case.yaml` with the known root cause; everything can be regenerated deterministically:

```powershell
.\.venv\Scripts\python.exe scripts\generate_benchmarks.py
```

Current progress: all 20 benchmark attribution checks pass (20/20) and all 7 rules are exercised by at least one case. The mixed cases `case-16` / `case-17` match the priority declared in `case.yaml`, `case-14` / `case-19` have no differences, and `case-15` stays clean with no false positives (100% residual). All 20 cases are also exercised end-to-end through CLI `compare --out`, with exit codes, deltas, and attributions matching `case.yaml`.

## CI integration

The repository ships a composite GitHub Action (see [docs/github-action.md](docs/github-action.md), Simplified Chinese, for the full input/output reference, permissions, and security boundary):

```yaml
permissions:
  contents: read
  pull-requests: write   # only needed when comment: true

steps:
  - uses: actions/checkout@v4
  - id: recon
    uses: emmy470/recon-diff@v0.5.1
    with:
      left: exports/bi_orders.csv
      right: exports/ads_orders.csv
      config: recon-diff.yaml
      comment: true
      fail_on: difference
```

- The Action runs `recon-diff compare`, writes the four-file report bundle, appends the Markdown report to the job summary, uploads an artifact by default, and creates or updates one same-repository pull-request comment marked with `<!-- recon-diff-report -->`; with `fail_on: never`, differences do not fail the step while the `has_differences` output stays `true`.
- You can also run the CLI directly in CI: `recon-diff compare --left left.csv --right right.csv --config recon-diff.yaml --out out`; differences exit with code `1`, so the command works as a gate directly.
- This repository's CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)): `lint` (`ruff check` / `ruff format --check` / `mypy src`), `test` (Ubuntu / Windows × Python 3.11 / 3.12, unit tests + coverage ≥ 85%, slow performance test, CLI smoke), and `package` (build sdist / wheel, install into a clean venv, verify `recon-diff --version` / `--help`); the Action self-test ([.github/workflows/action-self-test.yml](.github/workflows/action-self-test.yml)) covers Ubuntu / Windows / macOS smoke runs, both expected-difference modes, and pull-request comments.

## Who uses it

- **Dogfooding**: the author uses `recon-diff` to reconcile BI exports against warehouse ADS results. Everything under `examples/` is synthetic; no real company data is included.
- There are no public external user cases yet; the author's self-tests and the 20 synthetic benchmarks are regression checks, not external adoption. See the [English FAQ](docs/faq.en.md) and [FAQ (Chinese)](docs/faq.md).
- Share your own reconciliation case (read the [feedback and redaction guide](docs/feedback.md) first; use synthetic or redacted data): [Issues](https://github.com/emmy470/recon-diff/issues).

## How it differs from alternatives

| Approach | Strength | What it does not solve |
|---|---|---|
| Row-level diff tools such as `rowdelta` / `rowdiff` | Finds which rows differ | Does not explain why, gives no amount attribution and no audit report |
| Great Expectations / Soda Core / dbt tests | Pre-load data quality assertions and contracts | Requires connecting to data sources for upfront checks; does not explain why two exports disagree |
| Debezium / CDC tools | Real-time change capture | Pipeline-layer tools, not report-level reconciliation |
| Excel pivot tables / conditional formatting | No learning curve | Manual, not reusable, not versionable, breaks on large data |

`recon-diff` focuses on **post-hoc reconciliation and automatic attribution**: given two exported reports, it returns the diff list, candidate root causes, amount contribution, and an audit-ready report.

## FAQ

**Is my data uploaded to the cloud?** No. The core workflow makes zero network requests; all reads and writes happen locally.

**How large can the files be?** v0.1 target: 1M rows × 2 files (5 columns) in exact mode in ≤ 3 minutes; the exact-mode 1M-row performance test takes about 14 seconds on the development machine (for reference only). v0.2 adds a streaming exact-key engine: it reads CSV / TSV / Parquet / DuckDB tables in chunks, stages rows in a temporary DuckDB database, and merges by normalized key without keeping both full tables in memory. Force it with `--stream` or `engine: stream`; `auto` selects it when keys are exact, both sides are streamable formats, combined size is at least 32 MiB, and `duckdb` is importable. A 200k-row synthetic CSV slow test passes (regression check only, not a general performance promise); fuzzy keys and XLSX remain on the in-memory engine.

**Which formats are supported?** CSV, TSV, and Excel (`.xlsx`, single or multiple sheets); since v0.2, `.parquet` files and tables or views in `.duckdb` / `.ddb` databases are supported too (requires `pip install "recon-diff[duckdb]"`; name the database table via `left.table` / `right.table` or `--left-table` / `--right-table`). CSV / TSV encoding is auto-detected among UTF-8, UTF-8 BOM, UTF-16, and GB18030.

**How accurate is attribution?** Attribution is a candidate explanation with evidence and hints, not an automatic verdict. Unexplained parts are listed explicitly, and declaring definitions in the config improves accuracy.

**Why are two nulls not equal by default?** The default is `null_equal: false` (two nulls count as a difference). Use `--null-equal` or `comparison.null_equal: true` to change it. A null on one side and a value on the other is always a difference.

**How does it relate to `metriccontract`?** `metriccontract` governs SQL metric definitions; `recon-diff` explains differences between exported results — two independent tools on the same theme.

**What if a difference is not attributed?** The report keeps the residual and uncovered difference items instead of forcing an explanation. Check whether the config declares time columns, time zone, filters, currency columns, exchange rates, and cutoff first. v0.1 has no custom-rule plugin API; if the gap remains, submit a minimal synthetic fixture or rule request via the [feedback and redaction guide](docs/feedback.md).

**In CI, how do `fail_on: never` and `has_differences` differ?** `fail_on: never` only maps the difference exit code `1` to `0`; configuration or input errors with code `2` still fail the step, and `has_differences` stays `true` — differences are never disguised as all clear.

Full FAQ (privacy boundary, formats and encodings, the 7 rules, explanation ratio and residual, performance, exit codes, and feedback): [docs/faq.en.md](docs/faq.en.md) ｜ 中文：[docs/faq.md](docs/faq.md)

## Roadmap

**v0.1.0 (released)**

- [x] Config validation (strict pydantic models) and CSV / TSV / XLSX readers (D2)
- [x] Key normalization (`trim` / `width` / `case` / `number`) and composite keys (D3)
- [x] Key matching: exact grouping + fuzzy pairing (rapidfuzz similarity ≥ 90, D4)
- [x] Tolerance-aware comparison, diff engine (added / removed / changed), and 20 synthetic benchmarks (D5)
- [x] Attribution engine with the `filter_membership` and `time_window` rules (D6)
- [x] Remaining 5 attribution rules (`currency`, `dedup_key`, `grain`, `rounding`, `late_arrival`) and 20/20 benchmark attribution hits (D7)
- [x] Four report formats: `report.md`, `report.html`, `diff.xlsx`, `diff-result.json` (D8)
- [x] CLI `compare` / `explain` / `init` wiring and exit codes 0 / 1 / 2 (D9)
- [x] Standalone examples (2), end-to-end tests, and final README pass (D10)
- [x] Composite GitHub Action, cross-platform self-test workflow, and Chinese long-form article (D11)
- [x] PyPI publishing and the v0.1.0 GitHub Release (D12)

**v0.1.x post-release operations**: bilingual FAQ, English long-form article, Issue Forms, and feedback workflow (D13–D14; documentation and template updates, with the 0.1.0 package unchanged).

**v0.2.0 (released)**

- [x] Read-only DuckDB adapters: Parquet and `.duckdb` / `.ddb` tables or views (`recon-diff[duckdb]`; read-only, external access disabled, no arbitrary SQL, D15)
- [x] Streaming exact-key engine for large files: chunked CSV / TSV / Parquet / DuckDB reads, sorting and merging through a temporary DuckDB database, plus `engine` config and `--stream/--no-stream` (fuzzy keys and XLSX stay in memory, D16)
- [x] Version `0.2.0`, tag `v0.2.0`, PyPI, and GitHub Release

**v0.3.0 (released)**

- [x] Desktop visual interface: a Tkinter single-window workspace (six dashboard cards with a composition bar, attribution conclusions, searchable / filterable diff list, detail panel with evidence JSON, background reconciliation, four-file export and open HTML report; D17–D18)
- [x] Standalone executables for three platforms: Windows GUI / console twin executables (GUI subsystem, no console window), Linux x64, macOS arm64 / x86_64 `.app`, with brand icons, SHA-256 manifests, and a release-attachment workflow (D19)
- [x] Version `0.3.0`, tag `v0.3.0`, PyPI, and GitHub Release, with all three desktop builds and `SHA256SUMS.txt` attached (D20)

**v0.4.0 (released)**

- [x] D21 Multi-party reconciliation: `recon-diff multi` cross-checks A/B/C and more, with a pairwise difference matrix and per-key consistency issues (`multi-report.md` / `multi-report.html` / `multi-result.json`)
- [x] D22 Baseline comparison: `recon-diff baseline` compares previous / current `diff-result.json` and reports new / resolved / persistent differences plus rule contribution changes (`baseline-report.md` / `baseline-report.html` / `baseline-result.json`)
- [x] D23 Automated weekly reports: `recon-diff weekly` aggregates multiple `diff-result.json` snapshots into a per-snapshot overview, adjacent-period new / resolved / persistent changes, latest new items, recurring keys, and attribution rule totals (`weekly-report.md` / `weekly-report.html` / `weekly-result.json`)
- [x] Version `0.4.0`, tag `v0.4.0`, PyPI, and GitHub Release, with all three desktop builds and `SHA256SUMS.txt` attached (D24)

**v0.5.0 (released)**

- [x] D25 Smart table data-block detection and same-position multi-table comparison: skip title rows and leading blank rows / columns, record absolute block coordinates; `compare --left-block/--right-block`, config `left.block/right.block`, `multi --block/--by-block/--block-key/--block-value`, and unmatched-block reporting
- [x] D26 Batch reconciliation `recon-diff batch`: YAML-defined `compare` / `multi` tasks, continue and summarize failures by default, `--fail-fast` skips the rest, writes `batch-report.md` / `batch-report.html` / `batch-result.json`
- [x] D27 Custom attribution rule plugin API: public `RuleFn` protocol and `recon_diff.rules` entry point; explicit opt-in via `explain.plugins` and selection via `explain.rules`; shared ranking / claiming / `top_k` / ratio / residual semantics; example `examples/plugin-rule` and `docs/plugins.md` / `docs/plugins.en.md`
- [x] D28 Multi-mode desktop app and GitHub Action: Action `command` supports `multi` / `baseline` / `weekly` / `batch` plus data-block inputs; desktop app adds mode switching, block selectors, same-position multi-party reconciliation, baseline / weekly flows, and three-file exports, with `--self-test` covering the new flows
- [x] Version `0.5.0`, tag `v0.5.0`, PyPI, and GitHub Release, with all three desktop builds and `SHA256SUMS.txt` attached (D29)

**v0.5.1 (released)**

- [x] D30 Report invalid XLSX headers with the party, sheet, block coordinates and reason in `multi --by-block`.
- [x] D31 Use the same CSV / TSV record and header rules in memory, streaming and automatic modes.
- [x] D32 Run the desktop checks from `recon-diff gui --self-test`.
- [x] D33 Publish `v0.5.1` to PyPI and GitHub Releases.

**v0.6.0 (in development)**

- [x] D34 [Desktop preview](docs/desktop.md#表格预览): switch worksheets and inspect blocks and errors using the reconciliation readers.
- [ ] D35 Select blocks, keys and value columns and check alignment before running.
- [ ] D36 Run batch jobs and inspect per-task reports on the desktop.
- [ ] D37 Verify compatibility and all three platforms, then publish `v0.6.0`.

## License, contribution, and docs

- License: [Apache-2.0](LICENSE)
- Contributing guide: [CONTRIBUTING.md](CONTRIBUTING.md)
- Full FAQ: [docs/faq.en.md](docs/faq.en.md) ｜ FAQ (Chinese): [docs/faq.md](docs/faq.md)
- Feedback and redaction guide: [docs/feedback.md](docs/feedback.md) (Simplified Chinese)
- Post-release operations handbook (maintainers): [docs/operations.md](docs/operations.md) (Simplified Chinese)
- Configuration reference: [docs/config.md](docs/config.md) (Simplified Chinese)
- Desktop guide (Windows / Linux / macOS standalone builds): [docs/desktop.md](docs/desktop.md) (Simplified Chinese)
- Workflow guide (multi-party / baseline / weekly / data blocks): [docs/workflows.en.md](docs/workflows.en.md) (English; [Chinese](docs/workflows.md))
- Plugin development (custom attribution rules): [docs/plugins.en.md](docs/plugins.en.md) (English; [Chinese](docs/plugins.md))
- Example 1 (GMV / filter + currency): [examples/gmv-recon/README.md](examples/gmv-recon/README.md) (Simplified Chinese)
- Example 2 (orders / column mapping + grain): [examples/orders-recon/README.md](examples/orders-recon/README.md) (Simplified Chinese)
- Example 3 (table blocks / same-position multi-block): [examples/blocks-recon/README.md](examples/blocks-recon/README.md) (Simplified Chinese)
- Example 4 (batch reconciliation): [examples/batch-recon/README.md](examples/batch-recon/README.md) (Simplified Chinese)
- Example 5 (custom attribution rule plugin): [examples/plugin-rule/README.md](examples/plugin-rule/README.md) (Simplified Chinese)
- Synthetic benchmarks: [examples/benchmarks/README.md](examples/benchmarks/README.md) (Simplified Chinese)
- PyPI: [pypi.org/project/recon-diff](https://pypi.org/project/recon-diff/)
- GitHub Release: [v0.5.1](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1) (earlier: [v0.5.0](https://github.com/emmy470/recon-diff/releases/tag/v0.5.0), [v0.4.0](https://github.com/emmy470/recon-diff/releases/tag/v0.4.0), [v0.3.0](https://github.com/emmy470/recon-diff/releases/tag/v0.3.0), [v0.2.0](https://github.com/emmy470/recon-diff/releases/tag/v0.2.0), [v0.1.0](https://github.com/emmy470/recon-diff/releases/tag/v0.1.0))
- Changelog: [CHANGELOG.md](CHANGELOG.md)
- GitHub Action guide: [docs/github-action.md](docs/github-action.md) (Simplified Chinese)
- English long-form article (why two reports disagree): [docs/articles/why-reports-disagree.md](docs/articles/why-reports-disagree.md)
- Chinese long-form article (why two reports disagree): [docs/articles/why-reports-disagree.zh.md](docs/articles/why-reports-disagree.zh.md) (Simplified Chinese)
- Chinese README: [README.md](README.md)

Configuration, GitHub Action, feedback, and operations guides are currently available in Simplified Chinese; the FAQ and long-form article are available in both languages.

### Author and acknowledgements

- **Author**: GitHub: https://github.com/emmy470 | Gitee: https://gitee.com/KingSleyF
- Thanks to the authors of the open-source dependencies `pydantic`, `pandas`, `openpyxl`, `typer`, `rich`, `rapidfuzz`, and `duckdb`, and to everyone who files issues or suggestions.
