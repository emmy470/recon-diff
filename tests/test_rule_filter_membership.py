from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import RULE_REGISTRY, explain_diff
from recon_diff.explain.rules.filter_membership import (
    OTHER_SIDE_MAX_SHARE,
    filter_membership_rule,
)
from recon_diff.models import ExplainSettings


def _row(
    order_id: str,
    *,
    status: str = "PAID",
    channel: str = "APP",
    currency: str = "CNY",
    amount: str = "100.00",
    hour: int = 10,
) -> dict[str, Any]:
    return {
        "order_id": order_id,
        "created_at": f"2026-11-01 {hour:02d}:00:00",
        "status": status,
        "channel": channel,
        "currency": currency,
        "amount": amount,
    }


def test_removed_rows_concentrated_in_value_missing_on_right() -> None:
    removed_rows = [
        _row(
            f"L{i}",
            status="REFUNDED",
            channel=["WEB", "STORE", "MINI"][i],
            amount="300.00",
            hour=9 + i,
        )
        for i in range(3)
    ]
    changed_left = _row("C1", status="PAID", channel="APP", amount="100.00", hour=14)
    changed_right = dict(changed_left, amount="105.00")
    items = [
        make_item(
            f"removed-{i + 1}",
            "removed",
            key=f"L{i}",
            delta=-300.0,
            left=removed_rows[i],
            time_left=removed_rows[i]["created_at"],
        )
        for i in range(3)
    ]
    items.append(
        make_item(
            "changed-1",
            "changed",
            key="C1",
            delta=5.0,
            left=changed_left,
            right=changed_right,
            time_left=changed_left["created_at"],
            time_right=changed_right["created_at"],
        )
    )
    context = make_context(
        items,
        left_rows=[*removed_rows, changed_left],
        right_rows=[changed_right],
        filters_left=["status in ('PAID','SHIPPED','REFUNDED')"],
        filters_right=["status in ('PAID','SHIPPED')"],
    )

    explanations = filter_membership_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.rule == "filter_membership"
    assert explanation.item_ids == ["removed-1", "removed-2", "removed-3"]
    assert explanation.item_count == 3
    assert explanation.explained_amount == pytest.approx(900.0)
    assert explanation.net_amount == pytest.approx(-900.0)
    assert explanation.explained_ratio == pytest.approx(900.0 / 905.0)
    assert explanation.confidence == pytest.approx(explanation.explained_ratio)
    assert explanation.details["column"] == "status"
    assert explanation.details["value"] == "REFUNDED"
    assert explanation.details["side"] == "left"
    assert explanation.details["missing_side"] == "right"
    assert explanation.details["diff_share"] == pytest.approx(0.75)
    assert explanation.details["side_count"] == 3
    assert explanation.details["missing_side_count"] == 0
    assert explanation.details["missing_side_share"] == 0.0
    assert explanation.details["filters_right"] == ["status in ('PAID','SHIPPED')"]
    assert len(explanation.evidence) == 3
    assert explanation.evidence[0]["item_id"] == "removed-1"
    assert explanation.evidence[0]["column"] == "status"
    assert explanation.evidence[0]["value"] == "REFUNDED"
    assert explanation.evidence[0]["delta"] == -300.0
    assert "status=REFUNDED" in explanation.title
    assert "75.0%" in explanation.title
    assert "左侧独有" in explanation.title
    assert "status in ('PAID','SHIPPED')" in explanation.suggestion


def test_added_rows_concentrated_in_value_missing_on_left() -> None:
    added_rows = [
        _row(f"R{i}", status="CANCELLED", channel=["APP", "WEB", "STORE", "MINI"][i])
        for i in range(4)
    ]
    other_right = _row("C2", status="PAID", channel="APP")
    other_left = dict(other_right, amount="90.00")
    items = [
        make_item(
            f"added-{i + 1}",
            "added",
            key=f"R{i}",
            delta=50.0,
            right=added_rows[i],
            time_right=added_rows[i]["created_at"],
        )
        for i in range(4)
    ]
    items.append(
        make_item(
            "changed-1",
            "changed",
            key="C2",
            delta=-10.0,
            left=other_left,
            right=other_right,
            time_left=other_left["created_at"],
            time_right=other_right["created_at"],
        )
    )
    context = make_context(
        items,
        left_rows=[other_left],
        right_rows=[*added_rows, other_right],
        filters_left=["status != 'CANCELLED'"],
    )

    explanations = filter_membership_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.item_ids == ["added-1", "added-2", "added-3", "added-4"]
    assert explanation.explained_amount == pytest.approx(200.0)
    assert explanation.net_amount == pytest.approx(200.0)
    assert explanation.explained_ratio == pytest.approx(200.0 / 210.0)
    assert explanation.details["side"] == "right"
    assert explanation.details["missing_side"] == "left"
    assert explanation.details["value"] == "CANCELLED"
    assert explanation.details["missing_side_count"] == 0
    assert "右侧独有" in explanation.title
    assert "左表过滤条件" in explanation.suggestion
    assert "status != 'CANCELLED'" in explanation.suggestion


