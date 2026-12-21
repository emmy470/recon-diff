"""v0.4 辅助报告（多方 / 基线 / 周报）共用的 Markdown 与 HTML 片段工具。"""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence

from recon_diff import __version__
from recon_diff.report.common import text_value
from recon_diff.report.html import REPORT_CSS


def md_cell(value: object) -> str:
    """Markdown 表格单元格转义：竖线与换行不破坏表格结构。"""
    text = text_value(value)
    return (
        text.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")
    )


def md_table(
    headers: Sequence[str], rows: Iterable[Sequence[object]], *, right: set[int] | None = None
) -> list[str]:
    """生成 Markdown 表格行；``right`` 指定右对齐的列索引。"""
    right = right or set()
    lines = ["| " + " | ".join(md_cell(header) for header in headers) + " |"]
    lines.append(
        "| "
        + " | ".join("---:" if index in right else "---" for index in range(len(headers)))
        + " |"
    )
    for row in rows:
        lines.append("| " + " | ".join(md_cell(cell) for cell in row) + " |")
    return lines


def esc(value: object) -> str:
    """HTML 转义文本。"""
    return html.escape(text_value(value), quote=True)


def html_kv(rows: Iterable[tuple[str, str]]) -> str:
    """HTML 指标键值列表。"""
    parts = ['<dl class="kv">']
    for label, value in rows:
        parts.append(f"<div><dt>{esc(label)}</dt><dd>{esc(value)}</dd></div>")
    parts.append("</dl>")
    return "\n".join(parts)


def html_table(
    headers: Sequence[tuple[str, bool]],
    rows: Iterable[Sequence[object]],
    *,
    row_classes: Sequence[str] | None = None,
) -> str:
    """HTML 表格；``headers`` 的布尔值表示该列是否右对齐数值。"""
    parts = ['<div class="table-wrap"><table>', "<thead><tr>"]
    for header, numeric in headers:
        cls = ' class="num"' if numeric else ""
        parts.append(f"<th{cls}>{esc(header)}</th>")
    parts.append("</tr></thead>")
    parts.append("<tbody>")
    for row_index, row in enumerate(rows):
        row_class = ""
        if row_classes is not None and row_index < len(row_classes):
            row_class = row_classes[row_index]
        cls_attr = f' class="{esc(row_class)}"' if row_class else ""
        parts.append(f"<tr{cls_attr}>")
        for column_index, cell in enumerate(row):
            numeric = headers[column_index][1] if column_index < len(headers) else False
            cls = ' class="num"' if numeric else ""
            parts.append(f"<td{cls}>{esc(cell)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "\n".join(parts)


def html_page(
    *,
    title: str,
    eyebrow: str,
    heading: str,
    meta: Iterable[tuple[str, str]],
    sections: Sequence[str],
) -> str:
    """把报告正文包装为单文件 HTML（复用主报告的样式，零外部依赖）。"""
    meta_items = list(meta)
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{esc(title)}</title>",
        f"<style>\n{REPORT_CSS}\n</style>",
        "</head>",
        "<body>",
        '<main class="report">',
        '<header class="hero">',
        f'<p class="eyebrow">{esc(eyebrow)}</p>',
        f"<h1>{esc(heading)}</h1>",
    ]
    if meta_items:
        meta_text = "　｜　".join(
            f"{esc(label)}：<code>{esc(value)}</code>" for label, value in meta_items
        )
        parts.append(f'<p class="files">{meta_text}</p>')
    parts.append("</header>")
    parts.extend(sections)
    parts.append(f"<footer>本报告由 recon-diff v{esc(__version__)} 自动生成。</footer>")
    parts.append("</main>")
    parts.append("</body>")
    parts.append("</html>")
    return "\n".join(parts) + "\n"


__all__ = ["esc", "html_kv", "html_page", "html_table", "md_cell", "md_table"]
