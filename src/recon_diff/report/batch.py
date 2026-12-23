"""批量对账渲染：摘要、概览、任务清单与错误明细（终端 / Markdown / HTML）。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from recon_diff import __version__
from recon_diff.report.blocks import esc, html_kv, html_page, html_table, md_table

if TYPE_CHECKING:
    from recon_diff.batch import BatchResult, BatchTaskResult

BATCH_STATUS_LABELS: dict[str, str] = {
    "ok": "一致",
    "differences": "存在差异",
    "error": "错误",
    "skipped": "已跳过",
}
TASK_HEADERS: tuple[str, ...] = ("序号", "任务", "命令", "状态", "退出码", "输出目录", "摘要")
ERROR_HEADERS: tuple[str, ...] = ("序号", "任务", "命令", "错误信息")


def _batch_title(result: BatchResult) -> str:
    if result.name:
        return f"批量对账「{result.name}」"
    return "批量对账"


def batch_summary(result: BatchResult) -> str:
    """一句话摘要：任务统计、退出码与 fail-fast 情况。"""
    text = (
        f"{_batch_title(result)}：共 {result.total} 个任务，一致 {result.succeeded}、"
        f"存在差异 {result.differences}、错误 {result.errors}、已跳过 {result.skipped}；"
        f"整体退出码 {result.exit_code}（0 = 全部一致，1 = 存在差异，2 = 存在错误）。"
    )
    if result.skipped > 0:
        text += f"已启用 --fail-fast，后续 {result.skipped} 个任务未执行。"
    return text


def batch_overview_rows(result: BatchResult) -> list[tuple[str, str]]:
    return [
        ("批次名称", result.name or "—"),
        ("配置文件", result.source or "—"),
        ("任务总数", str(result.total)),
        ("一致", str(result.succeeded)),
        ("存在差异", str(result.differences)),
        ("错误", str(result.errors)),
        ("已跳过", str(result.skipped)),
        ("fail-fast", "开启" if result.fail_fast else "关闭"),
        ("整体退出码", str(result.exit_code)),
    ]


def _task_rows(result: BatchResult) -> list[list[str]]:
    return [
        [
            str(task.index),
            task.name,
            task.command,
            BATCH_STATUS_LABELS.get(task.status, task.status),
            "—" if task.exit_code is None else str(task.exit_code),
            task.out_dir or "—",
            task.summary,
        ]
        for task in result.tasks
    ]


def _error_tasks(result: BatchResult) -> list[BatchTaskResult]:
    return [task for task in result.tasks if task.status == "error"]


def _error_rows(result: BatchResult) -> list[list[str]]:
    return [
        [str(task.index), task.name, task.command, task.error or task.summary]
        for task in _error_tasks(result)
    ]


def render_batch_markdown(result: BatchResult) -> str:
    """把批量对账结果渲染为 Markdown 报告。"""
    title = _batch_title(result)
    lines: list[str] = [
        f"# {title}报告",
        "",
        f"> 生成工具：recon-diff v{__version__}",
        "",
        f"- 配置文件：`{result.source or '—'}`",
        "",
        "## 摘要",
        "",
        batch_summary(result),
        "",
        "## 概览",
        "",
    ]
    lines.extend(md_table(["指标", "数值"], batch_overview_rows(result)))
    lines.extend(["", "## 任务清单", ""])
    lines.extend(
        md_table(
            list(TASK_HEADERS),
            _task_rows(result),
            right={0, 4},
        )
    )
    lines.extend(["", "## 错误明细", ""])
    error_rows = _error_rows(result)
    if not error_rows:
        lines.append("无错误任务。")
    else:
        lines.extend(md_table(list(ERROR_HEADERS), error_rows, right={0}))
    lines.append("")
    lines.append(
        f"> 本报告由 recon-diff v{__version__} 自动生成，与同目录的 batch-report.html / "
        "batch-result.json 来自同一份结果；各任务产物写在其输出子目录中。"
    )
    lines.append("")
    return "\n".join(lines)


def render_batch_html(result: BatchResult) -> str:
    """把批量对账结果渲染为单文件 HTML。"""
    title = _batch_title(result)
    sections = [
        '<section id="summary"><h2>摘要</h2>'
        f'<div class="card"><p class="summary">{esc(batch_summary(result))}</p></div></section>',
        '<section id="overview"><h2>概览</h2>'
        f'<div class="card">{html_kv(batch_overview_rows(result))}</div></section>',
        '<section id="tasks"><h2>任务清单</h2>'
        + html_table(
            [(header, index in {0, 4}) for index, header in enumerate(TASK_HEADERS)],
            _task_rows(result),
        )
        + "</section>",
    ]
    error_rows = _error_rows(result)
    if error_rows:
        errors_html = html_table(
            [(header, index == 0) for index, header in enumerate(ERROR_HEADERS)],
            error_rows,
        )
    else:
        errors_html = '<div class="card"><p class="summary">无错误任务。</p></div>'
    sections.append(f'<section id="errors"><h2>错误明细</h2>{errors_html}</section>')
    return html_page(
        title=f"{title}报告",
        eyebrow=f"recon-diff 批量对账报告 · v{__version__}",
        heading=title,
        meta=[
            ("配置文件", result.source or "—"),
            ("fail-fast", "开启" if result.fail_fast else "关闭"),
            ("整体退出码", str(result.exit_code)),
        ],
        sections=sections,
    )


def render_batch_console(result: BatchResult, *, console: Console | None = None) -> None:
    """把批量对账结果打印到终端。"""
    target = console if console is not None else Console()
    target.print()
    target.print(Text(f"{_batch_title(result)}报告", style="bold"))
    target.print(Text(f"配置文件：{result.source or '—'}", style="dim"))
    target.print(Text(batch_summary(result)))

    overview = Table(
        title="概览",
        title_style="bold",
        header_style="bold",
        box=box.SIMPLE,
        padding=(0, 1),
    )
    overview.add_column("指标")
    overview.add_column("数值", justify="right")
    for label, value in batch_overview_rows(result):
        overview.add_row(label, value)
    target.print(overview)

    tasks = Table(
        title="任务清单",
        title_style="bold",
        header_style="bold",
        box=box.SIMPLE,
        padding=(0, 1),
    )
    tasks.add_column("序号", justify="right")
    tasks.add_column("任务")
    tasks.add_column("命令")
    tasks.add_column("状态")
    tasks.add_column("退出码", justify="right")
    tasks.add_column("摘要")
    has_out = any(task.out_dir for task in result.tasks)
    if has_out:
        tasks.add_column("输出目录")
    for task in result.tasks:
        row = [
            str(task.index),
            task.name,
            task.command,
            BATCH_STATUS_LABELS.get(task.status, task.status),
            "—" if task.exit_code is None else str(task.exit_code),
            task.summary,
        ]
        if has_out:
            row.append(task.out_dir or "—")
        tasks.add_row(*row)
    target.print(tasks)

    error_tasks = _error_tasks(result)
    if error_tasks:
        target.print(Text("错误明细", style="bold"))
        for task in error_tasks:
            target.print(Text(f"- [{task.index}] {task.name}：{task.error or task.summary}"))
    target.print(
        Text(
            "完整报告可用 --out DIR 写出 batch-report.md / batch-report.html / batch-result.json。",
            style="dim",
        )
    )


__all__ = [
    "BATCH_STATUS_LABELS",
    "ERROR_HEADERS",
    "TASK_HEADERS",
    "batch_overview_rows",
    "batch_summary",
    "render_batch_console",
    "render_batch_html",
    "render_batch_markdown",
]
