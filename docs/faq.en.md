# Frequently Asked Questions (FAQ)

This page summarizes common questions about `recon-diff` (the current release is `0.5.0`, including read-only DuckDB / Parquet adapters, the streaming exact-key engine, multi-party / baseline / weekly workflows, table data-block detection, batch reconciliation, a custom attribution rule plugin API, and the Windows / Linux / macOS desktop GUI with standalone executables): privacy boundaries, input formats, attribution semantics, performance, CI integration, and feedback. Field names and defaults are defined in the [configuration reference](config.md) (Simplified Chinese); desktop builds are described in the [desktop guide](desktop.md) (Simplified Chinese); multi-party / baseline / weekly / data-block workflows are described in the [workflow guide](workflows.en.md); plugin development is described in the [plugin guide](plugins.en.md); GitHub Action details are in the [GitHub Action guide](github-action.md) (Simplified Chinese); for the full narrative see [Why two reports disagree](articles/why-reports-disagree.md). 中文版：[常见问题（FAQ）](faq.md).

## Is my data uploaded to the cloud? What is the privacy boundary?

The core CLI makes no network requests and depends on no HTTP client. `compare`, `explain`, and `init` only read and write the files you explicitly point them at on your machine or runner; your input reports never leave the machine.

Inside GitHub Actions, there are two layers to distinguish:

- The reconciliation child process still only performs local file I/O. Before starting it, the Action removes `GITHUB_TOKEN`, `GITHUB_ENV`, `GITHUB_OUTPUT`, `GITHUB_PATH`, `GITHUB_STEP_SUMMARY`, and GitHub Actions runtime token variables from its environment.
- The Action itself writes the generated Markdown report to the job summary, uploads the four-file bundle through `actions/upload-artifact`, and, when `comment: true`, sends the report body to the current repository's Pull Request comment API. That content is readable by repository readers and anyone with access under the repository's permissions.

Do not send unredacted production detail into comments, artifacts, or logs on a public repository. See the [feedback and redaction guide](feedback.md) (Simplified Chinese) for a redaction checklist.

## Which input formats, encodings, and Excel sheets are supported?

CSV, TSV, and Excel (`.xlsx`) are supported; since v0.2, `.parquet` files and tables or views in `.duckdb` / `.ddb` databases are supported as well.

- Every cell is read as a string without implicit numeric or date coercion; empty cells stay as `""`. Numeric XLSX cells become their shortest decimal string (for example `12.3` or `100`).
- Parquet and DuckDB tables / views use the same string conversion (`NULL` → `""`, booleans → `true` / `false`, `DECIMAL` keeps its scale, date/time values use ISO forms) and require the optional dependency `pip install "recon-diff[duckdb]"`. Name the database table / view via `left.table` / `right.table` or `--left-table` / `--right-table` (only table names or `schema.table` are accepted, never arbitrary SQL); database files are opened read-only with external access disabled.
- CSV / TSV encoding detection order: UTF-8 BOM → `utf-8-sig`; UTF-16 BOM → `utf-16`; strict UTF-8 decodable → `utf-8`; GB18030 (compatible with GBK / GB2312) decodable → `gb18030`; otherwise an error asks for an explicit `encoding`.
- Delimiter detection: `.tsv` defaults to tab and `.csv` defaults to comma; in the header line, a candidate among `,`, `\t`, `;`, and `|` with a strictly higher count overrides the default.
- Every row after the header must have the same field count as the header; extra or missing fields raise `InputError` with the row number. Empty headers, `Unnamed: N` placeholder columns, and duplicate column names also fail explicitly.
- XLSX reads the first worksheet by default; `left.sheet` / `right.sheet` accepts a sheet name or 0-based index, and a missing sheet error lists all available names. Empty worksheets, empty headers, duplicate headers, and corrupt files fail explicitly.

CSV, XLSX, Parquet, and DuckDB sources are not business-typed: whether amounts and dates match is decided by the normalization and comparison rules. The v0.2 streaming engine supports CSV / TSV / Parquet / DuckDB tables or views (exact keys only); XLSX and `fuzzy` keys still use the in-memory engine.

## How accurate is attribution? Is it an automatic verdict?

Attribution produces **candidate explanations with evidence, explained amount, and verification hints** — not an automatic verdict, and not a final ruling on business definitions.

Each difference item is counted by at most one accepted explanation, so multiple rules cannot double-count the same item. Candidates are sorted by explained amount (absolute) in descending order; ties follow the order in `explain.rules`, and `top_k` shows at most the first 10 by default. The report lists uncovered difference items and the residual explicitly. When no rule can explain a difference, the residual stays as-is; the tool does not force an explanation just to make the ratio look good.

