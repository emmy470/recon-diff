# 合成对账基准（examples/benchmarks）

> 全部数据由 `scripts/generate_benchmarks.py` 程序合成，是虚拟订单，不含任何企业真实数据。
> 每个 case 目录包含 `left.csv`、`right.csv`、`config.yaml` 与 `case.yaml`（已知根因与期望结果）。
>
> 另有两组独立的业务示例：[GMV 对账（过滤 + 币种）](../gmv-recon/README.md) 与
> [订单粒度对账（列名映射 + 粒度）](../orders-recon/README.md)。

运行单个用例：

```powershell
recon-diff compare --left examples/benchmarks/<case>/left.csv `
  --right examples/benchmarks/<case>/right.csv `
  --config examples/benchmarks/<case>/config.yaml --out out/<case>
```

| 编号 | 场景 | 已知根因（期望首要归因） | 期望退出码 | 期望差额（右−左） | 期望差异行（新增/缺失/变更） |
|---|---|---|---|---|---|
| `case-01-refund-filter` | 退款行过滤差异（左表含 37 行 REFUNDED） | `filter_membership` | 1 | -12880.00 | 0 / 37 / 0 |
| `case-02-time-window-eod` | 日切时间窗截断（右表 23:00 截止，缺失 6 行 23 点订单） | `time_window` | 1 | -2100.00 | 0 / 6 / 0 |
| `case-03-rounding` | 舍入差异（18 行 0.01 / 0.05 级别差额） | `rounding` | 1 | +0.08 | 0 / 0 / 18 |
| `case-04-currency-usd` | 币种不一致（3 行 USD，按 7.1 折算后差额消失） | `currency` | 1 | -2135.00 | 0 / 0 / 3 |
| `case-05-grain-split` | 粒度不一致（左表 1 行 1000，右表同一主键拆成 3 行子单） | `grain` | 1 | +0.00 | 3 / 1 / 0 |
| `case-06-late-arrival-cutoff` | 迟到数据（右表 20:00 截止，缺失 10 行 20-21 点订单） | `late_arrival` | 1 | -3550.00 | 0 / 10 / 0 |
| `case-07-dedup-duplicates` | 去重键不一致（右表 12 个主键各重复 1 行） | `dedup_key` | 1 | +6615.03 | 24 / 12 / 0 |
| `case-08-grain-two-way` | 粒度不一致（左表 1 行 520，右表同一主键拆成 2 行子单） | `grain` | 1 | +0.00 | 2 / 1 / 0 |
| `case-09-rounding-small` | 舍入差异（25 行 0.01 / 0.02 级别差额，容差为 0） | `rounding` | 1 | -0.02 | 0 / 0 / 25 |
| `case-10-currency-multi` | 多币种不一致（2 行 EUR + 2 行 USD，按 7.8 / 7.1 折算后一致） | `currency` | 1 | -1508.00 | 0 / 0 / 4 |
| `case-11-filter-cancelled` | 取消单过滤差异（左表含 20 行 CANCELLED） | `filter_membership` | 1 | -3000.00 | 0 / 20 / 0 |
| `case-12-time-window-midnight` | 日切边界截断（右表缺失 8 行次日 00:01-00:12 订单） | `time_window` | 1 | -2020.00 | 0 / 8 / 0 |
| `case-13-late-arrival-added` | 迟到数据新增（右表多出 7 行 18-19 点订单，晚于截止 18:00） | `late_arrival` | 1 | +2280.00 | 7 / 0 / 0 |
| `case-14-identical-clean` | 完全一致（30 行两侧无差异） | `—` | 0 | +0.00 | 0 / 0 / 0 |
| `case-15-random-unexplained` | 随机差异无明确归因（防误报：7 条规则均不应命中） | `—` | 1 | -11823.09 | 15 / 25 / 20 |
| `case-16-mixed-filter-rounding` | 混合归因：取消单过滤（15 行，-4500）+ 舍入差异（8 行，绝对 0.08） | `filter_membership` | 1 | -4500.00 | 0 / 15 / 8 |
| `case-17-mixed-time-currency` | 混合归因：23 点截断（6 行，-2400）+ USD 币种（2 行，-1830） | `time_window` | 1 | -4230.00 | 0 / 6 / 2 |
| `case-18-multi-value-currency` | 多值列 + 币种（amount 与 fee 两对值列在 4 行 USD 上同时不同） | `currency` | 1 | -2318.00 | 0 / 0 / 4 |
| `case-19-fuzzy-key-typos` | fuzzy 近似主键 + 归一化（5 对单字符差异主键按 ≥90 相似度配对，全一致） | `—` | 0 | +0.00 | 0 / 0 / 0 |
| `case-20-dedup-triple-copies` | 去重键不一致升级版（右表 9 个主键各重复 2 行，共 3 行） | `dedup_key` | 1 | +10567.74 | 27 / 9 / 0 |
