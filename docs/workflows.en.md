# Multi-party reconciliation, baseline comparison, and weekly reports (v0.4)

This page documents the three periodic reconciliation subcommands added in `recon-diff` v0.4: `multi` (A/B/C cross-check), `baseline` (compare two diff results over time), and `weekly` (aggregate multiple snapshots into a weekly report). All three read and write local files only — no network access and no arbitrary SQL. Standard output supports `--format text | md | json`, and `--out DIR` writes the report files.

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
