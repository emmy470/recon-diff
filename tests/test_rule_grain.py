from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import RULE_REGISTRY, explain_diff
from recon_diff.explain.rules.grain import grain_rule
from recon_diff.models import ExplainSettings


def _row(
    order_id: str,
    amount: str,
    *,
    channel: str = "APP",
    status: str = "PAID",
) -> dict[str, Any]:
    return {
        "order_id": order_id,
        "created_at": "2026-11-01 10:00:00",
        "status": status,
        "channel": channel,
        "currency": "CNY",
        "amount": amount,
    }


def _removed(item_id: str, row: dict[str, Any]):
    return make_item(
        item_id,
        "removed",
        key=row["order_id"],
        delta=-float(row["amount"]),
        left=row,
        time_left=row["created_at"],
    )


def _added(item_id: str, row: dict[str, Any]):
    return make_item(
        item_id,
        "added",
        key=row["order_id"],
        delta=float(row["amount"]),
        right=row,
        time_right=row["created_at"],
    )


def _settings(**overrides: Any) -> ExplainSettings:
    payload: dict[str, Any] = {"rules": ["grain"]}
    payload.update(overrides)
    return ExplainSettings(**payload)


def test_benchmark_case_05_grain_split_hits() -> None:
    run = load_benchmark("case-05-grain-split")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["grain"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 4
    assert explanation.explained_amount == pytest.approx(2000.0)
    assert explanation.net_amount == pytest.approx(0.0)
    assert explanation.explained_ratio == pytest.approx(1.0)
    assert explanation.confidence == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0
    assert explanation.details["key_count"] == 1
    assert explanation.details["keys"] == [{"key": "ORD-5005", "left_rows": 1, "right_rows": 3}]
    assert explanation.details["keys_truncated"] is False
    assert explanation.details["left_rows"] == 1
    assert explanation.details["right_rows"] == 3
    assert explanation.details["left_total"] == pytest.approx(1000.0)
    assert explanation.details["right_total"] == pytest.approx(1000.0)
    assert explanation.details["diff_item_count"] == 4
    assert len(explanation.evidence) == 1
    evidence = explanation.evidence[0]
    assert evidence["item_id"] == "removed-1"
    assert evidence["key"] == "ORD-5005"
    assert evidence["left_rows"] == 1
    assert evidence["right_rows"] == 3
    assert evidence["left_total"] == pytest.approx(1000.0)
    assert evidence["right_total"] == pytest.approx(1000.0)
    assert "左表 1 行 / 右表 3 行" in explanation.title
    assert "粒度" in explanation.suggestion


def test_benchmark_case_08_grain_two_way_hits() -> None:
    run = load_benchmark("case-08-grain-two-way")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["grain"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 3
    assert explanation.explained_amount == pytest.approx(1040.0)
    assert explanation.net_amount == pytest.approx(0.0)
    assert explanation.details["left_rows"] == 1
    assert explanation.details["right_rows"] == 2
    assert explanation.details["keys"] == [{"key": "ORD-8011", "left_rows": 1, "right_rows": 2}]


def test_totals_mismatch_is_not_claimed() -> None:
    left = _row("ORD-1", "1000.00", channel="MINI")
    right_rows = [
        _row("ORD-1", "400.00", channel="APP"),
        _row("ORD-1", "350.00", channel="WEB"),
        _row("ORD-1", "200.00", channel="STORE"),
    ]
    items = [
        _removed("removed-1", left),
        *(_added(f"added-{i + 1}", row) for i, row in enumerate(right_rows)),
    ]
    context = make_context(items, settings=_settings())

    assert grain_rule(items, context) == []


def test_duplicate_rows_are_left_to_dedup_rule() -> None:
    # 左侧两行整行相同、合计 100，与右侧 1 行 100 合计相等；有重复行时 grain 不认领
    left_a = _row("ORD-2", "50.00")
    left_b = _row("ORD-2", "50.00")
    right = _row("ORD-2", "100.00")
    items = [_removed("removed-1", left_a), _removed("removed-2", left_b), _added("added-1", right)]
    context = make_context(items, settings=_settings())

    assert grain_rule(items, context) == []


def test_equal_row_counts_are_not_grain() -> None:
    left_rows = [_row("ORD-3", "30.00", channel="APP"), _row("ORD-3", "70.00", channel="WEB")]
    right_rows = [_row("ORD-3", "40.00", channel="APP"), _row("ORD-3", "60.00", channel="WEB")]
    items = [
        *(_removed(f"removed-{i + 1}", row) for i, row in enumerate(left_rows)),
        *(_added(f"added-{i + 1}", row) for i, row in enumerate(right_rows)),
    ]
    context = make_context(items, settings=_settings())

    assert grain_rule(items, context) == []


def test_multi_row_both_sides_with_matching_total_is_claimed() -> None:
    left_rows = [_row("ORD-4", "300.00", channel="APP"), _row("ORD-4", "200.00", channel="WEB")]
    right_rows = [
        _row("ORD-4", "100.00", channel="APP"),
        _row("ORD-4", "150.00", channel="WEB"),
        _row("ORD-4", "250.00", channel="STORE"),
    ]
    items = [
        *(_removed(f"removed-{i + 1}", row) for i, row in enumerate(left_rows)),
        *(_added(f"added-{i + 1}", row) for i, row in enumerate(right_rows)),
    ]
    context = make_context(items, settings=_settings())

    explanations = grain_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.item_count == 5
    assert explanation.explained_amount == pytest.approx(1000.0)
    assert explanation.net_amount == pytest.approx(0.0)
    assert explanation.details["left_rows"] == 2
    assert explanation.details["right_rows"] == 3
    assert explanation.details["left_total"] == pytest.approx(500.0)
    assert explanation.details["right_total"] == pytest.approx(500.0)
    assert [item["item_id"] for item in explanation.evidence] == ["removed-1"]


def test_tolerance_boundary_decides_grain_match() -> None:
    left = _row("ORD-6", "1000.00")
    within = [_row("ORD-6", "600.00", channel="APP"), _row("ORD-6", "400.01", channel="WEB")]
    beyond = [_row("ORD-6", "600.00", channel="APP"), _row("ORD-6", "400.02", channel="WEB")]

    within_items = [
        _removed("removed-1", left),
        _added("added-1", within[0]),
        _added("added-2", within[1]),
    ]
    within_context = make_context(within_items, settings=_settings())
    assert len(grain_rule(within_items, within_context)) == 1

    beyond_items = [
        _removed("removed-1", left),
        _added("added-1", beyond[0]),
        _added("added-2", beyond[1]),
    ]
    beyond_context = make_context(beyond_items, settings=_settings())
    assert grain_rule(beyond_items, beyond_context) == []


def test_partial_keys_only_claim_balancing_keys() -> None:
    balanced_left = _row("ORD-7", "500.00", channel="MINI")
    balanced_right = [
        _row("ORD-7", "300.00", channel="APP"),
        _row("ORD-7", "200.00", channel="WEB"),
    ]
    other_left = _row("ORD-8", "100.00", channel="MINI")
    other_right = [_row("ORD-8", "60.00", channel="APP"), _row("ORD-8", "30.00", channel="WEB")]
    items = [
        _removed("removed-1", balanced_left),
        _added("added-1", balanced_right[0]),
        _added("added-2", balanced_right[1]),
        _removed("removed-2", other_left),
        _added("added-3", other_right[0]),
        _added("added-4", other_right[1]),
    ]
    context = make_context(items, settings=_settings())

    explanations = grain_rule(items, context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["removed-1", "added-1", "added-2"]
    assert explanations[0].details["keys"] == [{"key": "ORD-7", "left_rows": 1, "right_rows": 2}]
    assert explanations[0].explained_amount == pytest.approx(1000.0)


def test_grain_rule_is_registered() -> None:
    assert RULE_REGISTRY["grain"] is grain_rule
    assert grain_rule([], make_context([], settings=_settings())) == []
