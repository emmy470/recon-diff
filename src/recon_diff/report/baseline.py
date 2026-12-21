"""基线对比报告渲染：摘要、概览、差异项变化、归因规则变化与口径。"""

from __future__ import annotations

from collections.abc import Iterable

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from recon_diff import __version__
from recon_diff.baseline import BaselineEntry, BaselineResult
from recon_diff.report.blocks import esc, html_kv, html_page, html_table, md_table
from recon_diff.report.common import KIND_LABELS, format_amount, format_ratio

BASELINE_STATUS_LABELS: dict[str, str] = {
    "new": "新增差异",
    "resolved": "已解决",
    "persistent": "持续差异",
}
BASELINE_CONSOLE_MAX_ENTRIES = 10

ENTRY_HEADERS: tuple[str, ...] = ("状态", "类型", "主键", "旧差额", "新差额", "差额变化", "说明")
RULE_HEADERS: tuple[str, ...] = ("规则", "旧解释金额", "新解释金额", "变化", "状态")


def baseline_summary(result: BaselineResult) -> str:
    """一句话摘要：差异数量与金额变化、归因解释率变化与新增判定。"""
    head = (
        f"基线对比：旧快照差异 {result.previous_diff_count} 项 → 新快照差异 "
        f"{result.current_diff_count} 项（新增 {len(result.new_entries)} / 已解决 "
        f"{len(result.resolved_entries)} / 持续 {len(result.persistent_entries)}，其中金额或说明"
        f"变化 {result.persistent_changed_count} 项）。"
    )
    amounts = (
        f"绝对差额 {format_amount(result.previous_total_abs_delta)} → "
        f"{format_amount(result.current_total_abs_delta)}"
        f"（{format_amount(result.abs_delta_change, signed=True)}）；净差额 "
        f"{format_amount(result.previous_total_amount_delta, signed=True)} → "
        f"{format_amount(result.current_total_amount_delta, signed=True)}"
        f"（{format_amount(result.amount_delta_change, signed=True)}）。"
    )
    if result.rule_comparable:
        previous_ratio = (
            format_ratio(result.previous_explained_ratio)
            if result.previous_explained_ratio is not None
            else "—"
        )
        current_ratio = (
            format_ratio(result.current_explained_ratio)
            if result.current_explained_ratio is not None
            else "—"
        )
        attribution = f"归因解释率 {previous_ratio} → {current_ratio}。"
    else:
        attribution = "至少一份快照未执行归因，未比较规则贡献。"
    verdict = "存在新增差异。" if result.has_new_differences else "未发现新增差异。"
    return head + amounts + attribution + verdict


def baseline_overview_rows(result: BaselineResult) -> list[tuple[str, str]]:
    return [
        ("旧快照差异数", str(result.previous_diff_count)),
        ("新快照差异数", str(result.current_diff_count)),
        ("新增差异", str(len(result.new_entries))),
        ("已解决差异", str(len(result.resolved_entries))),
        ("持续差异", str(len(result.persistent_entries))),
        ("持续差异中发生变化", str(result.persistent_changed_count)),
        ("旧绝对差额", format_amount(result.previous_total_abs_delta)),
        ("新绝对差额", format_amount(result.current_total_abs_delta)),
        ("绝对差额变化", format_amount(result.abs_delta_change, signed=True)),
        ("旧净差额（右−左）", format_amount(result.previous_total_amount_delta, signed=True)),
        ("新净差额（右−左）", format_amount(result.current_total_amount_delta, signed=True)),
        ("净差额变化", format_amount(result.amount_delta_change, signed=True)),
        (
            "旧归因解释率",
            format_ratio(result.previous_explained_ratio)
            if result.previous_explained_ratio is not None
            else "—",
        ),
        (
            "新归因解释率",
            format_ratio(result.current_explained_ratio)
            if result.current_explained_ratio is not None
            else "—",
        ),
    ]


