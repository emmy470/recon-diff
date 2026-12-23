# 常见问题（FAQ）

本页汇总 `recon-diff` 的常见问题（当前正式版 `0.5.0`，包含只读 DuckDB / Parquet 适配、大文件精确流式引擎、多方对账 / 基线对比 / 周报、表格数据块识别、批量对账与自定义归因规则插件，以及 Windows / Linux / macOS 桌面图形界面与独立可执行程序），覆盖隐私边界、输入格式、归因口径、性能、CI 集成与反馈方式。字段与默认值以 [配置说明](config.md) 为准，桌面版见 [桌面版指南](desktop.md)，多方对账 / 基线对比 / 周报 / 数据块见 [工作流指南](workflows.md)，插件开发见 [插件指南](plugins.md)，GitHub Action 细节见 [GitHub Action 指南](github-action.md)，完整背景见长文[两张报表对不上时，先分清“差在哪”和“为什么差”](articles/why-reports-disagree.zh.md)。English version: [FAQ (English)](faq.en.md).

## 数据会上传到云端吗？隐私边界是什么？

核心 CLI 不发起任何网络请求，也不引入 HTTP 客户端依赖。`compare`、`explain`、`init` 只读写你在本机或 runner 上显式指定的文件；输入报表不会离开当前机器。

在 GitHub Actions 中使用复合 Action 时，需要区分两层：

- 对账子进程仍然只做本地文件读写，且 Action 在启动它之前会移除 `GITHUB_TOKEN`、`GITHUB_ENV`、`GITHUB_OUTPUT`、`GITHUB_PATH`、`GITHUB_STEP_SUMMARY` 与 Actions 运行时令牌变量；
- Action 本身会把生成的 Markdown 报告写入 Job Summary、通过 `actions/upload-artifact` 上传四件套，并在 `comment: true` 时把报告正文发送到当前仓库的 Pull Request 评论 API。这些内容对仓库读者（以及按仓库权限可见的人）是可读的。

因此不要把未脱敏的真实明细交给公开仓库的评论、artifact 或日志。脱敏清单见 [反馈与脱敏指南](feedback.md)。

## 支持哪些输入格式、编码与 Excel 多工作表？

支持 CSV、TSV 与 Excel（`.xlsx`）；v0.2 起新增 `.parquet` 文件，以及 `.duckdb` / `.ddb` 数据库中的表或视图。

- 所有单元格按字符串读入，不做隐式数值或日期转换；空单元格保留为空字符串 `""`。XLSX 的数值单元格会转成最短十进制字符串（如 `12.3`、`100`）。
- Parquet 与 DuckDB 表 / 视图同样统一转换为字符串（`NULL` → `""`，布尔 → `true` / `false`，`DECIMAL` 保留标度，日期时间用 ISO 形式），需要安装可选依赖 `pip install "recon-diff[duckdb]"`；数据库表 / 视图通过 `left.table` / `right.table` 或 `--left-table` / `--right-table` 指定（只接受表名或 `schema.table`，不执行任意 SQL）；数据库以只读方式打开并禁用外部访问。
- CSV / TSV 自动编码探测顺序：UTF-8 BOM → `utf-8-sig`；UTF-16 BOM → `utf-16`；严格 UTF-8 可解码 → `utf-8`；GB18030（兼容 GBK / GB2312）可解码 → `gb18030`；都不行则报错并要求显式指定 `encoding`。
- 分隔符自动判断：`.tsv` 默认制表符、`.csv` 默认逗号，表头中 `,`、`\t`、`;`、`|` 出现次数严格更多的候选会覆盖默认值。
- 表头后的每行字段数必须与表头一致；多了或少了都会报 `InputError` 并指出行号。空表头、`Unnamed: N` 占位列名与重复列名也会直接报错。
- XLSX 默认读取第一个工作表；可用 `left.sheet` / `right.sheet` 指定工作表名称或 0 起始索引，找不到时错误信息会列出可用工作表名。空工作表、空表头、重复表头与损坏文件都会报错。

