# When two reports disagree: separate what differs from why

> 中文版：[两张报表对不上时，先分清“差在哪”和“为什么差”](why-reports-disagree.zh.md)

At the start of the month, the GMV exported from the BI tool and the number from the warehouse ADS layer differ by a few thousand. The first instinct is to go back to the SQL: was a filter missing, was the currency not unified, did a dimension table arrive a day late? After an afternoon of digging, you may have confirmed only that “the two sides really are different”, without being able to say which orders account for the gap or how much each definition can explain.

The problem is that “what differs” and “why it differs” are two separate questions. The first is a fact: after aligning two reports by key, which rows are missing, which are added, which share a key but carry different values, and how large each amount delta is. The second is an explanation: can a candidate definition rule claim those differences, how much can it account for, and how much remains unexplained. Mix the two together and you are left guessing.

`recon-diff` separates the steps: it first computes a key-aligned diff, then attributes differences with candidate rules, and finally writes a local, auditable report.

## Differences are facts; attribution is a candidate explanation

Take the synthetic example `examples/gmv-recon` in the repository. The left side is a BI order export (11 rows); the right side is a warehouse payment table (7 rows); the key is `order_id`. After aligning by key, there are 6 differences: 4 missing rows and 2 changed rows. The report gives two numbers: total delta (right minus left) `-4830.00`, and total absolute delta `4830.00`.

Two rules then claim those 6 differences. `filter_membership` finds that the 4 missing orders all have `status = REFUNDED`, while the right side keeps only `PAID` / `SHIPPED`, accounting for `-3000.00`. `currency` finds that the 2 changed orders are CNY on the left and USD on the right; converted at the declared rate `1 USD = 7.1 CNY`, the amounts agree, with an original-currency delta of `-1830.00`. Together the two explanations cover the absolute delta `4830.00`, leaving a residual of `0.00` and an explanation ratio of 100%.

Two design choices are deliberate. First, a rule produces a candidate explanation with evidence, an amount, and a verification hint — not an automatic verdict. The report states the trigger conditions, such as the share of difference rows taken by one value or the exchange-rate assumption, so a reader can check the business definition behind it. Second, whatever cannot be explained is not forced: each difference item is counted by at most the first rule that claims it, and uncovered items remain in the residual. Across the 20 synthetic benchmarks, `case-15-random-unexplained` keeps 100% residual; no rule is allowed to misattribute random differences just to make the ratio look better. The 20 benchmark attribution checks currently hit 20/20, as the author's own regression check of the built-in rules.

The other synthetic example, `examples/orders-recon`, shows different value-column names plus a grain difference: net delta `0.00`, absolute delta `3200.00`, explained 100% by `grain`.

## Rules only claim what they can explain

There are 7 built-in rules covering the definition gaps that show up most often in report reconciliation:

- `filter_membership`: missing or added rows cluster around one value of a category column, and that value is almost absent on the other side;
- `time_window`: difference rows cluster around the same hour or day boundary, or changed rows show a consistent time offset between the two sides;
- `currency`: changed rows have different currencies on the two sides, and after converting at the configured rate the amounts match across every value column;
- `dedup_key`: the extra rows for the same key on one side are exact whole-row duplicates;
- `grain`: the same key has different row counts on the two sides (for example a summary table against a detail table), while the primary amount totals match;
- `rounding`: for changed rows, the absolute delta in every value column stays within the configured cap;
- `late_arrival`: missing or added rows have a timestamp later than the configured cutoff.

Rules are not guessing the most plausible-sounding story. `grain`, for instance, requires different row counts for the same key, extra rows that are not exact duplicates, and equal primary amount totals. `currency` requires **every** value column to match after conversion. When the conditions are not met, the rule does not claim the difference. Thresholds, exchange-rate tables, and the cutoff all live in YAML; argument precedence is “explicit CLI argument > configuration file > built-in default”, and a misspelled config field fails immediately with the field path.

## Reports should be auditable and CI-ready

A single `compare --out DIR` writes four outputs: `report.md`, `report.html`, `diff.xlsx`, and `diff-result.json`. All four come from the same report view, so the summary, deltas, attribution, and residual stay consistent. The HTML file is self-contained with inline styling, no scripts, and no external links. The Excel workbook contains overview, attribution, residual, difference detail, and changed-column worksheets. The JSON can be fed to `recon-diff explain` for re-attribution without rereading the raw reports.

CLI exit codes are straightforward: `0` when there are no differences, `1` when differences exist, and `2` for configuration or input errors. Exit code `1` works directly as a CI gate. The repository also ships a composite GitHub Action that runs reconciliation, writes a job summary, uploads the four-file artifact, and updates a pull request comment. By default, differences fail the step; with `fail_on: never` the step reports without blocking, while the `has_differences` output stays `true` — “there are differences” is never disguised as “everything is fine”. On repeated pushes to the same pull request, the Action updates the marked comment authored by `github-actions[bot]` instead of posting a new one each time.

The privacy boundary is part of the design. The core reconciliation workflow makes no network requests; all reads and writes happen locally or on the runner. The Action only sends the generated Markdown report body to the repository's pull request comment API, and it removes workflow credentials such as `GITHUB_TOKEN` from the reconciliation subprocess before starting it. Remember that reports and comments are visible to repository readers: log redaction is not an erasure guarantee, so redact real data before it enters a public repository.

## Its boundaries

`recon-diff` addresses the layer where two exported reports disagree: where the differences are and which definitions can explain them. It does not connect to databases, does not replace pre-load data quality assertions, and does not replace SQL metric definition management. Attribution is always a candidate explanation: if the config does not declare time columns, time zones, currency columns, or filter conditions, the rules can only do so much, and the residual remains visible.

For performance, the v0.1 target is 1M rows × 2 files (5 columns) in exact mode within 3 minutes. The 1M-row performance test takes about 14 seconds on the development machine; that number represents only that machine and is not a general promise. v0.2 adds read-only Parquet / DuckDB adapters and a streaming exact-key engine for large files (chunked CSV / TSV / Parquet / DuckDB reads staged in a temporary DuckDB database and merged by normalized key); streaming supports exact keys only, while fuzzy keys and XLSX remain in memory.

Every example and every one of the 20 benchmarks in the project is synthetic program-generated order data; no company data is included. The 20/20 benchmark hit rate is the author's regression check of the rules, not an external adoption report — and the repository does not yet have public external user cases. These distinctions matter: trust in a reconciliation tool comes from reproducible results and stated limits, not from presenting “the demo passes” as “every reconciliation is solved”. If you have a redacted or synthetic real-world case, the [feedback guide](../feedback.md) explains how to submit it safely.

Next time two reports disagree, do not rush to edit the SQL. Align the two exports by key first, compute the difference list and the residual, and let candidate attribution point to the definitions most worth checking. Once “what differs” becomes a reproducible report, “why it differs” has somewhere to land. To try it:

```shell
pipx install recon-diff
recon-diff compare --left examples/gmv-recon/left.csv --right examples/gmv-recon/right.csv --config examples/gmv-recon/config.yaml --out out/gmv-recon
```

See the [English FAQ](../faq.en.md) and [README.en.md](../../README.en.md) for installation, configuration, and GitHub Action details.
