<p align="right">
  <a href="https://github.com/emmy470/recon-diff/blob/main/README.md">简体中文</a> |
  <a href="https://github.com/emmy470/recon-diff/blob/main/README.en.md">English</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/emmy470/recon-diff/main/assets/logo.svg" width="112" alt="recon-diff logo">
</p>

# recon-diff · 报表对账与差异归因

**两张报表数字对不上时，按主键对齐差异行，用 7 条候选归因规则给出「差在哪、为什么差」，输出可复核的本地报告。**

[![CI](https://github.com/emmy470/recon-diff/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emmy470/recon-diff/actions/workflows/ci.yml?query=branch%3Amain)
[![PyPI](https://img.shields.io/pypi/v/recon-diff.svg)](https://pypi.org/project/recon-diff/)
[![Release](https://img.shields.io/github/v/release/emmy470/recon-diff)](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![License Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-20765C.svg)](https://github.com/emmy470/recon-diff/blob/main/LICENSE)

> **开发状态：v0.5.1 已发布（PyPI 与 GitHub Release）。** 核心库、命令行、桌面图形界面与周期化对账可用：配置校验与 CSV / TSV / XLSX 读取（默认自动识别表格数据块，跳过前置空行、空列与标题 / 说明行）、Parquet 与 DuckDB 表 / 视图只读读取（`recon-diff[duckdb]`）、主键归一化与 exact / fuzzy 匹配、容差比较与差异引擎、大文件精确流式引擎（`engine: auto | memory | stream` 或 `--stream/--no-stream`；fuzzy 与 XLSX 仍走内存路径）、归因引擎与全部 7 条规则（支持自定义规则插件）、四格式报告层（终端摘要、Markdown、单文件 HTML、Excel 差异工作簿与 `diff-result.json`）、`compare` / `explain` / `init` / `multi` / `baseline` / `weekly` / `batch` / `gui` 子命令与退出码 `0` / `1` / `2`、多方对账（含按同位置数据块对比）/ 基线对比 / 周报汇总 / 批量对账、Tkinter 多模式桌面工作区与 Windows / Linux / macOS 独立可执行程序（无需安装 Python、Windows 无黑框控制台）、5 组独立示例、20 组可复算的合成基准，以及复合型 GitHub Action（`compare` / `multi` / `baseline` / `weekly` / `batch` + Job Summary + 报告 artifact + PR 评论，逐项见[路线图](#路线图)）。
> 安装：`pipx install recon-diff`（[PyPI 项目页](https://pypi.org/project/recon-diff/)）；需要 Parquet / DuckDB / 流式能力时安装 `pip install "recon-diff[duckdb]"`（pipx 可用 `pipx inject recon-diff duckdb`）；桌面版见 [docs/desktop.md](docs/desktop.md)；多方对账 / 基线对比 / 周报 / 数据块见 [docs/workflows.md](docs/workflows.md)；插件开发见 [docs/plugins.md](docs/plugins.md)；发布记录见 [GitHub Release v0.5.1](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1)。
> **v0.5.1** 修复 XLSX 同位置对账漏比，统一 CSV / TSV 跨引擎读取规则，并支持 `recon-diff gui --self-test`。使用 `pipx upgrade recon-diff` 升级。[更新日志](CHANGELOG.md)

> 两张报表差 16 万，多数时候不是系统坏了，而是口径不同。
> `recon-diff` 读两份 CSV / Excel，按主键对齐差异行，自动比对时间窗口、过滤条件、去重键、币种、舍入这些候选归因，30 秒给出一份「差异在哪 16 万、因为什么」的报告。
> **数据对账从「两天人工」变成「三十分钟结论」。**

## 安装

需要 Python 3.11 或更新版本。推荐用 pipx（或 uv）安装到独立环境：

```shell
pipx install recon-diff
recon-diff --version
```

也可以用 uv：

```shell
uv tool install recon-diff
```

也可以直接装进当前环境：`pip install recon-diff`；需要 fuzzy 主键匹配时安装 `pip install "recon-diff[fuzzy]"`；v0.2 的 Parquet / DuckDB 读取与流式引擎需要额外安装 `pip install "recon-diff[duckdb]"`（pipx 环境可用 `pipx inject recon-diff duckdb`）。

源码方式（Windows PowerShell）：

```powershell
git clone https://github.com/emmy470/recon-diff.git
cd recon-diff
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\recon-diff.exe --version
```

macOS / Linux 将最后两行换成 `source .venv/bin/activate`、`pip install -e ".[dev]"` 与 `recon-diff --version`。
`fuzzy` 主键匹配依赖 `rapidfuzz`，已包含在 `[dev]` 中；运行期按需安装可用 `pip install "recon-diff[fuzzy]"`。

### 桌面版（Windows / Linux / macOS，无需安装 Python）

不想装 Python，或更习惯图形界面：到 [GitHub Releases](https://github.com/emmy470/recon-diff/releases) 下载对应平台的独立程序（Windows x64 `recon-diff-<版本>-windows-x86_64-gui.exe`、Linux x64 `-linux-x86_64-gui.tar.gz`、macOS `-macos-arm64-gui.tar.gz` / `-macos-x86_64-gui.tar.gz`），打开即可使用——Windows 为 GUI 子系统程序，**不会弹出黑色命令行窗口**。

运行 `recon-diff gui` 打开桌面工作区，也可用 `--left`、`--right` 和 `--config` 预填报表与配置。点击「开始对账」后可查看差异金额、归因和逐项证据，再选择「导出四件套…」或「打开 HTML 报告」。

**开发版（`main`，尚未包含在 v0.5.1 中）**：双表或多方模式下，选一份文件就能点「表格预览」，不用先填主键。切换工作表即可查看数据块范围、列名、行数、样本和异常位置。用源码安装后，在仓库根目录试用[日报示例](examples/blocks-recon/README.md)：

```shell
recon-diff gui --left examples/blocks-recon/left.xlsx --right examples/blocks-recon/right.xlsx
```

`recon-diff gui --check-runtime` 检查 Tk 环境并显示版本。`recon-diff gui --self-test` 使用内置样例运行与独立桌面版相同的对账和导出流程。两项检查都需要图形显示，成功后自动退出并返回 `0`，失败返回 `2` 并提示原因。[桌面自检说明](docs/desktop.md#桌面自检)

各平台运行要求、SHA-256 校验、Windows SmartScreen / macOS Gatekeeper 首次打开说明、以及用 `pip install ".[exe]"` + `python scripts/build-desktop.py` 从源码打三平台安装包，见 [docs/desktop.md](docs/desktop.md)。

## 快速开始

> 以下命令可直接运行（Windows PowerShell 续行符为反引号 `` ` ``；macOS / Linux 改成 `\`）。

```powershell
# 1) 生成带注释的对账配置模板（口径声明写进 YAML）
recon-diff init --output recon-diff.yaml

# 2) 对账两份报表：终端摘要 + 四件套报告
recon-diff compare `
  --left   examples/gmv-recon/left.csv `
  --right  examples/gmv-recon/right.csv `
  --config examples/gmv-recon/config.yaml `
  --out out/gmv-recon

# 3) 对已有 diff-result.json 重新归因（可加 --config 覆盖归因参数）
recon-diff explain --diff-result out/gmv-recon/diff-result.json --format md
```

`gmv-recon` 的预期结果：左表 4 行 `REFUNDED` 订单在右表缺失（`-3000.00`，归因 `filter_membership`）；2 行 USD / CNY 币种差异按 `1 USD = 7.1 CNY` 折算后金额一致（原币种差额 `-1830.00`，归因 `currency`）。总差额 `-4830.00`，残差 `0.00`，退出码 `1`（发现差异）。另一组 `orders-recon` 演示左右值列名不同与一对多粒度归因 `grain`；20 组基准的期望见 [examples/benchmarks/README.md](examples/benchmarks/README.md)。

| 退出码 | 含义 |
|---|---|
| `0` | 两份报表无差异，或差异全部落在容差内 |
| `1` | 存在差异（可用于 CI 门禁） |
| `2` | 配置或输入错误（配置文件、参数、CSV / TSV / XLSX 读取等问题） |

三个子命令均已接入业务逻辑：`compare` 对账并归因（可 `--out DIR` 写出四件套），`explain` 对已有 `diff-result.json` 重新归因，`init` 生成带注释的配置模板；配置或输入错误统一输出中文提示并以退出码 `2` 结束。也可以直接调用 Python API：`recon_diff.config.load_config`、`recon_diff.compare.run_compare`、`recon_diff.explain.explain_run`、`recon_diff.report.build_report` 与 `recon_diff.io.writers.write_reports`。

## 它解决什么问题

| # | Before | After |
|---|---|---|
| 1 | 昨天 BI 的 GMV 是 1203 万，数仓是 1187 万，差 16 万；定位原因要半天到两天 | `recon-diff compare` 自动按主键对齐，定位到新增 / 缺失 / 值不同的具体行 |
| 2 | 差异原因靠猜：时间窗口、状态过滤、汇率、去重键、粒度、舍入、迟到数据 | 7 条候选归因规则按「解释金额」排序，逐条给出金额贡献、证据行、置信度与核对建议；解释不了的部分明确列出，不硬凑 |
| 3 | 结论散落在聊天记录和个人 Excel 里，无法复用、无法版本化 | 终端摘要 + Markdown 报告 + Excel 差异工作簿（差异行高亮 + 归因页）+ 单文件 HTML（零外部依赖），同一份结果四种输出 |

## 核心命令

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `recon-diff compare` | 读取左右两份报表，按主键对齐、比较差异并归因 | `--left` `--right` `--config` `--key` `--value` `--left-table` `--right-table` `--left-block` `--right-block` `--stream/--no-stream` `--abs-tolerance` `--rel-tolerance` `--null-equal` `--key-mode exact\|fuzzy` `--trim` `--ignore-case` `--normalize-width` `--format text\|md\|json` `--out DIR` `--no-explain` |
| `recon-diff explain` | 对已有 `diff-result.json` 重新归因（可换配置） | `--diff-result FILE` `--config FILE` `--format text\|md\|json` `--out DIR` |
| `recon-diff init` | 生成 `recon-diff.yaml` 配置模板 | `--output FILE`（默认 `recon-diff.yaml`）`--force` |
| `recon-diff multi` | A/B/C 等多方报表按主键交叉核对，输出两两差异矩阵与按主键一致性结论 | `--input NAME=PATH`（可重复）`--key` `--value` `--table NAME=TABLE` `--sheet NAME=SHEET` `--block NAME=VALUE` `--by-block` `--block-key ANCHOR=COLS` `--block-value ANCHOR=COLS` `--abs-tolerance` `--rel-tolerance` `--null-equal` `--trim` `--ignore-case` `--normalize-width` `--format text\|md\|json` `--out DIR` |
| `recon-diff baseline` | 比较旧 / 新两份 `diff-result.json`，列出新增 / 已解决 / 持续差异与规则贡献变化 | `--previous FILE` `--current FILE` `--format text\|md\|json` `--out DIR` |
| `recon-diff weekly` | 汇总多份 `diff-result.json`，生成逐期概览、相邻期变化、最新新增、高频差异与规则累计周报 | `--input LABEL=PATH`（可重复）`--dir DIR` `--format text\|md\|json` `--out DIR` |
| `recon-diff batch` | 按 YAML 批量执行多个 `compare` / `multi` 对账任务，汇总结果、退出码与产物 | `--file FILE` (`-f`) `--out DIR` `--fail-fast` `--format text\|md\|json` |
| `recon-diff gui` | 打开桌面图形界面（Tkinter 单窗口工作区） | `--left` `--right` `--config` `--check-runtime` `--self-test` |

`--format` 只影响标准输出（`text` 为终端摘要、`md` 为 Markdown、`json` 为完整 `diff-result.json` 同构负载），`--out DIR` 始终写出四件套文件。`--null-equal` / `--no-null-equal` 未传时沿用配置或默认值，显式传入则覆盖配置。

`compare` 支持 `--stream` / `--no-stream`（覆盖配置 `engine`）与 `--left-table` / `--right-table`（指定 `.duckdb` / `.ddb` 中的表或视图）。在 `engine: auto` 下，使用 exact 主键、两侧格式均可流式读取且 `block` 均为 `auto`、两文件合计 ≥ 32 MiB 并已安装 `duckdb` 时，程序自动启用流式对账。fuzzy 与 XLSX 使用内存引擎。

CSV / TSV 在三种引擎设置下共用表头识别和字段校验。即使导出工具给单格标题补齐分隔符，程序也能定位到 `B4` 等实际表头，保留引号内换行，并校验左右空列。可用[跨格式示例](examples/blocks-recon/README.md)复算结果。

v0.4 新增 `multi`、`baseline` 与 `weekly`：`multi` 用 `--input NAME=PATH` 传入 2 方及以上报表，按统一主键输出两两差异矩阵与「完全一致 / 部分缺失 / 值冲突」问题清单；`baseline` 用 `--previous` / `--current` 比较两份 `diff-result.json`，按稳定差异身份输出新增 / 已解决 / 持续差异与规则贡献变化（退出码 0 = 无新增差异、1 = 有新增差异）；`weekly` 用 `--input LABEL=PATH`（可重复）或 `--dir DIR` 汇总 2 份及以上 `diff-result.json` 快照，按相邻期输出新增 / 已解决 / 持续变化、最新一期新增明细、高频差异主键与归因规则累计（退出码 0 = 期间无新增差异、1 = 期间存在新增差异）。`--out DIR` 分别写出 `multi-report.*` / `multi-result.json`、`baseline-report.*` / `baseline-result.json` 与 `weekly-report.*` / `weekly-result.json`。完整用法、口径与退出码见 [docs/workflows.md](docs/workflows.md)。

v0.5 新增表格数据块智能识别：XLSX / CSV / TSV 默认自动跳过前置空行、空列与标题 / 说明行，定位首个数据块并记录绝对坐标（如 `B4`）；`compare` 用 `--left-block` / `--right-block`（或 `left.block` / `right.block`）选择 `auto` / `none` / 序号 / A1 坐标；`multi --by-block` 按相同坐标对齐各参与方的数据块，用 `--block-key F4=sku` / `--block-value F4=qty` 按块覆盖列，未对齐块单独列出。示例见 [examples/blocks-recon](examples/blocks-recon/README.md)。v0.5.1 修复同位置对账漏比：含数据但表头无效（空列名 / 重复列名）的区域会以退出码 `2` 报错，并定位到参与方、工作表与数据块坐标。

v0.5.0 新增 `recon-diff batch`：用一份 YAML 定义多个 `compare` / `multi` 任务，逐任务执行并输出 `batch-report.md` / `batch-report.html` / `batch-result.json`，默认继续执行并汇总失败项，`--fail-fast` 时跳过剩余任务。v0.5.0 还支持自定义归因规则插件 API：第三方包通过 `recon_diff.rules` entry point 暴露规则，配置中用 `explain.plugins` 显式启用并在 `explain.rules` 中选用，与内置规则共用排序、认领去重、`top_k`、解释率与残差口径，默认不加载任何第三方插件；协议、示例与开发步骤见 [docs/plugins.md](docs/plugins.md)。同版本还扩展了 GitHub Action 与桌面端：Action 通过 `command` 支持 `multi` / `baseline` / `weekly` / `batch` 并暴露数据块输入（`left_block` / `right_block` / `blocks` / `by_block` / `block_key` / `block_value`）；桌面端新增「对账模式」切换（双表 / 多方 / 基线 / 周报）、双表数据块选择、多方按同位置数据块对账、报告正文标签页与各模式三件套导出，`--self-test` 覆盖上述流程。用法见 [docs/github-action.md](docs/github-action.md) 与 [docs/desktop.md](docs/desktop.md)。

## 归因规则

七条规则只认领自己解释得了的差异项，候选按解释金额降序排列；同一差异项只计入首条认领它的规则，重叠部分写入 `rule_notes` 不重复计入。

| 规则 | 判定思路 | 认领对象 | 状态 |
|---|---|---|---|
| `filter_membership` | 差异行集中在某个低基数分类列的同一取值（占比 ≥ `min_share`），且该取值在另一侧几乎不出现（≤ 2%） | 缺失 / 新增 | 已实现（D6） |
| `time_window` | 缺失 / 新增行集中在同一小时，或落在 00:00 日切边界 ±`boundary_minutes` 内；或变更行左右时间存在统一非零偏移 | 缺失 / 新增 / 变更 | 已实现（D6） |
| `currency` | 变更行左右币种不同，按 `exchange_rates` 折算到 `base_currency` 后各值列一致 | 变更 | 已实现（D7） |
| `dedup_key` | 同一主键一侧行数更多，且多出的是整行重复 | 缺失 / 新增 | 已实现（D7） |
| `grain` | 同一主键两侧行数不同（如 1 行对多行）、没有整行重复，但主金额合计相等 | 缺失 / 新增 | 已实现（D7） |
| `rounding` | 每行全部值列的绝对差额不超过 `rounding_cap`（默认 `max(0.5, 20 × abs_tolerance)`） | 变更 | 已实现（D7） |
| `late_arrival` | 缺失 / 新增行的时间晚于配置的 `cutoff` 截止时刻 | 缺失 / 新增 | 已实现（D7） |

口径说明：

- **解释金额** `explained_amount`：被采纳归因认领的差异项主金额绝对差额之和；`explained_net_amount` 为对应的带符号之和。
- **解释率 / 置信度** `explained_ratio`：`explained_amount / total_abs_delta`，截断到 `[0, 1]`。
- **残差** `residual_abs` / `residual_net` / `residual_item_ids`：未被任何规则认领的部分明确列出，不硬凑。
- 归因是「候选归因 + 证据 + 核对建议」，不是全自动结论；在配置里声明时间列、时区、币种列、过滤条件与截止时刻可以提升准确率。

## 配置示例

`recon-diff.yaml`（`recon-diff init` 生成的模板同款；完整字段、默认值与约束见 [docs/config.md](docs/config.md)）：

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

最小配置只需声明主键：

```yaml
version: 1
key:
  columns: [order_id]
```

配置中所有层级禁止未知字段：拼错字段名会直接报错并给出字段路径，不会悄悄回退默认值。参数优先级为 **CLI 显式参数 > 配置文件 > 内置默认值**。

## 输出与报告

`compare --out DIR` 与 `explain --out DIR` 写出四件套（通过 `recon_diff.io.writers.write_reports(out_dir, view)`；同一份 `ReportView` 渲染，同一结果四种输出）：

| 文件 | 内容 |
|---|---|
| `report.md` | Markdown 报告：摘要、差异清单、归因、残差、核对建议 |
| `report.html` | 单文件 HTML，样式内联、零外部依赖，可直接发群或归档 |
| `diff.xlsx` | Excel 差异工作簿：差异行高亮 + 归因页 |
| `diff-result.json` | 机器可读的差异与归因结果，也是 `recon-diff explain` 的输入 |

四份产物共用同一份 `ReportView`（摘要、指标、归因条目与金额、残差、差异清单完全同口径）：HTML 为单文件、样式内联、无脚本、零外链；Excel 含「概览」「归因」「残差」「差异明细」（按新增 / 缺失 / 变更分色高亮）与「变更列」工作表，并对以 `=` 开头的文本做了公式注入防护。`diff-result.json` 的顶层字段为 `schema_version`（当前 `1`）、`tool`、`tool_version`、`diff_result`、`explain_context` 与 `attribution`（未执行归因时为 `null`），`recon-diff explain` 读取它即可在不重读原表的情况下重新归因。

## 示例

- [examples/gmv-recon](examples/gmv-recon/README.md)：GMV 对账，演示 `filter_membership`（退款行过滤）与 `currency`（USD/CNY 折算）混合归因；缺失 4 行、变更 2 行，净差额 `-4830.00`，残差 `0.00`。
- [examples/orders-recon](examples/orders-recon/README.md)：订单汇总表与行项目明细对账，演示左右值列名不同（`order_amount` 对 `line_amount`）与一对多粒度归因 `grain`；净差额 `0.00`，绝对差额 `3200.00`。
- [examples/blocks-recon](examples/blocks-recon/README.md)：非 A1 起始的表格数据块示例（标题行、前置空列、左右两个数据块），演示自动识别、`--left-block` / `--right-block` 坐标选择与 `multi --by-block` 同位置多块对比。
- [examples/batch-recon](examples/batch-recon/README.md)：批量对账示例，用一份 `batch.yaml` 串起 4 个 `compare` / `multi` 任务（含完全一致、归因差异与同位置数据块对比）。
- 示例均为完全合成的虚拟订单数据，不含任何企业真实数据；可直接按各自 README 中的 `recon-diff` 命令复跑并查看报告。

## 合成对账基准

[examples/benchmarks](examples/benchmarks/README.md) 含 20 组程序合成的对账用例（`case-01` ～ `case-20`，全部为虚拟订单，不含任何企业真实数据），覆盖 7 条归因规则、混合归因、完全一致、无归因（防误报）与 fuzzy 近似主键。每组包含 `left.csv`、`right.csv`、`config.yaml` 与带「已知根因」的 `case.yaml`，可确定性重新生成：

```powershell
.\.venv\Scripts\python.exe scripts\generate_benchmarks.py
```

当前进度：20 组基准归因校验 20/20 通过，7 条规则均有基准命中；混合归因 `case-16` / `case-17` 的排序与 `case.yaml` 一致，`case-14` / `case-19` 无差异，`case-15` 不误报（残差 100%）。20 组基准也全部经 CLI `compare --out` 端到端回归，退出码、差额与归因均与 `case.yaml` 一致。

## CI 集成

仓库提供开箱即用的复合型 GitHub Action（完整输入输出、权限与安全边界见 [docs/github-action.md](docs/github-action.md)）：

```yaml
permissions:
  contents: read
  pull-requests: write   # 仅 comment: true 时需要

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

- Action 会运行 `recon-diff compare`，写出四件套报告并追加到 Job Summary，默认上传 artifact，并在同仓库 PR 上创建或更新一条带 `<!-- recon-diff-report -->` 标记的评论；`fail_on: never` 时差异不拦步骤，但 `has_differences` 输出仍为 `true`。
- 也可以直接在 CI 里跑 CLI：`recon-diff compare --left left.csv --right right.csv --config recon-diff.yaml --out out`；存在差异时退出码 `1`，可直接作为门禁。
- 本仓库 CI（[.github/workflows/ci.yml](.github/workflows/ci.yml)）：`lint`（`ruff check` / `ruff format --check` / `mypy src`）、`test`（Ubuntu / Windows × Python 3.11 / 3.12，单测 + 覆盖率 ≥ 85%，slow 性能测试，CLI 冒烟）、`package`（构建 sdist / wheel，在干净虚拟环境安装并校验 `recon-diff --version` / `--help`）；Action 自测（[.github/workflows/action-self-test.yml](.github/workflows/action-self-test.yml)）覆盖 Ubuntu / Windows / macOS 三平台冒烟、预期差异双模式与 PR 评论。

## 谁在用

- **dogfooding**：作者本人用 `recon-diff` 对账 BI 导出与数仓 ADS 结果；仓库内 `examples/` 全部为合成数据，不含任何企业真实数据。
- 当前尚无外部公开用户案例；作者自测与 20 组合成基准只用于回归验证，不计为外部采用，详见 [English FAQ](docs/faq.en.md) 与 [常见问题](docs/faq.md)。
- 欢迎提交你的对账案例（请先阅读[反馈与脱敏指南](docs/feedback.md)，使用合成或脱敏数据）：[Issues](https://github.com/emmy470/recon-diff/issues)。

## 与其他方案的差异

| 方案 | 强项 | 不解决的问题 |
|---|---|---|
| `rowdelta` / `rowdiff` 等行级 diff | 找出哪些行不同 | 不解释为什么差、无金额归因、无审计报告 |
| Great Expectations / Soda Core / dbt tests | 事前数据质量断言与契约 | 需要接入数据源做事前校验，不处理「两份导出结果对不上如何解释」 |
| Debezium / CDC 工具 | 实时变更捕获 | 链路层工具，不做报表级对账 |
| Excel 透视表 / 条件格式 | 无学习成本 | 手工、不可复用、不可版本化、数据量大就崩 |

`recon-diff` 的定位是**事后对账 + 自动归因**：面向已经导出的两份报表，给出差异清单、候选根因、金额贡献与可复核报告。

## 常见问题

**数据会上传到云端吗？** 不会。核心流程零网络请求，所有读写都在本机完成。

**支持多大文件？** v0.1 目标：100 万行 × 2 文件（5 列）exact 模式 ≤ 3 分钟；开发机 100 万行 exact 性能测试约 14 秒（仅作参考）。v0.2 新增流式精确引擎：分块读取 CSV / TSV / Parquet / DuckDB 表并按归一化主键排序归并，不要求两表同时完整留在内存；可显式使用 `--stream` 或 `engine: stream`，`auto` 在 exact 主键、两侧为可流式格式、两文件合计 ≥ 32 MiB 且已安装 `duckdb` 时自动启用。20 万行合成 CSV 慢测通过（仅作回归验证，不是普遍性能承诺）；fuzzy 与 XLSX 仍走内存引擎。

**支持哪些格式？** CSV、TSV、Excel（`.xlsx`，单 / 多 sheet）；v0.2 起新增 `.parquet` 与 `.duckdb` / `.ddb` 中的表或视图（需 `pip install "recon-diff[duckdb]"`，数据库表名通过 `left.table` / `right.table` 或 `--left-table` / `--right-table` 指定）。CSV / TSV 自动探测 UTF-8、UTF-8 BOM、UTF-16 与 GB18030 编码。

**归因结果准吗？** 归因是「候选归因 + 证据 + 建议」，不是全自动结论；报告会明确列出未解释部分，可在配置里声明口径提升准确率。

**为什么空值默认不等于空值？** 默认 `null_equal: false`（两侧都为空也算差异）；可用 `--null-equal` 或配置 `comparison.null_equal: true` 切换。一侧为空、另一侧非空始终算差异。

**和 `metriccontract` 的关系？** `metriccontract` 管 SQL 口径定义，`recon-diff` 管导出结果差异，同一主题的两个独立工具。

**归因没有解释出差异怎么办？** 报告会保留残差与未覆盖的差异项，不会硬凑解释。先检查配置里是否声明了时间列、时区、过滤条件、币种列、汇率与截止时刻；v0.1 不提供自定义规则插件 API，仍无法解释时可按[反馈与脱敏指南](docs/feedback.md)提交最小合成样例或新规则需求。

**CI 里 `fail_on: never` 和 `has_differences` 有什么区别？** `fail_on: never` 只把“存在差异”的退出码 `1` 折算为 `0`，配置或输入错误 `2` 仍会让步骤失败；`has_differences` 仍为 `true`，不会把有差异伪装成无差异。

完整 FAQ（隐私边界、格式与编码、7 条规则、解释率与残差口径、性能、退出码与反馈）：[docs/faq.md](docs/faq.md) ｜ English: [docs/faq.en.md](docs/faq.en.md)

## 路线图

**v0.1.0（已发布）**

- [x] 配置校验（pydantic 严格模式）与 CSV / TSV / XLSX 读取器（D2）
- [x] 主键归一化（`trim` / `width` / `case` / `number`）与复合主键（D3）
- [x] 主键匹配：exact 分组 + fuzzy 近似配对（rapidfuzz 相似度 ≥ 90，D4）
- [x] 容差比较、差异引擎（added / removed / changed）与 20 组合成基准（D5）
- [x] 归因引擎与 2 条规则：`filter_membership`、`time_window`（D6）
- [x] 其余 5 条归因规则：`currency`、`dedup_key`、`grain`、`rounding`、`late_arrival`，20 组基准归因校验 20/20 命中（D7）
- [x] 四格式报告：`report.md`、`report.html`、`diff.xlsx`、`diff-result.json`（D8）
- [x] CLI `compare` / `explain` / `init` 接入与退出码 0 / 1 / 2（D9）
- [x] 独立示例（2 组）、端到端测试与 README 完稿（D10）
- [x] 复合型 GitHub Action、跨平台自测工作流与中文长文（D11）
- [x] PyPI 发布与 v0.1.0 GitHub Release（D12）

**v0.1.x 发布后运营**：中英文 FAQ、英文长文、Issue 模板与反馈流程（D13–D14，文档与模板更新，不改变 0.1.0 包内容）。

**v0.2.0（已发布）**

- [x] DuckDB 只读适配：Parquet 与 `.duckdb` / `.ddb` 表 / 视图（`recon-diff[duckdb]`；只读、禁用外部访问、不接受任意 SQL，D15）
- [x] 大文件精确流式引擎：分块读取 CSV / TSV / Parquet / DuckDB，临时 DuckDB 排序归并；`engine` 配置与 `--stream/--no-stream`（fuzzy 与 XLSX 保持内存路径，D16）
- [x] 版本号 `0.2.0`、tag `v0.2.0`、PyPI 与 GitHub Release

**v0.3.0（已发布）**

- [x] 桌面可视化界面：Tkinter 单窗口工作区（6 张看板卡片与构成比例条、归因结论、差异清单搜索 / 过滤、详情面板与证据 JSON、后台线程对账、导出四件套与打开 HTML 报告；D17–D18）
- [x] 三平台独立可执行程序：Windows GUI / 控制台双 exe（GUI 子系统无黑框）、Linux x64、macOS arm64 / x86_64 `.app`，含品牌图标、SHA-256 清单与发布附件工作流（D19）
- [x] 版本号 `0.3.0`、tag `v0.3.0`、PyPI 与 GitHub Release，同步上传三平台桌面产物与 `SHA256SUMS.txt`（D20）

**v0.4.0（已发布）**

- [x] D21 多方对账：`recon-diff multi` 支持 A/B/C 等多方交叉核对、两两差异矩阵与按主键一致性清单（`multi-report.md` / `multi-report.html` / `multi-result.json`）
- [x] D22 基线对比：`recon-diff baseline` 比较旧 / 新 `diff-result.json`，输出新增 / 已解决 / 持续差异与规则贡献变化（`baseline-report.md` / `baseline-report.html` / `baseline-result.json`）
- [x] D23 周报自动生成：`recon-diff weekly` 汇总多份 `diff-result.json` 快照，输出逐期概览、相邻期新增 / 已解决 / 持续变化、最新新增明细、高频差异主键与归因规则累计（`weekly-report.md` / `weekly-report.html` / `weekly-result.json`）
- [x] 版本号 `0.4.0`、tag `v0.4.0`、PyPI 与 GitHub Release，同步上传三平台桌面产物与 `SHA256SUMS.txt`（D24）

**v0.5.0（已发布）**

- [x] D25 智能表格数据块识别与同位置多表对比：自动跳过标题行与前置空行 / 空列，记录数据块绝对坐标；`compare --left-block/--right-block`、配置 `left.block/right.block`、`multi --block/--by-block/--block-key/--block-value` 与未对齐块报告
- [x] D26 批量对账 `recon-diff batch`：YAML 定义多个 `compare` / `multi` 任务，默认继续执行并汇总失败项，`--fail-fast` 跳过剩余任务，写出 `batch-report.md` / `batch-report.html` / `batch-result.json`
- [x] D27 自定义归因规则插件 API：公开 `RuleFn` 协议与 `recon_diff.rules` entry point；`explain.plugins` 显式启用、`explain.rules` 选用；与内置规则共用排序 / 认领 / `top_k` / 解释率 / 残差；示例 `examples/plugin-rule` 与 `docs/plugins.md` / `docs/plugins.en.md`
- [x] D28 多模式桌面端与 GitHub Action：Action `command` 支持 `multi` / `baseline` / `weekly` / `batch` 与数据块选项；桌面端新增模式切换、数据块选择、多方按同位置数据块对账、基线 / 周报与三件套导出，`--self-test` 覆盖新流程
- [x] 版本号 `0.5.0`、tag `v0.5.0`、PyPI 与 GitHub Release，同步上传三平台桌面产物与 `SHA256SUMS.txt`（D29）

**v0.5.1（已发布）**

- [x] D30 修复 XLSX 同位置对账漏比，定位参与方、工作表、坐标及表头错误。
- [x] D31 统一内存、流式和自动模式的 CSV / TSV 表头与记录读取规则。
- [x] D32 通过 `recon-diff gui --self-test` 自检桌面对账与导出。
- [x] D33 在 PyPI 与 GitHub Release 发布 `v0.5.1`。

**v0.6.0（开发中）**

- [x] D34 [桌面表格预览](docs/desktop.md#表格预览)：切换工作表，查看正式对账读取器识别的各数据块及异常原因。
- [ ] D35 点选数据块、主键和值列，运行前检查各方是否对齐。
- [ ] D36 在桌面运行批量任务并查看逐项报告。
- [ ] D37 完成兼容性与三平台验证，发布 `v0.6.0`。

## 许可、贡献与文档

- 许可证：[Apache-2.0](LICENSE)
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)
- 完整 FAQ：[docs/faq.md](docs/faq.md) ｜ English FAQ：[docs/faq.en.md](docs/faq.en.md)
- 反馈与脱敏指南：[docs/feedback.md](docs/feedback.md)
- 发布后运营手册（维护者）：[docs/operations.md](docs/operations.md)
- 配置说明：[docs/config.md](docs/config.md)
- 桌面版指南（Windows / Linux / macOS 独立程序）：[docs/desktop.md](docs/desktop.md)
- 工作流指南（多方对账 / 基线对比 / 周报 / 数据块）：[docs/workflows.md](docs/workflows.md)（[English](docs/workflows.en.md)）
- 插件开发（自定义归因规则）：[docs/plugins.md](docs/plugins.md)（[English](docs/plugins.en.md)）
- 示例一（GMV / 过滤 + 币种）：[examples/gmv-recon/README.md](examples/gmv-recon/README.md)
- 示例二（订单 / 列名映射 + 粒度）：[examples/orders-recon/README.md](examples/orders-recon/README.md)
- 示例三（表格数据块 / 同位置多块）：[examples/blocks-recon/README.md](examples/blocks-recon/README.md)
- 示例四（批量对账）：[examples/batch-recon/README.md](examples/batch-recon/README.md)
- 示例五（自定义归因规则插件）：[examples/plugin-rule/README.md](examples/plugin-rule/README.md)
- 合成对账基准：[examples/benchmarks/README.md](examples/benchmarks/README.md)
- PyPI：[pypi.org/project/recon-diff](https://pypi.org/project/recon-diff/)
- GitHub Release：[v0.5.1](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1)（历史版本：[v0.5.0](https://github.com/emmy470/recon-diff/releases/tag/v0.5.0)、[v0.4.0](https://github.com/emmy470/recon-diff/releases/tag/v0.4.0)、[v0.3.0](https://github.com/emmy470/recon-diff/releases/tag/v0.3.0)、[v0.2.0](https://github.com/emmy470/recon-diff/releases/tag/v0.2.0)、[v0.1.0](https://github.com/emmy470/recon-diff/releases/tag/v0.1.0)）
- 更新日志：[CHANGELOG.md](CHANGELOG.md)
- GitHub Action 使用指南：[docs/github-action.md](docs/github-action.md)
- 中文长文（两张报表为什么对不上）：[docs/articles/why-reports-disagree.zh.md](docs/articles/why-reports-disagree.zh.md)
- English long-form article (why two reports disagree): [docs/articles/why-reports-disagree.md](docs/articles/why-reports-disagree.md)
- English README：[README.en.md](README.en.md)

### 作者与致谢

- **作者**：GitHub：https://github.com/emmy470 ｜ Gitee：https://gitee.com/KingSleyF
- 感谢 `pydantic`、`pandas`、`openpyxl`、`typer`、`rich`、`rapidfuzz`、`duckdb` 等开源依赖的作者，以及所有提交 Issue 与建议的使用者。
