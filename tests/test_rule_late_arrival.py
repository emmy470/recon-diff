from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import RULE_REGISTRY, explain_diff
from recon_diff.explain.rules.late_arrival import late_arrival_rule
from recon_diff.models import ExplainSettings


def _row(order_id: str, when: str, amount: str = "100.00") -> dict[str, Any]:
    return {
        "order_id": order_id,
        "created_at": when,
        "status": "PAID",
        "channel": "APP",
        "currency": "CNY",
        "amount": amount,
    }


def _removed(item_id: str, order_id: str, when: str, amount: str = "100.00"):
    row = _row(order_id, when, amount)
    return make_item(
        item_id,
        "removed",
        key=order_id,
        delta=-float(amount),
        left=row,
        time_left=when,
    )


def _added(item_id: str, order_id: str, when: str, amount: str = "100.00"):
    row = _row(order_id, when, amount)
    return make_item(
        item_id,
        "added",
        key=order_id,
        delta=float(amount),
        right=row,
        time_right=when,
    )


def _settings(cutoff: str | None = "2026-11-01 20:00:00") -> ExplainSettings:
    return ExplainSettings(rules=["late_arrival"], cutoff=cutoff)


def test_benchmark_case_06_late_removed_rows_hit() -> None:
    run = load_benchmark("case-06-late-arrival-cutoff")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["late_arrival"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 10
    assert explanation.explained_amount == pytest.approx(3550.0)
    assert explanation.net_amount == pytest.approx(-3550.0)
    assert explanation.explained_ratio == pytest.approx(1.0)
    assert explanation.confidence == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0
    assert explanation.details["cutoff"] == "2026-11-01 20:00:00"
    assert explanation.details["count"] == 10
    assert explanation.details["removed_count"] == 10
    assert explanation.details["added_count"] == 0
    assert explanation.details["earliest_late"] == "2026-11-01 20:05:53"
    assert explanation.details["latest_late"].startswith("2026-11-01 21:")
    assert explanation.details["time_column_left"] == "created_at"
    assert explanation.details["time_column_right"] == "created_at"
    assert len(explanation.evidence) == 5
    first = explanation.evidence[0]
    assert first["item_id"] == "removed-1"
    assert first["key"] == "ORD-6L01"
    assert first["kind"] == "removed"
    assert first["time"] == "2026-11-01 20:05:53"
    assert first["delta"] == pytest.approx(-120.0)
    assert "10 行" in explanation.title
    assert "2026-11-01 20:00:00" in explanation.title
    assert "cutoff" in explanation.suggestion


def test_benchmark_case_13_late_added_rows_hit() -> None:
    run = load_benchmark("case-13-late-arrival-added")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["late_arrival"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 7
    assert explanation.explained_amount == pytest.approx(2280.0)
    assert explanation.net_amount == pytest.approx(2280.0)
    assert explanation.details["removed_count"] == 0
    assert explanation.details["added_count"] == 7
    assert explanation.details["cutoff"] == "2026-11-01 18:00:00"
    assert explanation.evidence[0]["kind"] == "added"
    assert explanation.evidence[0]["time"] == "2026-11-01 18:02:54"
    assert outcome.explained_ratio == pytest.approx(1.0)


def test_no_cutoff_returns_empty() -> None:
    item = _removed("removed-1", "ORD-1", "2026-11-01 23:30:00")
    context = make_context([item], settings=_settings(cutoff=None))

    assert late_arrival_rule([item], context) == []


def test_item_at_or_before_cutoff_is_not_claimed() -> None:
    items = [
        _removed("removed-1", "ORD-1", "2026-11-01 19:59:59"),
        _removed("removed-2", "ORD-2", "2026-11-01 20:00:00"),
        _removed("removed-3", "ORD-3", "2026-11-01 20:00:01"),
    ]
    context = make_context(items, settings=_settings(cutoff="2026-11-01 20:00:00"))

    explanations = late_arrival_rule(items, context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["removed-3"]
    assert explanations[0].explained_amount == pytest.approx(100.0)
    assert explanations[0].details["earliest_late"] == "2026-11-01 20:00:01"
    assert explanations[0].details["latest_late"] == "2026-11-01 20:00:01"


def test_timezone_aware_cutoff_is_converted_to_side_timezone() -> None:
    removed_late = _removed("removed-1", "ORD-1", "2026-11-01 20:05:00")
    removed_early = _removed("removed-2", "ORD-2", "2026-11-01 19:55:00")
    added_late = _added("added-1", "ORD-3", "2026-11-01 20:30:00")
    items = [removed_late, removed_early, added_late]
    # 12:00 UTC == 20:00 Asia/Shanghai
    context = make_context(
        items,
        settings=_settings(cutoff="2026-11-01T12:00:00+00:00"),
        left_tz="Asia/Shanghai",
        right_tz="Asia/Shanghai",
    )

    explanations = late_arrival_rule(items, context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["removed-1", "added-1"]
    assert explanations[0].details["removed_count"] == 1
    assert explanations[0].details["added_count"] == 1
    assert explanations[0].details["earliest_late"] == "2026-11-01 20:05:00"
    assert explanations[0].details["latest_late"] == "2026-11-01 20:30:00"

    # naive cutoff 按各侧时区解释
    naive_context = make_context(
        items,
        settings=_settings(cutoff="2026-11-01 20:00:00"),
        left_tz="Asia/Shanghai",
        right_tz="Asia/Shanghai",
    )
    naive_explanations = late_arrival_rule(items, naive_context)
    assert naive_explanations[0].item_ids == ["removed-1", "added-1"]


def test_changed_items_and_missing_time_column_are_ignored() -> None:
    left = _row("ORD-1", "2026-11-01 21:00:00", "100.00")
    right = _row("ORD-1", "2026-11-01 21:00:00", "105.00")
    changed = make_item(
        "changed-1",
        "changed",
        key="ORD-1",
        delta=5.0,
        left=left,
        right=right,
        time_left=left["created_at"],
        time_right=right["created_at"],
    )
    changed_context = make_context([changed], settings=_settings())
    assert late_arrival_rule([changed], changed_context) == []

    removed = _removed("removed-1", "ORD-2", "2026-11-01 21:00:00")
    no_time_context = make_context(
        [removed],
        settings=_settings(),
        left_time=None,
        right_time=None,
    )
    assert late_arrival_rule([removed], no_time_context) == []


def test_invalid_cutoff_is_ignored() -> None:
    item = _removed("removed-1", "ORD-1", "2026-11-01 23:30:00")
    context = make_context([item], settings=_settings(cutoff="not-a-date"))

    assert late_arrival_rule([item], context) == []


def test_late_arrival_rule_is_registered() -> None:
    assert RULE_REGISTRY["late_arrival"] is late_arrival_rule
    assert late_arrival_rule([], make_context([], settings=_settings())) == []
