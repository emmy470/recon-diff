"""Markdown 报告渲染：摘要、对比结果、归因、残差、差异清单、规则备注与口径。"""

from __future__ import annotations

from recon_diff import __version__
from recon_diff.report.common import KIND_LABELS, ReportExplanation, ReportView, text_value

_DIFF_HEADERS = ["编号", "主键", "金额", "差额", "左表行", "右表行", "说明"]
_DIFF_ALIGNS = {2, 3, 4, 5}


def _cell(value: object) -> str:
    text = text_value(value)
    return (
        text.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")
    )


def _heading(value: str) -> str:
    return " ".join(value.split())


def _table(
    headers: list[str], rows: list[list[str]], *, right: set[int] | None = None
) -> list[str]:
    right = right or set()
    lines = ["| " + " | ".join(_cell(header) for header in headers) + " |"]
    lines.append(
        "| " + " | ".join("---:" if i in right else "---" for i in range(len(headers))) + " |"
    )
    for row in rows:
        lines.append("| " + " | ".join(_cell(cell) for cell in row) + " |")
    return lines


def _code_block(text: str, language: str = "json") -> list[str]:
    fence = "```"
    while fence in text:
        fence += "`"
    return [f"{fence}{language}", text, fence]


def _explanation_block(index: int, explanation: ReportExplanation) -> list[str]:
    lines: list[str] = []
    lines.append(f"### {index}. `{explanation.rule}` — {_heading(explanation.title)}")
    lines.append("")
    lines.append(f"- 解释金额（绝对）：{explanation.explained_amount_text}")
    lines.append(f"- 净额（带符号）：{explanation.net_amount_text}")
    lines.append(f"- 解释率：{explanation.ratio_text}")
    lines.append(f"- 置信度：{explanation.confidence_text}")
    lines.append(f"- 覆盖差异项：{explanation.item_count} 项")
    if explanation.suggestion:
        lines.append(f"- 核对建议：{explanation.suggestion}")
    lines.append("")
    lines.append(f"**证据（{len(explanation.evidence)} 条）**：")
    lines.append("")
    lines.extend(_code_block(explanation.evidence_json, "json"))
    lines.append("")
    if explanation.details:
        lines.append("**详情**：")
        lines.append("")
        lines.extend(_code_block(explanation.details_json, "json"))
        lines.append("")
    return lines


def render_markdown(view: ReportView) -> str:
    """把报告视图渲染为完整 Markdown 文本。"""
    result = view.result
    lines: list[str] = []
    lines.append(f"# 对账报告：{result.left_name} ↔ {result.right_name}")
    lines.append("")
    lines.append(f"> 生成工具：recon-diff v{__version__}")
    lines.append("")
    lines.append(f"- 左表：`{result.left_file}`（{result.left_name}，{result.total_rows_left} 行）")
    lines.append(
        f"- 右表：`{result.right_file}`（{result.right_name}，{result.total_rows_right} 行）"
    )
    lines.append("")

    lines.append("## 摘要")
    lines.append("")
    lines.append(view.summary_text)
    lines.append("")

    lines.append("## 对比结果")
    lines.append("")
    lines.extend(
        _table(["指标", "数值"], [[label, value] for label, value in view.overview_rows()])
    )
    lines.append("")

    lines.append("## 归因")
    lines.append("")
    lines.extend(
        _table(["指标", "数值"], [[label, value] for label, value in view.attribution_rows()])
    )
    lines.append("")
    if view.attribution is None:
        lines.append("本次未执行归因（`--no-explain`）。")
        lines.append("")
    elif not view.explanations:
        if view.has_differences:
            lines.append("没有规则命中，全部差异列为未解释残差。")
        else:
            lines.append("两表无差异，未产生归因。")
        lines.append("")
    else:
        for index, explanation in enumerate(view.explanations, start=1):
            lines.extend(_explanation_block(index, explanation))

    lines.append("## 残差")
    lines.append("")
    if view.attribution is None:
        lines.append("未执行归因，无残差数据。")
    elif not view.residual_item_ids:
        lines.append(
            f"无未解释残差（残差绝对额 {view.residual_amount_text}，占比 {view.residual_ratio_text}）。"
        )
    else:
        lines.append(
            f"未解释残差 {view.residual_amount_text}（净额 {view.residual_net_amount_text}，"
            f"占比 {view.residual_ratio_text}），共 {len(view.residual_item_ids)} 项。"
        )
        lines.append("")
        lines.append(f"残差条目：{view.residual_ids_text()}")
    lines.append("")

    lines.append("## 差异清单")
    lines.append("")
    if not view.has_differences:
        lines.append("两表无差异。")
        lines.append("")
    else:
        for kind in ("added", "removed", "changed"):
            group = [item for item in view.items if item.kind == kind]
            lines.append(f"### {KIND_LABELS[kind]}（{kind}，{len(group)} 项）")
            lines.append("")
            if not group:
                lines.append("无。")
                lines.append("")
                continue
            rows = [
                [
                    item.item_id,
                    item.key,
                    item.amount_text,
                    item.delta_text,
                    item.left_index_text,
                    item.right_index_text,
                    item.detail,
                ]
                for item in group
            ]
            lines.extend(_table(_DIFF_HEADERS, rows, right=_DIFF_ALIGNS))
            lines.append("")

    if view.rule_notes:
        lines.append("## 规则备注")
        lines.append("")
        lines.extend(_table(["规则", "备注"], [[rule, note] for rule, note in view.rule_notes]))
        lines.append("")

    lines.append("## 口径")
    lines.append("")
    lines.extend(_table(["指标", "数值"], [[label, value] for label, value in view.scope_rows()]))
    lines.append("")

    lines.append(
        f"> 本报告由 recon-diff v{__version__} 自动生成，与同目录的 report.html / diff.xlsx / "
        "diff-result.json 来自同一份结果。"
    )
    lines.append("")
    return "\n".join(lines)


__all__ = ["render_markdown"]
