# 多方对账、基线对比、周报、数据块与批量对账（v0.4–v0.5）

本页说明 `recon-diff` v0.4 新增的三个周期化对账子命令：`multi`（A/B/C 多方交叉核对）、`baseline`（两份差异结果的基线对比）与 `weekly`（多快照周报），以及 v0.5 的表格数据块识别与同位置多块对比、批量对账 `batch`。所有命令都只读写本机文件，不联网、不执行任意 SQL；标准输出支持 `--format text | md | json`，`--out DIR` 写出对应报告。

## 1. 多方对账：`recon-diff multi`

当同一指标来自三张或更多报表（例如 BI 导出、数仓 ADS、财务台账）时，`multi` 按统一主键把各方对齐，给出**两两差异矩阵**与**逐主键一致性**结论：

- **完全一致**：该主键在每一方都存在，且各方的行数与值列在容差内一致（同一主键多行时按可配对的多重集比较，行顺序不影响结论）。
- **部分缺失**：至少一方缺少该主键；缺失方列表与各方行数写入问题清单。
- **值冲突**：各方都有该主键，但值列不同或行数不同；清单会给出相对第一方的差异明细（例如 `C：amount: 200 → 250（差额 +50.00）`）。

### 1.1 用法

```powershell
recon-diff multi `
  --input "A=examples/gmv-recon/left.csv" `
  --input "B=examples/gmv-recon/right.csv" `
  --input "C=exports/c.csv" `
  --key order_id `
  --value amount `
  --out out/multi
```

`--input` 可重复，至少 2 个，格式为 `NAME=PATH`（省略 `NAME=` 时取文件名主干）；参与方名称必须唯一。每个输入支持 CSV / TSV / XLSX / Parquet / DuckDB 表或视图：

- DuckDB 输入用 `--table NAME=TABLE` 指定表或视图名（`schema.table` 也可）；
- XLSX 输入用 `--sheet NAME=SHEET` 指定工作表名或索引；
- 其余读取规则（编码探测、分隔符、只读边界）与 `compare` 一致。

`--value` 省略时，自动取**所有参与方同名的公共列**（排除主键列），并把所有参与方都能解析为数值的列排在前面；第一列值列作为「主金额列」，用于各方主金额汇总与差额展示。主键匹配固定为 exact（归一化用 `--trim` / `--ignore-case` / `--normalize-width`），容差与空值策略用 `--abs-tolerance` / `--rel-tolerance` / `--null-equal` / `--no-null-equal`。

### 1.2 输出与退出码

- 标准输出：`--format text` 打印摘要、概览、两两矩阵与问题清单（默认最多显示前 10 项问题）；`md` 输出 Markdown；`json` 输出 `multi-result.json` 同构负载。
- `--out DIR` 写出 `multi-report.md`、`multi-report.html`（单文件内联样式、零外链）与 `multi-result.json`（`schema_version: 1`、`tool`、`tool_version`、`multi_result`）。
- 退出码：`0` = 所有参与方在所有主键上一致；`1` = 存在部分缺失或值冲突；`2` = 参数或输入错误。

口径提示：两两矩阵中的 `新增` 指右方多出、`缺失` 指左方多出（左 / 右按参与方输入顺序），`总差额（右−左）` 与 `compare` 的符号约定一致。`multi` 只做交叉核对与金额汇总，不运行 7 条归因规则；需要归因时请对关键两方使用 `recon-diff compare`。

## 2. 基线对比：`recon-diff baseline`

把旧快照（例如昨天）与新快照（例如今天）的 `diff-result.json` 放在一起比较，回答三个问题：哪些差异是**新增**的、哪些**已解决**、哪些**持续存在**。

### 2.1 用法

```powershell
recon-diff baseline `
  --previous out/2026-12-20/diff-result.json `
  --current  out/2026-12-21/diff-result.json `
  --out out/baseline
