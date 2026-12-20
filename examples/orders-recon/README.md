# 示例二：订单汇总表与行项目明细对账（粒度 + 列名映射）

这是完全合成的虚拟订单数据，用来演示当两侧**值列名不同**且**粒度不同**时，`recon-diff` 如何对齐并归因：

- 左表 `order_amount` 为订单汇总金额（一单一行），右表 `line_amount` 为行项目明细金额（一单多行）；配置里用 `left.value_columns` / `right.value_columns` 做列名映射。
- `ORD-8013`：左表 `1000.00`，右表拆成 `400.00 + 350.00 + 250.00 = 1000.00`。
- `ORD-8014`：左表 `600.00`，右表拆成 `200.00 + 150.00 + 250.00 = 600.00`。
- 两侧按主键汇总后总额一致，差异来自粒度而非金额丢失，归因为 `grain`。

## 文件

- `left.csv`：订单汇总表（14 行）
- `right.csv`：订单行项目明细（18 行）
- `config.yaml`：声明左右值列映射与比较口径

## 运行

在仓库根目录执行（Windows PowerShell）：

```powershell
.\.venv\Scripts\recon-diff.exe compare `
  --left examples/orders-recon/left.csv `
  --right examples/orders-recon/right.csv `
  --config examples/orders-recon/config.yaml `
  --out out/orders-recon
```

## 预期结果

- 退出码：`1`（存在差异）
- 差异：缺失 `2` 行、新增 `6` 行、变更 `0` 行，共 `8` 项
- 差额（右 − 左）：`0.00`；绝对差额：`3200.00`
- 归因：`grain`（解释 `3200.00`，解释率 `100%`）
- 残差：`0.00`

这类差异不应直接认定为金额丢失；报告会建议先按主键汇总到同一粒度再对账。