The more complete your configuration, the more meaningful the evidence: time columns, time zones, filter descriptions, currency columns, exchange rates, base currency, cutoff time, share thresholds, and rounding caps are all declared in YAML (see the [configuration reference](config.md)). Misspelled fields fail directly with the field path. v0.1 does not expose a custom-rule plugin API, but `explain.rules` selects which built-in rules to run; for a new rule, please file a feature request with a synthetic case.

## Which attribution rules are built in? How are explanation ratio and residual calculated?

The current release ships 7 rules:

- `filter_membership`: missing or added rows are concentrated in one value of a category column (status / type / flag), and that value is almost absent on the other side;
- `time_window`: differences cluster in the same hour or around a day boundary, or changed rows show a systematic time offset; needs a declared time column and boundary minutes;
- `currency`: changed rows carry different currencies on the two sides, and after converting with configured rates to the base currency all value columns match; needs a currency column and exchange rates;
- `dedup_key`: extra rows for the same key on one side are exact whole-row duplicates;
- `grain`: the two sides have different row counts for the same key (for example a summary table vs a detail table), the extra rows are not exact duplicates, and the primary amount total matches;
- `rounding`: for all changed rows, the absolute delta in every value column is at most `rounding_cap` (default `max(0.5, 20 × abs_tolerance)`);
- `late_arrival`: missing or added rows have a time later than the configured `cutoff`; needs a time column and cutoff.

Definitions:

- **Explained amount** is the sum of absolute amounts of difference items claimed by accepted explanations; **explained net amount** is their signed sum.
- **Explanation ratio** = `explained absolute amount / total absolute delta`.
- **Total absolute delta** is the sum of absolute amounts across all difference items; it is not necessarily `abs(total amount delta)`. For example, an addition and a removal can cancel to a net delta of `0.00` while the absolute delta stays positive.
- **Residual absolute amount** = `max(total absolute delta − explained absolute amount, 0)`; **residual net amount** = `total amount delta − explained net amount`; difference items not claimed by any explanation are listed in `residual_item_ids`.

For the synthetic `examples/gmv-recon`, the net delta is `-4830.00` and the absolute delta is `4830.00`; `filter_membership` explains `3000.00` and `currency` explains `1830.00`, giving 100% explained and `0.00` residual. For `examples/orders-recon`, the net delta is `0.00` while the absolute delta is `3200.00`, explained 100% by `grain`.

## Why are two nulls different by default? How do tolerance boundaries work?

Null tokens include: empty string, `-`, `--`, `na`, `n/a`, `null`, `none`, `nan`, `nil` (after trimming, width-folding, and lowercasing).

- `comparison.null_equal` defaults to `false`: two nulls count as a difference. Set it to `true` to treat two nulls as equal. A null on one side and a value on the other is always a difference.
- `abs_tolerance` defaults to `0.01`: `|right − left| <= abs_tolerance` counts as equal, and **a delta exactly equal to the tolerance counts as equal**.
- `rel_tolerance` defaults to `0.0`, `pct_tolerance` defaults to `0.0`; the effective relative tolerance is `max(rel_tolerance, pct_tolerance / 100)`, and `|right − left| <= effective relative tolerance × max(|left|, |right|)` counts as equal.
- `decimal_places` defaults to `2`: values are rounded with `ROUND_HALF_UP` to that many places before comparison; `null` disables pre-rounding.
- Numeric parsing accepts thousands separators (`1,234.56`), full-width digits, currency prefixes, accounting parentheses `(123.45)`, and Unicode minus signs; if either side is not numeric, the values are compared as trimmed strings.

Precedence is fixed: **explicit CLI argument > configuration file > built-in default**. `--null-equal` / `--no-null-equal` explicitly overrides the configured value.

## How are duplicate keys, one-to-many grain, and different value column names handled?

- Keys can be composite columns with normalization `trim` / `width` / `case` / `number`; key columns must be non-empty and unique.
- **When the two sides have different row counts for the same key** (grain split or duplicate keys), every row under that key becomes removed / added instead of being forced into pairs; rules such as `grain` and `dedup_key` then help tell a grain difference from duplicate data.
- **When both sides have the same count greater than 1 for a key**, exactly equal value rows are paired as unchanged first, and the remaining rows are paired in order as changed. Before reconciling, it is still best to confirm that both sides share the same grain and deduplication rule.
- **When value columns have different names on each side**, declare `left.value_columns` and `right.value_columns` in YAML; they are paired by position and the first pair is the primary amount column. Both sides must be declared together with the same length. The CLI `--value` option replaces value-column declarations and applies to same-named columns on both sides.
- When neither side declares value columns, shared same-named columns are used automatically (key columns excluded).
- `fuzzy` key mode runs exact matching first, then matches remaining unmatched keys with `rapidfuzz.fuzz.ratio`; candidates with similarity `>= 90` are greedily paired by descending score. Fuzzy mode needs the optional extra: `pip install "recon-diff[fuzzy]"`. If it is missing, configuration fails with a hint showing that install command.

