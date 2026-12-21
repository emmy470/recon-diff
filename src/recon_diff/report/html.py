"""单文件 HTML 报告：样式内联、零外部依赖（无 CDN、无外链、无脚本）。"""

from __future__ import annotations

import html
from collections.abc import Iterable

from recon_diff import __version__
from recon_diff.report.common import (
    KIND_LABELS,
    ReportExplanation,
    ReportItem,
    ReportView,
    text_value,
)

REPORT_CSS = """
:root {
  --ink: #1f2933;
  --muted: #5b6b7c;
  --line: #d9e2ec;
  --bg: #f5f7fa;
  --card: #ffffff;
  --accent: #1f5f8b;
  --green: #1e7b45;
  --red: #b42318;
  --amber: #9a6700;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font: 15px/1.65 -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
main.report { max-width: 1080px; margin: 0 auto; padding: 32px 20px 48px; }
header.hero {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 24px 28px;
}
.eyebrow { margin: 0 0 6px; color: var(--accent); font-size: 13px; letter-spacing: .08em; }
h1 { margin: 0 0 8px; font-size: 26px; line-height: 1.3; }
h2 { margin: 32px 0 12px; font-size: 20px; border-left: 4px solid var(--accent); padding-left: 10px; }
h3 { margin: 20px 0 8px; font-size: 16px; }
.files { margin: 0; color: var(--muted); font-size: 13px; word-break: break-all; }
code { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: .92em; }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 18px 20px;
  margin: 12px 0;
}
.summary { margin: 0; }
.table-wrap { overflow-x: auto; }
table {
  width: 100%;
  border-collapse: collapse;
  background: var(--card);
  border: 1px solid var(--line);
  font-size: 14px;
}
th, td { padding: 8px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
th { background: #eef3f8; font-weight: 600; white-space: nowrap; }
td.num, th.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
tbody tr:last-child td { border-bottom: none; }
.tag {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  margin-right: 4px;
}
.tag-added { background: #e3f5e9; color: var(--green); }
.tag-removed { background: #fde8e6; color: var(--red); }
.tag-changed { background: #fff3d6; color: var(--amber); }
.kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 6px 24px; margin: 0; }
.kv div { display: flex; justify-content: space-between; gap: 12px; border-bottom: 1px dashed var(--line); padding: 4px 0; }
.kv dt { color: var(--muted); }
.kv dd { margin: 0; font-weight: 600; font-variant-numeric: tabular-nums; text-align: right; }
.explanation { border-left: 4px solid var(--accent); }
.explanation h3 { margin-top: 0; }
.meta { color: var(--muted); font-size: 13px; margin: 12px 0 6px; font-weight: 600; }
.hint { background: #f2f8fc; border: 1px solid #c9e0f0; border-radius: 8px; padding: 10px 12px; margin: 10px 0; }
pre {
  background: #f4f7fa;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px;
  overflow-x: auto;
  font-size: 12.5px;
  line-height: 1.5;
  margin: 8px 0;
}
details summary { cursor: pointer; color: var(--accent); font-weight: 600; margin-top: 8px; }
.muted { color: var(--muted); }
footer { margin-top: 28px; color: var(--muted); font-size: 12px; text-align: center; }
@media print {
  body { background: #fff; }
  main.report { max-width: none; padding: 0; }
}
""".strip()

_DIFF_HEADERS: tuple[tuple[str, bool], ...] = (
    ("编号", False),
    ("主键", False),
    ("金额", True),
    ("差额", True),
    ("左表行", True),
    ("右表行", True),
    ("说明", False),
)


def _esc(value: object) -> str:
    return html.escape(text_value(value), quote=True)


def _kv(rows: Iterable[tuple[str, str]]) -> str:
    parts = ['<dl class="kv">']
    for label, value in rows:
        parts.append(f"<div><dt>{_esc(label)}</dt><dd>{_esc(value)}</dd></div>")
    parts.append("</dl>")
    return "\n".join(parts)


def _explanation_card(index: int, explanation: ReportExplanation) -> str:
    parts = ['<article class="card explanation">']
    parts.append(
        f"<h3>{index}. <code>{_esc(explanation.rule)}</code> — {_esc(explanation.title)}</h3>"
    )
    parts.append(
        _kv(
            [
                ("解释金额（绝对）", explanation.explained_amount_text),
                ("净额（带符号）", explanation.net_amount_text),
                ("解释率", explanation.ratio_text),
                ("置信度", explanation.confidence_text),
                ("覆盖差异项", f"{explanation.item_count} 项"),
            ]
        )
    )
    if explanation.suggestion:
        parts.append(
            f'<p class="hint"><strong>核对建议：</strong>{_esc(explanation.suggestion)}</p>'
        )
    parts.append(f'<p class="meta">证据（{len(explanation.evidence)} 条）</p>')
    parts.append(f"<pre>{_esc(explanation.evidence_json)}</pre>")
    if explanation.details:
        parts.append("<details><summary>详情</summary>")
        parts.append(f"<pre>{_esc(explanation.details_json)}</pre>")
        parts.append("</details>")
    parts.append("</article>")
    return "\n".join(parts)