```

两份输入必须是 `recon-diff compare` / `explain` 写出的 `diff-result.json`，且口径兼容：**主键列、主键匹配模式与值列对必须一致**，否则直接以退出码 `2` 报错并说明差异，不会悄悄混比不同口径。

### 2.2 差异身份与状态口径

- 差异项身份使用 `(kind, key, 同键同类出现序号)` 而不是位置型 `item_id`，因此行顺序变化或文件重排不会把持续差异误判成「已解决 + 新增」；同一主键有重复差异行时按出现次序编号。
- **新增差异**：只在当前快照出现；**已解决差异**：只在旧快照出现；**持续差异**：两份快照都存在，并给出旧差额、新差额与差额变化（`新 − 旧`）。
- 持续差异会标记 `amount_changed`（主差额按两位小数比较发生变化）与 `detail_changed`（说明文本变化），报告中单列「持续差异中发生变化」数量。
- 若两份快照都执行过归因，按规则汇总 `explained_amount`：给出每条规则旧 / 新解释金额、变化与 `new` / `resolved` / `persistent` 状态；任一份快照未执行归因（`--no-explain`）时不做规则比较并明确提示。

### 2.3 输出与退出码

- 标准输出：`--format text` 打印摘要、概览、差异项变化与归因规则变化（默认最多显示前 10 项差异）；`md` / `json` 分别输出 Markdown 与 `baseline-result.json` 同构负载。
- `--out DIR` 写出 `baseline-report.md`、`baseline-report.html`、`baseline-result.json`（`schema_version: 1`、`baseline_result`）。
- 退出码：`0` = 没有新增差异（允许存在持续差异或已解决差异）；`1` = 存在新增差异；`2` = 参数、输入或口径兼容性错误。适合做「今天不能比昨天多出新差异」的巡检门禁。

## 3. 周报：`recon-diff weekly`

把一周内多份 `diff-result.json` 快照按顺序汇总成一份周报，回答四个问题：逐期差异怎么变、相邻两期新增 / 已解决 / 持续了哪些差异、哪些主键反复出现、哪些归因规则在持续解释差异。

### 3.1 用法

```powershell
recon-diff weekly `
  --input "2026-12-20=out/2026-12-20/diff-result.json" `
  --input "2026-12-21=out/2026-12-21/diff-result.json" `
  --input "2026-12-22=out/2026-12-22/diff-result.json" `
  --out out/weekly