CSV、XLSX、Parquet 与 DuckDB 数据源都没有做业务类型推断：金额、日期是否相等由后续归一化与比较逻辑决定。v0.2 的流式引擎支持 CSV / TSV / Parquet / DuckDB 表或视图（仅 exact 主键）；XLSX 与 `fuzzy` 仍使用内存引擎。

## 归因结果准吗？是自动判决吗？

归因是**候选归因 + 证据 + 解释金额 + 核对建议**，不是自动判决，也不会替业务口径做最终认定。

每条差异项最多被首条认领它的规则计入，不会重复计入多条归因；候选按解释金额（绝对值）降序排列，同额时按 `explain.rules` 中的顺序，`top_k` 默认只展示前 10 条。报告会明确列出未覆盖的差异项与残差；没有规则能解释时，残差保持原样，不会为了“解释率好看”硬凑一条归因。

配置声明越完整，规则越容易给出有意义的证据：时间列、时区、过滤条件、币种列、汇率、基准币种、对账截止时刻、占比阈值与舍入上限都在 [配置说明](config.md) 中声明；写错字段名会直接报错并指出字段路径。v0.1 不提供自定义规则插件 API，但可以用 `explain.rules` 选择启用哪些内置规则；需要新规则时请按 feature request 模板提交一个合成案例。

## 内置了哪些归因规则？解释率和残差怎么算？

当前版本内置 7 条规则：

- `filter_membership`：缺失或新增行集中在某个分类列（状态 / 类别 / 标记）的同一取值，且该取值在另一侧几乎不出现；
- `time_window`：差异行集中在同一小时或日切边界附近，或变更行左右时间存在系统性偏移；需要声明时间列与日切边界分钟数；
- `currency`：变更行左右币种不同，按配置汇率折算到基准币种后各值列一致；需要币种列与汇率表；
- `dedup_key`：同一主键一侧多出的行是整行重复；
- `grain`：同一主键两侧行数不同（如汇总表对明细表），多出的不是整行重复，且主金额合计相等；
- `rounding`：变更行全部值列的绝对差额不超过 `rounding_cap`（默认 `max(0.5, 20 × abs_tolerance)`）；
- `late_arrival`：缺失或新增行的时间晚于配置的对账截止时刻 `cutoff`；需要声明时间列与截止时刻。

口径说明：

- **解释金额**是已采纳归因覆盖的差异项绝对金额之和；**已解释净额**是这些差异项的带符号金额之和；
- **解释率** = `已解释绝对金额 / 绝对差额`；
- **绝对差额** = 全部差异项的绝对金额之和；它不一定等于「总差额（右 − 左）」的绝对值。例如一增一减时净差额可以是 `0.00`，但绝对差额仍大于 0；
- **残差绝对额** = `max(绝对差额 − 已解释绝对金额, 0)`；**残差净额** = `总差额 − 已解释净额`；未被任何归因覆盖的差异项会以 `residual_item_ids` 列出。

以合成示例 `examples/gmv-recon` 为例：净差额 `-4830.00`、绝对差额 `4830.00`；`filter_membership` 解释 `3000.00`，`currency` 解释 `1830.00`，合计解释率 100%，残差 `0.00`。而 `examples/orders-recon` 净差额为 `0.00`、绝对差额为 `3200.00`，由 `grain` 解释 100%。

## 为什么空值默认算差异？容差边界怎么比较？

空值记号包括：空字符串、`-`、`--`、`na`、`n/a`、`null`、`none`、`nan`、`nil`（比较前会去首尾空白、全角转半角并转小写）。

