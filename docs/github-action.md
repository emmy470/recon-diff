# GitHub Action

`recon-diff` 提供 Python 实现的复合 Action（`action.yml`）：从 Action 检出目录安装本包与
`rapidfuzz`、`duckdb`（分别用于 fuzzy 主键匹配与 Parquet / DuckDB / 流式能力；v0.2.0 起生效，
`v0.1.0` 标签仍只安装 `[fuzzy]`；`v0.4.0` 的 Action 能力与 v0.2.0 / v0.3.0 相同），运行 `recon-diff compare`，写出四件套报告，把 Markdown
报告追加到 Job Summary，按需更新 Pull Request 评论，并上传 `out_dir` 作为 workflow artifact。
整个 Action 不依赖 Bash，也不依赖 `gh` CLI，可在 Linux、Windows、macOS 的 GitHub 托管 runner 上运行。

## 用法

```yaml
name: reconcile
on: pull_request

permissions:
  contents: read
  pull-requests: write

jobs:
  recon:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - id: recon
        uses: emmy470/recon-diff@v0.4.0
        with:
          left: exports/bi_orders.csv
          right: exports/ads_orders.csv
          config: recon-diff.yaml
          comment: true
          fail_on: difference

      - name: Show compact outputs
        if: always()
        run: |
          echo "exit_code=${{ steps.recon.outputs.exit_code }}"
          echo "has_differences=${{ steps.recon.outputs.has_differences }}"
          echo "report_path=${{ steps.recon.outputs.report_path }}"
```

只有在开启 PR 评论时才需要 `pull-requests: write`；不需要评论时删掉该权限并把 `comment` 设为
`false`，Job Summary 与 artifact 仍会保留结果。`left` / `right` 为必填输入；未提供 `config` 时，
必须通过 `key`（以及可选的 `value`）给出主键与值列。

## 输入

| 输入 | 默认值 | 说明 |
| --- | --- | --- |
| `left` | 必填 | 左侧报表文件（CSV / TSV / XLSX / Parquet；`.duckdb` / `.ddb` 需在配置中设置 `left.table`） |
| `right` | 必填 | 右侧报表文件（CSV / TSV / XLSX / Parquet；`.duckdb` / `.ddb` 需在配置中设置 `right.table`） |
| `config` | 空 | 对账配置 YAML 路径（相对仓库根目录） |
| `key` | 空 | 主键列，多个用逗号分隔；覆盖配置 `key.columns` |
| `value` | 空 | 值列，多个用逗号分隔，同时作用于左右两侧；覆盖配置 `value_columns` |
| `out_dir` | `recon-diff-out` | 四件套报告的输出目录（相对路径基于 `GITHUB_WORKSPACE`） |
| `comment` | `true` | 在 `pull_request` 事件中创建或更新一条报告评论 |
| `fail_on` | `difference` | `difference`：存在差异时 Action 以退出码 `1` 失败；`never`：存在差异也返回 `0` |
| `upload_artifacts` | `true` | 是否把 `out_dir` 上传为 workflow artifact |
| `artifact_name` | `recon-diff-reports` | artifact 名称；矩阵构建请为不同 job 设置不同名称 |
| `python_version` | `3.11` | 运行 recon-diff 的 Python 版本 |

> v0.2 起：Action 会安装 `[fuzzy,duckdb]`，因此可通过配置使用 Parquet、`.duckdb` / `.ddb`
> 表 / 视图（`left.table` / `right.table`）与 `engine: stream`；`uses: emmy470/recon-diff@v0.1.0`
> 仍指向旧版 Action（只安装 `[fuzzy]`），需要新能力请使用 `uses: emmy470/recon-diff@v0.4.0`
> （或 `@v0.3.0` / `@v0.2.0`，Action 能力相同）。
> Action 目前不单独暴露 `left_table` / `right_table` 或 `--stream` 输入，请在 `config` 中声明。

## 输出

