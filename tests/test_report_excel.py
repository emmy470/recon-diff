from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from recon_diff.models import ColumnChange, RowChange, RowRef
from recon_diff.report import build_report, write_excel
from report_support import benchmark_view, simple_result


def test_excel_sheets_overview_and_properties(tmp_path: Path) -> None:
    view = benchmark_view("case-01-refund-filter")
    path = write_excel(view, tmp_path / "nested" / "diff.xlsx")
    assert path.is_file()
    workbook = load_workbook(path)
    assert workbook.sheetnames == ["概览", "归因", "残差", "差异明细", "变更列"]
    assert workbook.properties.creator == "recon-diff"
    assert "对账报告" in (workbook.properties.title or "")

    ws = workbook["概览"]
    assert "对账报告：左表（BI 导出） ↔ 右表（数仓 ADS）" in str(ws["A1"].value)
    pairs = [
        (str(row[0]), str(row[1]))
        for row in ws.iter_rows(min_row=1, max_col=2, values_only=True)
        if row[0] is not None and row[1] is not None
    ]
    assert ("摘要正文", view.summary_text) in pairs
    for label, value in view.overview_rows() + view.attribution_rows() + view.scope_rows():
        assert (label, value) in pairs, label
    for rule, note in view.rule_notes:
        assert (rule, note) in pairs


def test_excel_attribution_sheet_mixed_case(tmp_path: Path) -> None:
    view = benchmark_view("case-16-mixed-filter-rounding")
    path = write_excel(view, tmp_path / "diff.xlsx")
    ws = load_workbook(path)["归因"]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:L3"
    assert [ws.cell(row=1, column=col).value for col in (1, 2, 4, 5, 6)] == [
        "序号",
        "规则",
        "解释金额（绝对）",
        "净额（带符号）",
        "解释率",
    ]
    assert ws.max_row == 3
    first = view.explanations[0]
    second = view.explanations[1]
    assert ws["A2"].value == 1
    assert ws["B2"].value == "filter_membership"
    assert ws["C2"].value == first.title
    assert ws["D2"].value == pytest.approx(4500.0)
    assert ws["E2"].value == pytest.approx(-4500.0)
    assert ws["F2"].value == pytest.approx(first.explained_ratio)
    assert ws["F2"].number_format == "0.00%"
    assert ws["G2"].value == pytest.approx(first.confidence)
    assert ws["H2"].value == 15
    assert ws["I2"].value == first.item_ids_text
    assert ws["J2"].value == first.suggestion
    assert str(ws["K2"].value).lstrip().startswith("[")
    assert str(ws["L2"].value).lstrip().startswith("{")
    assert ws["B3"].value == "rounding"
    assert ws["D3"].value == pytest.approx(0.08)
    assert ws["E3"].value == pytest.approx(0.0)
    assert ws["F3"].value == pytest.approx(second.explained_ratio)
    assert ws["H3"].value == 8


def test_excel_diff_rows_are_highlighted_by_kind(tmp_path: Path) -> None:
    view = benchmark_view("case-15-random-unexplained")
    path = write_excel(view, tmp_path / "diff.xlsx")
    ws = load_workbook(path)["差异明细"]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:J61"
    assert ws.max_row == 61
    assert ws["A2"].value == "added-1"
    assert ws["B2"].value == "新增"
    assert ws["A17"].value.startswith("removed-")
    assert ws["B17"].value == "缺失"
    assert ws["A42"].value.startswith("changed-")
    assert ws["B42"].value == "变更"
    assert ws["C2"].value == "ORD-15X01"
    assert ws["D2"].value == pytest.approx(505.99)
    assert ws["E2"].value == pytest.approx(505.99)
    assert ws["F2"].value is None
    assert ws["G2"].value == 65
    assert ws["J2"].value == "右表多出整行，金额 505.99"
    for row in range(2, 17):
        assert ws.cell(row=row, column=1).fill.fgColor.rgb.endswith("E3F5E9")
        assert ws.cell(row=row, column=10).fill.fgColor.rgb.endswith("E3F5E9")
    for row in range(17, 42):
        assert ws.cell(row=row, column=1).fill.fgColor.rgb.endswith("FDE8E6")
    for row in range(42, 62):
        assert ws.cell(row=row, column=1).fill.fgColor.rgb.endswith("FFF3D6")
        assert ws.cell(row=row, column=10).fill.fgColor.rgb.endswith("FFF3D6")


def test_excel_case16_removed_and_changed_highlight(tmp_path: Path) -> None:
    view = benchmark_view("case-16-mixed-filter-rounding")
    path = write_excel(view, tmp_path / "diff.xlsx")
    ws = load_workbook(path)["差异明细"]
    assert ws.max_row == 24
    assert ws["B2"].value == "缺失"
    assert ws["F2"].value == 55
    assert ws["G2"].value is None
    assert ws["B17"].value == "变更"
    assert ws["F17"].value is not None and ws["G17"].value is not None
    assert ws["A2"].fill.fgColor.rgb.endswith("FDE8E6")
    assert ws["A17"].fill.fgColor.rgb.endswith("FFF3D6")


