"""报告层：统一视图与终端 / Markdown / HTML / Excel 四种渲染。"""

from recon_diff.report.baseline import (
    BASELINE_CONSOLE_MAX_ENTRIES,
    BASELINE_STATUS_LABELS,
    baseline_overview_rows,
    baseline_scope_rows,
    baseline_summary,
    render_baseline_console,
    render_baseline_html,
    render_baseline_markdown,
)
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
from recon_diff.report.multi import (
    MULTI_CONSOLE_MAX_ISSUES,
    multi_overview_rows,
    multi_scope_rows,
    multi_summary,
    render_multi_console,
    render_multi_html,
    render_multi_markdown,
)

__all__ = [
    "BASELINE_CONSOLE_MAX_ENTRIES",
    "BASELINE_STATUS_LABELS",
    "CONSOLE_MAX_ITEMS",
    "KIND_LABELS",
    "MULTI_CONSOLE_MAX_ISSUES",
    "RESIDUAL_ID_LIMIT",
    "SHEET_NAMES",
    "ReportExplanation",
    "ReportItem",
    "ReportView",
    "baseline_overview_rows",
    "baseline_scope_rows",
    "baseline_summary",
    "build_report",
    "format_amount",
    "format_ratio",
    "json_text",
    "multi_overview_rows",
    "multi_scope_rows",
    "multi_summary",
    "render_baseline_console",
    "render_baseline_html",
    "render_baseline_markdown",
    "render_console",
    "render_html",
    "render_markdown",
    "render_multi_console",
    "render_multi_html",
    "render_multi_markdown",
    "text_value",
    "write_excel",
]