def test_other_side_share_threshold_is_inclusive_at_two_percent() -> None:
    channels = ["WEB", "STORE", "MINI"]
    items = [
        make_item(
            f"removed-{i + 1}",
            "removed",
            key=f"L{i}",
            delta=-100.0,
            left=_row(f"L{i}", status="REFUNDED", channel=channels[i]),
        )
        for i in range(3)
    ]
    left_rows = [_row(f"L{i}", status="REFUNDED", channel=channels[i]) for i in range(3)]
    base_right = [_row(f"P{i}", status="PAID", channel="APP") for i in range(98)]
    within = [
        *base_right,
        _row("T1", status="REFUNDED", channel="APP"),
        _row("T2", status="REFUNDED", channel="APP"),
    ]
    context_within = make_context(items, left_rows=left_rows, right_rows=within)
    assert len(within) == 100
    assert OTHER_SIDE_MAX_SHARE == 0.02
    assert len(filter_membership_rule(items, context_within)) == 1

    beyond = [*base_right[:97], *[_row(f"T{i}", status="REFUNDED") for i in range(3)]]
    context_beyond = make_context(items, left_rows=left_rows, right_rows=beyond)
    assert filter_membership_rule(items, context_beyond) == []


def test_min_share_threshold_boundary() -> None:
    left_rows = [
        _row(f"L{i}", status="REFUNDED", channel=["WEB", "STORE", "MINI"][i]) for i in range(3)
    ]
    changed_left = [_row(f"C{i}", status="PAID", channel="APP") for i in range(2)]
    changed_right = [dict(row) for row in changed_left]
    items = [
        make_item(
            f"removed-{i + 1}",
            "removed",
            key=f"L{i}",
            delta=-100.0,
            left=left_rows[i],
        )
        for i in range(3)
    ] + [
        make_item(
            f"changed-{i + 1}",
            "changed",
            key=f"C{i}",
            delta=1.0,
            left=changed_left[i],
            right=changed_right[i],
        )
        for i in range(2)
    ]
    context = make_context(items, left_rows=[*left_rows, *changed_left], right_rows=changed_right)
    explanations = filter_membership_rule(items, context)
    assert len(explanations) == 1
    assert explanations[0].details["diff_share"] == pytest.approx(0.6)

    extra_left = [_row(f"X{i}", status="PAID", channel="APP") for i in range(1)]
    extra_right = [dict(row) for row in extra_left]
    six_items = items + [
        make_item(
            "changed-3",
            "changed",
            key="X0",
            delta=1.0,
            left=extra_left[0],
            right=extra_right[0],
        )
    ]
    context_six = make_context(
        six_items,
        left_rows=[*left_rows, *changed_left, *extra_left],
        right_rows=[*changed_right, *extra_right],
    )
    assert filter_membership_rule(six_items, context_six) == []

    relaxed = ExplainSettings(min_share=0.5)
    context_relaxed = make_context(
        six_items,
        left_rows=[*left_rows, *changed_left, *extra_left],
        right_rows=[*changed_right, *extra_right],
        settings=relaxed,
    )
    assert len(filter_membership_rule(six_items, context_relaxed)) == 1


def test_value_common_on_both_sides_does_not_fire() -> None:
    rows = [
        _row(f"L{i}", status="PAID", channel=["APP", "WEB", "STORE", "MINI"][i]) for i in range(4)
    ]
    items = [
        make_item(f"removed-{i + 1}", "removed", key=f"L{i}", delta=-100.0, left=rows[i])
        for i in range(4)
    ]
    right_rows = [_row(f"R{i}", status="PAID", channel="APP") for i in range(4)]
    context = make_context(items, left_rows=rows, right_rows=right_rows)
    assert filter_membership_rule(items, context) == []


def test_currency_and_time_columns_are_excluded() -> None:
    left_rows = [
        _row(f"L{i}", status="PAID", channel=["APP", "WEB", "STORE"][i], currency="CNY")
        for i in range(3)
    ]
    right_rows = [dict(row, currency="USD", amount="1000.00") for row in left_rows]
    items = [
        make_item(
            f"changed-{i + 1}",
            "changed",
            key=f"L{i}",
            delta=-900.0,
            left=left_rows[i],
            right=right_rows[i],
            time_left=left_rows[i]["created_at"],
            time_right=right_rows[i]["created_at"],
        )
        for i in range(3)
    ]
    context = make_context(items, left_rows=left_rows, right_rows=right_rows)
    assert filter_membership_rule(items, context) == []


