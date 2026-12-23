# 发布后运营手册（v0.5.x）

本文件供维护者使用：记录 v0.5.0 发布后的运营检查清单、反馈处理方式、传播草稿与复盘模板。**这里的内容不会自动发布，也不构成对外事实声明；发布到任何渠道前必须按当时实际情况核对并替换日期、链接与数字。**

## 1. 当前基线（2026-12-23）

- `recon-diff 0.5.0` 已于 2026-12-23 发布到 PyPI 与 GitHub Release（tag `v0.5.0`）；`publish-pypi` 工作流 `build` / `publish` 通过，`desktop-build` 四目标构建与 `attach-desktop-release` 附件校验通过，Release 附 Windows / Linux / macOS 桌面产物与 `SHA256SUMS.txt`。上一版本 `0.4.0` 于 2026-12-21 发布。
- 仓库当前为 1 star、0 fork、0 个外部 Issue / 外部公开案例；尚无首批外部用户反馈，也尚无外部采用声明。作者自测、`examples/` 与 20 组合成基准不计为外部案例。
- 当前已知 P0 bug：无。v0.5.0 新增表格数据块识别与同位置多表对比、批量对账（`batch`）、自定义归因规则插件 API 与多模式桌面 / GitHub Action；核心离线边界不变（本地只读、不执行任意 SQL、不联网；插件仅加载用户显式启用并已安装的 entry point；桌面版同样不联网、不收集遥测）。
- 详细进度、测试数与发布证据记录在父工作区的 `工作进度说明/P3-progress.md`。

## 2. 发布后 0–7 天检查清单

- [ ] 核对 PyPI `recon-diff` 0.5.0 文件、publish attestation、GitHub Release 附件（wheel / sdist、Windows GUI 与 CLI exe、Linux / macOS tar.gz、`SHA256SUMS.txt`）与 tag `v0.5.0` 指向一致。
- [ ] 核对 `uses: emmy470/recon-diff@v0.5.0` 在示例工作流可用，CI 与 `action-self-test` 在 `main` 全绿；三平台桌面产物经 `--check-runtime` 与 `--self-test` 验证。
- [ ] 每天查看 Issues / PR：Bug、Feature、Reconciliation case 按 [反馈与脱敏指南](feedback.md) 分诊；缺少复现先要最小合成样例，不凭猜测修。
- [ ] 同类问题出现两次：补进 [FAQ](faq.md) 与 [FAQ (English)](faq.en.md)，必要时补最小测试。
- [ ] 确认外部反馈与案例后才更新“谁在用 / 用户案例”；未获书面许可或未脱敏时只记录在内部进度表，不公开引用。
- [ ] 若发现 P0：在 `fix/...` 分支修复并关联 Issue，补回归测试与 `CHANGELOG.md`，发布补丁版本（见下一节），不要移动已发布 tag。
- [ ] 每周记录 Star / fork / 外部 Issue / 外部案例数与下一步动作（见第 4 节）。

## 3. 补丁版本发布流程

1. 确认问题级别与影响范围，在 GitHub Issue 记录复现与验收标准。
2. 从 `main` 新建 `fix/<scope>` 分支，修复并补回归测试 / 合成 fixture。
3. 更新 `pyproject.toml` 与 `src/recon_diff/__init__.py` 版本号、`CHANGELOG.md`，运行完整本地校验（ruff / mypy / pytest 非慢速 + slow）。
4. PR 说明 `Closes #N`，等待 `ci` 与 `action-self-test` 全绿后合并。
5. 打新 tag `vX.Y.Z` 并创建 GitHub Release（发布事件会触发 `.github/workflows/publish.yml`：校验 tag 与版本一致、构建并干净安装冒烟、PyPI 可信发布、上传 Release 附件）。
6. 用全新 pipx 环境执行 `pipx install recon-diff==X.Y.Z`，核对 `--version` 与 `gmv-recon` 示例退出码和报告关键数字。
7. 在 Issue 公布修复与版本号；如已发布版本存在严重问题，评估 PyPI yank（保留版本与通知，不覆盖已发布文件）。

## 4. 指标与复盘模板

计划书目标（**目标，不是既有成绩**）：T+7 ≥ 60 Star；T+30 ≥ 200 Star；至少 5 个外部用户公开真实对账案例（脱敏或合成后）。

| 检查点 | 日期 | Star | Fork | 外部 Issue / 案例 | 结论与下一步 |
| --- | --- | --- | --- | --- | --- |
| 基线（发布后第 1 天） | 2026-12-21 | 1 | 0 | 0 / 0 | 无外部反馈；继续观察与维护 |
| T+7 | 2026-12-27 | 待记录 | 待记录 | 待记录 | 待复盘 |
| T+30 | 2027-01-19 | 待记录 | 待记录 | 待记录 | 待复盘 |

