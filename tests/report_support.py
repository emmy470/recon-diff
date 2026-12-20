"""报告层单测共用辅助（不从生产代码导入测试辅助）。"""

from __future__ import annotations

import io
from pathlib import Path

from openpyxl import load_workbook
from rich.console import Console

from explain_support import load_benchmark
from recon_diff.explain import explain_run
from recon_diff.models import DiffResult, RowChange, RowRef, ValuePair
from recon_diff.report import ReportView, build_report, format_amount, render_console


def benchmark_view(case_id: str, *, with_attribution: bool = True) -> ReportView:
    run = load_benchmark(case_id)
    attribution = explain_run(run) if with_attribution else None
    return build_report(run.result, attribution, run.context)


def console_text(view: ReportView, *, max_items: int = 10, width: int = 2000) -> str:
    buffer = io.StringIO()
    console = Console(
        file=buffer,
        force_terminal=False,
        color_system=None,
        width=width,
        legacy_windows=False,
    )
    render_console(view, console=console, max_items=max_items)
    return buffer.getvalue()


def workbook_text(path: Path) -> str:
    workbook = load_workbook(path)
    lines: list[str] = []
    for ws in workbook.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                value = cell.value
                if value is None:
                    continue
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    number_format = cell.number_format
                    if number_format == "0.00%":
                        lines.append(f"{value * 100:.2f}%")
                    elif number_format.startswith("+"):
                        lines.append(format_amount(float(value), signed=True))
                    elif number_format == "0.00":
                        lines.append(format_amount(float(value)))
                    else:
                        lines.append(str(value))
                else:
                    lines.append(str(value))
    return "\n".join(lines)


def simple_result(
    *,
    left_name: str = "左表",
    right_name: str = "右表",
    added: list[RowRef] | None = None,
    removed: list[RowRef] | None = None,
    changed: list[RowChange] | None = None,
    total_amount_left: float = 100.0,
    total_amount_right: float = 100.0,
    left_file: str = "left.csv",
    right_file: str = "right.csv",
) -> DiffResult:
    added_items = added or []
    removed_items = removed or []
    changed_items = changed or []
    delta = total_amount_right - total_amount_left
    return DiffResult(
        left_name=left_name,
        right_name=right_name,
        left_file=left_file,
        right_file=right_file,
        key_columns=["order_id"],
        value_pairs=[ValuePair("amount", "amount")],
        total_rows_left=1 + len(removed_items) + len(changed_items),
        total_rows_right=1 + len(added_items) + len(changed_items),
        matched_rows=len(changed_items),
        unchanged_rows=0,
        added=added_items,
        removed=removed_items,
        changed=changed_items,
        total_amount_left=total_amount_left,
        total_amount_right=total_amount_right,
        total_amount_delta=delta,
        total_abs_delta=abs(delta),
        unmatched_key_rate=0.0,
    )


__all__ = ["benchmark_view", "console_text", "simple_result", "workbook_text"]