def _diff_table(items: list[ReportItem]) -> str:
    parts = ['<div class="table-wrap"><table>', "<thead><tr>"]
    for header, numeric in _DIFF_HEADERS:
        cls = ' class="num"' if numeric else ""
        parts.append(f"<th{cls}>{_esc(header)}</th>")
    parts.append("</tr></thead>")
    parts.append("<tbody>")
    for item in items:
        parts.append("<tr>")
        parts.append(f"<td><code>{_esc(item.item_id)}</code></td>")
        parts.append(f"<td>{_esc(item.key)}</td>")
        parts.append(f'<td class="num">{_esc(item.amount_text)}</td>')
        parts.append(f'<td class="num">{_esc(item.delta_text)}</td>')
        parts.append(f'<td class="num">{_esc(item.left_index_text)}</td>')
        parts.append(f'<td class="num">{_esc(item.right_index_text)}</td>')
        parts.append(f"<td>{_esc(item.detail)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "\n".join(parts)


def render_html(view: ReportView) -> str:
    """把报告视图渲染为单文件 HTML（全部样式内联，不含任何外部资源引用）。"""
    result = view.result
    parts: list[str] = []
    parts.append("<!DOCTYPE html>")
    parts.append('<html lang="zh-CN">')
    parts.append("<head>")
    parts.append('<meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    parts.append(f"<title>对账报告：{_esc(result.left_name)} ↔ {_esc(result.right_name)}</title>")
    parts.append(f"<style>\n{REPORT_CSS}\n</style>")
    parts.append("</head>")
    parts.append("<body>")
    parts.append('<main class="report">')
    parts.append('<header class="hero">')
    parts.append(f'<p class="eyebrow">recon-diff 对账报告 · v{_esc(__version__)}</p>')
    parts.append(f"<h1>{_esc(result.left_name)} ↔ {_esc(result.right_name)}</h1>")
    parts.append(
        '<p class="files">左表：<code>'
        f"{_esc(result.left_file)}</code>（{result.total_rows_left} 行）　｜　右表：<code>"
        f"{_esc(result.right_file)}</code>（{result.total_rows_right} 行）</p>"
    )
    parts.append("</header>")

    parts.append('<section id="summary">')
    parts.append("<h2>摘要</h2>")
    parts.append(f'<div class="card"><p class="summary">{_esc(view.summary_text)}</p></div>')
    parts.append("</section>")

    parts.append('<section id="overview">')
    parts.append("<h2>对比结果</h2>")
    parts.append(f'<div class="card">{_kv(view.overview_rows())}</div>')
    parts.append("</section>")

    parts.append('<section id="attribution">')
    parts.append("<h2>归因</h2>")
    parts.append(f'<div class="card">{_kv(view.attribution_rows())}</div>')
    if view.attribution is None:
        parts.append('<p class="muted">本次未执行归因（--no-explain）。</p>')
    elif not view.explanations:
        if view.has_differences:
            parts.append('<p class="muted">没有规则命中，全部差异列为未解释残差。</p>')
        else:
            parts.append('<p class="muted">两表无差异，未产生归因。</p>')
    else:
        for index, explanation in enumerate(view.explanations, start=1):
            parts.append(_explanation_card(index, explanation))
    parts.append("</section>")

    parts.append('<section id="residual">')
    parts.append("<h2>残差</h2>")
    if view.attribution is None:
        parts.append('<p class="muted">未执行归因，无残差数据。</p>')
    elif not view.residual_item_ids:
        parts.append(
            '<p class="muted">无未解释残差（残差绝对额 '
            f"{_esc(view.residual_amount_text)}，占比 {_esc(view.residual_ratio_text)}）。</p>"
        )
    else:
        parts.append(
            f'<p class="card">未解释残差 <strong>{_esc(view.residual_amount_text)}</strong>'
            f"（净额 {_esc(view.residual_net_amount_text)}，占比 {_esc(view.residual_ratio_text)}），"
            f"共 {len(view.residual_item_ids)} 项。<br>"
            f'<span class="muted">残差条目：{_esc(view.residual_ids_text())}</span></p>'
        )
    parts.append("</section>")

    parts.append('<section id="diffs">')
    parts.append("<h2>差异清单</h2>")
    if not view.has_differences:
        parts.append('<p class="muted">两表无差异。</p>')
    else:
        for kind in ("added", "removed", "changed"):
            group = [item for item in view.items if item.kind == kind]
            parts.append(f'<h3><span class="tag tag-{kind}">{KIND_LABELS[kind]}</span>')
            parts.append(f"<code>{kind}</code>（{len(group)} 项）</h3>")
            if not group:
                parts.append('<p class="muted">无。</p>')
            else:
                parts.append(_diff_table(group))
    parts.append("</section>")

    if view.rule_notes:
        parts.append('<section id="notes">')
        parts.append("<h2>规则备注</h2>")
        parts.append(
            '<div class="table-wrap"><table><thead><tr><th>规则</th><th>备注</th></tr></thead><tbody>'
        )
        for rule, note in view.rule_notes:
            parts.append(f"<tr><td><code>{_esc(rule)}</code></td><td>{_esc(note)}</td></tr>")
        parts.append("</tbody></table></div>")
        parts.append("</section>")

    parts.append('<section id="scope">')
    parts.append("<h2>口径</h2>")
    parts.append(f'<div class="card">{_kv(view.scope_rows())}</div>')
    parts.append("</section>")

    parts.append(
        f"<footer>由 recon-diff v{_esc(__version__)} 自动生成 · 单文件 HTML，样式内联、零外部依赖 · "
        "与同目录 report.md / diff.xlsx / diff-result.json 来自同一份结果</footer>"
    )
    parts.append("</main>")
    parts.append("</body>")
    parts.append("</html>")
    return "\n".join(parts) + "\n"


__all__ = ["render_html"]