复盘问题：哪些渠道带来真实反馈？FAQ 新增了哪些问题？是否有规则误报或高频缺失规则？桌面版是否带来安装 / 首次打开问题（SmartScreen / Gatekeeper / Linux Tk 运行库）？表格数据块识别 / 批量对账 / 自定义规则插件是否带来真实反馈？是否具备进入 v0.6 的条件？

## 5. 首批用户反馈记录

| 日期 | 来源渠道 | 版本 | 问题 / 场景摘要 | 是否允许公开引用 | 状态 | 关联 Issue |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-21 | — | 0.2.0 | 尚无外部反馈（作者自测与 20 组合成基准不计为外部案例） | — | — | — |
| 2026-12-21 | — | 0.3.0 | 尚无外部反馈（作者自测、20 组合成基准与桌面版自检不计为外部案例） | — | — | — |
| 2026-12-21 | — | 0.4.0 | 尚无外部反馈（作者自测、20 组合成基准、桌面版自检与 v0.4 示例不计为外部案例） | — | — | — |
| 2026-12-23 | — | 0.5.0 | 尚无外部反馈（作者自测、20 组合成基准、桌面版自检与 v0.5 示例不计为外部案例） | — | — | — |

收到真实反馈后，只记录**脱敏摘要**与是否获准公开引用；完整复现留在 Issue 或本地，不把真实数据写入仓库。

## 6. 传播草稿（未发布）

传播角度：不要讲“又一个 diff 工具”，讲“对账归因”——两张报表对不上，多数时候不是系统坏了，而是口径不同；先按主键对齐差异，再用 7 条候选规则给出「差在哪、为什么差」、证据与残差。

发布前统一核对：

- 只引用当前版本真实具备的能力与真实数字；不要写“全自动归因”“准确率 100%”“支持远程数据库直连”等未实现承诺。
- 合成示例 `examples/gmv-recon` 的可复算数字：缺失 4 行 / 变更 2 行，净差额 `-4830.00`，`filter_membership` 解释 `3000.00`，`currency` 解释 `1830.00`，残差 `0.00`。它完全由程序合成。
- 20/20 是作者对 20 组合成基准的回归验证，不是外部采用或任意真实数据的准确率承诺。
- 不在未获同意时引用任何公司名、个人案例或 Star 数；不要把“待提交 PR”或“作者自测”写成外部采用。
- 遵守各社区对自发项目的规则；同一天不要把同一段文字跨版复制到多个社区。

### Show HN / Reddit（英文）

**Title**

`Show HN: recon-diff – explain why two exported reports disagree`

**Body 草稿**

Two exports from the same month rarely disagree for no reason. Usually a filter, a time window, a currency conversion, a dedup key, or a grain difference explains the gap — but finding that out takes an afternoon of manual comparison.

`recon-diff` is a local CLI that takes two CSV / TSV / XLSX exports, aligns rows by key, classifies differences (added / removed / changed), and runs 7 candidate attribution rules. It returns evidence, an explained amount, and an explicit residual — candidate explanations, not an automatic verdict.

In the synthetic `gmv-recon` example (11 rows vs 7 rows, 6 differences), `filter_membership` accounts for 3000.00 of missing REFUNDED rows and `currency` accounts for 1830.00 of CNY-vs-USD differences, leaving zero residual on a net delta of -4830.00. It also writes Markdown / HTML / Excel / JSON reports, exits 0 / 1 / 2 for CI gating, and has a composite GitHub Action with a job summary, artifact, and PR comment.

Current scope is explicit: v0.5 reads local CSV / TSV / XLSX / Parquet and local DuckDB tables or views (read-only, no arbitrary SQL, no remote database connections), adds table data-block detection (including same-position multi-table comparison), batch reconciliation (`batch`), a custom attribution rule plugin API (opt-in via Python entry points and `explain.plugins`), multi-party reconciliation (`multi`), baseline comparison (`baseline`), and weekly reports (`weekly`) on top of the streaming exact-key engine, multi-mode Tkinter desktop GUI, and standalone Windows / Linux / macOS executables (no Python required, no console window on Windows), and keeps unexplained differences in the residual. Fuzzy keys and XLSX remain in memory (1M-row exact target ≤ 3 minutes; about 14 seconds on my development machine, reference only). The 20 synthetic benchmarks hit 20/20 against the built-in rules, which is my own regression check — not external adoption.

