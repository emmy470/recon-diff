# 多方对账、基线对比与周报（v0.4）

本页说明 `recon-diff` v0.4 新增的三个周期化对账子命令：`multi`（A/B/C 多方交叉核对）、`baseline`（两份差异结果的基线对比）与 `weekly`（多快照周报）。三个命令都只读写本机文件，不联网、不执行任意 SQL；标准输出支持 `--format text | md | json`，`--out DIR` 写出对应报告。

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
