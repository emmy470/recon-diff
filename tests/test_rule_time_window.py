from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain.rules.time_window import time_window_rule
from recon_diff.models import ExplainSettings


def _row(order_id: str, hour: int, minute: int = 0, *, day: int = 1) -> dict[str, Any]:
    return {
        "order_id": order_id,
        "created_at": f"2026-11-{day:02d} {hour:02d}:{minute:02d}:00",
        "status": "PAID",
        "channel": "APP",
        "currency": "CNY",
        "amount": "100.00",
    }


def _removed(item_id: str, hour: int, minute: int = 0, *, day: int = 1, delta: float = -100.0):
    row = _row(item_id, hour, minute, day=day)
    return make_item(
        item_id,
        "removed",
        key=item_id,
        delta=delta,
        left=row,
        time_left=row["created_at"],
    )


def _changed(item_id: str, hour: int, minute: int = 0, *, delta: float = 5.0):
    row = _row(item_id, hour, minute)
    return make_item(
        item_id,
        "changed",
        key=item_id,
        delta=delta,
        left=row,
        right=dict(row, amount="105.00"),
        time_left=row["created_at"],
        time_right=row["created_at"],
    )


def test_hour_concentration_on_removed_rows() -> None:
    minutes = [10, 18, 27, 36, 45, 54]
    removed = [
        _removed(f"removed-{i + 1}", 23, minutes[i], delta=-100.0 * (i + 1)) for i in range(6)
    ]
    changed = [_changed("changed-1", 9), _changed("changed-2", 20)]
    items = [*removed, *changed]
    context = make_context(
        items,
        filters_left=["created_at < '2026-11-02'"],
        filters_right=["created_at < '2026-11-01 23:00:00'"],
    )

    explanations = time_window_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.rule == "time_window"
    assert explanation.item_ids == [f"removed-{i + 1}" for i in range(6)]
    assert explanation.item_count == 6
    assert explanation.explained_amount == pytest.approx(2100.0)
    assert explanation.net_amount == pytest.approx(-2100.0)
    assert explanation.explained_ratio == pytest.approx(2100.0 / 2110.0)
    assert explanation.confidence == pytest.approx(explanation.explained_ratio)
    assert explanation.details["criterion"] == "hour"
    assert explanation.details["hour"] == 23
    assert explanation.details["count"] == 6
    assert explanation.details["diff_count"] == 8
    assert explanation.details["share"] == pytest.approx(0.75)
    assert explanation.details["filters_right"] == ["created_at < '2026-11-01 23:00:00'"]
    assert len(explanation.evidence) == 5
    assert explanation.evidence[0]["item_id"] == "removed-1"
    assert explanation.evidence[0]["time"] == "2026-11-01 23:10:00"
    assert explanation.evidence[0]["hour"] == 23
    assert "23 时段" in explanation.title
    assert "75.0%" in explanation.title
    assert "23:00-23:59" in explanation.suggestion


def test_midnight_boundary_cluster_when_hour_share_below_threshold() -> None:
    before = [_removed(f"before-{i + 1}", 23, 55) for i in range(4)]
    after = [_removed(f"after-{i + 1}", 0, 5, day=2) for i in range(4)]
    items = [*before, *after]
    context = make_context(items)

    explanations = time_window_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.details["criterion"] == "boundary"
    assert explanation.details["boundary_minutes"] == 15
    assert explanation.details["count"] == 8
    assert explanation.details["share"] == pytest.approx(1.0)
    assert explanation.item_count == 8
    assert "日切边界" in explanation.title
    assert "15 分钟" in explanation.title

    no_boundary = make_context(items, settings=ExplainSettings(boundary_minutes=0))
    assert time_window_rule(items, no_boundary) == []


def test_small_sample_cluster_is_ignored_below_min_items() -> None:
    changed = [
        _changed("changed-1", 8),
        _changed("changed-2", 8),
        _changed("changed-3", 15),
    ]
    context = make_context(changed)
    assert time_window_rule(changed, context) == []

    three_removed = [_removed(f"removed-{i + 1}", 8) for i in range(3)]
    context_three = make_context(three_removed)
    explanations = time_window_rule(three_removed, context_three)
    assert len(explanations) == 1
    assert explanations[0].details["criterion"] == "hour"
    assert explanations[0].details["hour"] == 8
    assert explanations[0].item_count == 3


def test_min_share_boundary_is_inclusive() -> None:
    removed = [_removed(f"removed-{i + 1}", 23, 5 + i) for i in range(6)]
    changed = [_changed(f"changed-{i + 1}", 9 + i) for i in range(4)]
    items = [*removed, *changed]
    context = make_context(items)
    explanations = time_window_rule(items, context)
    assert len(explanations) == 1
    assert explanations[0].details["share"] == pytest.approx(0.6)
    assert explanations[0].item_count == 6

    fewer = [*removed[:5], *changed, _changed("changed-5", 16)]
    context_fewer = make_context(fewer, settings=ExplainSettings(min_share=0.6))
    assert time_window_rule(fewer, context_fewer) == []
    relaxed = make_context(fewer, settings=ExplainSettings(min_share=0.5))
    explanations_relaxed = time_window_rule(fewer, relaxed)
    assert len(explanations_relaxed) == 1
    assert explanations_relaxed[0].item_count == 5


