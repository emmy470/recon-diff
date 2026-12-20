from __future__ import annotations

import html as html_lib
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from explain_support import load_benchmark
from recon_diff import __version__
from recon_diff.errors import DiffResultError
from recon_diff.io.writers import (
    DIFF_RESULT_JSON,
    REPORT_EXCEL,
    REPORT_FILENAMES,
    REPORT_HTML,
    REPORT_MARKDOWN,
    SCHEMA_VERSION,
    build_result_payload,
    load_diff_result_json,
    write_diff_result_json,
    write_reports,
)
from recon_diff.models import DEFAULT_RULES
from recon_diff.report import build_report, render_html, render_markdown
from report_support import benchmark_view, console_text, workbook_text


def test_write_reports_creates_four_consistent_files(tmp_path: Path) -> None:
    view = benchmark_view("case-01-refund-filter")
    files = write_reports(tmp_path / "nested" / "out", view)
    assert files.out_dir == tmp_path / "nested" / "out"
    assert {path.name for path in files.out_dir.iterdir()} == set(REPORT_FILENAMES)
    assert files.markdown.name == REPORT_MARKDOWN
    assert files.html.name == REPORT_HTML
    assert files.excel.name == REPORT_EXCEL
    assert files.json.name == DIFF_RESULT_JSON
    assert files.markdown.read_text(encoding="utf-8") == render_markdown(view)
    assert files.html.read_text(encoding="utf-8") == render_html(view)
    assert files.excel.stat().st_size > 0

    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["tool"] == "recon-diff"
    assert payload["tool_version"] == __version__
    assert payload["diff_result"]["total_amount_delta"] == pytest.approx(-12880.0)
    assert payload["explain_context"]["key_columns"] == ["order_id"]
    assert payload["attribution"]["explanations"][0]["rule"] == "filter_membership"


@pytest.mark.parametrize(
    "case_id",
    [
        "case-01-refund-filter",
        "case-16-mixed-filter-rounding",
        "case-17-mixed-time-currency",
        "case-18-multi-value-currency",
    ],
)
def test_diff_result_json_roundtrip(tmp_path: Path, case_id: str) -> None:
    view = benchmark_view(case_id)
    files = write_reports(tmp_path / case_id, view)
    stored = load_diff_result_json(files.json)
    assert stored.schema_version == SCHEMA_VERSION
    assert stored.result == view.result
    assert stored.context == view.context
    assert stored.attribution == view.attribution
    assert stored.attribution is not None
    assert [item.rule for item in stored.attribution.explanations] == [
        explanation.rule for explanation in view.explanations
    ]


def test_diff_result_json_roundtrip_without_attribution(tmp_path: Path) -> None:
    view = benchmark_view("case-01-refund-filter", with_attribution=False)
    files = write_reports(tmp_path, view)
    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload["attribution"] is None
    stored = load_diff_result_json(files.json)
    assert stored.attribution is None
    assert stored.result == view.result
    assert stored.context == view.context
    assert "本次未执行归因" in files.markdown.read_text(encoding="utf-8")


def test_diff_result_json_null_context_falls_back_to_result(tmp_path: Path) -> None:
    run = load_benchmark("case-16-mixed-filter-rounding")
    view = build_report(run.result, None, None)
    files = write_reports(tmp_path, view)
    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload["explain_context"] is None
    stored = load_diff_result_json(files.json)
    assert stored.context.left_name == run.result.left_name
    assert stored.context.right_name == run.result.right_name
    assert stored.context.key_columns == run.result.key_columns
    assert stored.context.value_pairs == run.result.value_pairs
    assert stored.context.left_profile == run.result.left_profile
    assert stored.context.right_profile == run.result.right_profile
    assert stored.context.settings.rules == list(DEFAULT_RULES)


def _valid_payload() -> dict[str, object]:
    run = load_benchmark("case-14-identical-clean")
    return build_result_payload(run.result, run.context, None)


