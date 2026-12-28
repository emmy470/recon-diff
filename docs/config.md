# recon-diff.yaml 配置说明

`recon-diff.yaml` 用来声明两份报表的「口径」：列映射、主键与归一化方式、容差、空值策略，以及归因引擎使用的参数。
配置是纯 YAML 文本，UTF-8 编码；`recon-diff init` 会生成一份带注释的模板（即 `src/recon_diff/templates/recon-diff.yaml.tpl`）。

## 1. 加载与优先级

- 配置文件必须存在、非空、顶层是映射（mapping），且是合法 UTF-8 与合法 YAML。
- 所有层级都禁止未知字段（`extra="forbid"`）：拼错字段名会直接报错，并给出出错字段路径，而不是悄悄回退默认值。
- 校验失败时抛出 `ConfigError`，错误信息形如 `字段路径: 原因`；CLI 捕获后打印中文提示并以退出码 `2` 结束。
- 参数优先级：**CLI 显式参数 > 配置文件 > 内置默认值**。
- `left.file` / `right.file` 仅作说明用途；实际读取的文件始终由命令行 `--left` / `--right` 决定。
- DuckDB 数据库文件（`.duckdb` / `.ddb`）的表 / 视图名由 `left.table` / `right.table` 或
  `--left-table` / `--right-table` 指定；显式命令行参数覆盖配置。

命令行开关与配置的对应关系：`--null-equal` / `--no-null-equal` 显式覆盖 `comparison.null_equal`
（不传时沿用配置文件或默认值）；`--trim` / `--ignore-case` / `--normalize-width` 与
`key.normalize` 合并去重；`--key` / `--value` 整体覆盖配置中的列声明（`--value` 为同名值列，
左右列名不同时请使用 `left.value_columns` / `right.value_columns`）。
`--stream` / `--no-stream` 显式覆盖 `engine`（分别为 `stream` / `memory`，不传时沿用配置或默认值）；
`--left-table` / `--right-table` 显式覆盖 `left.table` / `right.table`。

## 2. 顶层结构

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `version` | 整数 | `1` | 配置版本，目前只接受 `1` |
| `engine` | 字符串 | `auto` | 对账引擎：`auto` / `memory` / `stream`；`stream` 仅支持 exact 主键，且需要 `recon-diff[duckdb]` |
| `left` | 映射 | `{}` | 左表（通常为 BI 导出）的读取与口径声明 |
| `right` | 映射 | `{}` | 右表（通常为数仓 ADS）的读取与口径声明 |
| `key` | 映射或 `null` | `null` | 主键声明；为 `null` 时必须通过 `--key` 指定主键 |
| `comparison` | 映射 | 见下文 | 值比较的容差、空值与舍入策略 |
| `explain` | 映射 | 见下文 | 归因引擎参数 |

### 2.1 引擎选择（v0.2）

| 取值 | 行为 |
|---|---|
| `memory` | 使用 pandas 将两侧数据读入内存后比较；支持 exact / fuzzy 与全部输入格式（CSV / TSV / XLSX / Parquet / DuckDB 表或视图） |
| `stream` | 分块读取两侧数据并暂存到临时 DuckDB，按归一化主键排序后归并比较；支持 CSV / TSV / Parquet / DuckDB 表或视图，**仅支持 exact 主键**；`fuzzy` 会报 `ConfigError`，`.xlsx` 会报 `InputError` 并提示改用内存引擎；未安装 `duckdb` 时提示 `pip install "recon-diff[duckdb]"` |
| `auto` | 主键为 `exact`、两侧文件均为可流式类型（`.csv` / `.tsv` / `.parquet` / `.duckdb` / `.ddb`）、两侧 `block` 均为 `auto`、文件合计 ≥ 32 MiB 且可导入 `duckdb` 时使用 `stream`，其余情况使用 `memory` |

