# 表格数据块示例（blocks-recon）

两份 Excel 报表都不从第 1 行、第 1 列开始放数据：工作表 `日报` 的 A 列与第 1 行留空，`B2` 是标题行，真正的数据从 `B4` 开始，并且同一张工作表里左右各放了一个数据块：

| 左表 | 右表 | 内容 |
|---|---|---|
| `B2` | `B2` | 标题 `2026-12-22 销售日报`（单格标题，识别时跳过） |
| `B4:D7` · 3 行 | `B4:D6` · 2 行 | 数据块 1：表头 `id` / `amount` / `note`；左表 K1=100、K2=200、K3=300，右表 K1=100、K2=250 |
| `F4:G7` · 3 行 | `F4:G6` · 2 行 | 数据块 2：表头 `sku` / `qty`；左表 S1=10、S2=20、S3=30，右表 S1=10、S2=25 |

用 `main` 开发版（非 v0.5.1 发行包）从仓库根目录打开[桌面预览](../../docs/desktop.md#表格预览)：

```shell
recon-diff gui --left examples/blocks-recon/left.xlsx --right examples/blocks-recon/right.xlsx
```

左侧应列出四个区域。点右表的 `F4:G6` 查看 `sku` 和 `qty`，可见 S1、S2 两行。单击仅查看；要对账第二块，在左右数据块框分别填 `F4`，主键填 `sku`、值列填 `qty`，按 `F5`，结果应与第 2 节一致。

## 1. 自动识别（默认 `block: auto`）

```powershell
recon-diff compare `
  --left examples/blocks-recon/left.xlsx `
  --right examples/blocks-recon/right.xlsx `
  --config examples/blocks-recon/config.yaml `
  --out out/blocks
```

不传 `block` 选项时，读取器自动跳过标题行与前置空行 / 空列，定位到首个数据块 `B4`（`block_index=1`、`block_count=2`），按 `id` 对齐：

- K1 一致；K2 的 `amount` 从 `200` 变为 `250`（差额 `+50.00`）；K3 只在左表存在（缺失，主金额 `300.00`）。
- 汇总：左 3 行 / 右 2 行，匹配 2 行，未变 1 行，净差额 `-250.00`，绝对差额 `350.00`，退出码 `1`。

## 2. 按坐标选择第二个数据块

```powershell
recon-diff compare `
  --left examples/blocks-recon/left.xlsx `
  --right examples/blocks-recon/right.xlsx `
  --left-block F4 --right-block F4 `
  --key sku --value qty `
  --format json
```

按 `sku` 对齐 `F4` 数据块：S1 一致；S2 的 `qty` 从 `20` 变为 `25`（`+5.00`）；S3 只在左表存在（缺失 `30.00`），退出码 `1`。

`--left-block` / `--right-block`（或配置 `left.block` / `right.block`）接受四种取值：

- `auto`（默认）：自动定位含数据行的首个数据块（按表头行从上到下、起始列从左到右排序）；
- `none`：关闭识别，沿用旧行为（第 1 行表头、A1 起始）；
- 正整数序号：如 `2` 选择第 2 个数据块；
- Excel A1 坐标：如 `F4` 选择表头位于 `F4` 的数据块。坐标是绝对坐标，`B4` 就是工作表第 4 行第 2 列，不会因为前置空列而改变。

## 3. 按同位置数据块多表对比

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

`--by-block` 会识别每个参与方的全部数据块，并只在**同位置**（表头行与起始列相同）的数据块之间比较：本例两个参与方都有 `B4` 与 `F4` 两个同位置数据块，`--block-key F4=sku` / `--block-value F4=qty` 为 `F4` 块覆盖主键与值列（`B4` 块继续使用全局 `--key id`）：

- `B4`：K1 一致、K2 值冲突、K3 部分缺失；
- `F4`：S1 一致、S2 值冲突、S3 部分缺失；
- 汇总：可比较 2 个位置、未对齐 0 个位置，共 6 个主键：一致 2、部分缺失 2、值冲突 2；退出码 `1`。

若某个数据块只在部分参与方出现，它会被列入「未对齐数据块」并写明缺少方，同时整体退出码为 `1`；若没有任何一个位置被所有参与方同时拥有，命令以退出码 `2` 报错并列出各方识别到的块坐标。

## 4. CSV 与 TSV 跨格式对账

[left.csv](left.csv) 用单格标题，[right.tsv](right.tsv) 用制表符补齐标题行。两份文件的表头均从 `B4` 开始，首尾各有一个空列，K1 的备注包含换行。安装 `recon-diff[duckdb]` 后，在仓库根目录运行以下命令。

```powershell
recon-diff compare --left examples/blocks-recon/left.csv --right examples/blocks-recon/right.tsv --key id --value amount --stream
```

将 `--stream` 换成 `--no-stream` 或省略该选项，三次都应匹配 2 行。仅 K2 的金额从 200 变为 250，净差额为 `+50.00`，退出码为 `1`。
