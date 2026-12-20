from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import RULE_REGISTRY, explain_diff
from recon_diff.explain.rules.rounding import resolve_rounding_cap, rounding_rule
from recon_diff.models import ColumnChange, ExplainSettings


def _row(order_id: str, amount: str, fee: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "order_id": order_id,
        "created_at": "2026-11-01 10:00:00",
        "status": "PAID",
        "channel": "APP",
        "currency": "CNY",
        "amount": amount,
    }
    if fee is not None:
        row["fee"] = fee
    return row


def _change(column: str, left: Any, right: Any, delta: float | None, *, numeric: bool = True):
    return ColumnChange(
        column=column,
        left_column=column,
        right_column=column,
        left=left,
        right=right,
        delta=delta,
        numeric=numeric,
    )


def _changed(item_id: str, changes: list[ColumnChange], *, fee: bool = False):
    left = _row("ORD-" + item_id, "255.05", "10.00" if fee else None)
    right = _row("ORD-" + item_id, "255.06", "10.01" if fee else None)
    return make_item(
        item_id,
        "changed",
        key=left["order_id"],
        delta=changes[0].delta or 0.0,
        left=left,
        right=right,
        time_left=left["created_at"],
        time_right=right["created_at"],
        changes=changes,
    )


def _settings(**overrides: Any) -> ExplainSettings:
    payload: dict[str, Any] = {"rules": ["rounding"]}
    payload.update(overrides)
    return ExplainSettings(**payload)


def test_benchmark_case_03_rounding_hits() -> None:
    run = load_benchmark("case-03-rounding")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["rounding"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 18
    assert explanation.explained_amount == pytest.approx(0.26)
    assert explanation.net_amount == pytest.approx(0.08)
    assert explanation.explained_ratio == pytest.approx(1.0)
    assert explanation.confidence == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0
    assert explanation.details["rounding_cap"] == pytest.approx(0.5)
    assert explanation.details["cap_from_config"] is False
    assert explanation.details["abs_tolerance"] == pytest.approx(0.0)
    assert explanation.details["count"] == 18
    assert explanation.details["changed_count"] == 18
    assert explanation.details["max_abs_delta"] == pytest.approx(0.05)
    assert explanation.details["total_abs_delta"] == pytest.approx(0.26)
    assert len(explanation.evidence) == 5
    first = explanation.evidence[0]
    assert first["item_id"] == "changed-1"
    assert first["changes"][0]["column"] == "amount"
    assert first["changes"][0]["left"] == "255.05"
    assert first["changes"][0]["right"] == "255.06"
    assert first["changes"][0]["delta"] == pytest.approx(0.01)
    assert "18 行" in explanation.title
    assert "0.5" in explanation.title
    assert "舍入" in explanation.suggestion


def test_benchmark_case_09_rounding_small_hits() -> None:
    run = load_benchmark("case-09-rounding-small")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["rounding"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 25
    assert explanation.explained_amount == pytest.approx(0.3)
    assert explanation.net_amount == pytest.approx(-0.02)
    assert explanation.details["max_abs_delta"] == pytest.approx(0.02)
    assert explanation.explained_ratio == pytest.approx(1.0)


def test_benchmark_case_16_coexists_with_filter_membership() -> None:
    run = load_benchmark("case-16-mixed-filter-rounding")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["filter_membership", "rounding"]
    rounding = outcome.explanations[1]
    assert rounding.item_count == 8
    assert rounding.explained_amount == pytest.approx(0.08)
    assert rounding.details["changed_count"] == 8
    assert all(item_id.startswith("changed-") for item_id in rounding.item_ids)
    assert outcome.explained_ratio == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0


def test_delta_above_cap_is_not_claimed() -> None:
    within = _changed("changed-1", [_change("amount", "255.05", "255.55", 0.5)])
    within_context = make_context([within], settings=_settings())
    assert len(rounding_rule([within], within_context)) == 1

    above = _changed("changed-2", [_change("amount", "255.05", "255.56", 0.51)])
    above_context = make_context([above], settings=_settings())
    assert rounding_rule([above], above_context) == []

    # 负差额按绝对值判断
    negative = _changed("changed-3", [_change("amount", "255.55", "255.05", -0.5)])
    negative_context = make_context([negative], settings=_settings())
    assert len(rounding_rule([negative], negative_context)) == 1


def test_custom_rounding_cap_is_respected() -> None:
    items = [
        _changed("changed-1", [_change("amount", "255.05", "255.06", 0.01)]),
        _changed("changed-2", [_change("amount", "255.05", "255.07", 0.02)]),
        _changed("changed-3", [_change("amount", "255.05", "255.08", 0.03)]),
    ]
    context = make_context(items, settings=_settings(rounding_cap=0.02))

    explanations = rounding_rule(items, context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["changed-1", "changed-2"]
    assert explanations[0].details["rounding_cap"] == pytest.approx(0.02)
    assert explanations[0].details["cap_from_config"] is True
    assert explanations[0].details["count"] == 2
    assert explanations[0].details["changed_count"] == 3
    assert explanations[0].details["max_abs_delta"] == pytest.approx(0.02)
    assert explanations[0].details["total_abs_delta"] == pytest.approx(0.03)


def test_any_value_column_above_cap_skips_the_row() -> None:
    both_small = _changed(
        "changed-1",
        [
            _change("amount", "255.05", "255.06", 0.01),
            _change("fee", "10.00", "10.01", 0.01),
        ],
        fee=True,
    )
    fee_too_large = _changed(
        "changed-2",
        [
            _change("amount", "255.05", "255.06", 0.01),
            _change("fee", "10.00", "10.60", 0.6),
        ],
        fee=True,
    )
    context = make_context([both_small, fee_too_large], settings=_settings())

    explanations = rounding_rule([both_small, fee_too_large], context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["changed-1"]
    assert explanations[0].details["changed_count"] == 2
    assert len(explanations[0].evidence[0]["changes"]) == 2


def test_non_numeric_change_is_not_claimed() -> None:
    item = _changed(
        "changed-1",
        [
            _change("amount", "255.05", "255.06", 0.01),
            _change("memo", "A", "B", None, numeric=False),
        ],
    )
    context = make_context([item], settings=_settings())

    assert rounding_rule([item], context) == []


def test_cap_scales_with_abs_tolerance() -> None:
    default_context = make_context([], settings=_settings())
    default_context.abs_tolerance = 0.01
    assert resolve_rounding_cap(default_context) == pytest.approx(0.5)

    tiny_tolerance = make_context([], settings=_settings())
    tiny_tolerance.abs_tolerance = 0.001
    assert resolve_rounding_cap(tiny_tolerance) == pytest.approx(0.5)

    loose_tolerance = make_context([], settings=_settings())
    loose_tolerance.abs_tolerance = 0.05
    assert resolve_rounding_cap(loose_tolerance) == pytest.approx(1.0)

    explicit = make_context([], settings=_settings(rounding_cap=0.2))
    explicit.abs_tolerance = 0.05
    assert resolve_rounding_cap(explicit) == pytest.approx(0.2)

    item = _changed("changed-1", [_change("amount", "255.05", "255.85", 0.8)])
    strict_context = make_context([item], settings=_settings())
    strict_context.abs_tolerance = 0.01
    assert rounding_rule([item], strict_context) == []
    loose_context = make_context([item], settings=_settings())
    loose_context.abs_tolerance = 0.05
    assert len(rounding_rule([item], loose_context)) == 1


def test_rounding_rule_is_registered() -> None:
    assert RULE_REGISTRY["rounding"] is rounding_rule
    assert rounding_rule([], make_context([], settings=_settings())) == []