def test_load_diff_result_error_paths(tmp_path: Path) -> None:
    def dump(name: str, content: object) -> Path:
        path = tmp_path / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        elif isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        return path

    with pytest.raises(DiffResultError, match="不存在"):
        load_diff_result_json(tmp_path / "missing.json")
    with pytest.raises(DiffResultError, match="目录"):
        load_diff_result_json(tmp_path)
    with pytest.raises(DiffResultError, match="不是合法 JSON"):
        load_diff_result_json(dump("bad.json", "{not json"))
    with pytest.raises(DiffResultError, match="顶层必须是 JSON 对象"):
        load_diff_result_json(dump("list.json", [1, 2]))
    with pytest.raises(DiffResultError, match="不是有效的 UTF-8 文本"):
        load_diff_result_json(dump("bytes.json", b"\xff\xfe\x00\x01"))
    with pytest.raises(DiffResultError, match="schema_version"):
        load_diff_result_json(dump("v2.json", {**_valid_payload(), "schema_version": 2}))

    missing_result = _valid_payload()
    missing_result.pop("diff_result")
    with pytest.raises(DiffResultError, match="缺少 diff_result"):
        load_diff_result_json(dump("noresult.json", missing_result))
    with pytest.raises(DiffResultError, match="缺少 diff_result"):
        load_diff_result_json(dump("badresult.json", {**_valid_payload(), "diff_result": []}))

    broken_result = _valid_payload()
    broken_result["diff_result"] = {"added": [{"key": "x"}]}
    with pytest.raises(DiffResultError, match="diff_result 结构无效"):
        load_diff_result_json(dump("brokenresult.json", broken_result))

    with pytest.raises(DiffResultError, match="explain_context 结构无效"):
        load_diff_result_json(dump("badctx.json", {**_valid_payload(), "explain_context": "oops"}))
    bad_ctx = _valid_payload()
    bad_ctx["explain_context"] = {"value_pairs": [{"left": "amount"}]}
    with pytest.raises(DiffResultError, match="explain_context 结构无效"):
        load_diff_result_json(dump("badctx2.json", bad_ctx))
    with pytest.raises(DiffResultError, match="attribution 结构无效"):
        load_diff_result_json(dump("badattr.json", {**_valid_payload(), "attribution": []}))
    bad_attr = _valid_payload()
    bad_attr["attribution"] = {"explanations": [{"title": "missing rule"}]}
    with pytest.raises(DiffResultError, match="attribution 结构无效"):
        load_diff_result_json(dump("badattr2.json", bad_attr))


def test_write_diff_result_json_accepts_explicit_path(tmp_path: Path) -> None:
    run = load_benchmark("case-16-mixed-filter-rounding")
    path = write_diff_result_json(
        tmp_path / "custom" / "result.json",
        result=run.result,
        context=run.context,
        attribution=None,
    )
    stored = load_diff_result_json(path)
    assert stored.result == run.result
    assert stored.attribution is None


@pytest.mark.parametrize(
    "case_id",
    [
        "case-01-refund-filter",
        "case-16-mixed-filter-rounding",
        "case-17-mixed-time-currency",
        "case-15-random-unexplained",
        "case-14-identical-clean",
    ],
)
def test_four_formats_share_same_facts(tmp_path: Path, case_id: str) -> None:
    view = benchmark_view(case_id)
    markdown = render_markdown(view)
    html_text = html_lib.unescape(render_html(view))
    console = console_text(view, width=2000)
    files = write_reports(tmp_path / case_id, view)
    excel = workbook_text(files.excel)
    texts = {"markdown": markdown, "html": html_text, "console": console, "excel": excel}
    for name, text in texts.items():
        assert view.summary_text in text, name
        for label, value in view.overview_rows():
            assert label in text, (name, label)
            assert value in text, (name, label, value)
        for explanation in view.explanations:
            assert explanation.rule in text, (name, explanation.rule)
            assert explanation.title in text, (name, explanation.title)
            assert explanation.explained_amount_text in text, (name, explanation.rule)
            assert explanation.net_amount_text in text, (name, explanation.rule)
            assert explanation.ratio_text in text, (name, explanation.rule)


def test_excel_numbers_and_json_match_view(tmp_path: Path) -> None:
    view = benchmark_view("case-16-mixed-filter-rounding")
    files = write_reports(tmp_path, view)
    workbook = load_workbook(files.excel)
    ws = workbook["归因"]
    assert view.attribution is not None
    for index, explanation in enumerate(view.explanations, start=2):
        assert ws.cell(row=index, column=2).value == explanation.rule
        assert ws.cell(row=index, column=4).value == pytest.approx(explanation.explained_amount)
        assert ws.cell(row=index, column=5).value == pytest.approx(explanation.net_amount)
        assert ws.cell(row=index, column=6).value == pytest.approx(explanation.explained_ratio)
        assert ws.cell(row=index, column=7).value == pytest.approx(explanation.confidence)
        assert ws.cell(row=index, column=8).value == explanation.item_count

    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload["attribution"]["explained_amount"] == pytest.approx(
        view.attribution.explained_amount
    )
    assert payload["attribution"]["explained_ratio"] == pytest.approx(
        view.attribution.explained_ratio
    )
    assert payload["attribution"]["residual_amount"] == pytest.approx(
        view.attribution.residual_amount
    )
    assert payload["diff_result"]["total_abs_delta"] == pytest.approx(view.result.total_abs_delta)
    assert workbook["概览"]["A1"].value is not None
