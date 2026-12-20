from __future__ import annotations

from typing import Any

import pytest

from explain_support import load_benchmark, make_context, make_item
from recon_diff.explain import RULE_REGISTRY, explain_diff
from recon_diff.explain.rules.currency import currency_rule
from recon_diff.models import ColumnChange, ExplainSettings


def _row(
    order_id: str,
    *,
    currency: str = "CNY",
    amount: str = "710.00",
    fee: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "order_id": order_id,
        "created_at": "2026-11-01 10:00:00",
        "status": "PAID",
        "channel": "APP",
        "currency": currency,
        "amount": amount,
    }
    if fee is not None:
        row["fee"] = fee
    return row


def _change(
    column: str,
    left: Any,
    right: Any,
    delta: float | None,
    *,
    numeric: bool = True,
) -> ColumnChange:
    return ColumnChange(
        column=column,
        left_column=column,
        right_column=column,
        left=left,
        right=right,
        delta=delta,
        numeric=numeric,
    )


def _changed(
    item_id: str,
    left: dict[str, Any],
    right: dict[str, Any],
    changes: list[ColumnChange],
):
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
    payload: dict[str, Any] = {
        "rules": ["currency"],
        "base_currency": "CNY",
        "exchange_rates": {"USD": 7.1},
    }
    payload.update(overrides)
    return ExplainSettings(**payload)