```

也可以直接扫描目录：

```powershell
recon-diff weekly --dir exports/weekly --out out/weekly
```

- `--input` 可重复，至少 2 份 `diff-result.json`，格式为 `LABEL=PATH`；省略 `LABEL=` 时，文件名为 `diff-result.json` 取所在目录名，否则取文件名主干。标签必须唯一，按传入顺序排列。
- `--dir DIR` 递归查找该目录下所有 `diff-result.json`，按相对路径字典序排列；标签取相对父目录路径（直接位于根目录的文件取根目录名）。`--input` 与 `--dir` 可同时使用：先按传入顺序追加 `--input`，再追加目录扫描结果。
- 全部快照必须口径一致：**主键列、主键匹配模式与值列对必须一致**，否则以退出码 `2` 报错并指出不兼容的标签。

### 3.2 统计口径

- **快照概览**：每份快照的差异数、新增行 / 缺失行 / 变更行、净差额（右−左）、绝对差额与归因解释率（未归因显示 `—`）。
- **相邻期变化**：对每对相邻快照复用基线对比的稳定身份 `(kind, key, 同键出现序号)`，给出新增差异、已解决、持续差异、持续中金额或说明变化数，以及绝对差额 / 净差额变化；行序变化不影响结论。
- **最新一期新增差异**：最后一对相邻快照中判定为「新增差异」的明细（类型、主键、差额、说明）。
- **高频差异主键**：在至少 2 份快照中以相同稳定身份出现的差异项，给出出现快照数、持续期数（在相邻期中均为持续差异的期数）、最新差额、累计绝对差额与最大绝对差额；按出现快照数、持续期数、累计绝对差额降序排列。
- **归因规则累计**：对已执行归因的快照按规则汇总解释金额（出现快照数、累计解释金额、最新一份已归因快照中的解释金额）；部分快照未归因时只汇总已归因快照并在报告中提示，全部未归因时明确说明无法汇总。
- 报告中的「相邻期新增合计 / 已解决合计 / 持续合计」为各相邻期计数之和；同一差异可在多期重复计入持续，「持续差异中发生变化合计」同理。

### 3.3 输出与退出码

- 标准输出：`--format text` 打印摘要、概览、快照概览、相邻期变化、最新一期新增差异（默认最多 10 项）、高频差异（默认最多 10 项）与归因规则累计；`md` / `json` 分别输出 Markdown 与 `weekly-result.json` 同构负载。
- `--out DIR` 写出 `weekly-report.md`、`weekly-report.html`（单文件内联样式、零外链）与 `weekly-result.json`（`schema_version: 1`、`weekly_result`）。Markdown / HTML 中最新一期新增差异与高频差异最多显示前 20 项，完整清单在 `weekly-result.json`。
- 退出码：`0` = 所有相邻期都没有新增差异（允许持续差异与已解决差异）；`1` = 至少一对相邻期存在新增差异；`2` = 参数、输入或口径兼容性错误。周报门禁关注「整周是否出现过新增差异」，因此即使最后一期没有新增，只要周内某相邻期出现过新增也会返回 `1`。

## 4. 表格数据块与同位置多表对比（v0.5）

实际拿到的报表未必从第 1 行、第 1 列开始放数据：上方可能有标题 / 说明行，左侧可能留空列，一张工作表里还可能上下 / 左右放多个数据块。v0.5 起 `compare` 与 `multi` 读取 XLSX / CSV / TSV 时默认自动识别数据块，并支持按坐标或序号指定数据块；`multi --by-block` 还可以只在**同位置数据块**之间做多表对比。

### 4.1 自动识别规则

CSV / TSV 使用同一个读取器分批解析单个数据块。内存与流式对账都能识别带单格标题、分隔符补齐标题、左右空列和引号内换行的文件。[跨格式示例](../examples/blocks-recon/README.md)中两侧表头均位于 `B4`。

XLSX 按以下规则识别工作表内的多个数据块。

- 被整行空白或整列空白分隔的连续非空区域视为不同数据块；只占一个单元格的标题 / 说明区域不构成数据块。
- 每个块顶部未占满表格宽度的标题 / 说明行会被跳过，取块内第一行跨度 ≥ 最宽行 90% 的行作为表头（最多向下检查前 8 个非空行）。
- 块坐标使用 1 起始的 Excel 绝对坐标：`anchor` 是表头行 + 起始列（如 `B4`），元信息同时记录 `start_row` / `start_column` / `end_row` / `end_column`、`index` 与 `count`。
- 有效数据块优先选择含数据行的块；只有表头的块仅在整张表都没有数据行时参与选择。空列名、占位列名与重复列名仍直接报错并给出可用块坐标。

块选择器 `block` 的取值：`auto`（默认，首个含数据行的块）、`none`（关闭识别，沿用第 1 行表头 / A1 起始）、正整数序号（按表头行从上到下、起始列从左到右）或 A1 坐标（如 `F4`，必须正好命中某个块的表头行与起始列）。

### 4.2 `compare`：分别选择左右数据块

```powershell
recon-diff compare `
  --left examples/blocks-recon/left.xlsx `
  --right examples/blocks-recon/right.xlsx `
  --left-block F4 --right-block F4 `
  --key sku --value qty `
  --out out/blocks
```

- 命令行用 `--left-block` / `--right-block`，配置文件用 `left.block` / `right.block`；命令行优先。取值同样支持 `auto` / `none` / 序号 / A1 坐标。
- 默认 `auto` 会跳过标题行与前置空列，直接读首个数据块；旧版 A1 起始且第 1 行为表头的文件结果不变。
- CSV / TSV 显式使用 `--stream` 时，两侧可分别设置 `auto` 或 `none`。按序号或坐标选择数据块需要内存引擎，显式 `--stream` 时退出码为 `2`。Parquet / DuckDB 仅支持 `auto` 和 `none`。

### 4.3 `multi`：按同位置数据块交叉核对

```powershell
recon-diff multi `
  --input "BI=examples/blocks-recon/left.xlsx" `
  --input "DW=examples/blocks-recon/right.xlsx" `
  --key id `
  --by-block `
  --block-key F4=sku `
  --block-value F4=qty `
  --out out/blocks-multi