- 流式引擎不要求两张全表同时留在内存中，但差异清单、归因与报告仍会完整生成；临时 DuckDB 文件位于系统临时目录，对账结束即清理。
- 流式路径与内存路径保持同一套结果语义：主键归一化、重复键配对、容差 / 空值 / 舍入、`item_id` 排序、双侧画像、总金额与差额口径一致；`diff-result.json` 的 `schema_version` 仍为 `1`。
- 流式模式（含 `auto` 选中的流式路径）下，`CompareRun.left_table` / `right_table` 仅保留列名、读取元信息与总行数（`total_rows`），不保留全表行；四件套报告与 `explain` 不受影响。
- 32 MiB 是当前 `auto` 的内部阈值（实现常量，合成数据回归验证），不代表性能承诺；可用 `--stream` / `--no-stream` 或 `engine` 显式覆盖。
- 显式读取 Parquet / `.duckdb` / `.ddb` 时，即使 `engine: memory` 也需要安装 `recon-diff[duckdb]`；`auto` 的回退仅针对未安装依赖时是否自动选择流式，不会吞掉显式 DuckDB 数据源的缺依赖错误。

## 3. `left` / `right`（单侧配置）

`left` 与 `right` 字段完全相同：

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `name` | 字符串 | 文件名（不含扩展名） | 报告中展示的报表名称；空白字符串视为未设置 |
| `file` | 字符串 | `null` | 仅作说明的文件名，不参与实际读取 |
| `sheet` | 字符串或整数 | 第一个工作表 | 仅 `.xlsx` 使用：工作表名称，或 0 起始的索引 |
| `table` | 字符串 | `null` | 仅 `.duckdb` / `.ddb` 使用：要读取的表或视图名，可写 `schema.table`；不执行任意 SQL |
| `block` | 字符串或整数 | `auto` | 仅 `.xlsx` / `.csv` / `.tsv` 使用：数据块选择器 `auto` / `none` / 正整数序号 / A1 坐标（如 `C3`）；详见 3.3 节 |
| `encoding` | 字符串 | 自动探测 | 仅 CSV/TSV 使用：显式指定编码（如 `utf-8`、`gbk`）时跳过自动探测 |
| `delimiter` | 单字符字符串 | 自动判断 | 仅 CSV/TSV 使用：显式分隔符；制表符可写 `"\t"`、`"\\t"` 或 `tab` |
| `time_column` | 字符串 | `null` | 时间列名，供 `time_window` / `late_arrival` 归因使用 |
| `timezone` | 字符串 | `null` | IANA 时区名（如 `Asia/Shanghai`），用于解释和输出时间 |
| `filters` | 字符串列表 | `[]` | 该侧口径的过滤条件描述（如 `status in ('PAID','SHIPPED')`），供 `filter_membership` 归因作证据 |
| `currency_column` | 字符串 | `null` | 币种列名，供 `currency` 归因使用 |
| `value_columns` | 字符串列表 | `null` | 参与比较的值列；左右两侧必须同时声明且数量一致，按位置一一配对，第一对为主金额列；都留空则自动取两侧同名的公共列（排除主键列）；空列表 `[]` 非法 |

### 3.1 CSV / TSV 读取约定

- 所有单元格按**字符串**读入，不做隐式数值或日期转换；空单元格保留为空字符串 `""`。
- 列名去除首尾空白与 BOM；空列名、`Unnamed: N` 形式的占位列名、以及重复列名都会直接报 `InputError`。
- CSV / TSV 按一个数据块读取。`block: auto` 跳过前置空行和单格标题（含用分隔符补齐的标题），取首条至少有两个非空字段的记录作表头。单列表取首条含内容的记录作表头。`block: none` 直接使用首条非空记录作表头，保留全部列。
- 内存和流式读取都按表头的原始宽度逐条校验，再裁掉左右全空列。若空列名下出现数据，或记录字段数与表头宽度不同，程序报 `InputError` 并指出文件行号。流式引擎按批处理数据行。
- 块坐标按逻辑记录计行，引号内换行属于同一条记录。字段数错误按原文件的物理行号定位。可用 [B4 示例](../examples/blocks-recon/README.md)验证。
- 自动编码探测顺序：UTF-8 BOM → `utf-8-sig`；UTF-16 BOM → `utf-16`；严格 UTF-8 可解码 → `utf-8`；GB18030 可解码（兼容 GBK / GB2312）→ `gb18030`；否则报错并要求显式指定 `encoding`。
- `.tsv` 默认用制表符，`.csv` 默认用逗号。程序在开头 65,536 个字符的前 50 个非空行中统计引号外的 `,`、`\t`、`;`、`|`。仅当其他候选的单行最大出现次数更多时才替换默认分隔符。

