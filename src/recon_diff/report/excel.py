"""Excel 差异工作簿（openpyxl）：概览、归因、残差、差异明细（按类型高亮）与变更列。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from recon_diff import __version__
from recon_diff.align import parse_decimal
from recon_diff.models import ColumnChange
from recon_diff.report.common import ReportItem, ReportView, text_value

SHEET_OVERVIEW = "概览"
SHEET_ATTRIBUTION = "归因"
SHEET_RESIDUAL = "残差"
SHEET_DIFFS = "差异明细"
SHEET_CHANGES = "变更列"
SHEET_NAMES: tuple[str, ...] = (
    SHEET_OVERVIEW,
    SHEET_ATTRIBUTION,
    SHEET_RESIDUAL,
    SHEET_DIFFS,
    SHEET_CHANGES,
)

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TITLE_FONT = Font(bold=True, size=14)
SECTION_FILL = PatternFill("solid", fgColor="DCE6F1")
SECTION_FONT = Font(bold=True, color="1F4E78")
LABEL_FONT = Font(color="334E68")
MUTED_FONT = Font(color="5B6B7C", size=9)
KIND_FILLS: dict[str, PatternFill] = {
    "added": PatternFill("solid", fgColor="E3F5E9"),
    "removed": PatternFill("solid", fgColor="FDE8E6"),
    "changed": PatternFill("solid", fgColor="FFF3D6"),
}
KIND_FONTS: dict[str, Font] = {
    "added": Font(bold=True, color="1E7B45"),
    "removed": Font(bold=True, color="B42318"),
    "changed": Font(bold=True, color="9A6700"),
}
SIGNED_FORMAT = "+0.00;-0.00;0.00"
_THIN = Side(style="thin", color="D9E2EC")
BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _safe_string(value: object) -> str:
    """清洗非法控制字符，并把以 ``=`` 开头的文本转成普通字符串，避免被 Excel 当公式执行。"""
    text = _ILLEGAL.sub("", text_value(value))
    if text.startswith("="):
        return "'" + text
    return text


def _set(
    ws: Worksheet,
    row: int,
    column: int,
    value: object,
    *,
    fill: PatternFill | None = None,
    font: Font | None = None,
    number_format: str | None = None,
    align: str | None = None,
    wrap: bool = False,
) -> Cell:
    safe: object = _safe_string(value) if isinstance(value, str) else value
    cell = ws.cell(row=row, column=column, value=safe)
    cell.border = BORDER
    if fill is not None:
        cell.fill = fill
    if font is not None:
        cell.font = font
    if number_format is not None:
        cell.number_format = number_format
    cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=wrap)
    return cell


def _write_header(
    ws: Worksheet,
    row: int,
    headers: list[str],
    *,
    widths: list[int] | None = None,
) -> None:
    for column, header in enumerate(headers, start=1):
        _set(ws, row, column, header, fill=HEADER_FILL, font=HEADER_FONT, align="center")
    ws.row_dimensions[row].height = 22
    if widths is not None:
        for column, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(column)].width = width


def _write_kv_section(
    ws: Worksheet,
    start_row: int,
    title: str,
    rows: list[tuple[str, str]],
) -> int:
    _set(ws, start_row, 1, title, fill=SECTION_FILL, font=SECTION_FONT)
    _set(ws, start_row, 2, "", fill=SECTION_FILL)
    row = start_row + 1
    for label, value in rows:
        _set(ws, row, 1, label, font=LABEL_FONT)
        _set(ws, row, 2, value, wrap=True)
        if len(value) > 60:
            ws.row_dimensions[row].height = min(150, 15 * ((len(value) + 54) // 55))
        row += 1
    return row + 1


def _write_overview(ws: Worksheet, view: ReportView) -> None:
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 110
    result = view.result
    _set(ws, 1, 1, f"对账报告：{result.left_name} ↔ {result.right_name}", font=TITLE_FONT)
    _set(
        ws,
        2,
        1,
        f"recon-diff v{__version__} ｜ 同一结果四格式一致：report.md / report.html / diff.xlsx / diff-result.json",
        font=MUTED_FONT,
    )
    row = 4
    row = _write_kv_section(ws, row, "摘要", [("摘要正文", view.summary_text)])
    row = _write_kv_section(ws, row, "对比结果", view.overview_rows())
    row = _write_kv_section(ws, row, "归因汇总", view.attribution_rows())
    row = _write_kv_section(ws, row, "口径", view.scope_rows())
    if view.rule_notes:
        _set(ws, row, 1, "规则备注", fill=SECTION_FILL, font=SECTION_FONT)
        _set(ws, row, 2, "", fill=SECTION_FILL)
        row += 1
        _write_header(ws, row, ["规则", "备注"])
        row += 1
        for rule, note in view.rule_notes:
            _set(ws, row, 1, rule)
            _set(ws, row, 2, note)
            row += 1


def _write_attribution(ws: Worksheet, view: ReportView) -> None:
    headers = [
        "序号",
        "规则",
        "标题",
        "解释金额（绝对）",
        "净额（带符号）",
        "解释率",
        "置信度",
        "条目数",
        "条目编号",
        "核对建议",
        "证据（JSON）",
        "详情（JSON）",
    ]
    widths = [6, 20, 42, 16, 16, 10, 10, 8, 36, 50, 60, 60]
    _write_header(ws, 1, headers, widths=widths)
    ws.freeze_panes = "A2"
    if view.attribution is None:
        _set(ws, 2, 1, "本次未执行归因（--no-explain）。")
        return
    if not view.explanations:
        message = (
            "没有规则命中，全部差异列为未解释残差。"
            if view.has_differences
            else "两表无差异，无归因条目。"
        )
        _set(ws, 2, 1, message)
        return
    row = 2
    for index, explanation in enumerate(view.explanations, start=1):
        _set(ws, row, 1, index, align="center")
        _set(ws, row, 2, explanation.rule)
        _set(ws, row, 3, explanation.title, wrap=True)
        _set(ws, row, 4, explanation.explained_amount, number_format="0.00", align="right")
        _set(ws, row, 5, explanation.net_amount, number_format=SIGNED_FORMAT, align="right")
        _set(ws, row, 6, explanation.explained_ratio, number_format="0.00%", align="right")
        _set(ws, row, 7, explanation.confidence, number_format="0.00%", align="right")
        _set(ws, row, 8, explanation.item_count, align="right")
        _set(ws, row, 9, explanation.item_ids_text, wrap=True)
        _set(ws, row, 10, explanation.suggestion, wrap=True)
        _set(ws, row, 11, explanation.evidence_json, wrap=True)
        _set(ws, row, 12, explanation.details_json, wrap=True)
        row += 1
    ws.auto_filter.ref = f"A1:L{row - 1}"


def _write_residual(ws: Worksheet, view: ReportView) -> None:
    headers = ["编号", "类型", "主键", "金额差额", "说明"]
    widths = [12, 10, 24, 14, 64]
    _write_header(ws, 1, headers, widths=widths)
    ws.freeze_panes = "A2"
    if view.attribution is None:
        _set(ws, 2, 1, "本次未执行归因（--no-explain）。")
        return
    items = view.residual_items
    if not items:
        _set(ws, 2, 1, "无未解释残差。")
        return
    for row, item in enumerate(items, start=2):
        fill = KIND_FILLS.get(item.kind)
        _set(ws, row, 1, item.item_id, fill=fill)
        _set(ws, row, 2, item.kind_label, fill=fill)
        _set(ws, row, 3, item.key, fill=fill)
        _set(ws, row, 4, item.delta, fill=fill, number_format=SIGNED_FORMAT, align="right")
        _set(ws, row, 5, item.detail, fill=fill, wrap=True)
    ws.auto_filter.ref = f"A1:E{len(items) + 1}"


def _write_diffs(ws: Worksheet, view: ReportView) -> None:
    headers = [
        "编号",
        "类型",
        "主键",
        "金额",
        "金额差额",
        "左表行",
        "右表行",
        "左表时间",
        "右表时间",
        "说明",
    ]
    widths = [12, 8, 24, 14, 14, 10, 10, 20, 20, 76]
    _write_header(ws, 1, headers, widths=widths)
    ws.freeze_panes = "A2"
    if not view.items:
        _set(ws, 2, 1, "两表无差异。")
        return
    for row, item in enumerate(view.items, start=2):
        fill = KIND_FILLS.get(item.kind)
        font = KIND_FONTS.get(item.kind)
        _set(ws, row, 1, item.item_id, fill=fill, font=font)
        _set(ws, row, 2, item.kind_label, fill=fill, font=font, align="center")
        _set(ws, row, 3, item.key, fill=fill)
        _set(
            ws,
            row,
            4,
            item.amount if item.amount is not None else None,
            fill=fill,
            number_format="0.00",
            align="right",
        )
        _set(ws, row, 5, item.delta, fill=fill, number_format=SIGNED_FORMAT, align="right")
        _set(
            ws,
            row,
            6,
            item.left_index if item.left_index is not None else None,
            fill=fill,
            align="right",
        )
        _set(
            ws,
            row,
            7,
            item.right_index if item.right_index is not None else None,
            fill=fill,
            align="right",
        )
        _set(ws, row, 8, item.time_left or "", fill=fill)
        _set(ws, row, 9, item.time_right or "", fill=fill)
        _set(ws, row, 10, item.detail, fill=fill, wrap=True)
    ws.auto_filter.ref = f"A1:J{len(view.items) + 1}"


def _change_value(value: Any, numeric: bool) -> object:
    if numeric:
        parsed = parse_decimal(value)
        if parsed is not None:
            return float(parsed)
    return _safe_string(value)


def _write_changes(ws: Worksheet, view: ReportView) -> None:
    headers = ["编号", "主键", "列", "左列", "右列", "左值", "右值", "差额", "数值型"]
    widths = [12, 24, 20, 18, 18, 16, 16, 14, 8]
    _write_header(ws, 1, headers, widths=widths)
    ws.freeze_panes = "A2"
    rows: list[tuple[ReportItem, ColumnChange]] = [
        (item, change) for item in view.items if item.kind == "changed" for change in item.changes
    ]
    if not rows:
        _set(ws, 2, 1, "无字段级差异。")
        return
    fill = KIND_FILLS["changed"]
    for row, (item, change) in enumerate(rows, start=2):
        _set(ws, row, 1, item.item_id, fill=fill)
        _set(ws, row, 2, item.key, fill=fill)
        _set(ws, row, 3, change.column, fill=fill)
        _set(ws, row, 4, change.left_column, fill=fill)
        _set(ws, row, 5, change.right_column, fill=fill)
        _set(ws, row, 6, _change_value(change.left, change.numeric), fill=fill)
        _set(ws, row, 7, _change_value(change.right, change.numeric), fill=fill)
        delta: object = change.delta if change.delta is not None else ""
        _set(ws, row, 8, delta, fill=fill, number_format=SIGNED_FORMAT, align="right")
        _set(ws, row, 9, "是" if change.numeric else "否", fill=fill, align="center")
    ws.auto_filter.ref = f"A1:I{len(rows) + 1}"


def write_excel(view: ReportView, path: str | Path) -> Path:
    """把报告视图写为 Excel 差异工作簿，返回写入路径。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    overview = workbook.active
    overview.title = SHEET_OVERVIEW
    _write_overview(overview, view)
    _write_attribution(workbook.create_sheet(SHEET_ATTRIBUTION), view)
    _write_residual(workbook.create_sheet(SHEET_RESIDUAL), view)
    _write_diffs(workbook.create_sheet(SHEET_DIFFS), view)
    _write_changes(workbook.create_sheet(SHEET_CHANGES), view)
    workbook.properties.creator = "recon-diff"
    workbook.properties.title = f"对账报告：{view.result.left_name} ↔ {view.result.right_name}"
    workbook.save(target)
    return target


__all__ = ["SHEET_NAMES", "write_excel"]
