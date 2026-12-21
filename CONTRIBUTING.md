# 参与贡献

感谢你愿意改进 `recon-diff`。提 Issue 或 PR 前请先看下面的约定。

## 开发环境

需要 Python 3.11 或更新版本。

```powershell
git clone https://github.com/emmy470/recon-diff.git
cd recon-diff
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
```

## 提交前自检

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\python.exe -m pytest -q --cov=recon_diff --cov-report=term-missing --cov-fail-under=85
```

## 约定

- **提交信息**：Conventional Commits（`feat:` / `fix:` / `docs:` / `test:` / `refactor:` / `chore:`）。
- **分支与 PR**：功能分支 `feat/<scope>-<short>`（修复用 `fix/...`），PR 描述中关联对应 Issue（`Closes #N` / `Refs #N`），CI 全绿后合并。
- **测试**：核心逻辑行覆盖率 ≥ 85%；新功能附带单元测试或端到端测试，修复附带回归用例。
- **数据红线**：`examples/`、`tests/fixtures/` 与文档中的数据必须**完全合成或脱敏**，禁止出现真实企业库名、内部指标名、客户名、连接串或密钥。
- **离线优先**：核心流程不得发起任何网络请求；`recon-diff` 只在本机读写用户显式指定的文件。
- **类型与风格**：`ruff`（lint + format）与 `mypy --strict` 必须通过。

## 反馈与运营

- 提交 Issue 前先看 [FAQ](docs/faq.md) 与 [反馈与脱敏指南](docs/feedback.md)；Bug、功能建议与真实对账案例分别使用仓库的 Issue 表单，安全漏洞走私密 Advisory。
- 发布后检查清单、补丁发布流程与传播草稿见 [发布后运营手册](docs/operations.md)。
- 文档改动需保持中英文 README 标题对应、本地链接有效，并在 `CHANGELOG.md` 的 `[Unreleased]` 下记录用户可见变化。

## 作者与致谢

- **作者**：GitHub：https://github.com/emmy470 ｜ Gitee：https://gitee.com/KingSleyF
- 感谢所有提交 Issue、建议与 PR 的使用者。