### 3.2 XLSX 读取约定

- 默认读取第一个工作表；`sheet` 可指定名称或 0 起始索引，找不到时错误信息会列出全部可用工作表名。
- 所有单元格按字符串读入；数值单元格转为最短十进制表示（如 `12.3`、`100`），空单元格为 `""`。
- 默认启用数据块识别（`block: auto`）：按整行 / 整列空白切分连续非空区域，每个区域跳过顶部单格标题 / 说明行后取表头，得到 1 起始的绝对坐标（表头行、起始列、结束行、结束列）与块序号；`block: none` 时退回旧行为（第 1 行表头、A1 起始）。
- 空工作表、空表头、重复表头与损坏的 `.xlsx` 均报 `InputError`。

### 3.3 表格数据块识别（v0.5）

实际报表常在数据区上方放标题 / 说明行，或在左侧留空列，甚至在同一张工作表里上下 / 左右放多个数据块。`block` 选择器控制读取哪个块：

| 取值 | 含义 |
|---|---|
| `auto`（默认） | 自动识别并选择第一个含数据行的数据块；若所有块都只有表头，则退回第一个块 |
| `none` | 关闭识别，沿用旧行为：第 1 行即表头，A1 起始，字段数必须逐行一致 |
| 正整数（如 `2`） | 按「表头行从上到下、起始列从左到右」的顺序选择第 N 个数据块 |
| A1 坐标（如 `C3`、`$C$3`） | 选择表头行与起始列正好位于该坐标的数据块；坐标是 Excel 绝对坐标 |

识别规则（启发式，面向常见报表导出）：

1. 被整行空白或整列空白分隔的连续非空区域视为不同数据块（可上下 / 左右排列）；整块只有单个单元格的标题 / 说明区域会被忽略。
2. 块顶部只占一个单元格或未占满表格宽度（不足最宽行 90%）的标题 / 说明行会被跳过；从块顶部起前 8 个非空行内，取第一行跨度 ≥ 最宽行 90% 的行作为表头。
3. 数据区从表头起始列开始，到该块后续行出现的最右非空列结束；表头中的空列名、占位列名与重复列名仍按统一规则报 `InputError`。
4. 读取元信息 `LoadedTable.meta()["block"]` 记录 `index` / `count` / `anchor` / `start_row` / `start_column` / `end_row` / `end_column`；`block: none` 或 Parquet / DuckDB 输入时为 `null`。
5. 显式指定序号或坐标找不到对应数据块时，以退出码 `2` 报错并列出可用数据块坐标。

`compare` 用 `--left-block` / `--right-block`（或配置 `left.block` / `right.block`）分别选择两侧数据块。显式 `--stream` 支持 CSV / TSV 两侧分别指定 `auto` 或 `none`。序号或坐标选择需要 `--no-stream` 或自动回退到内存引擎。`multi` 用 `--block NAME=VALUE` 为单个参与方选择数据块，或使用 `--by-block` 按同位置数据块对齐，见 [workflows.md](workflows.md) 第 4 节。