## How large can the files be? What about performance?

The v0.1 acceptance target is 1M rows × 2 files (5 columns) in exact mode within `<= 3 minutes`; the 1M-row exact performance test takes about 14 seconds on the development machine. That number represents only that machine and fixture, not a general performance promise; actual time depends on hardware, column count, key distribution, and rule settings.

v0.1 processes data in memory with pandas and has no fixed file-size limit: available memory, column count, and row count together determine whether it fits. v0.2 adds a streaming exact-key engine: it reads CSV / TSV / Parquet / DuckDB tables in chunks, stages rows in a temporary DuckDB database, and merges by normalized key without keeping both full tables in memory. Force it with `--stream` or `engine: stream`; `engine: auto` selects it automatically when keys are exact, both sides are streamable formats, the combined size is at least 32 MiB, and `duckdb` is importable. A 200k-row synthetic CSV slow test passes (regression check only). `fuzzy` keys and XLSX remain on the in-memory engine; for large files, drop unrelated columns, check available memory, or split the data into batches, and note that `fuzzy` computes pairwise similarities and is usually slower.

## Which Python versions and platforms are supported? How do I install it?

Python 3.11 or newer is required. Installing into an isolated environment with pipx or uv is recommended:

```shell
pipx install recon-diff
recon-diff --version
```

You can also use `uv tool install recon-diff` or `pip install recon-diff`; for fuzzy key matching install `pip install "recon-diff[fuzzy]"`, and for Parquet / DuckDB / streaming install `pip install "recon-diff[duckdb]"`. The GitHub Action installs the package with its `[fuzzy,duckdb]` extras on the runner itself (since v0.2; the `v0.1.0` tag still installs `[fuzzy]` only); the repository does not need to pre-install anything.

Repository CI runs unit tests and a packaging smoke test on Ubuntu / Windows × Python 3.11 / 3.12; the Action self-test covers Ubuntu / Windows / macOS. On Windows PowerShell the line continuation character is the backtick `` ` `` (use `\` on macOS / Linux). CSV / TSV files in GBK (GB18030) are auto-detected, or you can set `left.encoding` / `right.encoding` explicitly. Detailed guides are currently available in Simplified Chinese; English entry points are [README.en.md](../README.en.md) and this FAQ.

## What do exit codes 0 / 1 / 2 mean? How do I use them as a CI gate?

| Exit code | Meaning |
| --- | --- |
| `0` | No differences, or every difference is within tolerance |
| `1` | Differences exist (usable directly as a CI gate) |
| `2` | Configuration or input error (YAML field, argument, CSV / TSV / XLSX read, etc.) |

`recon-diff compare --left ... --right ... [--config ...] [--out DIR]` exits with `1` when differences exist, `0` when there are none, and `2` on errors. `--out DIR` writes all four outputs at once: `report.md`, `report.html`, `diff.xlsx`, and `diff-result.json`. `recon-diff explain --diff-result FILE [--config FILE]` re-runs attribution on an existing JSON without rereading the raw reports. `recon-diff init` generates a commented configuration template (`--force` overwrites).

In CI you can run the CLI directly and gate on the exit code, or use the composite GitHub Action to write the job summary, upload artifacts, and update a PR comment automatically. See the [GitHub Action guide](github-action.md) (Simplified Chinese).

## In the GitHub Action, how do `fail_on: never` and `has_differences` differ? Why is my PR comment missing?

- `fail_on: difference` (default) fails the step with exit code `1` when differences exist. `fail_on: never` only maps the difference exit code `1` to `0`; configuration or input errors with exit code `2` still fail.
- `has_differences` reports whether differences were found, regardless of `fail_on`. With `fail_on: never` you therefore still get `has_differences=true`; “has differences” is never disguised as “all clear”.
- `comment: true` only takes effect on `pull_request` events and requires `pull-requests: write` in the workflow permissions. The Action looks for a comment posted by `github-actions[bot]` that contains the `<!-- recon-diff-report -->` marker and updates it; it creates a new one only if none exists. Comments over 60,000 characters are truncated. If posting fails (including read-only tokens on fork PRs or missing permissions), the Action only prints a warning and does not change the reconciliation exit code.
- Fork PRs usually receive a read-only `GITHUB_TOKEN`; use the job summary or download the artifact instead. Do not switch to `pull_request_target` on untrusted code just to gain comment permissions.
- A job summary report over 900,000 bytes is truncated at a UTF-8 boundary with a pointer to the full file; the four-file artifact is still uploaded with `always()` (disable it with `upload_artifacts: false`).

## How do I reproduce the official examples and the 20 benchmarks? What does 20/20 mean?

From the repository root (Windows PowerShell):

```powershell
.\.venv\Scripts\recon-diff.exe compare `
  --left examples/gmv-recon/left.csv `
  --right examples/gmv-recon/right.csv `
  --config examples/gmv-recon/config.yaml `
  --out out/gmv-recon
