from __future__ import annotations

from dataclasses import replace

import pytest

from explain_support import load_benchmark
from recon_diff.explain import explain_run
from recon_diff.models import RowRef
from recon_diff.report import build_report, format_amount, format_ratio, text_value
from report_support import benchmark_view, simple_result


@pytest.mark.parametrize(
    ("value", "signed", "expected"),
    [
        (None, False, "—"),
        (None, True, "—"),
        (12880.0, False, "12880.00"),
        (12880.0, True, "+12880.00"),
        (-12880.0, True, "-12880.00"),
        (0.08, True, "+0.08"),
        (0.0, False, "0.00"),
        (0.0, True, "0.00"),
        (-0.0, False, "0.00"),
        (1.005, False, "1.01"),
        (-1.005, True, "-1.01"),
    ],
)
def test_format_amount(value: float | None, signed: bool, expected: str) -> None:
    assert format_amount(value, signed=signed) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "—"),
        (0.0, "0.00%"),
        (1.0, "100.00%"),
        (0.4326241134751773, "43.26%"),
        (0.999982222538266, "100.00%"),
        (0.000017777461734013616, "0.00%"),
    ],
)
def test_format_ratio(value: float | None, expected: str) -> None:
    assert format_ratio(value) == expected


def test_text_value_handles_missing_and_containers() -> None:
    assert text_value(None) == ""
    assert text_value(float("nan")) == ""
    assert text_value(12) == "12"
    assert text_value("abc") == "abc"
    assert text_value({"a": 1}) == '{"a": 1}'
    assert text_value(["x", "y"]) == '["x", "y"]'


def test_build_report_case01_fields() -> None:
    view = benchmark_view("case-01-refund-filter")
    assert view.has_differences
    assert view.has_attribution
    assert (view.added_count, view.removed_count, view.changed_count) == (0, 37, 0)
    assert view.diff_count == 37
    assert len(view.items) == 37
    assert len(view.explanations) == 1
    assert len(view.rule_notes) > 0

    item = view.items[0]
    assert item.item_id == "removed-1"
    assert item.kind == "removed"
    assert item.kind_label == "缺失"
    assert item.key == "ORD-1084"
    assert item.amount_text == "300.00"
    assert item.delta_text == "-300.00"
    assert item.left_index_text == "83"
    assert item.right_index_text == "—"
    assert item.detail == "左表多出整行，金额 300.00"
    assert item.changes == ()

    explanation = view.explanations[0]
    assert explanation.rule == "filter_membership"
    assert explanation.explained_amount_text == "12880.00"
    assert explanation.net_amount_text == "-12880.00"
    assert explanation.ratio_text == "100.00%"
    assert explanation.confidence_text == "100.00%"
    assert explanation.item_count == 37
    assert explanation.item_ids[0] == "removed-1"
    assert len(explanation.evidence) == 5
    assert explanation.suggestion
    assert explanation.details["column"] == "status"
    assert explanation.evidence_json.lstrip().startswith("[")
    assert explanation.details_json.lstrip().startswith("{")


def test_report_summary_and_fact_rows_case01() -> None:
    view = benchmark_view("case-01-refund-filter")
    assert "左表「左表（BI 导出）」" in view.summary_text
    assert "差异 37 项（新增 0 / 缺失 37 / 变更 0）" in view.summary_text
    assert "总差额（右−左）-12880.00" in view.summary_text
    assert "已解释绝对差额 12880.00（解释率 100.00%）" in view.summary_text
    assert "首要归因为 filter_membership" in view.summary_text
    assert "未解释残差 0.00（0.00%）" in view.summary_text

    overview = dict(view.overview_rows())
    assert overview["左表行数"] == "120"
    assert overview["右表行数"] == "83"
    assert overview["差异合计"] == "37"
    assert overview["总差额（右−左）"] == "-12880.00"
    assert overview["绝对差额"] == "12880.00"
    assert overview["未匹配主键占比"] == "30.83%"

    attribution = dict(view.attribution_rows())
    assert attribution["归因状态"] == "已命中规则"
    assert attribution["采纳候选归因数"] == "1"
    assert attribution["已解释绝对差额"] == "12880.00"
    assert attribution["已解释净额"] == "-12880.00"
    assert attribution["解释率"] == "100.00%"
    assert attribution["残差条目数"] == "0"

    scope = dict(view.scope_rows())
    assert scope["主键列"] == "order_id"
    assert scope["主键匹配模式"] == "exact"
    assert scope["值列对"] == "amount → pay_amount"
    assert scope["绝对容差"] == "0.01"
    assert scope["相对容差"] == "0"
    assert scope["小数位"] == "2"
    assert scope["左表文件"].endswith("left.csv")
    assert scope["右表文件"].endswith("right.csv")

    facts = view.key_facts()
    assert facts["counts"] == "新增 0 / 缺失 37 / 变更 0"
    assert facts["total_amount_delta"] == "-12880.00"
    assert facts["explained_ratio"] == "100.00%"


