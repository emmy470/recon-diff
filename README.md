# recon-diff

> **两张报表数字对不上时，自动给出「差在哪、为什么差」。**
> 本地对账 + 差异归因，输出可直接贴群的结论。

[![CI](https://github.com/emmy470/recon-diff/actions/workflows/ci.yml/badge.svg)](https://github.com/emmy470/recon-diff/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

> **开发状态：D1 仓库骨架（v0.1.0 开发中）。** `recon-diff` 的命令行入口与 `--help` 已可用；
> `compare` / `explain` / `init` 的业务实现将在 D2-D10 接入，示例输出届时随实现回填。

---

## 1. 一句话价值主张

> 两张报表差 16 万，多数时候不是系统坏了，而是口径不同。
> `recon-diff` 读两份 CSV / Excel，按主键对齐差异行，自动比对时间窗口、过滤条件、去重键、币种、舍入这些候选归因，30 秒给出一份「差异在哪 16 万、因为什么」的报告。
> **数据对账从「两天人工」变成「三十分钟结论」。**

<!-- 主视觉占位：D10-D11 替换为 60-90 秒演示 GIF（≤ 3MB）或 3 张截图：命令 → 有色摘要 → 归因报告 -->

## 2. 安装

```powershell
# v0.1.0 发布后（D12）
pipx install recon-diff
# 或
uv tool install recon-diff
```

源码方式（当前开发阶段可用）：

```powershell
git clone https://github.com/emmy470/recon-diff.git
cd recon-diff
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.\.venv\Scripts\recon-diff.exe --help
```

## 3. 30 秒 Quickstart

```powershell
# 1) 生成对账配置模板（口径声明写进 YAML）
recon-diff init --output recon-diff.yaml

# 2) 对账两份报表，输出终端摘要 + 四件套报告
recon-diff compare `
  --left  examples/demo/gmv-recon/left.csv `
  --right examples/demo/gmv-recon/right.csv `
  --config examples/demo/gmv-recon/config.yaml `
  --key order_id --value amount --abs-tolerance 0.01 `
  --out out
```

> 示例输出（待 D8-D10 实跑后回填，与截图保持一致）：
>
> ```text
> 待回填
> ```

退出码：`0` 无差异或在容差内；`1` 存在差异（可用于 CI 门禁）；`2` 配置或输入错误。

## 4. 它解决什么问题

| # | Before | After |
|---|---|---|
| 1 | 昨天 BI 的 GMV 是 1203 万，数仓是 1187 万，差 16 万；定位原因要半天到两天 | `recon-diff compare` 自动按主键对齐，定位到新增 / 缺失 / 值不同的具体行 |
| 2 | 差异原因靠猜：时间窗口、状态过滤、汇率、去重键、粒度、舍入、迟到数据 | 7 条候选归因规则按「解释金额」排序，逐条给出金额贡献、证据行、置信度与核对建议；解释不了的部分明确列出，不硬凑 |
| 3 | 结论散落在聊天记录和个人 Excel 里，无法复用、无法版本化 | 终端摘要 + Markdown 报告 + Excel 差异工作簿（差异行高亮 + 归因页）+ 单文件 HTML（零外部依赖），同一份结果四种输出 |

## 5. 核心命令速查表

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `recon-diff compare` | 读取左右两份报表，按主键对齐、比较差异并归因 | `--left` `--right` `--config` `--key` `--value` `--abs-tolerance` `--rel-tolerance` `--null-equal` `--key-mode exact\|fuzzy` `--trim` `--ignore-case` `--normalize-width` `--format text\|md\|json` `--out DIR` `--no-explain` |
| `recon-diff explain` | 对已有 `diff-result.json` 重新归因（可换配置） | `--diff-result FILE` `--config FILE` |
| `recon-diff init` | 生成 `recon-diff.yaml` 配置模板 | `--output FILE`（默认 `recon-diff.yaml`） |

> 命令实现、参数默认值与示例输出在 D9 定稿后与本表对齐。

## 6. 配置/契约文件示例

`recon-diff.yaml`（`recon-diff init` 生成的模板；完整字段与默认值见 D2 后的 `docs/config.md`）：

```yaml
version: 1
left:
  name: "BI 导出"
  file: left.csv
  time_column: created_at
  timezone: Asia/Shanghai
  filters:
    - "status in ('PAID','SHIPPED','REFUNDED')"
  currency_column: currency
  value_columns: [amount]
right:
  name: "数仓 ADS"
  file: right.csv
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
  null_equal: false
  decimal_places: 2

explain:
  rules: [time_window, filter_membership, currency, dedup_key, grain, rounding, late_arrival]
  top_k: 10
```

## 7. CI 集成

```yaml
# 规划中（D11 交付 action.yml 与可复制 YAML）
- name: 报表对账
  run: recon-diff compare --left left.csv --right right.csv --config recon-diff.yaml --out out
```

- 差异存在时退出码为 `1`，可直接作为 CI 门禁；`--out out` 上传报告产物。
- 本仓库 CI（`.github/workflows/ci.yml`）：`ruff check` → `ruff format --check` → `mypy` → `pytest`（带覆盖率）→ 构建安装验证 → `recon-diff --help` 冒烟。

## 8. 谁在用

- **dogfooding**：作者本人对账 BI 导出与数仓 ADS 结果（合成数据见 `examples/`，不含任何企业真实数据）。
- 欢迎提交你的对账案例（请先脱敏）：[Issues](https://github.com/emmy470/recon-diff/issues)。

## 9. 与替代方案的差异

| 方案 | 强项 | 不解决的问题 |
|---|---|---|
| `rowdelta` / `rowdiff` 等行级 diff | 找出哪些行不同 | 不解释为什么差、无金额归因、无审计报告 |
| Great Expectations / Soda Core / dbt tests | 事前数据质量断言与契约 | 需要接入数据源做事前校验，不处理「两份导出结果对不上如何解释」 |
| Debezium / CDC 工具 | 实时变更捕获 | 链路层工具，不做报表级对账 |
| Excel 透视表 / 条件格式 | 无学习成本 | 手工、不可复用、不可版本化、数据量大就崩 |

`recon-diff` 的定位是**事后对账 + 自动归因**：面向已经导出的两份报表，给出差异清单、候选根因、金额贡献与可复核报告。

## 10. FAQ

1. **数据会上传到云端吗？** 不会。核心流程零网络请求，所有读写都在本机完成。
2. **支持多大文件？** v0.1 目标：100 万行 × 2 文件（5 列）exact 模式 ≤ 3 分钟；v0.2 再引入 DuckDB / 流式处理。
3. **支持哪些格式？** CSV、TSV、Excel（`.xlsx`，单/多 sheet）。
4. **归因结果准吗？** 归因是「候选归因 + 证据 + 建议」，不是全自动结论；报告会明确列出未解释部分，可在配置里声明口径提升准确率。
5. **为什么空值默认不等于空值？** 默认 `null_equal: false`（空值视为差异）；可用 `--null-equal` 或配置 `comparison.null_equal: true` 切换。
6. **和 `metriccontract` 的关系？** `metriccontract` 管 SQL 口径定义，`recon-diff` 管导出结果差异，同一主题的两个独立工具。

## 11. Roadmap

- **v0.1（开发中）**：CSV/TSV/XLSX 读取、主键 exact/fuzzy 匹配、容差比较、7 条归因规则、四格式报告、`compare / explain / init`、GitHub Action。
- **v0.2**：只读数据库适配（DuckDB 读 Parquet 起步）、大文件流式处理。
- **v0.3**：多方对账（A/B/C 交叉）、基线对比（昨天差异 vs 今天差异）、周报自动生成。

## 12. License / Contributing

- 许可证：[Apache-2.0](LICENSE)。
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)。
- 更新日志：[CHANGELOG.md](CHANGELOG.md)。
- 合成对账基准：[examples/benchmarks/README.md](examples/benchmarks/README.md)。

## 作者与致谢

- **作者**：emmy470（GitHub：https://github.com/emmy470）｜ KingSleyF（Gitee：https://gitee.com/KingSleyF）