```

`examples/gmv-recon` is synthetic data (11 rows left, 7 rows right, 7 matched, 5 identical, 6 differences: 4 removed / 2 changed). It exits with `1`, with net delta `-4830.00` and absolute delta `4830.00`, attributed to `filter_membership` (`3000.00`) and `currency` (`1830.00`), residual `0.00`. `examples/orders-recon` demonstrates value-column mapping and `grain`, with net delta `0.00` and absolute delta `3200.00`. The 20 synthetic benchmarks live in `examples/benchmarks/`, are generated by `scripts/generate_benchmarks.py`, and are recomputed in tests.

**The 20/20 attribution hit rate is the author's regression check of the built-in rules, not an external adoption report and not an accuracy promise for arbitrary real data.** Benchmark `case-15-random-unexplained` keeps 100% residual to verify that rules do not force explanations; `case-16` / `case-17` cover mixed attribution, and `case-14` / `case-19` cover no-difference cases. The repository does not yet have public external user cases; redacted or synthetic real-world cases are welcome (see the [feedback and redaction guide](feedback.md), Simplified Chinese).

## What happens if a config field is misspelled? Which wins: CLI arguments or the config file?

Every configuration level forbids unknown fields (pydantic `extra="forbid"`): misspelled fields, wrong types, or invalid values raise `ConfigError` with a message like `field path: reason`. The CLI prints it and exits with code `2`; it never silently falls back to a default.

Precedence is **explicit CLI argument > configuration file > built-in default**: `--key` replaces `key.columns`, `--value` replaces value columns (same-named on both sides), `--key-mode` overrides `key.mode`, `--stream` / `--no-stream` overrides `engine` (`stream` / `memory`), `--left-table` / `--right-table` overrides `left.table` / `right.table`, and `--trim` / `--ignore-case` / `--normalize-width` merge with `key.normalize` (configuration items first, duplicates removed). `left.file` / `right.file` are descriptive only; the actual files always come from `--left` / `--right`.

When re-running attribution with `recon-diff explain --diff-result FILE --config FILE`, non-empty `left` / `right` declarations (time column, time zone, currency column, filters) and the whole `explain` section from the config override the context stored in `diff-result.json`; `comparison` still uses the snapshot in `diff-result.json`.

## How does it relate to `metriccontract`, other diff tools, and Excel?

`metriccontract` governs SQL metric definitions; `recon-diff` locates and attributes differences between two exported reports — two independent tools on the same theme that can be used together. `recon-diff` does not connect to databases, does not replace pre-load data quality assertions (Great Expectations / Soda Core / dbt tests), and does not replace CDC or row-level diff tools; it targets the “two exported reports disagree” layer. Compared with Excel pivot tables or conditional formatting, it is reusable, versionable, CI-friendly, and produces an audit-ready four-file bundle plus machine-readable JSON.

See the comparison table in [README.en.md](../README.en.md#how-it-differs-from-alternatives).

## How do I report a bug, share a real reconciliation case, or request a new rule?

Follow the [feedback and redaction guide](feedback.md) (Simplified Chinese). The repository provides three Issue Forms: Bug report, Feature request, and Reconciliation case. Read this FAQ and search existing issues first.

Public issues, PR comments, and attachments are visible to repository readers. Before posting, remove real customer names, order IDs, phone numbers, internal table names, connection strings, tokens, cookies, and internal URLs; the best reproduction is a minimal synthetic dataset. Report security vulnerabilities privately through GitHub Security Advisory instead of posting exploit details publicly. The current version is `0.5.0`; include `recon-diff --version`, OS and Python version (for desktop builds, the Windows / Linux / macOS version), exact command or UI steps, expected result, actual result, and exit code.

```shell
recon-diff --version
```

If you would like to share a real-world case, submit it after redaction or fully synthesized, and describe the scenario, data grain, observed attribution and residual, and any missing rule or definition. Maintainers will quote a redacted case in docs or articles only with the submitter's explicit permission; author self-tests and the 20 synthetic benchmarks are not counted as external cases.