Install: `pipx install recon-diff`. Code and docs: https://github.com/emmy470/recon-diff

Feedback I would find most useful: which definition gaps you hit in your own month-end reconciliations, and what a minimal synthetic reproduction looks like. No real data needed — see the redaction guide in `docs/feedback.md`.

### 掘金 / 知乎（中文）

**标题候选**

- `两张报表对不上时，先分清“差在哪”和“为什么差”`
- `月结对账：把差异清单和候选归因分开做`

**正文骨架**

1. 用合成示例 `examples/gmv-recon` 说明差异事实与候选归因的区别：左 11 行、右 7 行，缺失 4 / 变更 2，净差额 `-4830.00`，`filter_membership` + `currency` 解释 `4830.00`、残差 `0.00`。
2. 给出 7 条规则与「候选 + 证据 + 建议」的定位；说明解释率、绝对差额、残差净额的口径，以及 `case-15` 保持 100% 残差的反例。
3. 展示四件套报告与退出码 `0 / 1 / 2`、GitHub Action 的工作流摘要 / artifact / PR 评论。
4. 明确边界：只读本地 Parquet / DuckDB 文件或表、不连接远程数据库、不接受任意 SQL；自定义规则需通过已安装的 Python 包 entry point 提供并在 `explain.plugins` 显式启用，默认不加载第三方插件；v0.5 新增表格数据块识别与同位置多表对比、批量对账（`batch`）与多模式桌面端；`multi` / `baseline` / `weekly` / `batch` 仅读写本地报表与 `diff-result.json`；流式仅 exact 主键，fuzzy 与 XLSX 走内存路径；桌面版为 Windows / Linux / macOS 独立可执行程序，同样不联网；20/20 是作者自测；所有示例均为合成数据。
5. 结尾邀请读者用合成数据复现并提交脱敏案例，不直接索要 Star。

链接：中文长文 [docs/articles/why-reports-disagree.zh.md](articles/why-reports-disagree.zh.md)、仓库 https://github.com/emmy470/recon-diff、PyPI https://pypi.org/project/recon-diff/。

### V2EX / 即刻（短帖）

**标题**

`做了一个本地对账 CLI：两份报表对不上时，找出差异并给出候选归因`

**正文草稿**

对账时“差在哪”和“为什么差”经常混在一起查。`recon-diff` 先把两份 CSV / TSV / Excel（v0.2 还支持 Parquet 与本地 DuckDB 表 / 视图）按主键对齐，列出新增 / 缺失 / 变更，再用 7 条规则给出候选归因、证据、解释金额与残差——不承诺全自动结论，解释不了的部分会明确留下。

支持终端 / Markdown / HTML / Excel / JSON 报告，退出码 0 / 1 / 2 可接 CI，也有 GitHub Action。v0.5 新增表格数据块识别与同位置多表对比、批量对账（`batch`）与自定义归因规则插件（`explain.plugins`），并保留 v0.4 的多方对账 / 基线对比 / 周报（`multi` / `baseline` / `weekly`）与 v0.3 的 Tkinter 桌面图形界面及 Windows / Linux / macOS 独立可执行程序（Windows 为 GUI 子系统，不弹黑框；首次运行可能有 SmartScreen / Gatekeeper 提示）；示例数据全部是合成的，当前版本只读取本地文件 / 数据库文件，不连接远程数据库，也不执行任意 SQL。仓库：https://github.com/emmy470/recon-diff （Apache-2.0）。想听听大家月结对账里最常见的口径差异是什么。

## 7. 话术与风险边界

- 归因是候选解释，不是自动判决；报告必须保留残差并给证据与核对建议。
- v0.5 只读本地 Parquet / `.duckdb` / `.ddb` 表或视图（`read_only=True` + `enable_external_access=False`，不接受任意 SQL），不连接远程数据库；`multi` / `baseline` / `weekly` / `batch` 只读写本地报表与 `diff-result.json`，不联网；自定义规则通过已安装包的 `recon_diff.rules` entry point 提供并在 `explain.plugins` 显式启用，默认不加载第三方插件；流式仅支持 exact 主键，fuzzy 与 XLSX 为内存路径；桌面版为未签名发行包，不提供自动更新。
- 核心 CLI 离线；GitHub Action 会把 Markdown 报告发到当前仓库 PR 评论、写 Job Summary 与上传 artifact，公开仓库必须先脱敏。
- 不编造数据、用户、Star、客户案例或响应时间承诺；响应目标见 [feedback.md](feedback.md)，不是 SLA。
- 若后续在 PyPI 项目页补充项目链接或元数据，保持与 `pyproject.toml` 的 `[project.urls]` 一致。
