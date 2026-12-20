"""终端摘要渲染（rich）：摘要段、指标表、归因条目与差异项 Top N。"""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from recon_diff.report.common import ReportView

CONSOLE_MAX_ITEMS = 10

_KIND_STYLES = {"added": "green", "removed": "red", "changed": "yellow"}


def _kv_table(title: str, rows: list[tuple[str, str]]) -> Table:
    table = Table(
        title=title, title_style="bold", header_style="bold", box=box.SIMPLE, padding=(0, 1)
    )
    table.add_column("指标")
    table.add_column("数值", justify="right")
    for label, value in rows:
        table.add_row(label, value)
    return table


def render_console(
    view: ReportView,
    *,
    console: Console | None = None,
    max_items: int = CONSOLE_MAX_ITEMS,
) -> None:
    """把报告视图打印到终端（可传入自定义 Console 便于测试）。"""
    target = console if console is not None else Console()
    result = view.result

    target.print()
    target.print(Text(f"对账报告：{result.left_name} ↔ {result.right_name}", style="bold"))
    target.print(Text(f"左表 {result.left_file} ｜ 右表 {result.right_file}", style="dim"))
    target.print()
    target.print(Text(view.summary_text))
    target.print()
    target.print(_kv_table("对比结果", view.overview_rows()))

    target.print()
    if view.attribution is None:
        target.print(Text("归因：未执行（--no-explain）。", style="yellow"))
    else:
        target.print(Text(f"归因（{len(view.explanations)} 条）", style="bold"))
        if not view.explanations:
            if view.has_differences:
                target.print(Text("  没有规则命中，全部差异列为未解释残差。"))
            else:
                target.print(Text("  两表无差异，未产生归因。"))
        for index, explanation in enumerate(view.explanations, start=1):
            target.print(Text(f"  {index}. [{explanation.rule}] {explanation.title}", style="bold"))
            target.print(
                Text(
                    f"     解释金额 {explanation.explained_amount_text} ｜ "
                    f"净额 {explanation.net_amount_text} ｜ 解释率 {explanation.ratio_text} ｜ "
                    f"覆盖 {explanation.item_count} 项"
                )
            )
            if explanation.suggestion:
                target.print(Text(f"     建议：{explanation.suggestion}"))
        target.print(
            Text(
                f"  残差：{view.residual_amount_text}（{view.residual_ratio_text}，"
                f"{len(view.residual_item_ids)} 项）"
            )
        )
        extra_notes = [
            f"{rule}: {note}" for rule, note in view.rule_notes if note and note != "未命中"
        ]
        if extra_notes:
            target.print(Text("  备注：" + "；".join(extra_notes)))

    target.print()
    if not view.has_differences:
        target.print(Text("差异清单：无差异。"))
        return

    shown = view.items[: max(0, max_items)]
    table = Table(
        title=f"差异清单（共 {view.diff_count} 项）",
        title_style="bold",
        header_style="bold",
        box=box.SIMPLE,
        padding=(0, 1),
    )
    table.add_column("编号")
    table.add_column("类型")
    table.add_column("主键")
    table.add_column("差额", justify="right")
    table.add_column("说明")
    for item in shown:
        table.add_row(
            item.item_id,
            item.kind_label,
            item.key,
            item.delta_text,
            item.detail,
            style=_KIND_STYLES.get(item.kind, ""),
        )
    target.print(table)
    remaining = len(view.items) - len(shown)
    if remaining > 0:
        target.print(
            Text(
                f"仅显示前 {len(shown)} 项差异，其余 {remaining} 项见 report.md / report.html / diff.xlsx。",
                style="dim",
            )
        )


__all__ = ["CONSOLE_MAX_ITEMS", "render_console"]
