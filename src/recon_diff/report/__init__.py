"""报告层：统一视图与终端 / Markdown / HTML / Excel 四种渲染。"""

from recon_diff.report.common import (
    KIND_LABELS,
    RESIDUAL_ID_LIMIT,
    ReportExplanation,
    ReportItem,
    ReportView,
    build_report,
    format_amount,
    format_ratio,
    json_text,
    text_value,
)
from recon_diff.report.console import CONSOLE_MAX_ITEMS, render_console
from recon_diff.report.excel import SHEET_NAMES, write_excel
from recon_diff.report.html import render_html
from recon_diff.report.markdown import render_markdown

__all__ = [
    "CONSOLE_MAX_ITEMS",
    "KIND_LABELS",
    "RESIDUAL_ID_LIMIT",
    "SHEET_NAMES",
    "ReportExplanation",
    "ReportItem",
    "ReportView",
    "build_report",
    "format_amount",
    "format_ratio",
    "json_text",
    "render_console",
    "render_html",
    "render_markdown",
    "text_value",
    "write_excel",
]