含数据但表头校验失败的候选区域会记录坐标、原因与是否含数据；`multi --by-block` 遇到这类区域时以退出码 `2` 报错并标明参与方、工作表与坐标，避免只比较其余有效块而漏比。显式用 `--block` 选择有效单块时仍可按单块独立对账。

### 3.4 Parquet 与 DuckDB 读取约定（v0.2）

- 支持 `.parquet` 文件，以及 `.duckdb` / `.ddb` 数据库文件中的表或视图（读取表/视图时必须配置
  `left.table` / `right.table` 或传 `--left-table` / `--right-table`）。
- 读取依赖可选安装：

  ```shell
  pip install "recon-diff[duckdb]"
  # 或
  pipx inject recon-diff duckdb
  ```

  未安装 `duckdb` 时使用上述输入会直接报错并给出安装提示，基础 CSV / TSV / XLSX 功能不受影响。
- 所有单元格统一转为字符串：`NULL` → `""`；布尔值 → `true` / `false`；`DECIMAL` 保留标度且不用科学计数法；
  日期、时间与时间戳使用 ISO 形式（时间戳以空格分隔日期与时间）；`BLOB` → 十六进制字符串；
  `LIST` / `STRUCT` / `MAP` → JSON 字符串。数值型 Parquet 列不会保留原始前导零（需按字符串读取时请在写入
  Parquet 前转为字符串）。
- 数据库文件以 `read_only=True` 打开，同时禁用 DuckDB 外部访问与扩展自动安装：只读查询不能写出文件、
  读取外部文件或安装扩展；引用外部文件的视图会报错。
- 数据库输入只接受表 / 视图名（`table` 或 `schema.table`），标识符按 DuckDB 规则安全转义，不接受
  任意 SQL、`COPY`、`ATTACH` 等语句。
- 空 Parquet 表保留列结构与 0 行数据；损坏文件、空列名、重复列名、缺失表或缺失 `duckdb` 依赖均以
  `InputError` / 退出码 `2` 报错并带文件路径。

## 4. `key`（主键配置）

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `columns` | 字符串列表 | 必填、非空 | 主键列，至少一列；去首尾空白后不能为空、不能重复 |
| `mode` | `exact` 或 `fuzzy` | `exact` | 主键匹配模式；`fuzzy` 需要安装可选依赖 `recon-diff[fuzzy]`（rapidfuzz） |
| `normalize` | 字符串列表 | `[]` | 主键归一化操作，可选 `trim`、`width`、`case`、`number`，不能重复 |

归一化操作含义：

| 操作 | 作用 |
|---|---|
| `trim` | 去除首尾空白 |
| `width` | 全角字符转半角（含全角数字、字母、符号） |
| `case` | 英文字母统一转小写 |
| `number` | 按数值规范化（如 `0012.50` 与 `12.5` 归一为同一形式） |

命令行 `--key` 会整体覆盖 `key.columns`；`--key-mode` 覆盖 `key.mode`；`--trim` / `--ignore-case` / `--normalize-width` 与配置中的 `normalize` 合并去重（配置项在前）。

## 5. `comparison`（值比较配置）

| 字段 | 类型 | 默认值 | 约束 | 说明 |
|---|---|---|---|---|
| `abs_tolerance` | 浮点数 | `0.01` | 有限且 ≥ 0 | 绝对容差：`|右 − 左| <= abs_tolerance` 视为相同 |
| `rel_tolerance` | 浮点数 | `0.0` | 有限且 ≥ 0 | 相对容差：`|右 − 左| <= rel_tolerance × max(|左|, |右|)` 视为相同 |
| `pct_tolerance` | 浮点数 | `0.0` | 有限且 ≥ 0 | 百分比容差（`1` 表示 1%）；与 `rel_tolerance` 取较大者，即 `effective_rel = max(rel_tolerance, pct_tolerance / 100)` |
| `null_equal` | 布尔值 | `false` | — | `false`：两侧都为空值也算差异；`true`：两侧都为空值视为相同。一侧为空、另一侧非空始终算差异 |
| `decimal_places` | 整数或 `null` | `2` | 0–12，或 `null` | 比较前先按四舍五入（ROUND_HALF_UP）保留到该小数位；`null` 表示不预先舍入 |