- 默认 `comparison.null_equal: false`：两侧都为空也算差异；设为 `true` 后两侧都为空视为相同。一侧为空、另一侧非空始终算差异。
- `abs_tolerance` 默认 `0.01`：`|右 − 左| <= abs_tolerance` 视为相同，**等于容差也算相同**。
- `rel_tolerance` 默认 `0.0`，`pct_tolerance` 默认 `0.0`；有效相对容差取 `max(rel_tolerance, pct_tolerance / 100)`，满足 `|右 − 左| <= 有效相对容差 × max(|左|, |右|)` 视为相同。
- `decimal_places` 默认 `2`：比较前按 `ROUND_HALF_UP` 保留到该小数位；设为 `null` 表示不预先舍入。
- 能解析为数值的写法包括千分位（`1,234.56`）、全角数字、货币符号前缀、会计括号负数 `(123.45)` 与 Unicode 减号；任一侧不能解析为数值时按去首尾空白后的字符串比较。

优先级固定为：**CLI 显式参数 > 配置文件 > 内置默认值**。`--null-equal` / `--no-null-equal` 会显式覆盖配置值。

## 主键重复、一对多粒度、值列名不同怎么处理？

- 主键支持复合列与归一化 `trim` / `width` / `case` / `number`，主键列不能为空或重复。
- **同一主键两侧行数不一致**（粒度拆分或重复键）时，该主键下的所有行都会进入缺失 / 新增，不会强行一一配对；`grain`、`dedup_key` 等规则用于判断这是粒度差异还是重复数据。
- **同一主键两侧行数相同且大于 1** 时，先按值完全相等配对为一致行，剩余按原顺序配对为变更行。对账前仍建议确认两侧粒度与去重口径一致。
- **左右值列名不同**时，在配置中用 `left.value_columns` 与 `right.value_columns` 按位置一一配对，第一对是主金额列；必须两侧同时声明且数量一致。命令行 `--value` 会整体覆盖值列声明，且同时作用于左右两侧同名列。
- 两侧都不声明值列时，自动取两侧同名的公共列（排除主键列）。
- `fuzzy` 主键模式先做 exact 精确匹配，再对两侧未命中的主键用 `rapidfuzz.fuzz.ratio` 计算相似度，`>= 90` 的候选按相似度降序贪心配对。fuzzy 需要可选依赖：`pip install "recon-diff[fuzzy]"`；未安装时会报配置错误并提示该安装命令。

## 能处理多大文件？性能如何？

v0.1 的验收目标是 100 万行 × 2 文件（5 列）exact 模式 `<= 3 分钟`；开发机上的 100 万行 exact 性能测试约 14 秒。这个数字只代表该开发机和该测试数据，不作为普遍性能承诺；实际耗时取决于机器、列数、主键分布与规则配置。

v0.1 使用 pandas 在内存中处理，没有固定文件大小上限：可用内存、列数与行数共同决定能否跑动。v0.2 新增流式精确引擎：分块读取 CSV / TSV / Parquet / DuckDB 表，暂存到临时 DuckDB 后按归一化主键排序归并，不要求两侧全表同时驻留内存；可用 `--stream` 或配置 `engine: stream` 强制启用，`engine: auto` 在 exact 主键、两侧为可流式格式、两文件合计 ≥ 32 MiB 且已安装 `duckdb` 时自动选择流式。20 万行合成 CSV 慢测通过（仅作回归验证）。`fuzzy` 与 XLSX 仍使用内存引擎；大文件建议减少无关列、确认可用内存或分批处理，`fuzzy` 模式需要两两相似度计算，通常更慢。

## 支持哪些 Python 版本和平台？怎么安装？

需要 Python 3.11 或更新版本。推荐用 pipx 或 uv 安装到独立环境：

```shell
pipx install recon-diff
recon-diff --version
```

也可以 `uv tool install recon-diff` 或 `pip install recon-diff`；需要 fuzzy 主键匹配时安装 `pip install "recon-diff[fuzzy]"`，需要 Parquet / DuckDB / 流式能力时安装 `pip install "recon-diff[duckdb]"`。GitHub Action 会在 runner 中自行安装本包与 `[fuzzy,duckdb]` 依赖（自 v0.2 起；`v0.1.0` 标签仍只安装 `[fuzzy]`），不要求仓库事先安装。

