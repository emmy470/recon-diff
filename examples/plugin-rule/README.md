# 自定义归因规则插件示例（plugin-rule）

本目录同时演示两件事：

1. 如何把一条自定义归因规则打包成可安装的 Python 包，通过 `recon_diff.rules` entry point 暴露；
2. 如何在配置里用 `explain.plugins` 显式启用，并用 `explain.rules` 选中它。

示例规则 `sign_flip`（正负号录反）：两表同一主键的非零金额互为相反数（在容差内）时，判定为一方按方向记账、另一方按绝对值记账导致的口径差异。

## 目录

| 路径 | 说明 |
|---|---|
| `pyproject.toml` | 示例插件包 `recon-diff-example-rule`，声明 entry point `sign_flip = recon_diff_example_rule:sign_flip_rule` |
| `src/recon_diff_example_rule/__init__.py` | 规则实现（仅演示，不随本仓库发布到 PyPI） |
| `config.yaml` | 对账配置：`explain.plugins: [sign_flip]`、`explain.rules: [sign_flip]` |
| `left.csv` / `right.csv` | 合成数据：`A100` 左表 `100.00`、右表 `-100.00`，其余两行一致 |

## 运行

```powershell
pip install -e examples/plugin-rule
recon-diff compare `
  --config examples/plugin-rule/config.yaml `
  --left examples/plugin-rule/left.csv `
  --right examples/plugin-rule/right.csv
```

预期：退出码 `1`；差异 1 项（`A100`，差额 `-200.00`）；归因命中 `sign_flip`「正负号录反」，解释金额 `200.00`、解释率 `100.00%`、残差 `0.00`。

## 不安装插件时

如果配置里写了 `explain.plugins: [sign_flip]` 但没有安装对应插件，运行时会报：

```text
未找到归因规则插件: sign_flip（entry point 组 recon_diff.rules）
```

并以退出码 `2` 结束，不会打印 traceback。未在 `explain.plugins` 中列出的已安装插件不会被加载。

完整协议、字段说明与开发步骤见 [docs/plugins.md](../../docs/plugins.md)。