def baseline_scope_rows(result: BaselineResult) -> list[tuple[str, str]]:
    return [
        ("旧快照文件", result.previous_file or "—"),
        ("新快照文件", result.current_file or "—"),
        ("左表 / 右表", f"{result.left_name} ↔ {result.right_name}"),
        ("主键列", "、".join(result.key_columns)),
        ("主键匹配模式", result.key_mode),
        (
            "值列对",
            "；".join(f"{pair.left} → {pair.right}" for pair in result.value_pairs) or "—",
        ),
    ]


def _entry_detail(entry: BaselineEntry) -> str:
    if entry.status == "new":
        return entry.current_detail
    if entry.status == "resolved":
        return entry.previous_detail
    if entry.detail_changed:
        return f"{entry.previous_detail} → {entry.current_detail}"
    return entry.current_detail


def _entry_rows(result: BaselineResult) -> list[list[str]]:
    return [
        [
            BASELINE_STATUS_LABELS.get(entry.status, entry.status),
            KIND_LABELS.get(entry.kind, entry.kind),
            entry.key,
            format_amount(entry.previous_delta, signed=True),
            format_amount(entry.current_delta, signed=True),
            format_amount(entry.delta_change, signed=True),
            _entry_detail(entry),
        ]
        for entry in result.entries
    ]


def _rule_rows(result: BaselineResult) -> list[list[str]]:
    return [
        [
            item.rule,
            format_amount(item.previous_amount),
            format_amount(item.current_amount),
            format_amount(item.change, signed=True),
            BASELINE_STATUS_LABELS.get(item.status, item.status),
        ]
        for item in result.rule_changes
    ]


def render_baseline_markdown(result: BaselineResult) -> str:
    """把基线对比结果渲染为 Markdown 报告。"""
    lines: list[str] = [
        f"# 基线对比报告：{result.left_name} ↔ {result.right_name}",
        "",
        f"> 生成工具：recon-diff v{__version__}",
        "",
        "- 旧快照：`" + (result.previous_file or "—") + "`",
        "- 新快照：`" + (result.current_file or "—") + "`",
        "",
        "## 摘要",
        "",
        baseline_summary(result),
        "",
        "## 概览",
        "",
    ]
    lines.extend(md_table(["指标", "数值"], baseline_overview_rows(result)))
    lines.extend(["", "## 差异项变化", ""])
    if not result.entries:
        lines.append("无新增、已解决或持续差异。")
    else:
        lines.extend(md_table(list(ENTRY_HEADERS), _entry_rows(result), right={3, 4, 5}))
    lines.extend(["", "## 归因规则变化", ""])
    if not result.rule_comparable:
        lines.append("至少一份快照未执行归因，无法比较规则贡献。")
    elif not result.rule_changes:
        lines.append("两份快照均无规则归因记录。")
    else:
        lines.extend(md_table(list(RULE_HEADERS), _rule_rows(result), right={1, 2, 3}))
    lines.extend(["", "## 口径", ""])
    lines.extend(md_table(["指标", "数值"], baseline_scope_rows(result)))
    lines.append("")
    lines.append(
        f"> 本报告由 recon-diff v{__version__} 自动生成，与同目录的 baseline-report.html / "
        "baseline-result.json 来自同一份结果。"
    )
    lines.append("")
    return "\n".join(lines)