```

- `--block NAME=VALUE`：为单个参与方选择数据块（`auto` / `none` / 序号 / A1 坐标），适用于只核对某一方某个块的场景；不能与 `--by-block` 同时使用。
- `--by-block`：识别每个参与方的全部数据块，按**表头行与起始列完全相同的绝对坐标**配对；只有所有参与方都存在的同位置块才会进入比较。
- 含数据但表头无效（空列名 / 重复列名）的区域不会被静默跳过：`--by-block` 以退出码 `2` 报错，并逐项标明参与方、工作表、数据块坐标与原因（批量任务记录为错误任务，桌面端与 Action 同步提示）。确实缺少某个位置的块仍写入「未对齐数据块」（退出码 `1`）；若没有任何公共位置则退出码 `2`。用 `--block` 显式选择有效单块时不校验其他块，仍可独立对账。
- 不同位置的块即使表头与列完全相同也不会被强行配对；只在部分参与方出现的块写入「未对齐数据块」（列明已有方与缺少方），并使整体存在差异（退出码 `1`）；若没有任何一个位置被所有参与方同时拥有，则以退出码 `2` 报错并列出各方识别到的块坐标。
- 默认所有块共用全局 `--key` / `--value`；不同位置的表结构不同时，用 `--block-key ANCHOR=COL1,COL2` 与 `--block-value ANCHOR=COL1,COL2` 按块覆盖（ANCHOR 必须是 A1 坐标，如 `F4=sku`），未覆盖的块继续使用全局列。若某块缺少主键列，以退出码 `2` 报错并指出具体数据块坐标。
- 报告与 `multi-result.json` 增加 `mode: "by_block"`、`blocks[]`（每个同位置块独立的 `MultiResult`）与 `unmatched_blocks[]`；退出码口径不变：`0` 全部一致且无未对齐块、`1` 存在部分缺失 / 值冲突 / 未对齐块、`2` 参数或输入错误。

口径提示：同位置块对齐使用绝对坐标，不因某一方缺少前置空行 / 空列而自动平移；若两方报表的整体偏移不同，请先用 `--left-block` / `--right-block`（或对参与方用 `--block`）分别选中要比较的块。完整可复算示例见 [examples/blocks-recon/README.md](../examples/blocks-recon/README.md)，选择器与元信息细节见 [config.md](config.md) 第 3.3 节。

## 5. 批量对账：`recon-diff batch`（v0.5）

当需要定期跑一整个业务线的多组对账时，用一份 YAML 定义多个 `compare` / `multi` 任务，`recon-diff batch` 逐任务执行并汇总结果、退出码与产物。

### 5.1 用法

```powershell
recon-diff batch `
  --file examples/batch-recon/batch.yaml `
  --out out/batch
```

- `--file` / `-f`：批量对账 YAML 文件路径。
- `--out DIR`：可选。写出汇总报告 `batch-report.md`、`batch-report.html`（单文件内联样式、零外链）与 `batch-result.json`；每个任务的产物写到 `DIR/<out>/` 子目录（`out` 省略时用任务名）：`compare` 任务写出四件套，`multi` 任务写出三件套。不传 `--out` 时只执行并输出汇总，不写任何文件。
- `--fail-fast`：首个非零退出码任务执行完毕后停止，剩余任务标记为 `skipped`（不再读取文件或写出产物）。
- 默认行为：某个任务返回 `1`（存在差异）或 `2`（任务级错误）后继续执行后续任务，最后统一汇总；任务级错误不会打印 traceback，而是记录在该任务的 `error` 字段与报告「错误明细」中。
- 整体退出码：只要存在错误任务（`status: error`）为 `2`；否则只要存在差异任务（`status: differences`）为 `1`；全部一致为 `0`。批量 YAML 自身校验失败时直接以退出码 `2` 结束，不执行任何任务。

### 5.2 YAML 结构与字段

```yaml
version: 1
name: 示例批量对账                 # 可选，报告标题使用
tasks:                            # 至少 1 个任务，按顺序执行
  - name: GMV 归因对账             # 必填、批次内唯一；默认用作输出子目录
    command: compare              # compare（默认）| multi
    config: ../gmv-recon/config.yaml
    left: ../gmv-recon/left.csv
    right: ../gmv-recon/right.csv
    key: [order_id]               # 覆盖 config 的主键；也可写 "a,b"
    value: amount                 # 覆盖 config 的值列；也可写列表
    normalize: [trim]             # trim | width | case | number
    out: gmv                      # 可选，--out DIR 下的相对子目录
  - name: 同位置数据块多方对账
    command: multi
    inputs:                       # 至少 2 个 NAME=PATH
      - "BI=../blocks-recon/left.xlsx"
      - "DW=../blocks-recon/right.xlsx"
    key: id
    by_block: true
    block_keys:
      F4: [sku]                   # 也可写字符串 F4: sku
    block_values:
      F4: [qty]
    out: blocks-multi
