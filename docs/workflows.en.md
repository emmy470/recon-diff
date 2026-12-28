# Multi-party reconciliation, baseline comparison, weekly reports, data blocks, and batch reconciliation (v0.4–v0.5)

This page documents the three periodic reconciliation subcommands added in `recon-diff` v0.4: `multi` (A/B/C cross-check), `baseline` (compare two diff results over time), and `weekly` (aggregate multiple snapshots into a weekly report), plus the v0.5 table data-block detection, same-position block comparison, and batch reconciliation (`batch`). All commands read and write local files only — no network access and no arbitrary SQL. Standard output supports `--format text | md | json`, and `--out DIR` writes the report files.

## 1. Multi-party reconciliation: `recon-diff multi`

When the same metric comes from three or more reports (for example a BI export, warehouse ADS table, and finance ledger), `multi` aligns all parties by a shared key and produces a **pairwise difference matrix** plus **per-key consistency** conclusions:

- **Agree**: the key exists in every party, and row counts and value columns match within tolerance (for duplicate keys, rows are compared as a matchable multiset, so row order does not matter).
- **Missing**: at least one party lacks the key; the missing parties and row counts are listed.
- **Conflict**: every party has the key, but values or row counts differ; the detail describes differences relative to the first party (for example `C：amount: 200 → 250（差额 +50.00）`).

### 1.1 Usage

```powershell
recon-diff multi `
  --input "A=examples/gmv-recon/left.csv" `
  --input "B=examples/gmv-recon/right.csv" `
  --input "C=exports/c.csv" `
  --key order_id `
  --value amount `
  --out out/multi
```

`--input` is repeatable (at least two) and uses `NAME=PATH` (when `NAME=` is omitted, the file stem is used); party names must be unique. Each input supports CSV / TSV / XLSX / Parquet / DuckDB tables or views:

- for DuckDB inputs, pass `--table NAME=TABLE` (including `schema.table`);
- for XLSX inputs, pass `--sheet NAME=SHEET` (sheet name or index);
- all other reading rules (encoding detection, delimiters, read-only boundary) match `compare`.

When `--value` is omitted, `multi` automatically uses **columns with the same name in every party** (excluding key columns) and puts columns that parse as numeric in every party first; the first value column is the primary amount column used for party amount totals and delta display. Key matching is always exact (use `--trim` / `--ignore-case` / `--normalize-width` for normalization), and tolerances / null policy use `--abs-tolerance` / `--rel-tolerance` / `--null-equal` / `--no-null-equal`.

### 1.2 Outputs and exit codes

- Standard output: `--format text` prints the summary, overview, pairwise matrix, and issue list (up to 10 issues by default); `md` prints Markdown; `json` prints the same payload as `multi-result.json`.
- `--out DIR` writes `multi-report.md`, `multi-report.html` (single file, inline styles, zero external references), and `multi-result.json` (`schema_version: 1`, `tool`, `tool_version`, `multi_result`).
- Exit codes: `0` = all parties agree on every key; `1` = missing keys or value conflicts exist; `2` = argument or input error.

Definition note: in the pairwise matrix, `added` means extra rows on the right and `removed` means extra rows on the left (left / right follow input order), and `total delta (right − left)` uses the same sign convention as `compare`. `multi` only performs cross-checks and amount totals; it does not run the 7 attribution rules. Use `recon-diff compare` on the key pair when attribution is needed.

## 2. Baseline comparison: `recon-diff baseline`

Compare the `diff-result.json` of an older snapshot (for example yesterday) with a newer one (today) to answer three questions: which differences are **new**, which are **resolved**, and which are **persistent**.

### 2.1 Usage

```powershell
recon-diff baseline `
  --previous out/2026-12-20/diff-result.json `
  --current  out/2026-12-21/diff-result.json `
  --out out/baseline