仓库 CI 在 Ubuntu / Windows × Python 3.11 / 3.12 上运行单测与打包冒烟；Action 自测覆盖 Ubuntu / Windows / macOS。Windows PowerShell 的续行符是反引号 `` ` ``（macOS / Linux 用 `\`）；CSV / TSV 的 GBK（GB18030）编码可以自动探测，也可以在 `left.encoding` / `right.encoding` 中显式指定。详细文档目前以简体中文为主，英文入口见 [README.en.md](../README.en.md) 与 [English FAQ](faq.en.md)。

## 退出码 0 / 1 / 2 是什么意思？如何作为 CI 门禁？

| 退出码 | 含义 |
| --- | --- |
| `0` | 两份报表无差异，或全部差异都落在容差内 |
| `1` | 存在差异（可直接作为 CI 门禁） |
| `2` | 配置或输入错误（YAML 字段、参数、CSV / TSV / XLSX 读取等） |

`recon-diff compare --left ... --right ... [--config ...] [--out DIR]` 存在差异时返回 `1`，无差异返回 `0`，错误返回 `2`。`--out DIR` 会一次写出 `report.md`、`report.html`、`diff.xlsx`、`diff-result.json` 四件套；`recon-diff explain --diff-result FILE [--config FILE]` 可对已有 JSON 重新归因，不必重读原始报表；`recon-diff init` 生成带注释的配置模板（`--force` 覆盖）。

在 CI 中可以直接运行 CLI 并根据退出码阻断，也可以使用复合 GitHub Action 自动写 Job Summary、上传 artifact 与更新 PR 评论，详见 [GitHub Action 指南](github-action.md)。

## GitHub Action 里 `fail_on: never` 和 `has_differences` 有什么区别？PR 评论为什么没出现？

- `fail_on: difference`（默认）在存在差异时让步骤以退出码 `1` 失败；`fail_on: never` 只把差异的退出码 `1` 折算为 `0`，配置或输入错误 `2` 仍会失败。
- `has_differences` 只表示本次对账是否发现差异，不受 `fail_on` 影响；因此 `fail_on: never` 下仍会得到 `has_differences=true`，不会把“有差异”伪装成“没问题”。
- `comment: true` 只在 `pull_request` 事件生效，且需要工作流具备 `pull-requests: write` 权限；Action 会查找由 `github-actions[bot]` 发布且包含 `<!-- recon-diff-report -->` 标记的评论并更新，找不到才新建，超过 60,000 字符会截断。动手写评论失败（包括 fork PR 只读 token 或权限不足）只打印 warning，不影响对账退出码。
- fork PR 的 `GITHUB_TOKEN` 通常只读；此时请看 Job Summary 或下载 artifact，不要为了评论权限在不可信代码上改用 `pull_request_target`。
- Job Summary 中超过 900,000 字节的报告会按 UTF-8 边界截断并提示完整文件路径；四件套 artifact 仍会按 `always()` 上传（可用 `upload_artifacts: false` 关闭）。

## 怎么复现官方示例和 20 组基准？20/20 命中是什么意思？

在仓库根目录（Windows PowerShell）运行：

```powershell
.\.venv\Scripts\recon-diff.exe compare `
  --left examples/gmv-recon/left.csv `
  --right examples/gmv-recon/right.csv `
  --config examples/gmv-recon/config.yaml `
  --out out/gmv-recon