```

通用字段：`name`（必填、唯一、不能含路径分隔符）、`command`（`compare` / `multi`）、`out`（输出子目录，必须是相对路径、不能包含 `..`，同一批次内不能重复）、`key` / `value`（字符串逗号分隔或字符串列表）、`abs_tolerance`、`rel_tolerance`、`null_equal`、`normalize`。

`compare` 任务字段（与 `recon-diff compare` 同名参数语义一致，任务字段优先于 `config`）：`config`（引用一份 `recon-diff.yaml`，可省略）、`left` / `right`（必填）、`left_table` / `right_table`、`left_block` / `right_block`、`engine`（`auto` / `memory` / `stream`）、`key_mode`（`exact` / `fuzzy`）、`no_explain`。不引用 `config` 时必须提供 `key`。

`multi` 任务字段（与 `recon-diff multi` 同名参数语义一致）：`inputs`（必填、至少 2 个 `NAME=PATH` 或裸路径）、`tables`（`NAME=TABLE` 列表）、`sheets`（`NAME=SHEET` 列表）、`blocks`（`NAME=VALUE` 列表）、`by_block`、`block_keys` / `block_values`（`数据块坐标: 列名或列名列表` 映射，仅与 `by_block: true` 同用，不能与 `blocks` 同用）、`key`（必填）。`multi` 任务不接受 `config` / `left` / `right` / `engine` / `key_mode` / `no_explain` 等 compare 专用字段；`compare` 任务也不能写 multi 专用字段，混用会在执行前以退出码 `2` 报出字段路径。

路径解析：`config` / `left` / `right` 以及 `inputs` 中的 `PATH` 若为相对路径，一律相对于**批量 YAML 所在目录**解析（不是进程当前目录）；`out` 相对于 `--out DIR`。因此整个批次目录可以连同配置与报表一起移动。

### 5.3 汇总报告与 JSON

- 终端（`--format text`）：摘要、概览、任务清单（序号 / 任务 / 命令 / 状态 / 退出码 / 摘要 / 输出目录）与错误明细；`md` / `json` 分别输出 Markdown 与 `batch-result.json` 同构负载。
- 任务状态：`ok`（退出码 0）、`differences`（退出码 1）、`error`（退出码 2）、`skipped`（`--fail-fast` 跳过的任务，`exit_code: null`）。
- `batch-result.json`：`schema_version: 1`、`tool`、`tool_version`、`batch_result`；其中 `batch_result.summary` 含 `total` / `succeeded` / `differences` / `errors` / `skipped` / `has_failures` / `stopped_early` / `exit_code`，`tasks[]` 含 `index` / `name` / `command` / `status` / `exit_code` / `summary` / `error` / `out_dir` / `metrics` / `files`。
- `compare` 任务的 `metrics` 含 `diff_count` / `added` / `removed` / `changed` / `total_rows_left` / `total_rows_right` / `matched_rows` / `unchanged_rows` / `total_amount_delta` / `total_abs_delta` / `explained_ratio`（未归因为 `null`）；`multi` 任务含 `total_keys` / `agree_keys` / `missing_keys` / `conflict_keys`，`by_block: true` 时另含 `matched_blocks` / `unmatched_blocks`。

完整可复算示例（compare + multi 共 4 个任务）见 [examples/batch-recon/README.md](../examples/batch-recon/README.md)。