```

Both inputs must be `diff-result.json` files written by `recon-diff compare` / `explain`, and their definitions must be compatible: **key columns, key matching mode, and value column pairs must match**. Otherwise the command exits with code `2` and explains the mismatch instead of silently comparing different definitions.

### 2.2 Item identity and status definitions

- Difference identity uses `(kind, key, occurrence among the same kind and key)` instead of positional `item_id`, so row reordering or file reshuffling never turns a persistent difference into a false "resolved + new" pair. Duplicate difference rows for one key are numbered by occurrence.
- **New**: present only in the current snapshot. **Resolved**: present only in the previous snapshot. **Persistent**: present in both, reporting the previous delta, current delta, and delta change (`current − previous`).
- Persistent items are flagged with `amount_changed` (the primary delta differs when compared to two decimals) and `detail_changed` (description text changed); the report also counts how many persistent items changed.
- When both snapshots contain attribution results, `explained_amount` is aggregated per rule with previous / current amount, change, and `new` / `resolved` / `persistent` status. If either snapshot was produced with `--no-explain`, rule comparison is skipped with a clear note.

### 2.3 Outputs and exit codes

- Standard output: `--format text` prints the summary, overview, item changes, and rule changes (up to 10 differences by default); `md` / `json` print Markdown and the same payload as `baseline-result.json`.
- `--out DIR` writes `baseline-report.md`, `baseline-report.html`, and `baseline-result.json` (`schema_version: 1`, `baseline_result`).
- Exit codes: `0` = no new differences (persistent or resolved differences are allowed); `1` = new differences exist; `2` = argument, input, or compatibility error. This works well as a daily gate that fails only when new differences appear.

## 3. Weekly report: `recon-diff weekly`

Aggregate multiple `diff-result.json` snapshots from a week, in order, into one weekly report that answers four questions: how do differences evolve snapshot by snapshot, which items are new / resolved / persistent between adjacent snapshots, which keys recur across snapshots, and which attribution rules keep explaining differences.

### 3.1 Usage

```powershell
recon-diff weekly `
  --input "2026-12-20=out/2026-12-20/diff-result.json" `
  --input "2026-12-21=out/2026-12-21/diff-result.json" `
  --input "2026-12-22=out/2026-12-22/diff-result.json" `
  --out out/weekly
```

Or scan a directory directly:

```powershell
recon-diff weekly --dir exports/weekly --out out/weekly
```

- `--input` is repeatable (at least two `diff-result.json` snapshots) and uses `LABEL=PATH`; when `LABEL=` is omitted, a file named `diff-result.json` takes its parent directory name, otherwise the file stem is used. Labels must be unique and keep input order.
- `--dir DIR` recursively finds every `diff-result.json` under the directory in lexicographic relative-path order; the label is the relative parent directory path (a file directly under the root uses the root directory name). `--input` and `--dir` can be combined: explicit inputs are appended first in the given order, followed by the directory scan results.
- All snapshots must share the same definitions: **key columns, key matching mode, and value column pairs must match**. Otherwise the command exits with code `2` and names the incompatible labels.

### 3.2 Definitions

- **Snapshot overview**: per snapshot, the number of differences, added / removed / changed rows, net delta (right − left), absolute delta, and explained ratio (`—` when attribution was not run).
- **Adjacent-period changes**: for each pair of adjacent snapshots, reuse the stable identity `(kind, key, occurrence)` from baseline comparison to report new differences, resolved items, persistent items, persistent items whose amount or description changed, and absolute / net delta changes. Row order does not affect the result.
- **Latest new differences**: details (kind, key, delta, description) of items classified as new in the last adjacent pair.
- **Recurring keys**: difference items that appear with the same stable identity in at least two snapshots, with snapshot count, persistent periods (adjacent periods in which the item remains persistent), latest delta, cumulative absolute delta, and maximum absolute delta; sorted by snapshot count, persistent periods, and cumulative absolute delta descending.
- **Attribution rule totals**: for snapshots with attribution, aggregate explained amounts per rule (snapshot count, cumulative explained amount, and explained amount in the latest attributed snapshot). When some snapshots were not attributed, only attributed snapshots are summed and the report notes this; when none were attributed, the report states that totals are unavailable.
- The report's "adjacent-period new / resolved / persistent totals" are sums of counts across adjacent pairs; the same item can count as persistent in multiple periods, and the same applies to "persistent items changed".

### 3.3 Outputs and exit codes

- Standard output: `--format text` prints the summary, overview, snapshot overview, adjacent-period changes, latest new differences (up to 10 by default), recurring items (up to 10 by default), and attribution rule totals; `md` / `json` print Markdown and the same payload as `weekly-result.json`.
- `--out DIR` writes `weekly-report.md`, `weekly-report.html` (single file, inline styles, zero external references), and `weekly-result.json` (`schema_version: 1`, `weekly_result`). In Markdown / HTML, latest new differences and recurring items show up to the first 20 rows; the full list is in `weekly-result.json`.
- Exit codes: `0` = no adjacent period has new differences (persistent and resolved differences are allowed); `1` = at least one adjacent period has new differences; `2` = argument, input, or compatibility error. The weekly gate asks whether new differences appeared during the whole period, so it still returns `1` when an earlier adjacent period had new differences even if the last period has none.

## 4. Table data blocks and same-position multi-table comparison (v0.5)

Real-world reports do not always start at row 1, column 1: there may be title or note rows above the data, leading blank columns on the left, or several data blocks stacked vertically or placed side by side in one worksheet. Since v0.5, `compare` and `multi` automatically detect data blocks when reading XLSX / CSV / TSV, accept an explicit block selector, and `multi --by-block` can compare **same-position blocks** across parties.

### 4.1 Detection rules

CSV and TSV each contain one block. Both engines use the same reader for single-cell titles, delimiter-padded titles, empty outer columns and quoted line breaks. Both headers in the [CSV and TSV example](../examples/blocks-recon/README.md) start at `B4`.

For XLSX, detection works across multiple blocks in a sheet.

- Contiguous non-empty regions separated by whole blank rows or whole blank columns are treated as separate data blocks; a single-cell title or note region is not a data block.
- Title / note rows at the top of a block that do not span the table width are skipped, and the first row within the top 8 non-empty rows whose span is ≥ 90% of the widest row becomes the header.
- Block coordinates are 1-based absolute Excel coordinates: `anchor` is the header row + start column (for example `B4`), and metadata also records `start_row` / `start_column` / `end_row` / `end_column`, `index`, and `count`.
- Blocks with data rows are preferred; header-only blocks participate only when the entire sheet has no data rows. Empty, placeholder, and duplicate column names still raise `InputError` listing the available block anchors.

The `block` selector accepts `auto` (default, first block with data rows), `none` (disable detection, legacy row-1 header starting at A1), a positive integer index (ordered by header row then start column), or an A1 coordinate (for example `F4`, which must exactly match a block's header row and start column).

### 4.2 `compare`: choose left and right blocks separately

```powershell
recon-diff compare `
  --left examples/blocks-recon/left.xlsx `
  --right examples/blocks-recon/right.xlsx `
  --left-block F4 --right-block F4 `
  --key sku --value qty `
  --out out/blocks
```

