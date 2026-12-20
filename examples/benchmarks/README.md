# 合成对账基准（examples/benchmarks）

> 全部数据由 `scripts/generate_benchmarks.py` 程序合成，是虚拟订单，不含任何企业真实数据。
> 每个 case 目录包含 `left.csv`、`right.csv`、`config.yaml` 与 `case.yaml`（已知根因与期望结果）。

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