def test_systematic_time_column_offset_on_changed_rows() -> None:
    left_row = _row("C1", 10)
    right_row = dict(left_row, created_at="2026-11-01 18:00:00")
    shifted = [
        make_item(
            f"changed-{i + 1}",
            "changed",
            key=f"C{i}",
            delta=10.0,
            left=dict(left_row, order_id=f"C{i}"),
            right=dict(right_row, order_id=f"C{i}"),
            time_left="2026-11-01 10:00:00",
            time_right="2026-11-01 18:00:00",
        )
        for i in range(3)
    ]
    unchanged = make_item(
        "changed-4",
        "changed",
        key="C9",
        delta=20.0,
        left=dict(left_row, order_id="C9"),
        right=dict(left_row, order_id="C9"),
        time_left="2026-11-01 12:00:00",
        time_right="2026-11-01 12:00:00",
    )
    items = [*shifted, unchanged]
    context = make_context(items)

    explanations = time_window_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.item_ids == ["changed-1", "changed-2", "changed-3"]
    assert explanation.item_count == 3
    assert explanation.explained_amount == pytest.approx(30.0)
    assert explanation.details["criterion"] == "offset"
    assert explanation.details["offset_seconds"] == 8 * 3600
    assert explanation.details["share"] == pytest.approx(0.75)
    assert "+8 小时" in explanation.title
    assert explanation.evidence[0]["offset_seconds"] == 28800
    assert "偏移" in explanation.suggestion


def test_zero_offset_or_single_offset_does_not_fire() -> None:
    same = [_changed(f"changed-{i + 1}", 10 + i) for i in range(3)]
    assert time_window_rule(same, make_context(same)) == []

    one_shifted = [
        make_item(
            "changed-1",
            "changed",
            key="C1",
            delta=10.0,
            left=_row("C1", 10),
            right=dict(_row("C1", 10), created_at="2026-11-01 11:00:00"),
            time_left="2026-11-01 10:00:00",
            time_right="2026-11-01 11:00:00",
        ),
        make_item(
            "changed-2",
            "changed",
            key="C2",
            delta=10.0,
            left=_row("C2", 10),
            right=_row("C2", 10),
            time_left="2026-11-01 10:00:00",
            time_right="2026-11-01 10:00:00",
        ),
    ]
    assert time_window_rule(one_shifted, make_context(one_shifted)) == []


def test_timezone_aware_timestamp_is_converted_before_hour_clustering() -> None:
    utc_rows = [
        {
            **_row(f"L{i}", 15, 30),
            "created_at": "2026-11-01T15:30:00+00:00",
        }
        for i in range(3)
    ]
    items = [
        make_item(
            f"removed-{i + 1}",
            "removed",
            key=f"L{i}",
            delta=-100.0,
            left=utc_rows[i],
            time_left=utc_rows[i]["created_at"],
        )
        for i in range(3)
    ]
    context = make_context(items, left_rows=utc_rows, right_rows=[])
    explanations = time_window_rule(items, context)
    assert len(explanations) == 1
    assert explanations[0].details["criterion"] == "hour"
    assert explanations[0].details["hour"] == 23


def test_added_rows_hour_cluster_prefers_hour_over_boundary() -> None:
    added_rows = [
        {
            **_row(f"R{i}", 0, 2 + i * 2, day=2),
        }
        for i in range(4)
    ]
    added = [
        make_item(
            f"added-{i + 1}",
            "added",
            key=f"R{i}",
            delta=100.0,
            right=added_rows[i],
            time_right=added_rows[i]["created_at"],
        )
        for i in range(4)
    ]
    changed = _changed("changed-1", 12, delta=50.0)
    items = [*added, changed]
    context = make_context(items)

    explanations = time_window_rule(items, context)

    assert len(explanations) == 1
    explanation = explanations[0]
    assert explanation.details["criterion"] == "hour"
    assert explanation.details["hour"] == 0
    assert explanation.item_ids == ["added-1", "added-2", "added-3", "added-4"]
    assert explanation.explained_amount == pytest.approx(400.0)


def test_no_time_column_returns_empty() -> None:
    items = [
        make_item(
            f"changed-{i + 1}",
            "changed",
            key=f"C{i}",
            delta=10.0,
            left=_row(f"C{i}", 23),
            right=_row(f"C{i}", 23),
        )
        for i in range(4)
    ]
    context = make_context(
        items,
        left_time=None,
        right_time=None,
        left_tz=None,
        right_tz=None,
    )
    assert time_window_rule(items, context) == []
    assert time_window_rule([], context) == []


@pytest.mark.parametrize(
    ("case_id", "hour", "count", "amount"),
    [
        ("case-02-time-window-eod", 23, 6, 2100.0),
        ("case-12-time-window-midnight", 0, 8, 2020.0),
        ("case-17-mixed-time-currency", 23, 6, 2400.0),
    ],
)
def test_time_window_hits_time_benchmarks(
    case_id: str, hour: int, count: int, amount: float
) -> None:
    run = load_benchmark(case_id)
    explanations = time_window_rule(run.result.diff_items(), run.context)

    assert len(explanations) == 1
    top = explanations[0]
    assert top.rule == "time_window"
    assert top.details["criterion"] == "hour"
    assert top.details["hour"] == hour
    assert top.item_count == count
    assert top.explained_amount == pytest.approx(amount)
    assert top.net_amount == pytest.approx(-amount)


@pytest.mark.parametrize(
    "case_id",
    [
        "case-01-refund-filter",
        "case-04-currency-usd",
        "case-09-rounding-small",
        "case-13-late-arrival-added",
        "case-15-random-unexplained",
        "case-18-multi-value-currency",
    ],
)
def test_time_window_does_not_fire_on_non_time_cases(case_id: str) -> None:
    run = load_benchmark(case_id)
    assert time_window_rule(run.result.diff_items(), run.context) == []
