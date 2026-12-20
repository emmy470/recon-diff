from __future__ import annotations

from recon_diff.models import RowRef
from recon_diff.report import build_report, render_markdown
from report_support import benchmark_view, simple_result


def test_markdown_case01_sections_and_details() -> None:
    view = benchmark_view("case-01-refund-filter")
    text = render_markdown(view)
    assert text.startswith("# 对账报告：左表（BI 导出） ↔ 右表（数仓 ADS）")
    assert "\r" not in text
    assert text.endswith("\n")
    for heading in (
        "## 摘要",
        "## 对比结果",
        "## 归因",
        "## 残差",
        "## 差异清单",
        "## 规则备注",
        "## 口径",
    ):
        assert heading in text
    assert view.summary_text in text
    assert "| 左表行数 | 120 |" in text
    assert "| 总差额（右−左） | -12880.00 |" in text
    assert "### 1. `filter_membership` — 过滤口径差异" in text
    assert "- 解释金额（绝对）：12880.00" in text
    assert "- 净额（带符号）：-12880.00" in text
    assert "- 解释率：100.00%" in text
    assert "- 置信度：100.00%" in text
    assert "- 覆盖差异项：37 项" in text
    assert "- 核对建议：核对右表过滤条件" in text
    assert "**证据（5 条）**：" in text
    assert "**详情**：" in text
    assert "```json" in text
    assert "### 缺失（removed，37 项）" in text
    assert "### 新增（added，0 项）" in text
    assert "### 变更（changed，0 项）" in text
    assert (
        "| removed-1 | ORD-1084 | 300.00 | -300.00 | 83 | — | 左表多出整行，金额 300.00 |" in text
    )
    assert "无未解释残差（残差绝对额 0.00，占比 0.00%）。" in text
    assert "| time_window | 未命中 |" in text
    assert "| 主键列 | order_id |" in text
    assert "| 值列对 | amount → pay_amount |" in text
    assert "| 绝对容差 | 0.01 |" in text
    assert "| 左表文件 |" in text and "left.csv" in text


def test_markdown_mixed_case16_has_two_explanation_blocks() -> None:
    view = benchmark_view("case-16-mixed-filter-rounding")
    text = render_markdown(view)
    assert "### 1. `filter_membership`" in text
    assert "### 2. `rounding` — 舍入差异" in text
    assert "- 解释金额（绝对）：4500.00" in text
    assert "- 解释金额（绝对）：0.08" in text
    assert "- 净额（带符号）：0.00" in text
    assert text.count("```json") == 4
    assert "无未解释残差（残差绝对额 0.00，占比 0.00%）。" in text


def test_markdown_without_attribution() -> None:
    view = benchmark_view("case-01-refund-filter", with_attribution=False)
    text = render_markdown(view)
    assert "本次未执行归因（`--no-explain`）。" in text
    assert "未执行归因，无残差数据。" in text
    assert "| 归因状态 | 未执行（--no-explain） |" in text
    assert "### 1. `" not in text
    assert "## 规则备注" not in text
    assert "```json" not in text
    assert "### 缺失（removed，37 项）" in text


def test_markdown_clean_case14() -> None:
    view = benchmark_view("case-14-identical-clean")
    text = render_markdown(view)
    assert "两表无差异，未产生归因。" in text
    assert "两表无差异。" in text
    assert "### 新增" not in text
    assert "### 缺失" not in text
    assert "### 变更" not in text


def test_markdown_unexplained_case15_residual_and_notes() -> None:
    view = benchmark_view("case-15-random-unexplained")
    text = render_markdown(view)
    assert "没有规则命中，全部差异列为未解释残差。" in text
    assert "未解释残差 29829.49（净额 -11823.09，占比 100.00%），共 60 项。" in text
    assert "…（共 60 项，其余见 diff.xlsx 的「残差」工作表）" in text
    assert "| 归因状态 | 未命中规则 |" in text
    assert "## 规则备注" in text
    assert "| time_window | 未命中 |" in text


def test_markdown_multi_value_changed_rows() -> None:
    view = benchmark_view("case-18-multi-value-currency")
    text = render_markdown(view)
    assert "### 变更（changed，4 项）" in text
    assert "amount: 710.00 → 100.00（差额 -610.00）；fee: 71.00 → 10.00（差额 -61.00）" in text


def test_markdown_escapes_table_pipes_and_newlines() -> None:
    removed = RowRef(
        item_id="removed-1",
        key="A|B\nC",
        row_index=0,
        data={"order_id": "A|B\nC", "amount": "1"},
        amount=1.0,
        delta=-1.0,
    )
    view = build_report(
        simple_result(removed=[removed], total_amount_left=1.0, total_amount_right=0.0)
    )
    text = render_markdown(view)
    assert "| removed-1 | A\\|B<br>C | 1.00 | -1.00 | 0 | — | 左表多出整行，金额 1.00 |" in text


def test_markdown_heading_sanitizes_title_whitespace() -> None:
    view = benchmark_view("case-01-refund-filter")
    assert "\n" not in next(
        line for line in render_markdown(view).splitlines() if line.startswith("### 1. `")
    )
