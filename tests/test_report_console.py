from __future__ import annotations

from dataclasses import replace

from explain_support import load_benchmark
from recon_diff.explain import explain_run
from recon_diff.report import build_report
from report_support import benchmark_view, console_text


def test_console_case01_summary_attribution_and_top_items() -> None:
    view = benchmark_view("case-01-refund-filter")
    text = console_text(view)
    assert "对账报告：左表（BI 导出） ↔ 右表（数仓 ADS）" in text
    assert view.summary_text in text
    assert "对比结果" in text
    assert "左表行数" in text and "120" in text
    assert "归因（1 条）" in text
    assert "[filter_membership]" in text
    assert "解释金额 12880.00 ｜ 净额 -12880.00 ｜ 解释率 100.00% ｜ 覆盖 37 项" in text
    assert "建议：核对右表过滤条件" in text
    assert "残差：0.00（0.00%，0 项）" in text
    assert "差异清单（共 37 项）" in text
    assert "removed-1" in text and "ORD-1084" in text
    assert "左表多出整行，金额 300.00" in text
    assert "仅显示前 10 项差异，其余 27 项见 report.md / report.html / diff.xlsx。" in text
    assert "备注：" not in text


def test_console_mixed_case16_lists_both_explanations() -> None:
    view = benchmark_view("case-16-mixed-filter-rounding")
    text = console_text(view)
    assert "归因（2 条）" in text
    assert "1. [filter_membership]" in text
    assert "2. [rounding]" in text
    assert "舍入差异" in text
    assert "解释金额 0.08" in text
    assert "残差：0.00（0.00%，0 项）" in text


def test_console_without_attribution() -> None:
    view = benchmark_view("case-01-refund-filter", with_attribution=False)
    text = console_text(view)
    assert "归因：未执行（--no-explain）。" in text
    assert "[filter_membership]" not in text
    assert "归因（1 条）" not in text
    assert "差异清单（共 37 项）" in text


def test_console_clean_case14() -> None:
    view = benchmark_view("case-14-identical-clean")
    text = console_text(view)
    assert "两表无差异，未产生归因。" in text
    assert "归因（0 条）" in text
    assert "差异清单：无差异。" in text
    assert "仅显示前" not in text


def test_console_unexplained_case15() -> None:
    view = benchmark_view("case-15-random-unexplained")
    text = console_text(view)
    assert "归因（0 条）" in text
    assert "没有规则命中，全部差异列为未解释残差。" in text
    assert "残差：29829.49（100.00%，60 项）" in text
    assert "差异清单（共 60 项）" in text
    assert "仅显示前 10 项差异，其余 50 项见" in text


def test_console_max_items_limits_table() -> None:
    view = benchmark_view("case-01-refund-filter")
    text = console_text(view, max_items=2)
    assert "removed-1" in text and "removed-2" in text
    assert "removed-3" not in text
    assert "仅显示前 2 项差异，其余 35 项见" in text
    zero = console_text(view, max_items=0)
    assert "仅显示前 0 项差异，其余 37 项见" in zero


def test_console_shows_non_hit_rule_notes_only_when_present() -> None:
    run = load_benchmark("case-01-refund-filter")
    attribution = explain_run(run)
    notes = [{"rule": "top_k", "note": "另有 1 条候选归因因 top_k=1 未展示"}]
    view = build_report(run.result, replace(attribution, rule_notes=notes), run.context)
    text = console_text(view)
    assert "备注：top_k: 另有 1 条候选归因因 top_k=1 未展示" in text