def render_baseline_html(result: BaselineResult) -> str:
    """把基线对比结果渲染为单文件 HTML。"""
    sections = [
        '<section id="summary"><h2>摘要</h2>'
        f'<div class="card"><p class="summary">{esc(baseline_summary(result))}</p></div></section>',
        '<section id="overview"><h2>概览</h2>'
        f'<div class="card">{html_kv(baseline_overview_rows(result))}</div></section>',
    ]
    if result.entries:
        entries_html = html_table(
            [(header, index in {3, 4, 5}) for index, header in enumerate(ENTRY_HEADERS)],
            _entry_rows(result),
        )
    else:
        entries_html = '<div class="card"><p class="summary">无新增、已解决或持续差异。</p></div>'
    sections.append(f'<section id="entries"><h2>差异项变化</h2>{entries_html}</section>')
    if not result.rule_comparable:
        rules_html = '<div class="card"><p class="summary">至少一份快照未执行归因，无法比较规则贡献。</p></div>'
    elif not result.rule_changes:
        rules_html = '<div class="card"><p class="summary">两份快照均无规则归因记录。</p></div>'
    else:
        rules_html = html_table(
            [(header, index in {1, 2, 3}) for index, header in enumerate(RULE_HEADERS)],
            _rule_rows(result),
        )
    sections.append(f'<section id="rules"><h2>归因规则变化</h2>{rules_html}</section>')
    sections.append(
        '<section id="scope"><h2>口径</h2>'
        f'<div class="card">{html_kv(baseline_scope_rows(result))}</div></section>'
    )
    return html_page(
        title=f"基线对比报告：{result.left_name} ↔ {result.right_name}",
        eyebrow=f"recon-diff 基线对比报告 · v{__version__}",
        heading=f"{result.left_name} ↔ {result.right_name}",
        meta=[
            ("旧快照", result.previous_file or "—"),
            ("新快照", result.current_file or "—"),
        ],
        sections=sections,
    )


def _kv_table(title: str, rows: Iterable[tuple[str, str]]) -> Table:
    table = Table(
        title=title, title_style="bold", header_style="bold", box=box.SIMPLE, padding=(0, 1)
    )
    table.add_column("指标")
    table.add_column("数值", justify="right")
    for label, value in rows:
        table.add_row(label, value)
    return table


def render_baseline_console(
    result: BaselineResult,
    *,
    console: Console | None = None,
    max_entries: int = BASELINE_CONSOLE_MAX_ENTRIES,
) -> None:
    """把基线对比结果打印到终端。"""
    target = console if console is not None else Console()
    target.print()
    target.print(Text(f"基线对比报告：{result.left_name} ↔ {result.right_name}", style="bold"))
    target.print(
        Text(
            f"旧快照 {result.previous_file or '—'} ｜ 新快照 {result.current_file or '—'}",
            style="dim",
        )
    )
    target.print()
    target.print(Text(baseline_summary(result)))
    target.print()
    target.print(_kv_table("概览", baseline_overview_rows(result)))

    if result.entries:
        shown = result.entries[: max(0, max_entries)]
        table = Table(
            title=f"差异项变化（共 {len(result.entries)} 项）",
            title_style="bold",
            header_style="bold",
            box=box.SIMPLE,
            padding=(0, 1),
        )
        for index, header in enumerate(ENTRY_HEADERS):
            table.add_column(header, justify="right" if index in {3, 4, 5} else "left")
        styles = {"new": "red", "resolved": "green", "persistent": "yellow"}
        for entry, row in zip(shown, _entry_rows(result)[: len(shown)], strict=True):
            table.add_row(*row, style=styles.get(entry.status, ""))
        target.print(table)
        remaining = len(result.entries) - len(shown)
        if remaining > 0:
            target.print(
                Text(
                    f"仅显示前 {len(shown)} 项差异，其余 {remaining} 项见 baseline-report.md / "
                    "baseline-report.html。",
                    style="dim",
                )
            )
    else:
        target.print(Text("差异项变化：无新增、已解决或持续差异。"))

    if not result.rule_comparable:
        target.print(Text("归因规则变化：至少一份快照未执行归因。", style="dim"))
        return
    if not result.rule_changes:
        target.print(Text("归因规则变化：两份快照均无规则归因记录。"))
        return
    rules_table = Table(
        title="归因规则变化",
        title_style="bold",
        header_style="bold",
        box=box.SIMPLE,
        padding=(0, 1),
    )
    for index, header in enumerate(RULE_HEADERS):
        rules_table.add_column(header, justify="right" if index in {1, 2, 3} else "left")
    for row in _rule_rows(result):
        rules_table.add_row(*row)
    target.print(rules_table)


__all__ = [
    "BASELINE_CONSOLE_MAX_ENTRIES",
    "BASELINE_STATUS_LABELS",
    "baseline_overview_rows",
    "baseline_scope_rows",
    "baseline_summary",
    "render_baseline_console",
    "render_baseline_html",
    "render_baseline_markdown",
]
