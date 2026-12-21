"""周报渲染：摘要、快照概览、相邻期变化、最新新增、高频差异与归因规则累计。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from recon_diff import __version__
from recon_diff.report.blocks import esc, html_kv, html_page, html_table, md_table
from recon_diff.report.common import KIND_LABELS, format_amount, format_ratio
from recon_diff.weekly import WeeklyResult, WeeklyTransition

WEEKLY_CONSOLE_MAX_ITEMS = 10
WEEKLY_REPORT_MAX_ITEMS = 20

SNAPSHOT_HEADERS: tuple[str, ...] = (
    "快照",
    "差异数",
    "新增行",
    "缺失行",
    "变更行",
    "净差额（右−左）",
    "绝对差额",
    "解释率",
)
SNAPSHOT_RIGHT: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6, 7})
TRANSITION_HEADERS: tuple[str, ...] = (
    "期间",
    "新增差异",
    "已解决",
    "持续差异",
    "其中变化",
    "绝对差额变化",
    "净差额变化",
)
TRANSITION_RIGHT: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6})
RECURRING_HEADERS: tuple[str, ...] = (
    "差异身份",
    "类型",
    "主键",
    "出现快照数",
    "持续期数",
    "最新差额",
    "累计绝对差额",
)
RECURRING_RIGHT: frozenset[int] = frozenset({3, 4, 5, 6})
RULE_HEADERS: tuple[str, ...] = ("规则", "出现快照数", "累计解释金额", "最新归因快照金额")
RULE_RIGHT: frozenset[int] = frozenset({1, 2, 3})
NEW_ITEM_HEADERS: tuple[str, ...] = ("类型", "主键", "差额", "说明")
NEW_ITEM_RIGHT: frozenset[int] = frozenset({2})


def weekly_summary(result: WeeklyResult) -> str:
    """一句话摘要：快照覆盖范围、相邻期变化合计、金额与归因趋势、新增判定。"""
    first = result.first_snapshot
    latest = result.latest_snapshot
    head = (
        f"周报：共 {len(result.snapshots)} 份快照（{first.label} → {latest.label}），"
        f"差异数 {first.diff_count} → {latest.diff_count} 项（最新新增 {result.latest_new_count} 项）。"
    )
    changes = (
        f"相邻期合计：新增 {result.new_total} 项 / 已解决 {result.resolved_total} 项 / "
        f"持续 {result.persistent_total} 项（其中 {result.persistent_changed_total} 项金额或说明"
        "发生变化）。"
    )
    amounts = (
        f"最新绝对差额 {format_amount(latest.total_abs_delta)}"
        f"（较首期 {format_amount(latest.total_abs_delta - first.total_abs_delta, signed=True)}），"
        f"最新净差额（右−左）{format_amount(latest.total_amount_delta, signed=True)}。"
    )
    if result.attribution_snapshot_count == 0:
        attribution = "全部快照均未执行归因。"
    elif result.attribution_complete:
        attribution = (
            f"归因解释率 {format_ratio(first.explained_ratio)} → "
            f"{format_ratio(latest.explained_ratio)}。"
        )
    else:
        attribution = (
            f"已归因快照 {result.attribution_snapshot_count}/{len(result.snapshots)}，"
            "解释率不完全可比。"
        )
    recurring = f"跨期重复出现差异 {len(result.recurring_items)} 项。"
    verdict = "期间存在新增差异。" if result.has_new_differences else "期间无新增差异。"
    return head + changes + amounts + attribution + recurring + verdict


def weekly_overview_rows(result: WeeklyResult) -> list[tuple[str, str]]:
    first = result.first_snapshot
    latest = result.latest_snapshot
    return [
        ("快照数", str(len(result.snapshots))),
        ("覆盖顺序", f"{first.label} → {latest.label}"),
        ("首期差异数", str(first.diff_count)),
        ("最新差异数", str(latest.diff_count)),
        ("最新新增差异", str(result.latest_new_count)),
        ("相邻期新增合计", str(result.new_total)),
        ("相邻期已解决合计", str(result.resolved_total)),
        ("相邻期持续合计", str(result.persistent_total)),
        ("持续差异中发生变化合计", str(result.persistent_changed_total)),
        ("跨期重复出现差异", str(len(result.recurring_items))),
        ("首期绝对差额", format_amount(first.total_abs_delta)),
        ("最新绝对差额", format_amount(latest.total_abs_delta)),
        (
            "绝对差额变化（首→末）",
            format_amount(latest.total_abs_delta - first.total_abs_delta, signed=True),
        ),
        ("最新净差额（右−左）", format_amount(latest.total_amount_delta, signed=True)),
        ("已归因快照", f"{result.attribution_snapshot_count}/{len(result.snapshots)}"),
        ("最新归因解释率", format_ratio(latest.explained_ratio)),
    ]


def weekly_scope_rows(result: WeeklyResult) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = [
        ("左表 / 右表", f"{result.left_name} ↔ {result.right_name}"),
        ("主键列", "、".join(result.key_columns)),
        ("主键匹配模式", result.key_mode),
        (
            "值列对",
            "；".join(f"{pair.left} → {pair.right}" for pair in result.value_pairs) or "—",
        ),
        (
            "归因覆盖",
            f"{result.attribution_snapshot_count}/{len(result.snapshots)} 份快照",
        ),
    ]
    for index, snapshot in enumerate(result.snapshots, start=1):
        rows.append((f"快照 {index}：{snapshot.label}", snapshot.path))
    return rows


def weekly_snapshot_rows(result: WeeklyResult) -> list[list[str]]:
    return [
        [
            snapshot.label,
            str(snapshot.diff_count),
            str(snapshot.added_count),
            str(snapshot.removed_count),
            str(snapshot.changed_count),
            format_amount(snapshot.total_amount_delta, signed=True),
            format_amount(snapshot.total_abs_delta),
            format_ratio(snapshot.explained_ratio),
        ]
        for snapshot in result.snapshots
    ]


def weekly_transition_rows(result: WeeklyResult) -> list[list[str]]:
    return [
        [
            f"{transition.previous_label} → {transition.current_label}",
            str(transition.new_count),
            str(transition.resolved_count),
            str(transition.persistent_count),
            str(transition.persistent_changed_count),
            format_amount(transition.abs_delta_change, signed=True),
            format_amount(transition.amount_delta_change, signed=True),
        ]
        for transition in result.transitions
    ]


def weekly_recurring_rows(result: WeeklyResult, *, limit: int | None = None) -> list[list[str]]:
    items = result.recurring_items if limit is None else result.recurring_items[: max(0, limit)]
    return [
        [
            item.identity,
            KIND_LABELS.get(item.kind, item.kind),
            item.key,
            str(item.snapshot_count),
            str(item.persistent_count),
            format_amount(item.latest_delta, signed=True),
            format_amount(item.total_abs_delta),
        ]
        for item in items
    ]


def weekly_rule_rows(result: WeeklyResult) -> list[list[str]]:
    return [
        [
            item.rule,
            str(item.snapshot_count),
            format_amount(item.total_explained_amount),
            format_amount(item.latest_explained_amount),
        ]
        for item in result.rule_summaries
    ]


def weekly_new_rows(transition: WeeklyTransition, *, limit: int | None = None) -> list[list[str]]:
    entries = transition.new_entries if limit is None else transition.new_entries[: max(0, limit)]
    return [
        [
            KIND_LABELS.get(entry.kind, entry.kind),
            entry.key,
            format_amount(entry.current_delta, signed=True),
            entry.current_detail,
        ]
        for entry in entries
    ]


def _headers_with_right(headers: Sequence[str], right: frozenset[int]) -> list[tuple[str, bool]]:
    return [(header, index in right) for index, header in enumerate(headers)]


def _capped(total: int, shown: int) -> int:
    return max(0, total - shown)


def render_weekly_markdown(result: WeeklyResult) -> str:
    """把周报结果渲染为 Markdown 报告。"""
    first = result.first_snapshot
    latest = result.latest_snapshot
    lines: list[str] = [
        f"# 周报：{result.left_name} ↔ {result.right_name}",
        "",
        f"> 生成工具：recon-diff v{__version__}",
        "",
        f"- 快照数：{len(result.snapshots)}",
        f"- 覆盖顺序：{first.label} → {latest.label}",
        "- 相邻期判定：按 `(kind, key, 同键出现序号)` 稳定身份对比，行序变化不影响结论",
        "",
        "## 摘要",
        "",
        weekly_summary(result),
        "",
        "## 快照概览",
        "",
    ]
    lines.extend(
        md_table(list(SNAPSHOT_HEADERS), weekly_snapshot_rows(result), right=set(SNAPSHOT_RIGHT))
    )
    lines.extend(["", "## 相邻期变化", ""])
    lines.extend(
        md_table(
            list(TRANSITION_HEADERS),
            weekly_transition_rows(result),
            right=set(TRANSITION_RIGHT),
        )
    )

    latest_transition = result.transitions[-1]
    lines.extend(["", f"## 最新一期新增差异（{latest.label}）", ""])
    new_rows = weekly_new_rows(latest_transition, limit=WEEKLY_REPORT_MAX_ITEMS)
    if not new_rows:
        lines.append(f"最新一期（{latest.label}）无新增差异。")
    else:
        lines.extend(md_table(list(NEW_ITEM_HEADERS), new_rows, right=set(NEW_ITEM_RIGHT)))
        hidden = _capped(len(latest_transition.new_entries), len(new_rows))
        if hidden:
            lines.extend(
                [
                    "",
                    f"> 仅显示前 {len(new_rows)} 项，共 {len(latest_transition.new_entries)} 项；"
                    "完整清单见 weekly-result.json。",
                ]
            )

    lines.extend(
        [
            "",
            "## 高频差异主键",
            "",
            "> 高频差异：在至少 2 份快照中以相同身份出现的差异项；持续期数为在相邻期中均保持"
            "持续的期数。",
            "",
        ]
    )
    recurring_rows = weekly_recurring_rows(result, limit=WEEKLY_REPORT_MAX_ITEMS)
    if not recurring_rows:
        lines.append("没有跨期重复出现的差异项。")
    else:
        lines.extend(md_table(list(RECURRING_HEADERS), recurring_rows, right=set(RECURRING_RIGHT)))
        hidden_items = _capped(len(result.recurring_items), len(recurring_rows))
        if hidden_items:
            lines.extend(
                [
                    "",
                    f"> 仅显示前 {len(recurring_rows)} 项，共 {len(result.recurring_items)} 项；"
                    "完整清单见 weekly-result.json。",
                ]
            )

    lines.extend(["", "## 归因规则累计", ""])
    if result.attribution_snapshot_count == 0:
        lines.append("全部快照均未执行归因，无法汇总规则贡献。")
    elif not result.rule_summaries:
        lines.append("已归因快照均无规则归因记录。")
    else:
        lines.extend(md_table(list(RULE_HEADERS), weekly_rule_rows(result), right=set(RULE_RIGHT)))
        if not result.attribution_complete:
            lines.extend(
                [
                    "",
                    f"> 部分快照未执行归因，以上仅汇总 {result.attribution_snapshot_count}/"
                    f"{len(result.snapshots)} 份已归因快照。",
                ]
            )

    lines.extend(["", "## 口径", ""])
    lines.extend(md_table(["指标", "数值"], weekly_scope_rows(result)))
    lines.extend(
        [
            "",
            f"> 本报告由 recon-diff v{__version__} 自动生成，与同目录的 weekly-report.html / "
            "weekly-result.json 来自同一份结果。",
            "",
        ]
    )
    return "\n".join(lines)


def render_weekly_html(result: WeeklyResult) -> str:
    """把周报结果渲染为单文件 HTML。"""
    first = result.first_snapshot
    latest = result.latest_snapshot
    sections: list[str] = [
        '<section id="summary"><h2>摘要</h2>'
        f'<div class="card"><p class="summary">{esc(weekly_summary(result))}</p></div></section>',
        '<section id="snapshots"><h2>快照概览</h2>'
        + html_table(
            _headers_with_right(SNAPSHOT_HEADERS, SNAPSHOT_RIGHT),
            weekly_snapshot_rows(result),
        )
        + "</section>",
        '<section id="transitions"><h2>相邻期变化</h2>'
        + html_table(
            _headers_with_right(TRANSITION_HEADERS, TRANSITION_RIGHT),
            weekly_transition_rows(result),
        )
        + "</section>",
    ]

    latest_transition = result.transitions[-1]
    new_rows = weekly_new_rows(latest_transition, limit=WEEKLY_REPORT_MAX_ITEMS)
    if not new_rows:
        new_html = (
            f'<div class="card"><p class="summary">最新一期（{esc(latest.label)}）无新增差异。'
            "</p></div>"
        )
    else:
        new_html = html_table(_headers_with_right(NEW_ITEM_HEADERS, NEW_ITEM_RIGHT), new_rows)
        hidden = _capped(len(latest_transition.new_entries), len(new_rows))
        if hidden:
            new_html += (
                f'<div class="card"><p class="summary">仅显示前 {len(new_rows)} 项，共 '
                f"{len(latest_transition.new_entries)} 项；完整清单见 weekly-result.json。</p></div>"
            )
    sections.append(
        f'<section id="latest-new"><h2>最新一期新增差异（{esc(latest.label)}）</h2>'
        f"{new_html}</section>"
    )

    recurring_rows = weekly_recurring_rows(result, limit=WEEKLY_REPORT_MAX_ITEMS)
    if not recurring_rows:
        recurring_html = '<div class="card"><p class="summary">没有跨期重复出现的差异项。</p></div>'
    else:
        recurring_html = html_table(
            _headers_with_right(RECURRING_HEADERS, RECURRING_RIGHT), recurring_rows
        )
        hidden_items = _capped(len(result.recurring_items), len(recurring_rows))
        if hidden_items:
            recurring_html += (
                f'<div class="card"><p class="summary">仅显示前 {len(recurring_rows)} 项，共 '
                f"{len(result.recurring_items)} 项；完整清单见 weekly-result.json。</p></div>"
            )
    sections.append(
        '<section id="recurring"><h2>高频差异主键</h2>'
        '<p class="hint">在至少 2 份快照中以相同身份出现的差异项；持续期数为在相邻期中均保持'
        "持续的期数。</p>"
        f"{recurring_html}</section>"
    )

    if result.attribution_snapshot_count == 0:
        rules_html = '<div class="card"><p class="summary">全部快照均未执行归因，无法汇总规则贡献。</p></div>'
    elif not result.rule_summaries:
        rules_html = '<div class="card"><p class="summary">已归因快照均无规则归因记录。</p></div>'
    else:
        rules_html = html_table(
            _headers_with_right(RULE_HEADERS, RULE_RIGHT), weekly_rule_rows(result)
        )
        if not result.attribution_complete:
            rules_html += (
                '<div class="card"><p class="summary">部分快照未执行归因，以上仅汇总 '
                f"{result.attribution_snapshot_count}/{len(result.snapshots)} 份已归因快照。"
                "</p></div>"
            )
    sections.append(f'<section id="rules"><h2>归因规则累计</h2>{rules_html}</section>')
    sections.append(
        '<section id="scope"><h2>口径</h2>'
        f'<div class="card">{html_kv(weekly_scope_rows(result))}</div></section>'
    )
    return html_page(
        title=f"周报：{result.left_name} ↔ {result.right_name}",
        eyebrow=f"recon-diff 周报 · v{__version__}",
        heading=f"{result.left_name} ↔ {result.right_name}",
        meta=[
            ("快照数", str(len(result.snapshots))),
            ("覆盖顺序", f"{first.label} → {latest.label}"),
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


def _data_table(
    title: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    right: frozenset[int],
) -> Table:
    table = Table(
        title=title, title_style="bold", header_style="bold", box=box.SIMPLE, padding=(0, 1)
    )
    for index, header in enumerate(headers):
        table.add_column(header, justify="right" if index in right else "left")
    for row in rows:
        table.add_row(*row)
    return table


def render_weekly_console(
    result: WeeklyResult,
    *,
    console: Console | None = None,
    max_items: int = WEEKLY_CONSOLE_MAX_ITEMS,
) -> None:
    """把周报结果打印到终端。"""
    target = console if console is not None else Console()
    first = result.first_snapshot
    latest = result.latest_snapshot
    target.print()
    target.print(Text(f"周报：{result.left_name} ↔ {result.right_name}", style="bold"))
    target.print(
        Text(
            f"快照 {len(result.snapshots)} 份：{first.label} → {latest.label}",
            style="dim",
        )
    )
    target.print()
    target.print(Text(weekly_summary(result)))
    target.print()
    target.print(_kv_table("概览", weekly_overview_rows(result)))
    target.print(
        _data_table(
            "快照概览",
            SNAPSHOT_HEADERS,
            weekly_snapshot_rows(result),
            SNAPSHOT_RIGHT,
        )
    )
    target.print(
        _data_table(
            "相邻期变化",
            TRANSITION_HEADERS,
            weekly_transition_rows(result),
            TRANSITION_RIGHT,
        )
    )

    latest_transition = result.transitions[-1]
    new_total = len(latest_transition.new_entries)
    if new_total:
        new_rows = weekly_new_rows(latest_transition, limit=max_items)
        target.print(
            _data_table(
                f"最新一期新增差异（{latest.label}，共 {new_total} 项）",
                NEW_ITEM_HEADERS,
                new_rows,
                NEW_ITEM_RIGHT,
            )
        )
        remaining = new_total - len(new_rows)
        if remaining > 0:
            target.print(
                Text(
                    f"仅显示前 {len(new_rows)} 项新增差异，其余 {remaining} 项见 "
                    "weekly-report.md / weekly-report.html。",
                    style="dim",
                )
            )
    else:
        target.print(Text(f"最新一期新增差异：{latest.label} 无新增差异。"))

    recurring_total = len(result.recurring_items)
    if recurring_total:
        recurring_rows = weekly_recurring_rows(result, limit=max_items)
        target.print(
            _data_table(
                f"高频差异主键（共 {recurring_total} 项）",
                RECURRING_HEADERS,
                recurring_rows,
                RECURRING_RIGHT,
            )
        )
        remaining_items = recurring_total - len(recurring_rows)
        if remaining_items > 0:
            target.print(
                Text(
                    f"仅显示前 {len(recurring_rows)} 项高频差异，其余 {remaining_items} 项见 "
                    "weekly-report.md / weekly-report.html。",
                    style="dim",
                )
            )
    else:
        target.print(Text("高频差异主键：没有跨期重复出现的差异项。"))

    if result.attribution_snapshot_count == 0:
        target.print(Text("归因规则累计：全部快照均未执行归因。", style="dim"))
    elif not result.rule_summaries:
        target.print(Text("归因规则累计：已归因快照均无规则归因记录。"))
    else:
        target.print(
            _data_table(
                "归因规则累计",
                RULE_HEADERS,
                weekly_rule_rows(result),
                RULE_RIGHT,
            )
        )
        if not result.attribution_complete:
            target.print(
                Text(
                    f"部分快照未执行归因，以上仅汇总 {result.attribution_snapshot_count}/"
                    f"{len(result.snapshots)} 份已归因快照。",
                    style="dim",
                )
            )


__all__ = [
    "NEW_ITEM_HEADERS",
    "RECURRING_HEADERS",
    "RULE_HEADERS",
    "SNAPSHOT_HEADERS",
    "TRANSITION_HEADERS",
    "WEEKLY_CONSOLE_MAX_ITEMS",
    "WEEKLY_REPORT_MAX_ITEMS",
    "render_weekly_console",
    "render_weekly_html",
    "render_weekly_markdown",
    "weekly_new_rows",
    "weekly_overview_rows",
    "weekly_recurring_rows",
    "weekly_rule_rows",
    "weekly_scope_rows",
    "weekly_snapshot_rows",
    "weekly_summary",
    "weekly_transition_rows",
]
