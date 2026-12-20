# 示例一：GMV 对账（退款行过滤 + 币种折算）

这是完全合成的虚拟订单数据，用来演示 `recon-diff` 如何同时识别两类口径差异：

- **过滤口径差异（`filter_membership`）**：左侧 BI 导出包含 4 行 `REFUNDED` 订单，右侧数仓 ADS 只保留 `PAID` / `SHIPPED`，这 4 行在右表缺失，合计 `-3000.00`。
- **币种不一致（`currency`）**：`ORD-7010`、`ORD-7011` 左表为 CNY（`1420.00`、`710.00`），右表为 USD（`200.00`、`100.00`），按 `1 USD = 7.1 CNY` 折算后金额一致，原币种差额合计 `-1830.00`。

## 文件

- `left.csv`：BI 订单导出（11 行）
- `right.csv`：数仓 ADS 支付表（7 行）
- `config.yaml`：声明时间列、过滤条件、币种列、值列映射与汇率

## 运行

在仓库根目录执行（Windows PowerShell）：

```powershell
.\.venv\Scripts\recon-diff.exe compare `
  --left examples/gmv-recon/left.csv `
  --right examples/gmv-recon/right.csv `
  --config examples/gmv-recon/config.yaml `
  --out out/gmv-recon
```

也可以只看某一种格式的输出：

```powershell
.\.venv\Scripts\recon-diff.exe compare `
  --left examples/gmv-recon/left.csv `
  --right examples/gmv-recon/right.csv `
  --config examples/gmv-recon/config.yaml `
  --format md
```

## 预期结果

- 退出码：`1`（存在差异）
- 差异：缺失 `4` 行、新增 `0` 行、变更 `2` 行，共 `6` 项
- 差额（右 − 左）：`-4830.00`；绝对差额：`4830.00`
- 首要归因：`filter_membership`（解释 `3000.00`）
- 次要归因：`currency`（解释 `1830.00`）
- 残差：`0.00`（解释率 `100%`）

`--out out/gmv-recon` 会写出四件套：`report.md`、`report.html`、`diff.xlsx`、`diff-result.json`。
