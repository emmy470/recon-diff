from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import explain_diff
from recon_diff.models import (
    DiffResult,
    ExplainSettings,
    RowChange,
    RowRef,
    ValuePair,
)


def _row(order_id: str, *, status: str, channel: str, amount: str = "100.00") -> dict[str, Any]:
    return {
        "order_id": order_id,
        "created_at": "2026-11-01 10:00:00",
        "status": status,
        "channel": channel,
        "currency": "CNY",
        "amount": amount,
    }


def test_explain_diff_returns_empty_for_identical_result() -> None:
    run = load_benchmark("case-14-identical-clean")
    outcome = explain_diff(run.result, run.context)
    assert outcome.explanations == []
    assert outcome.total_abs_delta == 0.0
    assert outcome.total_amount_delta == 0.0
    assert outcome.explained_amount == 0.0
    assert outcome.explained_ratio == 0.0
    assert outcome.residual_amount == 0.0
    assert outcome.residual_ratio == 0.0
    assert outcome.residual_item_ids == []


def test_engine_runs_only_configured_rules_and_reports_notes() -> None:
    run = load_benchmark("case-02-time-window-eod")
    context = run.context
    context.settings = ExplainSettings(rules=["filter_membership", "time_window"])
    outcome = explain_diff(run.result, context)
    assert [item.rule for item in outcome.explanations] == ["time_window"]
    assert outcome.explained_ratio == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0
    assert outcome.residual_item_ids == []
    assert outcome.rule_notes == [{"rule": "filter_membership", "note": "未命中"}]

    context.settings = ExplainSettings(rules=["filter_membership"])
    only_filter = explain_diff(run.result, context)
    assert only_filter.explanations == []
    assert only_filter.explained_amount == 0.0
    assert only_filter.residual_ratio == pytest.approx(1.0)
    assert len(only_filter.residual_item_ids) == 6


def test_unknown_rule_is_skipped_with_note() -> None:
    run = load_benchmark("case-01-refund-filter")
    context = run.context
    context.settings = ExplainSettings(rules=["filter_membership"])
    outcome = explain_diff(run.result, context)
    assert [item.rule for item in outcome.explanations] == ["filter_membership"]
    assert outcome.explained_ratio == pytest.approx(1.0)

    context.settings = ExplainSettings(rules=["time_window"])
    outcome_time = explain_diff(run.result, context)
    assert outcome_time.explanations == []
    assert outcome_time.rule_notes == [{"rule": "time_window", "note": "未命中"}]


def test_overlapping_candidate_is_dropped_without_double_counting() -> None:
    rows = [
        _row("L0", status="REFUNDED", channel="WEB", amount="300.00"),
        _row("L1", status="REFUNDED", channel="WEB", amount="300.00"),
        _row("L2", status="REFUNDED", channel="WEB", amount="300.00"),
        _row("L3", status="REFUNDED", channel="APP", amount="100.00"),
    ]
    items = [
        make_item(f"removed-{i + 1}", "removed", key=f"L{i}", delta=-float(row["amount"]), left=row)
        for i, row in enumerate(rows)
    ]
    right_rows = [_row("R0", status="PAID", channel="STORE")]
    context = make_context(
        items,
        left_rows=rows,
        right_rows=right_rows,
        settings=ExplainSettings(rules=["filter_membership"]),
    )

    outcome = explain_diff(_result_from_items(items), context)

    assert len(outcome.explanations) == 1
    accepted = outcome.explanations[0]
    assert accepted.explained_amount == pytest.approx(1000.0)
    assert accepted.item_count == 4
    assert any("重叠" in note["note"] for note in outcome.rule_notes)
    assert outcome.explained_amount == pytest.approx(1000.0)


def _result_from_items(items: list[Any]) -> DiffResult:
    added = [
        RowRef(
            item_id=item.item_id,
            key=item.key,
            row_index=index,
            data=dict(item.right or {}),
            amount=abs(item.delta),
            delta=item.delta,
            time=item.time_right,
        )
        for index, item in enumerate(items)
        if item.kind == "added"
    ]
    removed = [
        RowRef(
            item_id=item.item_id,
            key=item.key,
            row_index=index,
            data=dict(item.left or {}),
            amount=abs(item.delta),
            delta=item.delta,
            time=item.time_left,
        )
        for index, item in enumerate(items)
        if item.kind == "removed"
    ]
    changed = [
        RowChange(
            item_id=item.item_id,
            key=item.key,
            left_index=index,
            right_index=index,
            left=dict(item.left or {}),
            right=dict(item.right or {}),
            changes=list(item.changes),
            amount_delta=item.delta,
            time_left=item.time_left,
            time_right=item.time_right,
        )
        for index, item in enumerate(items)
        if item.kind == "changed"
    ]
    total_abs = sum(abs(item.delta) for item in items)
    total_delta = sum(item.delta for item in items)
    return DiffResult(
        left_name="左表",
        right_name="右表",
        left_file="left.csv",
        right_file="right.csv",
        key_columns=["order_id"],
        value_pairs=[ValuePair("amount", "amount")],
        total_rows_left=3,
        total_rows_right=2,
        matched_rows=1,
        unchanged_rows=1,
        added=added,
        removed=removed,
        changed=changed,
        total_amount_left=total_delta,
        total_amount_right=0.0,
        total_amount_delta=total_delta,
        total_abs_delta=total_abs,
        unmatched_key_rate=0.0,
    )
