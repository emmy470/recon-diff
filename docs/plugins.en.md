# Developing custom attribution rule plugins

Since v0.5.0, `recon-diff` lets third-party packages plug attribution rules in through Python entry points. Plugins share the same candidate model, ranking, claim de-duplication, `top_k`, explained ratio and residual semantics as the seven built-in rules. **No third-party rule is discovered or loaded by default**; a plugin is loaded only when it is named explicitly in the configuration.

## 1. Protocol and entry point

- Entry point group: `recon_diff.rules` (constant `recon_diff.rules.RULE_ENTRY_POINT_GROUP`).
- Entry point name: the rule name, which must differ from every built-in rule name.
- Entry point value: `module.path:callable`, for example `my_package.rules:sign_flip_rule`.
- The callable must satisfy the `recon_diff.rules.RuleFn` protocol:

```python
from recon_diff.models import DiffItem, ExplainContext, Explanation


def my_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    ...
```

Declare it in the plugin package's `pyproject.toml`:

```toml
[project.entry-points."recon_diff.rules"]
sign_flip = "recon_diff_example_rule:sign_flip_rule"
```

## 2. Explicit opt-in

Users list both `explain.plugins` and `explain.rules` in `recon-diff.yaml` (or in the `--config` passed to `compare` / `explain`):

```yaml
version: 1

explain:
  plugins: [sign_flip]   # plugin names allowed to load (installed entry point names)
  rules: [sign_flip]     # rules actually executed, in order; built-in rules may be mixed in
```

Validation rules:

- `plugins` entries cannot be blank, contain whitespace, repeat, or collide with a built-in rule name;
- `rules` may reference built-in rules or plugins enabled in `plugins`; referencing a plugin that is not enabled fails with `explain.rules: 未知归因规则: ...（...；已启用插件: ...）`;
- a plugin listed in `plugins` but not in `rules` is loaded but not executed (`rules` defines the executed set and order);
- when `plugins` is absent, `recon-diff` never runs entry point discovery and installed plugins have no effect.

## 3. Minimal example

The repository ships a complete installable example at [examples/plugin-rule](../examples/plugin-rule/README.md): `sign_flip` claims a changed row when both non-zero amounts are exact opposites within tolerance (one side records direction, the other records absolute value).

Core of the rule implementation:

```python
from recon_diff.rules import EVIDENCE_LIMIT, amounts_close, make_explanation


def sign_flip_rule(items, context):
    # ...collect matched changed items into covered...
    return [
        make_explanation(
            rule="sign_flip",
            title="正负号录反",
            covered=covered,
            all_items=items,
            evidence=evidence[:EVIDENCE_LIMIT],
            suggestion="Check the sign convention on both sides.",
        )
    ]
```

`make_explanation` derives `explained_amount` (sum of absolute primary-value deltas), `net_amount` (signed sum), `explained_ratio` (share of total absolute delta), `confidence`, `item_count` and `item_ids` with the same semantics as built-in rules.

Run the example after installing the example plugin package:

```powershell
pip install -e examples/plugin-rule
recon-diff compare `
  --config examples/plugin-rule/config.yaml `
  --left examples/plugin-rule/left.csv `
  --right examples/plugin-rule/right.csv
```

Expected: exit code `1`; one changed row (`A100`, delta `-200.00`); attribution `sign_flip` (sign flip), explained amount `200.00`, explained ratio `100.00%`, residual `0.00`.

## 4. Engine semantics shared with built-in rules

Explanations returned by plugins enter the same pipeline as built-in candidates:

1. **Ranking**: all candidates are sorted by `explained_amount` descending; ties follow the rule order in `explain.rules`, then the title.
2. **Claim de-duplication**: each diff item is counted once, by the first accepted rule. Partially overlapping candidates are restricted to the remaining items and re-scored; fully overlapping candidates are dropped and recorded in `rule_notes`.
3. **`top_k`**: when more than `top_k` explanations are accepted, only the first `top_k` are kept and a `top_k` note is added to `rule_notes`.
4. **Ratio and residual**: `explained_amount / total_abs_delta`, `residual_amount` and `residual_item_ids` are always computed by the engine, never by the plugin.

A plugin must return `list[Explanation]`. Any other return type, non-`Explanation` elements, or an exception raised during execution becomes a `RulePluginError`; the CLI prints a Chinese error message and exits with code `2` (no traceback).

## 5. Context and public API

`context: ExplainContext` exposes `left_name` / `right_name`, `key_columns`, `value_pairs`, time / timezone / currency columns, filters, `abs_tolerance` / `rel_tolerance` / `decimal_places`, `settings`, both side profiles (`left_profile` / `right_profile`) and column lists (`left_columns` / `right_columns`). Convenience properties: `primary_left_value` / `primary_right_value` (the first value pair).

`recon_diff.rules` exports:

| Name | Purpose |
|---|---|
| `RuleFn` | Rule protocol: callable taking `items, context` and returning `list[Explanation]` |
| `RULE_ENTRY_POINT_GROUP` | Entry point group name `recon_diff.rules` |
| `discover_rule_entry_points()` | Map of installed plugin names to `EntryPoint`; raises `RulePluginError` on duplicate names |
| `load_rule_plugins(names)` | Loads and validates explicitly enabled plugins; raises `RulePluginError` when missing, not callable, failing to import, or colliding with a built-in rule |
| `make_explanation` | Builds an `Explanation` using the shared semantics |
| `sum_abs` / `sum_signed` / `to_float` / `amounts_close` | Amount aggregation and tolerance checks |
| `item_row` / `row_signature` / `parse_optional_time` | Row access, whole-row signature, optional time parsing |
| `EVIDENCE_LIMIT` / `MIN_CLUSTER_ITEMS` | Evidence cap (5) and minimum cluster size (3) |

You may build `recon_diff.models.Explanation` by hand, but `make_explanation` is recommended to keep the accounting consistent.

## 6. Snapshots, re-attribution and security boundary

- `explain_context.settings.plugins` in `diff-result.json` records the plugins enabled for that run; old snapshots without the field load as an empty list.
- Running `recon-diff explain --diff-result FILE` without `--config` re-loads the plugins recorded in the snapshot. If a plugin has been uninstalled, the command exits with code `2` and reports `未找到归因规则插件`. Pass `--config` to override plugins and rules.
- Plugins run in-process with full Python privileges and **no sandbox**: only enable plugins you trust. A plugin can access files and the network on its own; `recon-diff` does not restrict or audit that behaviour.
- Plugin packages should pin a compatible `recon-diff` version and verify in a clean virtual environment that the entry point is visible via `importlib.metadata.entry_points(group="recon_diff.rules")`.

## 7. Release checklist

- The `[project.entry-points."recon_diff.rules"]` name matches the rule name and does not collide with the seven built-in rules;
- The rule returns `list[Explanation]` and returns an empty list when nothing matches;
- Configure both `explain.plugins` and `explain.rules` and verify hits, explained ratio and residual with `recon-diff compare --config ...`;
- Verify behaviour when the plugin is not enabled (never loaded) and when it is not installed (clean error, exit code `2`).
