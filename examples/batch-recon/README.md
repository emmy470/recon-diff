# 批量对账示例（batch-recon）

`batch.yaml` 用一份 YAML 串起 4 个对账任务，覆盖 `compare` 与 `multi` 两种命令、通过 `config` 复用已有配置、按块覆盖列以及相对路径解析（所有相对路径都以 `batch.yaml` 所在目录为基准）：

| 序号 | 任务 | command | 说明 | 预期退出码 |
|---|---|---|---|---|
| 1 | 完全一致基准 | `compare` | 复用 `benchmarks/case-14-identical-clean` 配置，左右完全一致 | `0` |
| 2 | GMV 归因对账 | `compare` | 复用 `gmv-recon` 配置，缺失 4 行 / 变更 2 行，净差额 `-4830.00`，解释率 `100.00%` | `1` |
| 3 | 订单粒度对账 | `compare` | 复用 `orders-recon` 配置，并用任务级 `normalize: [trim]`、`key_mode: exact` 覆盖 | `1` |
| 4 | 同位置数据块多方对账 | `multi` | 两方 XLSX 按 `by_block` 同位置块比较，`F4` 块用 `block_keys` / `block_values` 覆盖主键与值列；共 6 个主键：一致 2 / 缺失 2 / 冲突 2 | `1` |

## 运行

```powershell
recon-diff batch `
  --file examples/batch-recon/batch.yaml `
  --out out/batch
```

预期结果：

- 默认继续执行全部任务并汇总：共 4 个任务，一致 1、存在差异 3、错误 0、已跳过 0，整体退出码 `1`；
- `--out out/batch` 写出汇总报告 `batch-report.md`、`batch-report.html`、`batch-result.json`，并把各任务产物写到子目录 `identical/`、`gmv/`、`orders/`、`blocks-multi/`（`compare` 四件套或 `multi` 三件套）；
- 阅读顺序建议：先看 `batch-report.html` 的任务清单与错误明细，再按需打开各子目录报告。

## fail-fast 与错误汇总

默认情况下，某个任务返回非零退出码（`1` 存在差异或 `2` 错误）后仍会继续执行后续任务，最后统一汇总；整体退出码遵循「有错误为 `2`，否则有差异为 `1`，全部一致为 `0`」。

加上 `--fail-fast` 后，首个非零退出码任务执行完毕即停止，后续任务在报告中标记为「已跳过」（`status: skipped`、`exit_code: null`），不会再读取文件或写出产物。任务级的配置错误、文件缺失等都会记录在该任务的 `error` 字段与报告「错误明细」中，不会打印 traceback。

## 任务字段

完整字段说明见 [docs/workflows.md](../../docs/workflows.md) 第 5 节；`compare` 任务的 `left` / `right` / `config` / `left_block` / `right_block` / `key` / `value` / 容差等字段与 `recon-diff compare` 命令行同名参数语义一致，`multi` 任务的 `inputs` / `tables` / `sheets` / `blocks` / `by_block` / `block_keys` / `block_values` / `key` / `value` 与 `recon-diff multi` 一致。
