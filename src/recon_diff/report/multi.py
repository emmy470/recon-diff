"""多方对账报告渲染：摘要、核对范围、两两对比矩阵与按主键一致性清单。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from recon_diff import __version__
from recon_diff.multi import MultiResult
from recon_diff.report.blocks import esc, html_kv, html_page, html_table, md_table
from recon_diff.report.common import format_amount

STATUS_LABELS: dict[str, str] = {"agree": "一致", "missing": "部分缺失", "conflict": "值冲突"}
MULTI_CONSOLE_MAX_ISSUES = 10

PAIR_HEADERS: tuple[str, ...] = (
    "对比",
    "差异合计",
    "右方多出",
    "左方多出",
    "值不同",
    "总差额（右−左）",
    "绝对差额",
)
ISSUE_HEADERS: tuple[str, ...] = ("主键", "状态", "缺失方", "各方主金额", "行数", "说明")


def multi_summary(result: MultiResult) -> str:
    """一句话摘要：参与方、主键一致性计数与最大两两差额。"""
    party_text = " / ".join(f"{party.name}（{party.row_count} 行）" for party in result.parties)
    max_abs = max((pair.total_abs_delta for pair in result.pairs), default=0.0)
    head = (
        f"{len(result.parties)} 方（{party_text}）按主键 {'、'.join(result.key_columns)} 与 "
        f"{len(result.value_columns)} 个值列（{'、'.join(result.value_columns)}）交叉核对，"
        f"共 {result.total_keys} 个主键：完全一致 {result.agree_keys}，部分缺失 "
        f"{result.missing_keys}，值冲突 {result.conflict_keys}。"
    )
    tail = (
        f"{len(result.pairs)} 对两两对比中 {result.pair_diff_count} 对有差异，"
        f"最大绝对差额 {format_amount(max_abs)}。"
    )
    if not result.has_differences:
        return head + tail + "所有参与方在所有主键上一致。"
    top = result.issues[0]
    return (
        head
        + tail
        + f"首要问题：主键 {top.key}（{STATUS_LABELS.get(top.status, top.status)}）— {top.detail}"
    )


def multi_scope_rows(result: MultiResult) -> list[tuple[str, str]]:
    return [
        (
            "参与方",
            "；".join(
                f"{party.name}（{party.path}，{party.row_count} 行）" for party in result.parties
            ),
        ),
        ("主键列", "、".join(result.key_columns)),
        ("值列", "、".join(result.value_columns)),
        ("主键匹配模式", result.key_mode),
        ("绝对容差", f"{result.abs_tolerance:g}"),
        ("相对容差", f"{result.rel_tolerance:g}"),
        ("空值相等", "是" if result.null_equal else "否"),
        ("主键归一化", "、".join(result.normalize) or "—"),
    ]


def multi_overview_rows(result: MultiResult) -> list[tuple[str, str]]:
    return [
        ("参与方数量", str(len(result.parties))),
        ("主键总数", str(result.total_keys)),
        ("完全一致主键", str(result.agree_keys)),
        ("部分缺失主键", str(result.missing_keys)),
        ("值冲突主键", str(result.conflict_keys)),
        ("两两对比对数", str(len(result.pairs))),
        ("有差异对数", str(result.pair_diff_count)),
        (
            "最大两两绝对差额",
            format_amount(max((pair.total_abs_delta for pair in result.pairs), default=0.0)),
        ),
    ]


def _pair_rows(result: MultiResult) -> list[list[str]]:
    return [
        [
            f"{pair.left} ↔ {pair.right}",
            str(pair.diff_count),
            str(pair.added),
            str(pair.removed),
            str(pair.changed),
            format_amount(pair.total_amount_delta, signed=True),
            format_amount(pair.total_abs_delta),
        ]
        for pair in result.pairs
    ]


def _amounts_text(result: MultiResult, issue_index: int) -> str:
    issue = result.issues[issue_index]
    parts: list[str] = []
    for party in result.parties:
        amount = issue.party_amounts.get(party.name)
        parts.append(f"{party.name}={format_amount(amount) if amount is not None else '—'}")
    return " / ".join(parts)


def _counts_text(result: MultiResult, issue_index: int) -> str:
    issue = result.issues[issue_index]
    return " / ".join(
        f"{party.name}={issue.row_counts.get(party.name, 0)}" for party in result.parties
    )


def _issue_rows(result: MultiResult) -> list[list[str]]:
    rows: list[list[str]] = []
    for index, issue in enumerate(result.issues):
        rows.append(
            [
                issue.key,
                STATUS_LABELS.get(issue.status, issue.status),
                "、".join(issue.missing_parties) or "—",
                _amounts_text(result, index),
                _counts_text(result, index),
                issue.detail,
            ]
        )
    return rows


def _table_section(
    title: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[object]],
    *,
    right: set[int] | None = None,
) -> list[str]:
    lines = [f"## {title}", ""]
    lines.extend(md_table(headers, rows, right=right))
    lines.append("")
    return lines


def render_multi_markdown(result: MultiResult) -> str:
    """把多方对账结果渲染为 Markdown 报告。"""
    names = " ↔ ".join(party.name for party in result.parties)
    lines: list[str] = [
        f"# 多方对账报告：{names}",
        "",
        f"> 生成工具：recon-diff v{__version__}",
        "",
    ]
    lines.extend(["## 摘要", "", multi_summary(result), ""])
    lines.extend(_table_section("概览", ["指标", "数值"], multi_overview_rows(result)))
    lines.extend(
        _table_section(
            "两两对比矩阵",
            list(PAIR_HEADERS),
            _pair_rows(result),
            right={1, 2, 3, 4, 5, 6},
        )
    )
    lines.append("说明：左方 / 右方按参与方输入顺序；新增 = 右方多出，缺失 = 左方多出。")
    lines.append("")
    lines.extend(["## 按主键一致性", ""])
    if not result.issues:
        lines.append("所有参与方在所有主键上一致。")
    else:
        lines.extend(md_table(list(ISSUE_HEADERS), _issue_rows(result)))
    lines.append("")
    lines.extend(_table_section("核对范围与口径", ["指标", "数值"], multi_scope_rows(result)))
    lines.append(
        f"> 本报告由 recon-diff v{__version__} 自动生成，与同目录的 multi-report.html / "
        "multi-result.json 来自同一份结果。"
    )
    lines.append("")
    return "\n".join(lines)


def render_multi_html(result: MultiResult) -> str:
    """把多方对账结果渲染为单文件 HTML。"""
    names = " ↔ ".join(party.name for party in result.parties)
    sections = [
        '<section id="summary"><h2>摘要</h2>'
        f'<div class="card"><p class="summary">{esc(multi_summary(result))}</p></div></section>',
        '<section id="overview"><h2>概览</h2>'
        f'<div class="card">{html_kv(multi_overview_rows(result))}</div></section>',
        '<section id="pairs"><h2>两两对比矩阵</h2>'
        + html_table(
            [(header, index in {1, 2, 3, 4, 5, 6}) for index, header in enumerate(PAIR_HEADERS)],
            _pair_rows(result),
        )
        + '<p class="muted">说明：左方 / 右方按参与方输入顺序；新增 = 右方多出，缺失 = 左方多出。</p></section>',
    ]
    if result.issues:
        issue_html = html_table([(header, False) for header in ISSUE_HEADERS], _issue_rows(result))
    else:
        issue_html = '<div class="card"><p class="summary">所有参与方在所有主键上一致。</p></div>'
    sections.append(f'<section id="keys"><h2>按主键一致性</h2>{issue_html}</section>')
    sections.append(
        '<section id="scope"><h2>核对范围与口径</h2>'
        f'<div class="card">{html_kv(multi_scope_rows(result))}</div></section>'
    )
    return html_page(
        title=f"多方对账报告：{names}",
        eyebrow=f"recon-diff 多方对账报告 · v{__version__}",
        heading=names,
        meta=[("参与方", " / ".join(party.name for party in result.parties))],
        sections=sections,
    )


def render_multi_console(
    result: MultiResult,
    *,
    console: Console | None = None,
    max_issues: int = MULTI_CONSOLE_MAX_ISSUES,
) -> None:
    """把多方对账结果打印到终端。"""
    target = console if console is not None else Console()
    names = " ↔ ".join(party.name for party in result.parties)
    target.print()
    target.print(Text(f"多方对账报告：{names}", style="bold"))
    target.print(
        Text(
            f"参与方：{len(result.parties)} 方 ｜ 主键：{', '.join(result.key_columns)}",
            style="dim",
        )
    )
    target.print()
    target.print(Text(multi_summary(result)))
    target.print()

    overview = Table(
        title="概览", title_style="bold", header_style="bold", box=box.SIMPLE, padding=(0, 1)
    )
    overview.add_column("指标")
    overview.add_column("数值", justify="right")
    for label, value in multi_overview_rows(result):
        overview.add_row(label, value)
    target.print(overview)

    pairs_table = Table(
        title="两两对比矩阵",
        title_style="bold",
        header_style="bold",
        box=box.SIMPLE,
        padding=(0, 1),
    )
    for index, header in enumerate(PAIR_HEADERS):
        pairs_table.add_column(header, justify="right" if index in {1, 2, 3, 4, 5, 6} else "left")
    for row in _pair_rows(result):
        pairs_table.add_row(*row)
    target.print(pairs_table)

    if not result.issues:
        target.print(Text("按主键一致性：所有参与方在所有主键上一致。"))
        return
    shown = result.issues[: max(0, max_issues)]
    issues_table = Table(
        title=f"按主键一致性问题（共 {len(result.issues)} 项）",
        title_style="bold",
        header_style="bold",
        box=box.SIMPLE,
        padding=(0, 1),
    )
    issues_table.add_column("主键")
    issues_table.add_column("状态")
    issues_table.add_column("各方主金额")
    issues_table.add_column("说明")
    for index, issue in enumerate(shown):
        issues_table.add_row(
            issue.key,
            STATUS_LABELS.get(issue.status, issue.status),
            _amounts_text(result, index),
            issue.detail,
            style="red" if issue.status == "conflict" else "yellow",
        )
    target.print(issues_table)
    remaining = len(result.issues) - len(shown)
    if remaining > 0:
        target.print(
            Text(
                f"仅显示前 {len(shown)} 项问题，其余 {remaining} 项见 multi-report.md / "
                "multi-report.html。",
                style="dim",
            )
        )


__all__ = [
    "MULTI_CONSOLE_MAX_ISSUES",
    "STATUS_LABELS",
    "multi_overview_rows",
    "multi_scope_rows",
    "multi_summary",
    "render_multi_console",
    "render_multi_html",
    "render_multi_markdown",
]
