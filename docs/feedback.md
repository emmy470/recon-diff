# 反馈与脱敏指南

`recon-diff` 的反馈默认公开在 GitHub Issue 中。公开 Issue、PR 评论、附件、artifact 与 Actions 日志对仓库读者可见，因此**任何真实报表、客户明细、内部表名、连接串、token 或截图都不能未经脱敏直接提交**。最安全的方式是用合成数据重建一个最小复现。

## 当前状态

- 当前版本为 `0.5.1`。本版修复 XLSX 同位置漏比和 CSV / TSV 读取差异，并提供 `recon-diff gui --self-test`。[发行说明与桌面下载](https://github.com/emmy470/recon-diff/releases/tag/v0.5.1)
- 截至 2026-12-23，仓库尚未收到外部公开对账案例或外部反馈；作者自测、`examples/` 与 20 组合成基准**不计为外部采用**。
- 欢迎提交脱敏或完全合成的真实对账场景；维护者只会在获得提交者明确同意后引用脱敏案例。

## 选择反馈渠道

| 需求 | 渠道 | 说明 |
| --- | --- | --- |
| 可复现的 bug / 报错 / 报告异常 | [Bug report](https://github.com/emmy470/recon-diff/issues/new?template=bug_report.yml) | 附最小复现、版本、环境、退出码与期望 / 实际结果 |
| 新规则 / 新能力 / 配置能力 | [Feature request](https://github.com/emmy470/recon-diff/issues/new?template=feature_request.yml) | 先描述对账问题与合成用例，再谈实现 |
| 真实对账案例（脱敏或合成） | [Reconciliation case](https://github.com/emmy470/recon-diff/issues/new?template=reconciliation_case.yml) | 描述场景、数据粒度、实际归因与残差、缺失的规则 |
| 安全漏洞 | [GitHub Security Advisory](https://github.com/emmy470/recon-diff/security/advisories/new) | 私密报告，不要在公开 Issue 贴出利用细节 |
| 使用问题 / 设计讨论 | [Issues](https://github.com/emmy470/recon-diff/issues) | 先读 [FAQ](faq.md) 与 [配置说明](config.md)；没有合适模板时查看 Issue 表单说明 |

提交前请先搜索已有 Issue，并确认问题不是由 [FAQ](faq.md) 中写明的边界导致（例如归因是候选解释、残差会如实保留、空值默认不等、fuzzy 需要 `[fuzzy]` 可选依赖）。

## 最小复现应包含什么

1. `recon-diff --version` 的输出与安装方式（pipx / uv / pip / 源码 / GitHub Action）。
2. 操作系统与 Python 版本。
3. 完整命令（含 `--config`、`--out`、`--format` 等参数）。
4. 最小配置 YAML 与最小左右数据（合成或脱敏 CSV / TSV / XLSX）。
5. 期望结果与实际结果：退出码 `0` / `1` / `2`、错误文本、`report.md` 片段或 `diff-result.json` 相关字段。
6. 是否使用了 fuzzy 主键、`--no-explain`、`fail_on: never` 或自定义配置项。

不要在公开内容中出现：真实订单号 / 合同号 / 客户名 / 手机号 / 身份证 / 地址 / 员工信息、内部库名 / 表名 / 指标代号、连接串 / 主机名 / 内网 URL、token / cookie / 密钥、带真实数据的截图或 Excel 隐藏工作表 / 批注 / 元数据、`report.html`、`diff.xlsx`、`diff-result.json` 中的原始行值。

推荐的脱敏顺序：

1. 优先把真实数据改写成**同构合成数据**：保持列名结构、类型、错误触发条件与行数级别，替换所有业务值。
2. 若必须保留部分数字，先确认数字本身不敏感；仍要移除可识别的主键、名称与内部描述。
3. 重新用合成 / 脱敏数据运行一次 `recon-diff compare --out`，确认问题仍可复现，再提交最小文件与报告片段。
4. 检查截图边缘、终端历史、文件路径、Excel 隐藏工作表与文档属性。

## 案例征集：我们需要哪些信息

如果你愿意分享真实对账经验，请在**脱敏或完全合成**的前提下说明：

- 两份报表分别是什么（BI 导出 / 数仓 ADS / 财务台账 / 对账明细等，可用泛化名称）、粒度、主键与值列；
- 你原本怀疑或已经确认的口径差异（过滤条件、时间窗、币种、去重键、粒度、舍入、迟到数据）；
- 实际运行的规则、解释金额、解释率、残差，以及哪些差异没有被解释；
- 哪条规则帮到了你，或你希望增加什么规则 / 配置项；
- 是否同意维护者在文档或文章中引用该脱敏案例（可选，只有勾选同意才会引用）。

维护者不会把作者自测、20 组合成基准或尚未验证的外部传闻写成“用户案例”；没有真实案例时会如实标注。

## 处理流程与响应目标

| 级别 | 判定标准 | 目标首次响应 | 目标处理 |
| --- | --- | --- | --- |
| P0 | 已发布产物不可用、默认行为泄露数据，或退出码把“有差异”当成“无差异”导致 CI 门禁失效 | 24 小时内确认 | 72 小时内给出规避方案或补丁 |
| P1 | 可复现的错误归因、常见平台失败、核心 CLI 回归 | 3 个工作日内确认 | 下一个补丁 / 次要版本 |
| P2 | 单场景输出、文档、可用性、新规则建议 | 7 个工作日内分诊 | 后续迭代或记录明确结论 |

以上是目标响应时间，不是合同 SLA；如果无法达到，会在项目进度说明中记录原因。处理流程：

1. 缺少复现的报告标记 `needs-repro`，维护者不猜测复现；
2. 可复现的报告确认问题、影响平台与验收标准；
3. 修复附带回归测试或合成用例，并在 `CHANGELOG.md` 记录用户可见变更；
4. Issue 以提交或发布链接关闭；无法复现或超出范围的问题会说明原因后关闭，不会静默忽略。

## 安全漏洞

请使用 [GitHub Security Advisory](https://github.com/emmy470/recon-diff/security/advisories/new) 私密报告，不要在公开 Issue 中贴出真实数据、token、内网地址或可利用细节。范围与边界见 [SECURITY.md](../.github/SECURITY.md)。