```

`examples/gmv-recon` 为合成数据（左 11 行、右 7 行，匹配 7 行、一致 5 行，差异 6 项：缺失 4 / 变更 2），退出码 `1`，净差额 `-4830.00`、绝对差额 `4830.00`，归因为 `filter_membership`（`3000.00`）与 `currency`（`1830.00`），残差 `0.00`。`examples/orders-recon` 演示值列名映射与 `grain`，净差额 `0.00`、绝对差额 `3200.00`。20 组合成基准位于 `examples/benchmarks/`，全部由 `scripts/generate_benchmarks.py` 生成并在测试中复算。

**20/20 归因命中是作者对自身规则的回归验证，不是外部用户采用报告，也不是对任意真实数据的准确率承诺。** 基准中 `case-15-random-unexplained` 保持 100% 残差，用来验证规则不会硬凑解释；`case-16` / `case-17` 覆盖混合归因，`case-14` / `case-19` 覆盖无差异场景。仓库当前还没有外部公开用户案例，欢迎提交脱敏或合成的真实使用案例（见 [反馈与脱敏指南](feedback.md)）。

## 配置里写错字段名会怎样？CLI 参数和配置文件谁优先？

所有配置层级都禁止未知字段（pydantic `extra="forbid"`）：拼错字段名、类型错误或非法取值会直接抛出 `ConfigError`，错误信息形如 `字段路径: 原因`，CLI 打印提示并以退出码 `2` 结束，不会悄悄回退默认值。

参数优先级是 **CLI 显式参数 > 配置文件 > 内置默认值**：`--key` 整体覆盖 `key.columns`，`--value` 整体覆盖值列（左右同名），`--key-mode` 覆盖 `key.mode`，`--stream` / `--no-stream` 覆盖 `engine`（`stream` / `memory`），`--left-table` / `--right-table` 覆盖 `left.table` / `right.table`，`--trim` / `--ignore-case` / `--normalize-width` 与配置中的 `normalize` 合并去重。`left.file` / `right.file` 只作说明用途，实际读取路径始终由 `--left` / `--right` 决定。

用 `recon-diff explain --diff-result FILE --config FILE` 重新归因时，配置里非空的 `left` / `right` 口径声明（时间列、时区、币种列、过滤条件）与整个 `explain` 段会覆盖 `diff-result.json` 中的上下文；`comparison` 仍沿用 `diff-result.json` 的快照。

## 和 `metriccontract`、其他 diff 工具及 Excel 是什么关系？

`metriccontract` 管 SQL 口径定义，`recon-diff` 管两份已导出报表的差异定位与归因，是同一主题下互相独立、可配合使用的工具。`recon-diff` 不连接数据库、不替代事前数据质量断言（如 Great Expectations / Soda Core / dbt tests），也不替代 CDC 或行级 diff 工具；它面向的是“报表已经导出、两边数字对不上”这一层问题。与 Excel 透视表 / 条件格式相比，它可复用、可版本化、可接入 CI，并输出可复核的四件套报告与机器可读 JSON。

详细对比表见 [README 的「与其他方案的差异」](../README.md#与其他方案的差异)。

## 发现 bug、想提交真实对账案例或新规则需求，怎么反馈？

请按 [反馈与脱敏指南](feedback.md) 提交；仓库提供 Bug report、Feature request 与 Reconciliation case 三种 Issue 表单（表单字段为英文）。提交前请先阅读本 FAQ 并搜索已有 Issue。

公开 Issue、PR 评论与附件对仓库读者可见，提交前必须移除真实客户名、订单号、手机号、内部库表名、连接串、token、cookie、内部 URL 等敏感信息；最好用最小化的合成数据复现。安全漏洞请使用 GitHub Security Advisory 私密报告，不要公开贴出利用细节。当前版本为 `0.5.0`，请附上 `recon-diff --version`、操作系统与 Python 版本（桌面版请注明 Windows / Linux / macOS 与版本号）、复现命令或界面操作步骤、期望结果、实际结果与退出码。

```shell
recon-diff --version
```

若愿意分享真实使用案例，请在脱敏或完全合成后提交，并说明场景、数据粒度、实际归因与残差、以及你觉得缺失的规则或口径。只有提交者明确同意后，维护者才会在文档或文章中引用脱敏案例；作者自测和 20 组合成基准不会计为外部案例。