def test_report_without_attribution_and_without_context() -> None:
    view = benchmark_view("case-01-refund-filter", with_attribution=False)
    assert view.attribution is None
    assert not view.has_attribution
    assert view.explanations == ()
    assert view.rule_notes == ()
    assert view.residual_item_ids == ()
    assert view.residual_items == ()
    assert view.summary_text.endswith("本次未执行归因（--no-explain）。")
    assert view.explained_amount_text == "—"
    assert view.explained_net_amount_text == "—"
    assert view.explained_ratio_text == "—"
    assert view.residual_amount_text == "—"
    assert view.residual_net_amount_text == "—"
    assert view.residual_ratio_text == "—"
    assert view.attribution_rows() == [("归因状态", "未执行（--no-explain）")]
    scratch = build_report(view.result, None, None)
    assert dict(scratch.scope_rows()).get("绝对容差") is None
    assert dict(scratch.scope_rows())["主键列"] == "order_id"


def test_report_clean_case14() -> None:
    view = benchmark_view("case-14-identical-clean")
    assert not view.has_differences
    assert view.diff_count == 0
    assert view.items == ()
    assert view.explanations == ()
    assert view.summary_text.endswith("两表无差异，未产生归因。")
    assert dict(view.attribution_rows())["归因状态"] == "无差异"
    assert dict(view.attribution_rows())["采纳候选归因数"] == "0"
    assert view.residual_ids_text() == ""


def test_report_unexplained_case15() -> None:
    view = benchmark_view("case-15-random-unexplained")
    assert view.has_differences
    assert view.explanations == ()
    assert view.explained_amount_text == "0.00"
    assert view.explained_ratio_text == "0.00%"
    assert view.residual_amount_text == "29829.49"
    assert view.residual_ratio_text == "100.00%"
    assert len(view.residual_item_ids) == 60
    assert len(view.residual_items) == 60
    assert view.residual_items[0].item_id == "added-1"
    assert "没有规则命中" in view.summary_text
    assert "全部差异列为未解释残差（29829.49，100.00%）" in view.summary_text
    assert dict(view.attribution_rows())["归因状态"] == "未命中规则"
    truncated = view.residual_ids_text(limit=5)
    assert truncated.startswith("added-1, added-2, added-3, added-4, added-5")
    assert "共 60 项" in truncated


def test_report_mixed_case16_and_changed_case18() -> None:
    mixed = benchmark_view("case-16-mixed-filter-rounding")
    assert [explanation.rule for explanation in mixed.explanations] == [
        "filter_membership",
        "rounding",
    ]
    assert mixed.explanations[0].explained_amount_text == "4500.00"
    assert mixed.explanations[1].explained_amount_text == "0.08"
    assert mixed.explanations[1].net_amount_text == "0.00"
    assert mixed.residual_item_ids == ()
    assert mixed.residual_ids_text() == ""

    multi = benchmark_view("case-18-multi-value-currency")
    changed_items = [item for item in multi.items if item.kind == "changed"]
    assert len(changed_items) == 4
    detail = changed_items[0].detail
    assert "amount:" in detail and "fee:" in detail
    assert "→" in detail and "差额" in detail
    assert changed_items[0].amount_text == "710.00"
    assert changed_items[0].delta_text == "-610.00"
    assert changed_items[0].left_index_text == "4"
    assert changed_items[0].right_index_text == "4"


def test_report_added_item_detail_case13() -> None:
    view = benchmark_view("case-13-late-arrival-added")
    added_items = [item for item in view.items if item.kind == "added"]
    assert len(added_items) == 7
    first = added_items[0]
    assert first.item_id == "added-1"
    assert first.kind_label == "新增"
    assert first.detail == "右表多出整行，金额 210.00"
    assert first.left_index_text == "—"
    assert first.right_index_text == "60"
    assert first.delta_text == "+210.00"
    assert first.delta == pytest.approx(210.0)


def test_report_rule_notes_and_replaced_attribution() -> None:
    run = load_benchmark("case-01-refund-filter")
    attribution = explain_run(run)
    notes = [{"rule": "top_k", "note": "另有 1 条候选归因因 top_k=1 未展示"}]
    view = build_report(run.result, replace(attribution, rule_notes=notes), run.context)
    assert view.rule_notes == (("top_k", "另有 1 条候选归因因 top_k=1 未展示"),)


def test_simple_result_builder_defaults() -> None:
    result = simple_result()
    assert not result.has_differences
    removed = RowRef(
        item_id="removed-1",
        key="K-1",
        row_index=0,
        data={"order_id": "K-1", "amount": "100.00"},
        amount=100.0,
        delta=-100.0,
    )
    result = simple_result(removed=[removed])
    assert result.diff_count == 1
    assert result.total_amount_delta == 0.0
