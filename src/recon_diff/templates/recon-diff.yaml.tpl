# recon-diff 对账配置模板（recon-diff init 生成）
# 把「口径声明」写在这里；compare 时命令行显式参数优先于本文件。
version: 1
engine: auto               # auto | memory | stream（stream 需要 recon-diff[duckdb]，仅 exact 主键）

left:
  name: "左表（BI 导出）"
  # file 仅作说明；compare 的 --left / --right 决定实际读取的文件
  file: left.csv
  # sheet: 0                # Excel 专用：sheet 名称或 0 起始索引；默认第一个 sheet
  # table: main.orders      # DuckDB 数据库专用（.duckdb / .ddb）：表或视图名，可写 schema.table
  # block: auto             # XLSX / CSV / TSV 专用：auto | none | 序号（如 2）| A1 坐标（如 C3）
  # encoding: utf-8         # CSV/TSV 专用：默认自动探测 UTF-8 / UTF-8-SIG / GB18030
  # delimiter: ","          # CSV/TSV 专用：默认按扩展名与表头探测
  time_column: created_at
  timezone: Asia/Shanghai
  filters:
    - "status in ('PAID','SHIPPED','REFUNDED')"
  currency_column: currency
  value_columns: [amount]

right:
  name: "右表（数仓 ADS）"
  file: right.csv
  time_column: pay_time
  timezone: Asia/Shanghai
  filters:
    - "status in ('PAID','SHIPPED')"
  currency_column: currency
  value_columns: [pay_amount]

key:
  columns: [order_id]
  mode: exact              # exact | fuzzy（fuzzy 需要安装 recon-diff[fuzzy]）
  normalize: [trim, width, case]   # trim | width | case | number

comparison:
  abs_tolerance: 0.01      # 绝对容差：|右-左| <= abs_tolerance 视为相同
  rel_tolerance: 0.0       # 相对容差：|右-左| <= rel_tolerance * max(|左|,|右|) 视为相同
  pct_tolerance: 0.0       # 百分比容差（1 表示 1%），与 rel_tolerance 取较大者
  null_equal: false        # false: 两侧都为空值也算差异；true: 两侧都为空值视为相同
  decimal_places: 2        # 比较前先四舍五入到该小数位；null 表示不预先舍入

explain:
  rules: [time_window, filter_membership, currency, dedup_key, grain, rounding, late_arrival]
  top_k: 10
  # cutoff: "2026-11-01 23:59:00"           # late_arrival：晚于该时刻的差异行判为迟到数据
  # base_currency: CNY                      # currency：基准币种
  # exchange_rates: {USD: 7.1, EUR: 7.8}    # currency：折算到基准币种的汇率
  # min_share: 0.6                          # filter_membership / time_window 集中度阈值
  # rounding_cap: 0.5                      # rounding：绝对差额上限；默认 max(0.5, 20×abs_tolerance)
  # boundary_minutes: 15                   # time_window：日切边界 ± 分钟数
