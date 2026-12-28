# 更新日志

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与
[语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### Added

- D34 双表与多方桌面预览：无需主键即可查看工作表、数据块范围、列名、行数和样本，定位表头异常。切换工作表会同步用于对账，更换文件后重新识别。预填左右表但不传配置时先打开预览。

## [0.5.1] - 2026-12-28

### Added

- D32 新增 `recon-diff gui --self-test`，复用独立桌面版的 Tk 流程自检，成功返回 `0`，失败返回 `2` 并显示原因。
  `--check-runtime` 可单独检查图形环境。内置自检在内存中核对复制内容，保留系统剪贴板。

### Fixed

- D30 修复 XLSX 同位置对账漏比：`extract_table_blocks` 对含数据但表头无效（重复列名 / 空列名）
  的区域返回 `InvalidBlock`（坐标、原因与 `has_data`），`io/readers.py` 新增
  `read_table_blocks_with_errors`；`multi --by-block` 在同一文件中还有有效块时也不再静默跳过无效
  区域，而是以退出码 `2` 报错，并逐项标明参与方、工作表、数据块坐标与原因。批量任务将该错误记录为
  `status: error`，桌面端弹窗与 GitHub Action 诊断报告保留完整定位信息；确实缺少某个位置的块仍按
  「未对齐数据块」列出（退出码 `1`），零公共块仍返回 `2`，显式 `--block` 选择有效单块不受其他
  无效块影响。
- D31 统一 CSV / TSV 内存、流式和自动模式的表头识别与行校验。分隔符补齐的标题和引号内换行均可正确解析，
  单列表保留首条表头记录。逐批读取时校验原始字段数和左右空列，错误指向原文件行号。
  显式 `--stream` 也按两侧各自的 `block: none` 设置读取。见 [跨格式示例](examples/blocks-recon/README.md)。

### Upgrade

- D33 发布 `v0.5.1`。使用 `pipx upgrade recon-diff` 或 `python -m pip install -U recon-diff==0.5.1` 更新。
  GitHub Action 使用 `emmy470/recon-diff@v0.5.1`。桌面程序和 `SHA256SUMS.txt` 见[发行页](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1)。

## [0.5.0] - 2026-12-23

### Added

- D25 智能表格数据块识别与同位置多表对比：新增 `src/recon_diff/io/blocks.py`
  （`parse_block_selector` / `detect_block_regions` / `extract_table_blocks` /
  `select_table_block`，按整行整列空白切分非空区域，跳过顶部单格标题与未占满宽度的说明行，
  取占满表格宽度的第一行为表头，记录 1 起始绝对坐标 `anchor` / `start_row` / `start_column` /
  `end_row` / `end_column` 与块序号）；`io/readers.py` 的 `read_table` 新增 `block` 参数并新增
  `read_table_blocks`，`LoadedTable` 元信息新增 `block` 字段；XLSX / CSV / TSV 默认
  `block: auto` 自动定位首个数据块（非 A1 起始、前置空行 / 空列、标题行均可读），
  `block: none` 保持旧行为；`config.py` 新增 `left.block` / `right.block`；CLI `compare` 新增
  `--left-block` / `--right-block`；CLI `multi` 新增 `--block NAME=VALUE`、`--by-block`、
  `--block-key ANCHOR=COLS`、`--block-value ANCHOR=COLS`，按相同坐标的数据块对齐各参与方并报告
  未对齐数据块（`MultiBlockResult` / `run_multi_blocks` 与对应终端 / Markdown / HTML / JSON 输出）；
  新增合成示例 `examples/blocks-recon`（非 A1 起始的双数据块 XLSX）与 `tests/test_blocks.py`；
  `docs/config.md` 新增 3.3 节，`docs/workflows.md` / `docs/workflows.en.md` 新增第 4 节。
- D26 批量对账：新增 `src/recon_diff/batch.py`（`BatchTaskConfig` / `BatchConfig` /
  `load_batch_config` / `run_batch`；YAML 顶层 `version: 1`、可选 `name`、`tasks` 列表；任务支持
  `command: compare | multi`、相对路径按批量 YAML 所在目录解析、`out` 相对 `--out` 子目录；`compare`
  复用 `resolve_compare_options` / `run_compare` / 归因 / 四件套写出，`multi` 复用
  `parse_multi_inputs` / `run_multi` / `run_multi_blocks` / 三件套写出；默认逐任务继续执行并汇总失败项，
  `--fail-fast` 时首个非零退出码任务后其余标记 `skipped`；任务级错误捕获为 `status: error` 与
  `error` 字段，整体退出码 0 / 1 / 2）、`src/recon_diff/report/batch.py`（终端 / Markdown / 单文件
  HTML 汇总报告）、`io/writers.py`（`batch-report.md` / `batch-report.html` / `batch-result.json`
  与 `build_batch_payload` / `write_batch_reports`）；CLI 新增 `recon-diff batch --file/-f FILE
  [--out DIR] [--fail-fast] [--format text|md|json]`；新增合成示例 `examples/batch-recon` 与
  `tests/test_batch.py`；`docs/workflows.md` / `docs/workflows.en.md` 新增第 5 节。
- D27 自定义归因规则插件 API：新增公开模块 `src/recon_diff/rules.py`
  （`RULE_ENTRY_POINT_GROUP = "recon_diff.rules"`、`RuleFn` 协议、`discover_rule_entry_points` /
  `load_rule_plugins`，并公开 `make_explanation` / `sum_abs` / `sum_signed` / `to_float` /
  `amounts_close` 等构造与校验辅助函数）；`errors.py` 新增 `RulePluginError`；
  `ExplainSettings` 新增 `plugins` 字段并随 `diff-result.json` 快照读写（旧快照缺省为空列表）；
  `ExplainConfig` 新增 `plugins` 字段（校验空白 / 重复 / 与内置规则同名），`rules` 可引用已启用插件名；
  归因引擎仅加载 `explain.plugins` 中显式启用的 entry point、默认不发现第三方插件，插件规则与内置规则
  共用按解释金额排序、认领去重、`top_k`、解释率与残差口径，插件执行异常或返回类型错误转为
  `RulePluginError`（CLI 退出码 2）；新增可安装示例 `examples/plugin-rule`（`sign_flip` 正负号录反插件 +
  合成数据 + 配置）、`docs/plugins.md` / `docs/plugins.en.md` 与 `tests/test_rule_plugins.py`；
  `docs/config.md` 第 6 节补充 `plugins` 字段，中英文 README 与路线图同步。
- D28 多模式桌面端与 GitHub Action 扩展：Action（`action.yml` / `scripts/github_action.py`）新增
  `command` 输入（`compare` 默认 / `multi` / `baseline` / `weekly` / `batch`），以及 `inputs` /
  `previous` / `current` / `dir` / `batch_file` / `fail_fast` 与数据块选项 `left_block` /
  `right_block` / `blocks` / `by_block` / `block_key` / `block_value`；`report_path` 与产物随命令切换
  （`report.md` / `multi-report.md` / `baseline-report.md` / `weekly-report.md` /
  `batch-report.md`），`batch` 退出码 2 但已写出非空 `batch-report.md` 时保留汇总报告；修复 `run_action`
  中命令变量被 CLI 列表覆盖、导致 batch 分支永远不成立的问题。桌面端 `src/recon_diff/gui_model.py` 新增
  `MultiRequest` / `BaselineRequest` / `WeeklyRequest`、`build_multi_options` /
  `build_baseline_files` / `build_weekly_inputs`、`GuiController.run_multi` / `run_baseline` /
  `run_weekly` / `export_current` 与 `summarize_multi` / `summarize_baseline` / `summarize_weekly`；
  `src/recon_diff/gui.py` 新增「对账模式」下拉框与四方模式输入区（多方 `--by-block` / 数据块列覆盖、基线旧新快照、
  周报输入与目录扫描）、双表数据块选择（`left_block` / `right_block`）、多模式「报告正文」标签页、
  看板卡片标题语义切换与三件套导出；`src/recon_diff/desktop_selftest.py` 的 `--self-test` 增加非 A1 数据块对比、
  同位置数据块多方对账、基线对比、周报汇总与三件套导出；`.github/workflows/action-self-test.yml`
  新增 `multi-mode-commands` job 覆盖四种命令；`docs/github-action.md` / `docs/desktop.md` 与
  `tests/test_github_action.py` / `tests/test_gui_model.py` / `tests/test_gui.py` 同步更新。
- v0.5.0 发布：2026-12-23 通过 PyPI Trusted Publishing 发布 `recon-diff 0.5.0`
  （`recon_diff-0.5.0-py3-none-any.whl` / `recon_diff-0.5.0.tar.gz`，附 publish attestation），
  GitHub Release `v0.5.0` 同步上传发行文件、Windows / Linux / macOS 独立可执行程序与
  `SHA256SUMS.txt`。

### Changed

- 读取层默认启用数据块识别后，带前置空行 / 空列、单格标题行或前置说明行的 XLSX / CSV / TSV 不再报
  「列名为空 / 字段数不一致」，而是自动定位数据块；A1 起始且第 1 行为表头的原有文件结果保持不变。
  非 `auto` 的块选择不启用流式引擎，显式 `--stream` 会提示改用 `--no-stream`；Parquet / DuckDB 输入
  不接受块序号或坐标。CSV / TSV 自动分隔符改为统计前 50 个非空行的单行最大出现次数，避免前置标题行
  干扰分隔符判断。
- 版本号升为 `0.5.0`：`pyproject.toml`、`src/recon_diff/__init__.py` 与发布契约测试同步；中英文 README
  更新为 v0.5.0 已发布（发布徽章 / Release 链接、`batch` 命令与数据块 / 插件文档入口、Action 示例
  `@v0.5.0`，路线图勾选 v0.5.0 发布）。
- 同步发布状态文档：`docs/faq.md` / `docs/faq.en.md` 当前版本改为 `0.5.0` 并补充数据块 / 批量对账 /
  插件入口；`docs/github-action.md` 示例与说明更新为 `v0.5.0`；`docs/desktop.md` 桌面版文件名示例更新为
  `0.5.0`；`docs/feedback.md`、`docs/operations.md` 更新为 v0.5.0 基线；`.github/SECURITY.md` 支持版本改为
  `0.5.x`；Issue 表单版本占位与 `publish.yml` / `attach-desktop-release.yml` 示例标签同步为 `0.5.0`。

## [0.4.0] - 2026-12-21

### Added

- D21 多方对账：新增 `src/recon_diff/multi.py`（`parse_multi_inputs` / `run_multi`，2 方及以上
  `--input NAME=PATH` 交叉核对，支持 `--table` / `--sheet`、自动或显式值列、容差 / 空值 /
  主键归一化；输出两两差异矩阵与按主键的「完全一致 / 部分缺失 / 值冲突」问题清单，重复键按
  多重集配对）、`src/recon_diff/report/multi.py`（终端 / Markdown / 单文件 HTML 三种渲染）与
  `src/recon_diff/report/blocks.py`（辅助报告共用的 Markdown / HTML 片段）；CLI 新增
  `recon-diff multi` 子命令；`io/writers.py` 新增 `write_multi_reports`（写出
  `multi-report.md` / `multi-report.html` / `multi-result.json`）；新增
  `docs/workflows.md` / `docs/workflows.en.md` 与 `tests/test_multi.py`。
- D22 基线对比：新增 `src/recon_diff/baseline.py`（读取旧 / 新两份 `diff-result.json`，校验
  主键列 / 主键模式 / 值列对口径一致；按 `(kind, key, 出现序号)` 生成稳定身份，输出新增 /
  已解决 / 持续差异、持续项金额与说明变化标记、归因规则解释金额变化）、
  `src/recon_diff/report/baseline.py`（终端 / Markdown / 单文件 HTML 渲染）；CLI 新增
  `recon-diff baseline` 子命令（退出码 0 = 无新增差异、1 = 存在新增差异、2 = 输入或口径错误）；
  `io/writers.py` 新增 `write_baseline_reports`（写出 `baseline-report.md` /
  `baseline-report.html` / `baseline-result.json`）；`docs/workflows.md` /
  `docs/workflows.en.md` 增补基线对比章节；新增 `tests/test_baseline.py`。
- D23 周报自动生成：新增 `src/recon_diff/weekly.py`（`parse_weekly_inputs` / `run_weekly` /
  `build_weekly`，`--input LABEL=PATH` 可重复或 `--dir DIR` 递归扫描 `diff-result.json`，至少 2 份、
  标签唯一、全部快照口径一致；输出逐期概览、相邻期新增 / 已解决 / 持续变化、最新一期新增明细、
  跨期高频差异主键（出现快照数 / 持续期数 / 最新差额 / 累计绝对差额）与归因规则累计解释金额）、
  `src/recon_diff/report/weekly.py`（终端 / Markdown / 单文件 HTML 渲染）；CLI 新增
  `recon-diff weekly` 子命令（退出码 0 = 期间无新增差异、1 = 任一相邻期存在新增差异、
  2 = 输入或口径错误）；`io/writers.py` 新增 `write_weekly_reports`（写出 `weekly-report.md` /
  `weekly-report.html` / `weekly-result.json`）；`docs/workflows.md` / `docs/workflows.en.md`
  增补周报章节；新增 `tests/test_weekly.py`。
- v0.4.0 发布：2026-12-21 通过 PyPI Trusted Publishing 发布 `recon-diff 0.4.0`
  （`recon_diff-0.4.0-py3-none-any.whl` / `recon_diff-0.4.0.tar.gz`，附 publish attestation），
  GitHub Release `v0.4.0` 同步上传发行文件、Windows / Linux / macOS 独立可执行程序与
  `SHA256SUMS.txt`。

### Changed

- 版本号升为 `0.4.0`：`pyproject.toml`、`src/recon_diff/__init__.py` 与发布契约测试同步；中英文 README
  更新为 v0.4.0 已发布（发布徽章 / Release 链接、`multi` / `baseline` / `weekly` 命令与
  `docs/workflows.md` 入口、Action 示例 `@v0.4.0`，路线图勾选 v0.4.0 发布）。
- 同步发布状态文档：`docs/faq.md` / `docs/faq.en.md` 当前版本改为 `0.4.0` 并补充多方对账 / 基线对比 /
  周报入口；`docs/github-action.md` 示例与说明更新为 `v0.4.0`；`docs/feedback.md`、
  `docs/operations.md` 更新为 v0.4.0 基线；`.github/SECURITY.md` 支持版本改为 `0.4.x`；Issue 表单版本
  占位与 `publish.yml` / `attach-desktop-release.yml` 示例标签同步为 `0.4.0`。

## [0.3.0] - 2026-12-21

### Added

- D17 桌面可视化数据模型：新增 `src/recon_diff/gui_dashboard.py`（看板 6 张卡片的数值与配色：
  差异合计 / 新增 / 缺失 / 变更 / 总差额 / 解释率，行构成比例条与健康概览文字）与
  `src/recon_diff/gui_model.py`（`CompareRequest` 表单校验、`GuiController` 对账与四件套导出、
  归因结论行与残差桶、差异清单搜索 / 类型过滤 / 截断、归因与差异项详情、配置模板写出）；
  新增 `tests/test_gui_model.py`（32 项，无 Tk 依赖）。
- D18 Tkinter 桌面界面与桌面自检：新增 `src/recon_diff/gui.py`（单窗口工作区：标题区、左右报表 /
  配置 / 主键 / 值列 / 容差 / 主键模式 / 引擎 / 归一化 / DuckDB 表名输入区、6 张看板卡片与构成
  比例条、归因结论与差异清单双标签页、右侧详情面板（指标块 + 说明 + 证据 JSON）、状态栏、进度条、
  「导出四件套…」与「打开 HTML 报告」按钮；后台线程对账 + `after` 轮询，F5 / Ctrl+Enter 对账、
  Ctrl+E 导出）；新增 `src/recon_diff/desktop.py`（无控制台图形入口：`--version` / `--left` /
  `--right` / `--config` / `--check-runtime` / `--self-test`，启动失败写诊断日志并在 Windows 弹出
  原生错误框）与 `src/recon_diff/desktop_selftest.py`（真实 Tk 走通对账 → 看板 → 归因 / 差异详情
  → 过滤 → 复制 → 导出 → 打开报告 → 生成模板）；CLI 新增 `gui` 子命令
  （`recon-diff gui [--left] [--right] [--config] [--check-runtime]`）；新增 `tests/test_gui.py`
  与 `tests/test_desktop.py`。
- D19 三平台桌面打包与发布工作流：新增 `packaging/recon-diff.spec`（PyInstaller：打包
  `recon_diff/assets` 与 `recon_diff/templates`、`collect_submodules("recon_diff")`；Windows / Linux
  为单文件程序，macOS 生成 `recon-diff.app`，bundle id 为 `io.github.emmy470.recon-diff`；`--gui`
  选择窗口入口 `recon-diff-gui` 且 `console=False`，CLI 入口保持控制台子系统）、
  `packaging/recon_diff_gui_entrypoint.py` / `recon_diff_cli_entrypoint.py` 与
  `scripts/build-desktop.py`（仅在原生宿主构建，产物命名
  `recon-diff-<version>-<system>-<arch>(-gui)`，Windows 校验 PE 子系统 GUI=2 / CUI=3，Linux 输出
  单成员 `755` 的 `-gui.tar.gz`，macOS 输出含 `recon-diff.app` 的 `-gui.tar.gz`，各平台生成
  `SHA256SUMS-<system>-<arch>.txt`，拒绝覆盖已有产物）；新增 `scripts/generate_logo.py`（用 Pillow
  按 `assets/logo.svg` 重绘 `assets/logo.png`、`src/recon_diff/assets/icon.png` / `icon.ico`、
  `packaging/recon-diff.ico` / `recon-diff.icns`）；新增 `.github/workflows/desktop-build.yml`
  （push `v*` tag 或手动触发：Windows x64、Linux x64（Ubuntu 22.04 构建，22.04 / 24.04 复验）、
  macOS arm64 / x86_64 四目标构建并运行 `--check-runtime` / `--self-test` 与 CLI 冒烟，上传 artifact
  与清单）及 `.github/workflows/attach-desktop-release.yml`（手动触发：校验 annotated tag、构建运行、
  artifact digest 与各平台清单，汇总 `SHA256SUMS.txt` 上传 Release 并逐个核对附件 digest 与大小）；
  `pyproject.toml` 新增 `[exe]` 可选依赖（`pillow>=10`、`pyinstaller>=6.22`），sdist 纳入 `/assets`
  与 `/packaging`；新增 `docs/desktop.md`，中英文 README 增补桌面版安装说明、`recon-diff gui`
  命令与路线图（原 v0.3 多方对账 / 基线对比 / 周报顺延至 v0.4）；新增
  `tests/test_desktop_packaging.py`（图标资产、spec 与入口脚本、构建脚本宿主映射与 PE 解析、
  两个工作流的 YAML 契约、打包元数据与桌面文档）。
- v0.3.0 发布：2026-12-21 通过 PyPI Trusted Publishing 发布 `recon-diff 0.3.0`
  （`recon_diff-0.3.0-py3-none-any.whl` / `recon_diff-0.3.0.tar.gz`，附 publish attestation），
  GitHub Release `v0.3.0` 同步上传发行文件、Windows / Linux / macOS 独立可执行程序与
  `SHA256SUMS.txt`。

### Changed

- 版本号升为 `0.3.0`：`pyproject.toml`、`src/recon_diff/__init__.py` 与发布契约测试同步；中英文 README
  更新为 v0.3.0 已发布（发布徽章 / Release 链接、桌面版下载入口、`recon-diff gui` 命令、Action 示例
  `@v0.3.0`，路线图勾选 v0.3.0 发布；原 v0.3 计划的多方对账 / 基线对比 / 周报顺延至 v0.4）。
- 同步发布状态文档：`docs/faq.md` / `docs/faq.en.md` 当前版本改为 `0.3.0` 并提及桌面版；
  `docs/github-action.md` 示例与说明更新为 `v0.3.0`；`docs/feedback.md`、`docs/operations.md` 更新为
  v0.3.0 基线；`.github/SECURITY.md` 支持版本改为 `0.3.x`；Issue 表单版本占位与 `publish.yml`
  示例标签同步为 `0.3.0`。

## [0.2.0] - 2026-12-21

### Added

- D16 大文件流式精确对账引擎：新增 `src/recon_diff/compare/streaming.py`（分块读取 CSV / TSV /
  Parquet / DuckDB 表或视图 → 临时 DuckDB 暂存 → 按归一化主键排序归并），复用内存引擎的重复键配对、
  容差 / 空值 / 舍入、`item_id`、双侧画像与金额口径；配置新增 `engine: auto | memory | stream`，CLI
  新增 `--stream` / `--no-stream`；`auto` 在 exact 主键、两侧均为可流式后缀、两文件合计 ≥ 32 MiB
  且可导入 `duckdb` 时启用，否则回退内存；`fuzzy` 与 XLSX 保持内存路径并明确报错；新增
  `tests/test_streaming.py`（20 组合成基准 exact 用例、编码 / 分隔符 / 多行字段 / 错误路径、
  `engine` 与 CLI 覆盖、20 万行合成 CSV 慢测）。
- D15 DuckDB 只读适配：`read_table` 新增 `.parquet` 直接读取与 `.duckdb` / `.ddb` 数据库表 / 视图读取
  （可选依赖 `recon-diff[duckdb]`，未安装时给出 `pip install "recon-diff[duckdb]"` 提示）；配置新增
  `left.table` / `right.table` 与 CLI `--left-table` / `--right-table`；数据库以 `read_only=True` 且
  `enable_external_access=False` 打开，仅按安全转义的表 / 视图名查询，不执行用户任意 SQL；新增
  `src/recon_diff/io/sources.py` 与 `tests/test_duckdb_io.py`，Parquet / DuckDB 值统一转换为字符串。
- D13–D14 运营缓冲与反馈渠道：新增 GitHub Issue 表单（Bug report / Feature request / Reconciliation
  case）、`config.yml` 联系入口与 `.github/SECURITY.md`；新增 `docs/feedback.md`（脱敏清单、
  最小复现要求、反馈分级与处理流程）与 `docs/operations.md`（发布后检查清单、补丁发布流程、
  传播草稿、复盘模板与首批反馈记录表，明确不编造外部用户、Star 或案例）。
- 中英文完整 FAQ：`docs/faq.md` 与 `docs/faq.en.md`，覆盖离线与 Action 隐私边界、CSV / TSV / XLSX
  格式与编码、7 条归因规则、解释率 / 绝对差额 / 残差口径、空值与容差边界、主键重复与粒度、
  性能与大文件限制、安装平台、退出码 `0` / `1` / `2`、Action `fail_on` 与 `has_differences`、
  示例复现及反馈方式。
- 英文长文 `docs/articles/why-reports-disagree.md`，与中文长文
  `docs/articles/why-reports-disagree.zh.md` 互链；沿用 `examples/gmv-recon` 与
  `examples/orders-recon` 的可复算合成数字，并明确 20/20 基准为作者自测而非外部采用。
- `tests/test_docs.py` 文档契约测试：校验本地 Markdown 链接存在、中英文 README 标题数量一致、
  中英文 FAQ 问题数一致、文章互链、示例关键数字与 CLI 实测一致、Issue 表单 YAML 可解析。
- v0.2.0 发布：2026-12-21 通过 PyPI Trusted Publishing 发布 `recon-diff 0.2.0`
  （`recon_diff-0.2.0-py3-none-any.whl` / `recon_diff-0.2.0.tar.gz`，附 publish attestation），
  GitHub Release `v0.2.0` 同步上传发行文件。

### Changed

- GitHub Action 安装本包时改为 `[fuzzy,duckdb]`，并同步 `action.yml` 输入说明与
  `docs/github-action.md`，使 Parquet / DuckDB（经配置 `left.table` / `right.table`）与流式引擎可在
  Action 中使用（`v0.1.0` 标签保持不变）；Action 暂不新增 `left_table` / `right_table` 输入。
- 中英文 README、`docs/config.md`、`docs/faq.md` / `docs/faq.en.md`、配置模板与 `tests/test_docs.py`
  同步 v0.2 的 DuckDB / Parquet 与流式引擎说明；保持中英文 README 各 15 个 H2、FAQ 各 14 问。
- 中英文 README 的常见问题与文档索引补充完整 FAQ、英文长文、反馈指南与运营手册入口，并如实说明
  当前暂无外部公开用户案例。
- `CONTRIBUTING.md` 增加反馈渠道、Issue 表单与运营文档约定。

## [0.1.0] - 2026-12-20

### Added

- D1 仓库骨架：`pyproject.toml`、`recon-diff` CLI 骨架（`--help` / `--version`）、CI 工作流
  （ruff / ruff format / mypy / pytest + 覆盖率 / 多平台矩阵 / 构建安装冒烟）、README 12 段骨架、CONTRIBUTING。
- 5 组合成对账锚点样例（`examples/benchmarks/case-01..05`，带「已知根因」标注，全部为合成数据）。
- D2 配置与读取器：`config.py`（pydantic 严格校验，未知字段报字段路径）、`io/readers.py`
  （CSV / TSV / XLSX，UTF-8 / UTF-16 / GB18030 编码与分隔符自动探测，字段数逐行严格校验并报行号）、
  `docs/config.md` 与 `recon-diff init` 配置模板。
- D3 归一化与主键：`align/normalize.py`（`trim` / `width` / `case` / `number`、空值记号、数值与时间解析）、
  `align/keyer.py`（复合键与 display key）。
- D4 主键匹配：`align/matcher.py`（exact 分组 + fuzzy 近似配对，rapidfuzz 相似度 ≥ 90，可选依赖 `recon-diff[fuzzy]`）。
- D5 差异引擎：`compare/tolerance.py`（Decimal 容差、空值策略、舍入）、`compare/differ.py`
  （added / removed / changed 分类、多值列、`item_id`、两侧画像）、20 组合成对账基准（`case-01..20`）与 `scripts/generate_benchmarks.py`。
- D6 归因引擎：`explain/`（规则注册表、候选排序、重叠裁剪、`top_k`、解释金额 / 解释率 / 残差），
  首批 2 条规则 `filter_membership`、`time_window`。
- D7 归因规则补齐：`currency`（按汇率折算到基准币种后各值列一致）、`dedup_key`（同一主键一侧多出整行重复）、
  `grain`（同一主键两侧行数不同但主金额合计一致）、`rounding`（变更行全部值列绝对差额不超过 `rounding_cap`）、
  `late_arrival`（缺失 / 新增行时间晚于 `cutoff`）；7 条规则全部注册，20 组合成基准归因校验 20/20 命中。
- 双语 README（`README.md` 简体中文 + `README.en.md` English）、`assets/logo.svg` 项目 Logo、
  统一的作者署名与致谢（GitHub `emmy470` ｜ Gitee `KingSleyF`）。
- D8 报告层：`report/`（`ReportView` 统一视图与 `console` / `markdown` / `html` / `excel` 渲染）与
  `io/writers.py`（四件套 `report.md` / `report.html` / `diff.xlsx` / `diff-result.json` 写出及
  `diff-result.json` 校验读取）；HTML 单文件、样式内联、无脚本、零外链；Excel 含「概览」「归因」「残差」
  「差异明细」（按新增 / 缺失 / 变更分色高亮）与「变更列」工作表，并防护公式注入；`diff-result.json`
  含 `schema_version`、`diff_result`、`explain_context`、`attribution`（未归因时为 `null`）。
- D9 CLI 接入：`cli.py` 接入 `compare` / `explain` / `init` 与退出码（`0` 无差异 / `1` 存在差异 /
  `2` 配置或输入错误，统一中文错误提示）；`compare` 支持 `--key` / `--value` / 容差 /
  `--null-equal|--no-null-equal` / `--trim` / `--ignore-case` / `--normalize-width` / `--key-mode` /
  `--format text|md|json` / `--out DIR` / `--no-explain`；`explain` 读取 `diff-result.json` 并可用
  `--config` 覆盖归因参数；`init` 生成带注释模板并支持 `--force` 覆盖。
- D10 示例与端到端验收：新增 2 组完全合成示例 `examples/gmv-recon`（`filter_membership` +
  `currency` 混合归因：缺失 4 行、变更 2 行，净差额 `-4830.00`）与 `examples/orders-recon`
  （左右值列名不同 + 一对多 `grain` 归因：缺失 2 行、新增 6 行，净差额 `0.00`、绝对差额 `3200.00`），
  各含左右 CSV、`config.yaml`、`README.md`；新增 `tests/test_e2e.py`（14 项非慢速 + 1 项 20 万行
  大文件慢测），覆盖一致 / 值不同 / 行数不同 / 主键重复 / 粒度 / 列名不同 / GBK 编码 / 空表 /
  四格式报告 / 退出码 0·1·2 / `explain` 重归因 / `init` 模板与两组示例，并通过 CLI 跑通 20 组基准；
  中英文 README 完稿（快速开始、示例章节、路线图 D10 完成）。
- D11 GitHub Action 与中文长文：新增复合型 `action.yml`（`actions/setup-python@v5`、安装本包
  `[fuzzy]`、`scripts/github_action.py`、`actions/upload-artifact@v4`），输入 `left` / `right` /
  `config` / `key` / `value` / `out_dir` / `comment` / `fail_on` / `upload_artifacts` /
  `artifact_name` / `python_version`，输出 `exit_code` / `has_differences` / `report_path` /
  `out_dir`；Job Summary（按 UTF-8 字节截断）、四件套 artifact、PR 评论按
  `<!-- recon-diff-report -->` 标记创建或更新、`fail_on: never` 只把差异退出码 `1` 折算为 `0`、
  对账子进程剔除 `GITHUB_TOKEN` 与 Actions 运行时令牌；新增
  `.github/workflows/action-self-test.yml`（Ubuntu / Windows / macOS 一致样例冒烟、`gmv-recon`
  预期差异双模式、同仓库 PR 评论断言）、`docs/github-action.md`、中文长文
  `docs/articles/why-reports-disagree.zh.md` 与 `tests/test_github_action.py`；sdist 纳入 `action.yml`。
- D12 PyPI 发布与 v0.1.0 Release：新增 `.github/workflows/publish.yml`（`release: published` 与
  `workflow_dispatch`），校验标签 `v<version>` 与 `pyproject.toml` 版本一致，构建并在干净 venv
  安装校验 sdist / wheel，通过 PyPI Trusted Publishing（`pypi` environment、`id-token: write`）
  发布，再把两个发行文件上传到对应 GitHub Release；新增 `tests/test_publish_workflow.py` 覆盖
  触发条件、构建校验、可信发布、Release 附件与版本元数据一致性；中英文 README 定稿为
  v0.1.0 已发布并补齐 PyPI / Release / Action / 中文长文入口。2026-12-20 通过 PyPI
  Trusted Publishing 发布 `recon-diff 0.1.0`（`recon_diff-0.1.0-py3-none-any.whl` /
  `recon_diff-0.1.0.tar.gz`，附 publish attestation），干净环境 `pipx install recon-diff==0.1.0` 验收通过。

[Unreleased]: https://github.com/emmy470/recon-diff/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/emmy470/recon-diff/releases/tag/v0.5.1
[0.5.0]: https://github.com/emmy470/recon-diff/releases/tag/v0.5.0
[0.4.0]: https://github.com/emmy470/recon-diff/releases/tag/v0.4.0
[0.3.0]: https://github.com/emmy470/recon-diff/releases/tag/v0.3.0
[0.2.0]: https://github.com/emmy470/recon-diff/releases/tag/v0.2.0
[0.1.0]: https://github.com/emmy470/recon-diff/releases/tag/v0.1.0