- Use `--left-block` / `--right-block` on the command line or `left.block` / `right.block` in the config file; CLI options win. Values are the same `auto` / `none` / index / A1 coordinate.
- With the default `auto`, title rows and leading blank columns are skipped and the first data block is read; legacy files that start at A1 with a header on row 1 produce identical results.
- With `--stream` you can set `auto` or `none` independently for each CSV / TSV input. Index or coordinate selection requires the in-memory engine and returns exit code `2` with explicit `--stream`. Parquet and DuckDB inputs accept `auto` and `none` only.

### 4.3 `multi`: cross-check same-position blocks

```powershell
recon-diff multi `
  --input "BI=examples/blocks-recon/left.xlsx" `
  --input "DW=examples/blocks-recon/right.xlsx" `
  --key id `
  --by-block `
  --block-key F4=sku `
  --block-value F4=qty `
  --out out/blocks-multi
```

- `--block NAME=VALUE` selects one block for one party (`auto` / `none` / index / A1 coordinate); it cannot be combined with `--by-block`.
- `--by-block` detects every data block in every party and pairs them by the **exact same absolute header row and start column**; only same-position blocks present in all parties are compared.
- A region that contains data but has an invalid header (blank or duplicate column names) is never skipped silently: `--by-block` fails with exit code `2` and reports every offending party, worksheet, block anchor, and reason (batch tasks record an error task; the desktop app and Action surface the same message). A position genuinely absent from some parties is still reported as an unmatched block (exit code `1`); when no position is shared the command exits with code `2`. `--block` explicitly selects a valid single block without validating other blocks, so it can still reconcile on its own.
- Blocks at different positions are never paired even when their headers and columns look identical. A block that exists in only some parties is reported under "unmatched blocks" (present and missing parties), makes the overall result differ (exit code `1`), and when no position is shared by all parties the command exits with code `2` listing each party's block anchors.
- All blocks share the global `--key` / `--value` by default. When blocks have different schemas, override columns per block with `--block-key ANCHOR=COL1,COL2` and `--block-value ANCHOR=COL1,COL2` (ANCHOR must be an A1 coordinate such as `F4=sku`); other blocks keep the global columns. A missing key column in a block fails with exit code `2` naming that block anchor.
- Reports and `multi-result.json` add `mode: "by_block"`, `blocks[]` (an independent `MultiResult` per same-position block), and `unmatched_blocks[]`. Exit codes are unchanged: `0` = all agree with no unmatched blocks, `1` = missing keys / conflicts / unmatched blocks exist, `2` = argument or input error.

Definition note: same-position alignment uses absolute coordinates and does not shift blocks when one party has different leading blank rows or columns. If two exports are offset as a whole, select the intended blocks explicitly with `--left-block` / `--right-block` (or `--block` per party). See [examples/blocks-recon/README.md](../examples/blocks-recon/README.md) (Simplified Chinese) for a reproducible example and [config.md](config.md) section 3.3 for selector and metadata details.

## 5. Batch reconciliation: `recon-diff batch` (v0.5)

When a whole business line has several reconciliations to run regularly, define multiple `compare` / `multi` tasks in one YAML file and let `recon-diff batch` execute them one by one and summarize results, exit codes, and artifacts.

### 5.1 Usage

```powershell
recon-diff batch `
  --file examples/batch-recon/batch.yaml `
  --out out/batch