| 输出 | 说明 |
| --- | --- |
| `exit_code` | Action 生效退出码：`0` 成功，`1` 存在差异（`fail_on: difference`），`2` 配置或输入错误；`fail_on: never` 会把差异的 `1` 折算为 `0` |
| `has_differences` | 本次对账是否发现差异：`true` / `false`（不受 `fail_on` 影响） |
| `report_path` | runner 上 `report.md` 的绝对路径 |
| `out_dir` | 包含 `report.md` / `report.html` / `diff.xlsx` / `diff-result.json` 的目录绝对路径 |

`fail_on: never` 只把「存在差异」的退出码 `1` 折算为 `0`；配置文件错误、读取失败等退出码 `2`
仍会让步骤失败。即使步骤失败，Job Summary、输出变量与报告文件也已经写出，`always()` 条件下仍可
上传产物（Action 内置的上传步骤已使用 `always()`）。

## 报告与产物

Action 调用与本地一致的命令：

```shell
recon-diff compare --left <left> --right <right> [--config <config>] \
  [--key <key>] [--value <value>] --format md --out <out_dir>
```

- `report.md` 同时写入 Job Summary（超过 900,000 字节时按 UTF-8 边界截断并提示完整文件路径）。
- `out_dir` 通过 `actions/upload-artifact@v4` 上传，包含 `report.md`、`report.html`、`diff.xlsx`、
  `diff-result.json` 四件套；`upload_artifacts: false` 可关闭上传。
- CLI 退出码为 `2` 或未写出报告时，Action 会把错误诊断写入 `out_dir/report.md`，并同样写入
  Job Summary 与输出，便于在 Actions 页面直接定位配置或输入问题。

## Pull Request 评论

在 `pull_request` 事件且 `comment: true` 时，Action 通过 GitHub REST API 查找**由
`github-actions[bot]` 发布且正文包含 `<!-- recon-diff-report -->` 标记**的评论：

- 找到则更新该评论（`PATCH`），避免每次 push 都新增一条；
- 找不到则创建一条新评论（`POST`）；
- 评论正文过长时按 60,000 字符截断，并提示查看 Job Summary 或 artifact；
- 评论失败（包括 fork PR 只读 token、权限不足、网络错误）只打印 warning，不会覆盖对账自身的退出码；
- 不要在不可信代码的 workflow 上改用 `pull_request_target` 来换取评论权限。

fork PR 的 `GITHUB_TOKEN` 通常只读，评论步骤会告警但不影响报告与门禁结果；需要评论时请让 PR
来自同仓库分支，或仅保留下载 artifact / 查看 Job Summary。

## 安全边界

- 核心对账 CLI 不发起任何网络请求，也不上传报表数据；Action 仅把生成的 Markdown 报告正文发送到
  本仓库的 GitHub PR 评论 API。
- Action 在启动对账子进程前，从环境中移除 `GITHUB_TOKEN`、`GITHUB_ENV`、`GITHUB_OUTPUT`、
  `GITHUB_PATH`、`GITHUB_STEP_SUMMARY` 以及 Actions 运行时令牌变量；token 只保留在 Action 进程内
  用于评论 API。
- 报告与 PR 评论对仓库读者可见，日志脱敏也不是可靠的擦除手段；请先脱敏敏感字段，不要把密钥或
  未脱敏的真实明细交给公开仓库的评论。

## 本地自测

仓库的 [.github/workflows/action-self-test.yml](../.github/workflows/action-self-test.yml)
会在 `push main` 与 `pull_request` 上运行三类自测：

1. `cross-platform-smoke`：Ubuntu / Windows / macOS 三个 runner 用完全一致的基准样例
   `case-14-identical-clean` 验证退出码 `0`、四件套齐全、报告写入 Job Summary 与 artifact；
2. `expected-difference`：用 `examples/gmv-recon` 验证 `fail_on: difference` 会以 `1` 失败、
   `has_differences=true`，而 `fail_on: never` 返回 `0` 但仍标记 `has_differences=true`；
3. `pull-request-comment`：同仓库 PR 上运行 `comment: true`，再通过 REST API 断言带标记的评论恰好一条。

本地等价命令：

```shell
recon-diff compare \
  --left examples/gmv-recon/left.csv \
  --right examples/gmv-recon/right.csv \
  --config examples/gmv-recon/config.yaml \
  --format md --out recon-diff-out
```
