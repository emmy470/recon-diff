from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import RULE_REGISTRY, explain_diff
from recon_diff.explain.rules.dedup_key import dedup_key_rule
from recon_diff.models import ExplainSettings


def _row(
    order_id: str,
    amount: str = "100.00",
    *,
    status: str = "PAID",
    channel: str = "APP",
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


def test_benchmark_case_07_dedup_duplicates_hits() -> None:
    run = load_benchmark("case-07-dedup-duplicates")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["dedup_key"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 36
    assert explanation.explained_amount == pytest.approx(19845.09)
    assert explanation.net_amount == pytest.approx(6615.03)
    assert explanation.explained_ratio == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0
    assert explanation.details["key_count"] == 12
    assert explanation.details["extra_rows_right"] == 12
    assert explanation.details["extra_rows_left"] == 0
    assert explanation.details["extra_rows"] == 12
    assert explanation.details["rows_left"] == 12
    assert explanation.details["rows_right"] == 24
    assert explanation.details["diff_item_count"] == 36
    assert explanation.details["duplicate_keys_truncated"] is False
    assert len(explanation.details["duplicate_keys"]) == 12
    assert len(explanation.evidence) == 5
    first = explanation.evidence[0]
    assert first["duplicate_side"] == "right"
    assert first["left_rows"] == 1
    assert first["right_rows"] == 2
    assert first["extra_rows"] == 1
    assert "右表多出 12 行" in explanation.title
    assert "右表" in explanation.suggestion


def test_benchmark_case_20_triple_copies_hits() -> None:
    run = load_benchmark("case-20-dedup-triple-copies")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["dedup_key"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 36
    assert explanation.explained_amount == pytest.approx(21135.48)
    assert explanation.net_amount == pytest.approx(10567.74)
    assert explanation.details["key_count"] == 9
    assert explanation.details["extra_rows_right"] == 18
    assert explanation.details["rows_left"] == 9
    assert explanation.details["rows_right"] == 27
    assert explanation.evidence[0]["right_rows"] == 3
    assert explanation.evidence[0]["extra_rows"] == 2
    assert outcome.explained_ratio == pytest.approx(1.0)


def test_left_side_duplicates_are_claimed_symmetrically() -> None:
    row = _row("ORD-1")
    items = [
        _removed("removed-1", dict(row)),
        _removed("removed-2", dict(row)),
        _added("added-1", dict(row)),
    ]
    context = make_context(items, settings=ExplainSettings(rules=["dedup_key"]))

    explanations = dedup_key_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.item_ids == ["removed-1", "removed-2", "added-1"]
    assert explanation.explained_amount == pytest.approx(300.0)
    assert explanation.net_amount == pytest.approx(-100.0)
    assert explanation.details["extra_rows_left"] == 1
    assert explanation.details["extra_rows_right"] == 0
    assert explanation.details["rows_left"] == 2
    assert explanation.details["rows_right"] == 1
    assert "左表多出 1 行" in explanation.title
    assert "左表" in explanation.suggestion


def test_partial_duplicate_subset_only_claims_duplicate_keys() -> None:
    row_a = _row("ORD-A", "100.00")
    row_b_left = _row("ORD-B", "50.00", status="SHIPPED")
    row_b1 = _row("ORD-B", "50.00", status="SHIPPED")
    row_b2 = _row("ORD-B", "70.00", status="SHIPPED")
    items = [
        _removed("removed-1", dict(row_a)),
        _added("added-1", dict(row_a)),
        _added("added-2", dict(row_a)),
        _removed("removed-2", dict(row_b_left)),
        _added("added-3", dict(row_b1)),
        _added("added-4", dict(row_b2)),
    ]
    context = make_context(items, settings=ExplainSettings(rules=["dedup_key"]))

    explanations = dedup_key_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.item_ids == ["removed-1", "added-1", "added-2"]
    assert explanation.item_count == 3
    assert explanation.explained_amount == pytest.approx(300.0)
    assert explanation.details["key_count"] == 1
    assert explanation.details["duplicate_keys"] == ["ORD-A"]
    assert explanation.explained_ratio == pytest.approx(300.0 / 470.0)


def test_grain_split_rows_are_not_claimed_as_duplicates() -> None:
    left_row = _row("ORD-5", "1000.00")
    right_rows = [
        _row("ORD-5", "400.00", channel="APP"),
        _row("ORD-5", "350.00", channel="WEB"),
        _row("ORD-5", "250.00", channel="STORE"),
    ]
    items = [
        _removed("removed-1", left_row),
        *(_added(f"added-{index + 1}", row) for index, row in enumerate(right_rows)),
    ]
    context = make_context(items, settings=ExplainSettings(rules=["dedup_key"]))

    assert dedup_key_rule(items, context) == []


def test_duplicates_with_extra_distinct_rows_are_not_claimed() -> None:
    row = _row("ORD-3", "100.00")
    other = _row("ORD-3", "200.00")
    items = [_removed("removed-1", row), _added("added-1", dict(row)), _added("added-2", other)]
    context = make_context(items, settings=ExplainSettings(rules=["dedup_key"]))

    assert dedup_key_rule(items, context) == []


def test_single_side_duplicates_without_counterpart_not_claimed() -> None:
    row = _row("ORD-9", "80.00")
    items = [_added("added-1", dict(row)), _added("added-2", dict(row))]
    context = make_context(items, settings=ExplainSettings(rules=["dedup_key"]))

    assert dedup_key_rule(items, context) == []


def test_duplicate_detection_normalizes_numeric_formatting() -> None:
    left = _row("ORD-7", "100.0")
    right_a = _row("ORD-7", "100.00")
    right_b = _row("ORD-7", "100.00")
    items = [
        _removed("removed-1", left),
        _added("added-1", right_a),
        _added("added-2", right_b),
    ]
    context = make_context(items, settings=ExplainSettings(rules=["dedup_key"]))

    explanations = dedup_key_rule(items, context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["removed-1", "added-1", "added-2"]


def test_dedup_key_rule_is_registered() -> None:
    assert RULE_REGISTRY["dedup_key"] is dedup_key_rule
    assert dedup_key_rule([], make_context([], settings=ExplainSettings(rules=["dedup_key"]))) == []
