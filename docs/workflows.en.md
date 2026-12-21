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