```

- `--file` / `-f`: path to the batch YAML file.
- `--out DIR`: optional. Writes the summary reports `batch-report.md`, `batch-report.html` (single file, inline styles, zero external references), and `batch-result.json`; each task writes its own artifacts into `DIR/<out>/` (`out` defaults to the task name): four files for `compare` tasks and three files for `multi` tasks. Without `--out`, tasks run and the summary is printed but no files are written.
- `--fail-fast`: stop after the first task with a non-zero exit code; remaining tasks are marked `skipped` and do not read files or write artifacts.
- Default behaviour: after a task returns `1` (differences) or `2` (task-level error), later tasks still run and the batch summarizes everything at the end. Task-level errors are recorded in the task's `error` field and the report's error section instead of printing a traceback.
- Overall exit code: `2` if any task has `status: error`; otherwise `1` if any task has `status: differences`; otherwise `0`. An invalid batch YAML fails with exit code `2` before any task runs.

### 5.2 YAML structure and fields

```yaml
version: 1
name: Sample batch                # optional, used in report titles
tasks:                            # at least one task, executed in order
  - name: GMV attribution         # required, unique within the batch, default output subdirectory
    command: compare              # compare (default) | multi
    config: ../gmv-recon/config.yaml
    left: ../gmv-recon/left.csv
    right: ../gmv-recon/right.csv
    key: [order_id]               # overrides config key; "a,b" is also accepted
    value: amount                 # overrides config value columns; list also accepted
    normalize: [trim]             # trim | width | case | number
    out: gmv                      # optional relative subdirectory under --out DIR
  - name: same-position blocks
    command: multi
    inputs:                       # at least two NAME=PATH entries
      - "BI=../blocks-recon/left.xlsx"
      - "DW=../blocks-recon/right.xlsx"
    key: id
    by_block: true
    block_keys:
      F4: [sku]                   # a string F4: sku is also accepted
    block_values:
      F4: [qty]
    out: blocks-multi
```

Shared fields: `name` (required, unique, no path separators), `command` (`compare` / `multi`), `out` (relative output subdirectory, no `..`, unique within the batch), `key` / `value` (comma-separated string or list of strings), `abs_tolerance`, `rel_tolerance`, `null_equal`, `normalize`.

`compare` task fields mirror the `recon-diff compare` options; task fields override the referenced `config`: `config` (optional `recon-diff.yaml`), `left` / `right` (required), `left_table` / `right_table`, `left_block` / `right_block`, `engine` (`auto` / `memory` / `stream`), `key_mode` (`exact` / `fuzzy`), `no_explain`. Without `config`, `key` is required.

`multi` task fields mirror the `recon-diff multi` options: `inputs` (required, at least two `NAME=PATH` or bare paths), `tables` (`NAME=TABLE` list), `sheets` (`NAME=SHEET` list), `blocks` (`NAME=VALUE` list), `by_block`, `block_keys` / `block_values` (mapping from block anchor to a column name or list, only with `by_block: true` and not together with `blocks`), `key` (required). `multi` tasks reject compare-only fields (`config` / `left` / `right` / `engine` / `key_mode` / `no_explain`), and `compare` tasks reject multi-only fields; mixing them fails with exit code `2` and a field path before execution.

Path resolution: relative `config` / `left` / `right` paths and `PATH` values in `inputs` are resolved against the **directory containing the batch YAML** (not the process working directory); `out` is relative to `--out DIR`. A batch directory can therefore be moved together with its configs and reports.

### 5.3 Summary reports and JSON

- Terminal (`--format text`): summary, overview, task list (index / task / command / status / exit code / summary / output directory), and error details; `md` / `json` print Markdown and the same payload as `batch-result.json`.
- Task status: `ok` (exit 0), `differences` (exit 1), `error` (exit 2), `skipped` (skipped by `--fail-fast`, `exit_code: null`).
- `batch-result.json`: `schema_version: 1`, `tool`, `tool_version`, `batch_result`; `batch_result.summary` contains `total` / `succeeded` / `differences` / `errors` / `skipped` / `has_failures` / `stopped_early` / `exit_code`, and `tasks[]` contains `index` / `name` / `command` / `status` / `exit_code` / `summary` / `error` / `out_dir` / `metrics` / `files`.
- `compare` task `metrics`: `diff_count` / `added` / `removed` / `changed` / `total_rows_left` / `total_rows_right` / `matched_rows` / `unchanged_rows` / `total_amount_delta` / `total_abs_delta` / `explained_ratio` (`null` when attribution was disabled). `multi` task metrics: `total_keys` / `agree_keys` / `missing_keys` / `conflict_keys`, plus `matched_blocks` / `unmatched_blocks` for `by_block: true`.

See [examples/batch-recon/README.md](../examples/batch-recon/README.md) (Simplified Chinese) for a reproducible four-task example mixing `compare` and `multi`.