### 5.1 空值记号

值单元格先去除首尾空白、全角转半角并转小写，若结果为以下记号之一则视为空值：
`""`（空字符串）、`-`、`--`、`na`、`n/a`、`null`、`none`、`nan`、`nil`。

### 5.2 数值解析

- 能解析为数值的写法包括：普通整数/小数、千分位逗号（`1,234.56`）、全角数字（`１２．３`）、货币符号前缀（`¥`、`￥`、`$`、`€`、`£`）、会计括号负数（`(123.45)` 表示 `-123.45`）以及 Unicode 减号（`−`、`－`）。
- 一对值都能解析为数值时按数值规则比较；任一侧不能解析为数值时按去首尾空白后的字符串比较。

## 6. `explain`（归因配置）

| 字段 | 类型 | 默认值 | 约束 | 说明 |
|---|---|---|---|---|
| `plugins` | 字符串列表 | `[]` | 不能为空 / 含空白 / 重复，不能与内置规则同名 | 显式启用的自定义归因规则插件（`recon_diff.rules` entry point 名称）；默认不加载任何第三方插件。协议与示例见 [plugins.md](plugins.md) |
| `rules` | 字符串列表 | 全部 7 条规则 | 不能有未知规则或重复项 | 可选内置规则：`time_window`、`filter_membership`、`currency`、`dedup_key`、`grain`、`rounding`、`late_arrival`；也可引用 `plugins` 中已启用的插件名 |
| `top_k` | 整数 | `10` | 1–100 | 报告中最多展示的归因条目数 |
| `cutoff` | 字符串或 `null` | `null` | ISO 8601 时间 | `late_arrival` 规则的对账截止时刻，例如 `"2026-11-01 23:59:00"` 或 `"2026-11-01T23:59:00"` |
| `exchange_rates` | 映射（币种 → 浮点数） | `{}` | 汇率有限且 > 0；币种代码转大写 | `currency` 规则折算到基准币种用的汇率，如 `{USD: 7.1}` |
| `base_currency` | 字符串或 `null` | `null` | 去除空白后转大写 | `currency` 规则的基准币种 |
| `min_share` | 浮点数 | `0.6` | `0 < min_share <= 1` | `filter_membership` / `time_window` 判定差异集中的占比阈值 |
| `rounding_cap` | 浮点数或 `null` | `null` | `> 0` | `rounding` 规则的绝对差额上限；`null` 时由引擎取 `max(0.5, 20 × abs_tolerance)` |
| `boundary_minutes` | 整数 | `15` | 0–180 | `time_window` 规则中日切边界前后纳入考量的分钟数 |

用 `recon-diff explain --diff-result FILE --config FILE` 重新归因时：配置文件里非空的 `left` / `right` 口径声明（时间列、时区、币种列、过滤条件）和整个 `explain` 段会覆盖 `diff-result.json` 中保存的上下文；`comparison` 仍沿用 `diff-result.json` 的快照。

## 7. 完整示例

```yaml
version: 1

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

最小配置（只声明主键）：

```yaml
version: 1
key:
  columns: [order_id]
```

可直接运行的两组完整 YAML 示例见
[examples/gmv-recon/config.yaml](../examples/gmv-recon/config.yaml)（过滤 + 币种）与
[examples/orders-recon/config.yaml](../examples/orders-recon/config.yaml)（值列名映射 + 粒度），
各自的 `README.md` 附有预期差异与归因结果。

## 8. 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 两份报表无差异，或差异全部落在容差内 |
| `1` | 存在差异（可用于 CI 门禁） |
| `2` | 配置或输入错误（配置文件、参数、CSV / TSV / XLSX / Parquet / DuckDB 读取等问题） |