def test_benchmark_case_04_currency_usd_hits() -> None:
    run = load_benchmark("case-04-currency-usd")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["currency"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 3
    assert explanation.explained_amount == pytest.approx(2135.0)
    assert explanation.net_amount == pytest.approx(-2135.0)
    assert explanation.explained_ratio == pytest.approx(1.0)
    assert explanation.confidence == pytest.approx(1.0)
    assert outcome.residual_amount == 0.0
    assert explanation.details["left_currency"] == "CNY"
    assert explanation.details["right_currency"] == "USD"
    assert explanation.details["base_currency"] == "CNY"
    assert explanation.details["rate_left"] == pytest.approx(1.0)
    assert explanation.details["rate_right"] == pytest.approx(7.1)
    assert explanation.details["conversion_ratio"] == pytest.approx(7.1)
    assert explanation.details["count"] == 3
    assert explanation.details["changed_count"] == 3
    assert explanation.details["value_pairs"] == [{"left": "amount", "right": "amount"}]
    assert len(explanation.evidence) == 3
    first = explanation.evidence[0]
    assert first["item_id"] == "changed-1"
    assert first["left_currency"] == "CNY"
    assert first["right_currency"] == "USD"
    assert first["changes"][0]["column"] == "amount"
    assert first["changes"][0]["left"] == "710.00"
    assert first["changes"][0]["right"] == "100.00"
    assert first["changes"][0]["left_base"] == pytest.approx(710.0)
    assert first["changes"][0]["right_base"] == pytest.approx(710.0)
    assert first["changes"][0]["delta_base"] == pytest.approx(0.0)
    assert "CNY" in explanation.title and "USD" in explanation.title
    assert "7.1" in explanation.title
    assert "7.1" in explanation.suggestion


def test_benchmark_case_10_groups_each_currency_pair() -> None:
    run = load_benchmark("case-10-currency-multi")
    items = run.result.diff_items()

    explanations = currency_rule(items, run.context)

    assert len(explanations) == 2
    eur, usd = explanations
    assert eur.details["right_currency"] == "EUR"
    assert eur.item_count == 2
    assert eur.explained_amount == pytest.approx(1020.0)
    assert eur.details["conversion_ratio"] == pytest.approx(7.8)
    assert usd.details["right_currency"] == "USD"
    assert usd.item_count == 2
    assert usd.explained_amount == pytest.approx(488.0)
    assert usd.details["conversion_ratio"] == pytest.approx(7.1)
    assert eur.explained_amount > usd.explained_amount
    assert all(item.rule == "currency" for item in explanations)


def test_benchmark_case_18_multi_value_currency_requires_all_columns() -> None:
    run = load_benchmark("case-18-multi-value-currency")

    outcome = explain_diff(run.result, run.context)

    assert [item.rule for item in outcome.explanations] == ["currency"]
    explanation = outcome.explanations[0]
    assert explanation.item_count == 4
    assert explanation.explained_amount == pytest.approx(2318.0)
    assert explanation.explained_ratio == pytest.approx(1.0)
    assert explanation.details["value_pairs"] == [
        {"left": "amount", "right": "amount"},
        {"left": "fee", "right": "fee"},
    ]
    for evidence in explanation.evidence:
        columns = [change["column"] for change in evidence["changes"]]
        assert columns == ["amount", "fee"]
        assert all(change["delta_base"] == pytest.approx(0.0) for change in evidence["changes"])


def test_benchmark_case_17_currency_claims_only_changed_rows() -> None:
    run = load_benchmark("case-17-mixed-time-currency")

    outcome = explain_diff(run.result, run.context)

    currency = [item for item in outcome.explanations if item.rule == "currency"]
    assert len(currency) == 1
    assert currency[0].item_count == 2
    assert currency[0].explained_amount == pytest.approx(1830.0)
    assert currency[0].item_ids == ["changed-1", "changed-2"]


def test_same_currency_is_not_claimed() -> None:
    left = _row("ORD-1", currency="CNY", amount="100.00")
    right = _row("ORD-1", currency="CNY", amount="110.00")
    item = _changed("changed-1", left, right, [_change("amount", "100.00", "110.00", 10.0)])
    context = make_context([item], settings=_settings())

    assert currency_rule([item], context) == []


def test_converted_amounts_still_mismatched_not_claimed() -> None:
    left = _row("ORD-1", currency="CNY", amount="710.00")
    right = _row("ORD-1", currency="USD", amount="120.00")
    item = _changed("changed-1", left, right, [_change("amount", "710.00", "120.00", -710.0)])
    context = make_context([item], settings=_settings())

    assert currency_rule([item], context) == []


def test_unknown_currency_or_missing_rate_not_claimed() -> None:
    left = _row("ORD-1", currency="CNY", amount="710.00")
    right = _row("ORD-1", currency="JPY", amount="100.00")
    item = _changed("changed-1", left, right, [_change("amount", "710.00", "100.00", -610.0)])
    context = make_context([item], settings=_settings())
    assert currency_rule([item], context) == []

    # 未配置任何汇率与基准币种时无法折算
    no_rate_context = make_context([item], settings=ExplainSettings(rules=["currency"]))
    assert currency_rule([item], no_rate_context) == []

    # 未声明币种列时直接跳过
    no_column_context = make_context(
        [item], settings=_settings(), left_currency=None, right_currency=None
    )
    assert currency_rule([item], no_column_context) == []


def test_partial_rows_and_non_numeric_changes_are_not_claimed() -> None:
    good_left = _row("ORD-1", currency="CNY", amount="710.00")
    good_right = _row("ORD-1", currency="USD", amount="100.00")
    good = _changed(
        "changed-1", good_left, good_right, [_change("amount", "710.00", "100.00", -610.0)]
    )
    non_numeric_left = _row("ORD-2", currency="CNY", amount="710.00")
    non_numeric_left["memo"] = "待核"
    non_numeric_right = _row("ORD-2", currency="USD", amount="100.00")
    non_numeric_right["memo"] = "已核"
    non_numeric = _changed(
        "changed-2",
        non_numeric_left,
        non_numeric_right,
        [
            _change("amount", "710.00", "100.00", -610.0),
            _change("memo", "待核", "已核", None, numeric=False),
        ],
    )
    wrong_left = _row("ORD-3", currency="CNY", amount="700.00")
    wrong_right = _row("ORD-3", currency="USD", amount="100.00")
    wrong = _changed(
        "changed-3", wrong_left, wrong_right, [_change("amount", "700.00", "100.00", -600.0)]
    )
    context = make_context([good, non_numeric, wrong], settings=_settings())

    explanations = currency_rule([good, non_numeric, wrong], context)

    assert len(explanations) == 1
    assert explanations[0].item_ids == ["changed-1"]
    assert explanations[0].item_count == 1
    assert explanations[0].explained_amount == pytest.approx(610.0)
    assert explanations[0].details["changed_count"] == 3
    assert explanations[0].explained_ratio == pytest.approx(610.0 / (610.0 + 610.0 + 600.0))


def test_lowercase_and_whitespace_currency_codes_are_normalized() -> None:
    left = _row("ORD-1", currency=" cny ", amount="710.00")
    right = _row("ORD-1", currency="usd", amount="100.00")
    item = _changed("changed-1", left, right, [_change("amount", "710.00", "100.00", -610.0)])
    context = make_context([item], settings=_settings(exchange_rates={"usd": 7.1}))

    explanations = currency_rule([item], context)

    assert len(explanations) == 1
    assert explanations[0].details["left_currency"] == "CNY"
    assert explanations[0].details["right_currency"] == "USD"


def test_currency_rule_is_registered() -> None:
    assert RULE_REGISTRY["currency"] is currency_rule
