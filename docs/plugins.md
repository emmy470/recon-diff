# 自定义归因规则插件开发

`recon-diff` 自 v0.5.0 起的归因引擎支持通过 Python entry point 接入第三方规则。插件与内置 7 条规则使用同一套候选归因模型、排序、认领去重、`top_k`、解释率与残差口径；**默认不发现、不加载任何第三方规则**，只有在配置中显式写出插件名才会加载。

## 1. 协议与入口点

- Entry point 组：`recon_diff.rules`（常量 `recon_diff.rules.RULE_ENTRY_POINT_GROUP`）。
- Entry point 名称：规则名，必须与内置规则名不同。
- Entry point 值：`模块路径:可调用对象`，例如 `my_package.rules:sign_flip_rule`。
- 可调用对象需满足 `recon_diff.rules.RuleFn` 协议：

```python
from recon_diff.models import DiffItem, ExplainContext, Explanation


def my_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    ...
```

在插件包的 `pyproject.toml` 中声明：

```toml
[project.entry-points."recon_diff.rules"]
sign_flip = "recon_diff_example_rule:sign_flip_rule"
```

## 2. 显式启用

用户必须在 `recon-diff.yaml`（或 `compare` / `explain` 的 `--config`）中同时写 `explain.plugins` 与 `explain.rules`：

```yaml
version: 1

explain:
  plugins: [sign_flip]   # 允许加载的插件名（安装后的 entry point 名称）
  rules: [sign_flip]     # 实际执行的规则与顺序；可以同时选内置规则
```

配置校验规则：

- `plugins` 不能为空字符串、不能含空白字符、不能重复，也不能与内置规则同名；
- `rules` 只能引用内置规则或 `plugins` 中已启用的插件名；未启用就引用会报 `explain.rules: 未知归因规则: ...（...；已启用插件: ...）`；
- 列在 `plugins` 但未列入 `rules` 的插件会被加载但不会执行（`rules` 决定实际执行集合与顺序）；
- 配置中没有 `plugins` 时，`recon-diff` 不会调用 entry point 发现逻辑，已安装的其他插件也不会生效。

## 3. 最小示例

仓库内提供完整可安装示例 [examples/plugin-rule](../examples/plugin-rule/README.md)：规则 `sign_flip`（正负号录反）在两表非零金额互为相反数（在容差内）时认领该差异项。

规则实现要点：

```python
from recon_diff.rules import EVIDENCE_LIMIT, amounts_close, make_explanation


def sign_flip_rule(items, context):
    # ...筛选出金额符号相反且绝对值一致的差异项 covered...
    return [
        make_explanation(
            rule="sign_flip",
            title="正负号录反",
            covered=covered,
            all_items=items,
            evidence=evidence[:EVIDENCE_LIMIT],
            suggestion="核对两表金额正负号口径。",
        )
    ]
```

`make_explanation` 会用被认领差异项计算 `explained_amount`（主金额绝对差额之和）、`net_amount`（带符号之和）、`explained_ratio`（占全部差异绝对金额之比）、`confidence`、`item_count` 与 `item_ids`，与内置规则口径一致。

运行示例（先安装示例插件包）：

```powershell
pip install -e examples/plugin-rule
recon-diff compare `
  --config examples/plugin-rule/config.yaml `
  --left examples/plugin-rule/left.csv `
  --right examples/plugin-rule/right.csv
```

预期：退出码 `1`；1 项变更（`A100`，差额 `-200.00`）；归因 `sign_flip`「正负号录反」，解释金额 `200.00`、解释率 `100.00%`、残差 `0.00`。

## 4. 与内置规则共用的引擎口径

插件规则返回的 `Explanation` 与内置规则一起进入同一条处理流水线：

1. **排序**：所有候选按 `explained_amount` 降序排列；金额相同时按配置 `explain.rules` 中的规则顺序，再按标题排序。
2. **认领去重**：同一差异项只计入首条认领它的规则；后续候选若部分重叠会被裁剪为剩余项并重算金额占比，若完全重叠则写入 `rule_notes`（「与已采纳归因重叠，未重复计入」）。
3. **`top_k`**：采纳的归因超过 `top_k` 时只保留前 `top_k` 条并在 `rule_notes` 记录 `top_k`。
4. **解释率与残差**：`explained_amount / total_abs_delta`、`residual_amount`、`residual_item_ids` 统一由引擎计算，插件无需自行填写全局口径。

插件返回值必须是 `list[Explanation]`；返回其他类型、元素不是 `Explanation` 或执行中抛出异常时，会转为 `RulePluginError`，CLI 输出中文错误并以退出码 `2` 结束（不打印 traceback）。

## 5. 上下文与公开 API

`context: ExplainContext` 提供：`left_name` / `right_name`、`key_columns`、`value_pairs`、时间列 / 时区 / 币种列、过滤条件、`abs_tolerance` / `rel_tolerance` / `decimal_places`、`settings`、两侧画像（`left_profile` / `right_profile`）与列清单（`left_columns` / `right_columns`）。常用便捷属性：`primary_left_value` / `primary_right_value`（第一对值列）。

`recon_diff.rules` 公开导出：

| 名称 | 说明 |
|---|---|
| `RuleFn` | 规则协议（可调用对象，接收 `items, context`，返回 `list[Explanation]`） |
| `RULE_ENTRY_POINT_GROUP` | entry point 组名 `recon_diff.rules` |
| `discover_rule_entry_points()` | 返回当前环境中已安装的插件名 → `EntryPoint` 映射；重名时抛 `RulePluginError` |
| `load_rule_plugins(names)` | 按名称加载并校验显式启用的插件；未找到、不可调用、加载失败或与内置规则冲突时抛 `RulePluginError` |
| `make_explanation` | 按统一口径构造 `Explanation` |
| `sum_abs` / `sum_signed` / `to_float` / `amounts_close` | 金额汇总与容差判断 |
| `item_row` / `row_signature` / `parse_optional_time` | 行访问、整行签名与可选时间解析 |
| `EVIDENCE_LIMIT` / `MIN_CLUSTER_ITEMS` | 证据条数上限（5）与最小聚类条数（3） |

也可直接复用 `recon_diff.models.Explanation` 手工构造候选，但建议使用 `make_explanation` 以保持口径一致。

## 6. 快照、重归因与安全边界

- `diff-result.json` 的 `explain_context.settings.plugins` 会记录本次启用的插件；旧快照没有该字段时按空列表读取，保持兼容。
- 对含插件规则的结果执行 `recon-diff explain --diff-result FILE`（不带 `--config`）会重新加载快照中记录的插件；若插件已卸载会返回退出码 `2` 和「未找到归因规则插件」提示。可用 `--config` 覆盖为新的插件与规则组合。
- 插件在本进程内以完整 Python 权限运行，**没有沙箱隔离**：只启用你信任的插件包；插件可自行访问文件与网络，`recon-diff` 不对其行为做限制或审计。
- 插件包应自行声明兼容的 `recon-diff` 版本，并在干净虚拟环境中安装验证入口点可被 `importlib.metadata.entry_points(group="recon_diff.rules")` 发现。

## 7. 发布检查清单

- `[project.entry-points."recon_diff.rules"]` 名称与规则名一致且不与 7 条内置规则冲突；
- 规则函数返回 `list[Explanation]`，未命中时返回空列表；
- 在配置中同时写 `explain.plugins` 与 `explain.rules`，用 `recon-diff compare --config ...` 验证命中、解释率与残差；
- 验证未安装插件或未启用插件时的行为（未启用不加载；未安装报错退出码 `2`）。