def test_empty_category_value_is_ignored() -> None:
    left_rows = [_row(f"L{i}", status="", channel=["APP", "WEB", "STORE"][i]) for i in range(3)]
    items = [
        make_item(f"removed-{i + 1}", "removed", key=f"L{i}", delta=-100.0, left=left_rows[i])
        for i in range(3)
    ]
    right_rows = [_row(f"R{i}", status="PAID", channel="APP") for i in range(3)]
    context = make_context(items, left_rows=left_rows, right_rows=right_rows)
    assert filter_membership_rule(items, context) == []


def test_changed_rows_are_not_claimed_by_filter_rule() -> None:
    removed_rows = [
        _row(f"L{i}", status="REFUNDED", channel=["WEB", "STORE", "MINI", "APP"][i])
        for i in range(4)
    ]
    changed_left = [_row(f"C{i}", status="REFUNDED", channel="APP") for i in range(2)]
    changed_right = [dict(row, status="PAID") for row in changed_left]
    items = [
        make_item(f"removed-{i + 1}", "removed", key=f"L{i}", delta=-100.0, left=removed_rows[i])
        for i in range(4)
    ] + [
        make_item(
            f"changed-{i + 1}",
            "changed",
            key=f"C{i}",
            delta=0.0,
            left=changed_left[i],
            right=changed_right[i],
        )
        for i in range(2)
    ]
    right_rows = [*changed_right, _row("R1", status="PAID", channel="APP")]
    context = make_context(
        items,
        left_rows=[*removed_rows, *changed_left],
        right_rows=right_rows,
    )
    explanations = filter_membership_rule(items, context)
    assert len(explanations) == 1
    assert explanations[0].item_ids == [
        "removed-1",
        "removed-2",
        "removed-3",
        "removed-4",
    ]
    assert explanations[0].details["diff_share"] == pytest.approx(4 / 6)


def test_multiple_candidate_columns_sorted_by_explained_amount() -> None:
    rows = [
        _row("L0", status="REFUNDED", channel="MINI", amount="300.00"),
        _row("L1", status="REFUNDED", channel="MINI", amount="300.00"),
        _row("L2", status="REFUNDED", channel="MINI", amount="300.00"),
        _row("L3", status="PAID", channel="MINI", amount="150.00"),
        _row("L4", status="PAID", channel="MINI", amount="150.00"),
    ]
    items = [
        make_item(f"removed-{i + 1}", "removed", key=f"L{i}", delta=-float(row["amount"]), left=row)
        for i, row in enumerate(rows)
    ]
    right_rows = [_row("R1", status="PAID", channel="APP") for _ in range(2)]
    context = make_context(items, left_rows=rows, right_rows=right_rows)

    explanations = filter_membership_rule(items, context)

    assert [item.details["column"] for item in explanations] == ["channel", "status"]
    assert explanations[0].details["value"] == "MINI"
    assert explanations[0].explained_amount == pytest.approx(1200.0)
    assert explanations[1].details["value"] == "REFUNDED"
    assert explanations[1].explained_amount == pytest.approx(900.0)


@pytest.mark.parametrize(
    ("case_id", "value", "count", "amount"),
    [
        ("case-01-refund-filter", "REFUNDED", 37, 12880.0),
        ("case-11-filter-cancelled", "CANCELLED", 20, 3000.0),
        ("case-16-mixed-filter-rounding", "REFUNDED", 15, 4500.0),
    ],
)
def test_filter_membership_hits_filter_benchmarks(
    case_id: str, value: str, count: int, amount: float
) -> None:
    run = load_benchmark(case_id)
    explanations = filter_membership_rule(run.result.diff_items(), run.context)

    assert explanations
    top = explanations[0]
    assert top.rule == "filter_membership"
    assert top.details["column"] == "status"
    assert top.details["value"] == value
    assert top.details["side"] == "left"
    assert top.item_count == count
    assert top.explained_amount == pytest.approx(amount)
    assert top.net_amount == pytest.approx(-amount)
    assert top.evidence


@pytest.mark.parametrize(
    "case_id",
    [
        "case-02-time-window-eod",
        "case-04-currency-usd",
        "case-09-rounding-small",
        "case-15-random-unexplained",
        "case-18-multi-value-currency",
    ],
)
def test_filter_membership_does_not_fire_on_non_filter_cases(case_id: str) -> None:
    run = load_benchmark(case_id)
    assert filter_membership_rule(run.result.diff_items(), run.context) == []


def test_explain_diff_uses_filter_rule_on_case_01() -> None:
    run = load_benchmark("case-01-refund-filter")
    settings = ExplainSettings(rules=["time_window", "filter_membership"])
    context = run.context
    context.settings = settings
    outcome = explain_diff(run.result, context)
    assert [item.rule for item in outcome.explanations] == ["filter_membership"]
    assert outcome.explained_ratio == pytest.approx(1.0)
    assert outcome.residual_item_ids == []
    assert "time_window" in RULE_REGISTRY
