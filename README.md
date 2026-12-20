# P3 · recon-diff（报表对账与差异归因）· 代码工作目录

> 本文件夹是 **P3 项目的代码工作目录**，所有代码、测试、示例、CI 都在此完成。
> 计划书：[..\计划书\P3-recon-diff.md](../计划书/P3-recon-diff.md)
> 进度状态源：[..\工作进度说明\P3-progress.md](../工作进度说明/P3-progress.md)

---

## 1. 强制规则

1. **禁止**把代码写进 `计划书\` 或 `工作进度说明\` 目录；那两个目录只放文档。
2. 本文件夹是**独立 Git 仓库**（`git init -b main`），与 `OpenSourcePlans` 根目录不是一个仓库。
3. 每次提交后，回到 `..\工作进度说明\P3-progress.md` 追加一行任务记录（日期 / 任务 / 产出 / 验收 / 状态）并更新「当前状态」与「本次会话待办」。
4. 计划书只在方案本身变更时修订，修订原因记入进度文件「计划书变更」。
5. examples / fixtures 中的数据**必须完全合成**；20 组合成基准是归因引擎的全部价值锚点，禁止用真实企业报表。

## 2. 目录约定

```
recon-diff/
├─ src/recon_diff/     # 包源码（io/align/compare/explain/report/cli）
├─ tests/
├─ examples/                 # 合成对账样例 + 20 组基准（含「已知根因」标注）
├─ docs/
├─ .github/workflows/
├─ pyproject.toml
└─ README.md
```

## 3. 初始化命令（30 分钟）

```powershell
cd D:\Others\Git\OpenSourcePlans\recon-diff
git init -b main
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip uv
uv pip install -e ".[dev]"
git config user.name "emmy470"
git config user.email "<你的 GitHub 邮箱>"
```

## 4. 首批任务（与进度文件「本次会话待办」一致）

1. 复核查重 `recon-diff`（GitHub / PyPI / npm）：2026-12-04 已核验三平台均未占用；开工前 24h 再复核一次，冲突则启用备选名 `reconward`（证据见 [..\计划书\命名决策.md](../计划书/命名决策.md)）。
2. 写 `pyproject.toml` + `src/recon_diff/__init__.py` + `cli.py` 骨架。
3. 按计划书 §12 写 README 骨架 12 段 + 作者署名块。
4. 建 3 个 GitHub Issue：epic-对齐与差异 / epic-归因引擎 / epic-报告。
5. **先做 5 组合成对账样例并写好「已知根因」标注**，再做 D1-D2。

---

## 5. 作者与致谢

- **作者**：emmy470（GitHub：https://github.com/emmy470）｜ KingSleyF（Gitee：https://gitee.com/KingSleyF）