def test_excel_changes_sheet_multi_value_case(tmp_path: Path) -> None:
    view = benchmark_view("case-18-multi-value-currency")
    path = write_excel(view, tmp_path / "diff.xlsx")
    ws = load_workbook(path)["变更列"]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:I9"
    assert ws.max_row == 9
    assert ws["A2"].value == "changed-1"
    assert ws["C2"].value == "amount"
    assert ws["D2"].value == "amount"
    assert ws["E2"].value == "amount"
    assert ws["F2"].value == pytest.approx(710.0)
    assert ws["G2"].value == pytest.approx(100.0)
    assert ws["H2"].value == pytest.approx(-610.0)
    assert ws["I2"].value == "是"
    assert ws["C3"].value == "fee"
    assert ws["F3"].value == pytest.approx(71.0)
    assert ws["G3"].value == pytest.approx(10.0)
    assert ws["H3"].value == pytest.approx(-61.0)
    assert {ws.cell(row=row, column=3).value for row in range(2, 10)} == {"amount", "fee"}
    assert ws["A2"].fill.fgColor.rgb.endswith("FFF3D6")


def test_excel_residual_sheet_case15(tmp_path: Path) -> None:
    view = benchmark_view("case-15-random-unexplained")
    path = write_excel(view, tmp_path / "diff.xlsx")
    ws = load_workbook(path)["残差"]
    assert ws.auto_filter.ref == "A1:E61"
    assert ws.max_row == 61
    assert ws["A2"].value == "added-1"
    assert ws["B2"].value == "新增"
    assert ws["C2"].value == "ORD-15X01"
    assert ws["D2"].value == pytest.approx(505.99)
    assert ws["E2"].value == "右表多出整行，金额 505.99"
    assert ws["A2"].fill.fgColor.rgb.endswith("E3F5E9")


def test_excel_no_differences_and_no_attribution(tmp_path: Path) -> None:
    clean = write_excel(benchmark_view("case-14-identical-clean"), tmp_path / "clean.xlsx")
    workbook = load_workbook(clean)
    assert workbook["归因"]["A2"].value == "两表无差异，无归因条目。"
    assert workbook["残差"]["A2"].value == "无未解释残差。"
    assert workbook["差异明细"]["A2"].value == "两表无差异。"
    assert workbook["变更列"]["A2"].value == "无字段级差异。"

    plain = write_excel(
        benchmark_view("case-01-refund-filter", with_attribution=False), tmp_path / "plain.xlsx"
    )
    workbook = load_workbook(plain)
    assert workbook["归因"]["A2"].value == "本次未执行归因（--no-explain）。"
    assert workbook["残差"]["A2"].value == "本次未执行归因（--no-explain）。"
    pairs = [
        (str(row[0]), str(row[1]))
        for row in workbook["概览"].iter_rows(min_row=1, max_col=2, values_only=True)
        if row[0] is not None and row[1] is not None
    ]
    assert ("归因状态", "未执行（--no-explain）") in pairs


def test_excel_guards_formula_injection_and_illegal_chars(tmp_path: Path) -> None:
    removed = RowRef(
        item_id="removed-1",
        key="=1+1\x00",
        row_index=0,
        data={"order_id": "=1+1", "amount": "5"},
        amount=5.0,
        delta=-5.0,
    )
    change = RowChange(
        item_id="changed-1",
        key="=SUM(A1)",
        left_index=0,
        right_index=0,
        left={"order_id": "=SUM(A1)", "amount": "=1+1"},
        right={"order_id": "=SUM(A1)", "amount": "=2+2"},
        changes=[
            ColumnChange(
                column="amount",
                left_column="amount",
                right_column="amount",
                left="=1+1",
                right="=2+2",
                delta=None,
                numeric=False,
            )
        ],
        amount_delta=0.0,
    )
    result = simple_result(
        removed=[removed],
        changed=[change],
        total_amount_left=5.0,
        total_amount_right=0.0,
    )
    view = build_report(result)
    path = write_excel(view, tmp_path / "guard.xlsx")
    workbook = load_workbook(path)
    diffs = workbook["差异明细"]
    assert diffs["C2"].value == "'=1+1"
    assert diffs["C2"].data_type == "s"
    assert diffs["C3"].value == "'=SUM(A1)"
    assert diffs["C3"].data_type == "s"
    changes = workbook["变更列"]
    assert changes["F2"].value == "'=1+1"
    assert changes["F2"].data_type == "s"
    assert changes["G2"].value == "'=2+2"
    assert changes["G2"].data_type == "s"


def test_excel_attribution_sheet_message_for_unexplained(tmp_path: Path) -> None:
    path = write_excel(benchmark_view("case-15-random-unexplained"), tmp_path / "diff.xlsx")
    ws = load_workbook(path)["归因"]
    assert ws["A2"].value == "没有规则命中，全部差异列为未解释残差。"
    assert ws.auto_filter.ref is None
