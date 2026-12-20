from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser

from recon_diff.models import RowRef
from recon_diff.report import build_report, render_html
from report_support import benchmark_view, simple_result


class _TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)


def test_html_case01_structure_and_zero_external_dependencies() -> None:
    view = benchmark_view("case-01-refund-filter")
    text = render_html(view)
    assert text.startswith("<!DOCTYPE html>")
    assert text.endswith("</html>\n")
    assert '<meta charset="utf-8">' in text
    assert '<html lang="zh-CN">' in text
    assert "<title>对账报告：左表（BI 导出） ↔ 右表（数仓 ADS）</title>" in text
    assert "<style>" in text
    assert not re.search(r"https?://", text)
    assert "<script" not in text
    assert "<link" not in text
    assert "src=" not in text
    assert "url(" not in text
    assert "@import" not in text

    parser = _TagCollector()
    parser.feed(text)
    for tag in ("html", "head", "body", "main", "style", "table", "pre", "details"):
        assert tag in parser.tags
    assert parser.tags.count("table") >= 2


def test_html_case01_core_content() -> None:
    view = benchmark_view("case-01-refund-filter")
    text = render_html(view)
    assert html_lib.escape(view.summary_text) in text
    assert "filter_membership" in text
    assert "12880.00" in text
    assert "100.00%" in text
    assert "核对右表过滤条件" in text
    assert "<details><summary>详情</summary>" in text
    assert "removed-1" in text and "ORD-1084" in text
    assert "左表多出整行，金额 300.00" in text
    assert 'class="tag tag-removed"' in text
    assert "规则备注" in text
    assert "口径" in text
    assert "无未解释残差" in text


def test_html_mixed_case16_and_unexplained_case15() -> None:
    mixed = render_html(benchmark_view("case-16-mixed-filter-rounding"))
    assert "filter_membership" in mixed and "rounding" in mixed
    assert "舍入差异" in mixed
    assert "无未解释残差" in mixed

    unexplained = render_html(benchmark_view("case-15-random-unexplained"))
    assert "没有规则命中，全部差异列为未解释残差。" in unexplained
    assert "29829.49" in unexplained
    assert "共 60 项" in unexplained
    assert "残差条目：" in unexplained


def test_html_without_attribution() -> None:
    view = benchmark_view("case-01-refund-filter", with_attribution=False)
    text = render_html(view)
    assert "本次未执行归因（--no-explain）。" in text
    assert "未执行归因，无残差数据。" in text
    assert "未执行（--no-explain）" in text
    assert "<details>" not in text
    assert "规则备注" not in text


def test_html_clean_case14_has_no_tables() -> None:
    text = render_html(benchmark_view("case-14-identical-clean"))
    assert "两表无差异，未产生归因。" in text
    assert "两表无差异。" in text
    assert "没有规则命中" not in text
    assert "<table>" not in text


def test_html_escapes_untrusted_text() -> None:
    removed = RowRef(
        item_id="removed-1",
        key="A&B<\"'>",
        row_index=0,
        data={"order_id": "A&B<\"'>", "amount": "1"},
        amount=1.0,
        delta=-1.0,
    )
    view = build_report(
        simple_result(
            left_name='<script>alert("x")</script>',
            removed=[removed],
            total_amount_left=1.0,
            total_amount_right=0.0,
        )
    )
    text = render_html(view)
    assert "<script>alert" not in text
    assert "<script" not in text
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in text
    assert html_lib.escape("A&B<\"'>", quote=True) in text
