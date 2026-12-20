from __future__ import annotations

import json
from typing import Any

from recon_diff.models import (
    DEFAULT_RULES,
    AttributionResult,
    ColumnChange,
    DiffResult,
    ExplainContext,
    ExplainSettings,
    Explanation,
    RowChange,
    RowRef,
    SideProfile,
    ValuePair,
)


def _json_round_trip(payload: dict[str, Any]) -> dict[str, Any]:
    loaded = json.loads(json.dumps(payload, ensure_ascii=False))
    assert isinstance(loaded, dict)
    return loaded


def _sample_result() -> DiffResult:
    return DiffResult(
        left_name="BI 导出",
        right_name="数仓 ADS",
        left_file="left.csv",
        right_file="right.csv",
        key_columns=["order_id"],
        value_pairs=[ValuePair("amount", "pay_amount")],
        total_rows_left=3,
        total_rows_right=2,
        matched_rows=1,
        unchanged_rows=0,
        added=[
            RowRef(
                item_id="added-1",
                key="A003",
                row_index=1,
                data={"order_id": "A003", "pay_amount": "8.80"},
                amount=8.8,
                delta=8.8,
                time="2026-11-01 23:00:00",
            )
        ],
        removed=[
            RowRef(
                item_id="removed-1",
                key="A002",
                row_index=1,
                data={"order_id": "A002", "amount": "5.50"},
                amount=None,
                delta=-5.5,
                time=None,
            )
        ],
        changed=[
            RowChange(
                item_id="changed-1",
                key="A001",
                left_index=0,
                right_index=0,
                left={"order_id": "A001", "amount": "10.00", "note": "x"},
                right={"order_id": "A001", "pay_amount": "12.50", "note": "y"},
                changes=[
                    ColumnChange(
                        column="amount",
                        left_column="amount",
                        right_column="pay_amount",
                        left="10.00",
                        right="12.50",
                        delta=2.5,
                        numeric=True,
                    ),
                    ColumnChange(
                        column="note",
                        left_column="note",
                        right_column="note",
                        left="x",
                        right="y",
                        delta=None,
                        numeric=False,
                    ),
                ],
                amount_delta=2.5,
                time_left="2026-11-01 10:00:00",
                time_right="2026-11-01 10:00:01",
            )
        ],
        total_amount_left=15.5,
        total_amount_right=21.3,
        total_amount_delta=2.5,
        total_abs_delta=16.8,
        unmatched_key_rate=0.6666666666666666,
        key_mode="exact",
        left_profile=SideProfile(
            row_count=2,
            value_counts={"status": {"PAID": 2}, "channel": {"APP": 1, "WEB": 1}},
            hour_counts={"10": 1, "23": 1},
        ),
        right_profile=SideProfile(
            row_count=2,
            value_counts={"status": {"PAID": 2}},
            hour_counts={"10": 1},
        ),
    )


def test_diff_result_json_round_trip() -> None:
    result = _sample_result()

    payload = _json_round_trip(result.to_dict())
    restored = DiffResult.from_dict(payload)

    assert restored == result
    assert restored.diff_count == 3
    assert restored.has_differences is True
    assert restored.added[0].amount == 8.8
    assert restored.removed[0].amount is None
    assert restored.changed[0].changes[1].delta is None
    assert restored.changed[0].changes[0].delta == 2.5
    assert restored.left_profile.hour_counts == {"10": 1, "23": 1}
    assert restored.right_profile.value_counts == {"status": {"PAID": 2}}
    assert payload["value_pairs"] == [{"left": "amount", "right": "pay_amount"}]


def test_diff_items_exposes_unified_view_in_stable_order() -> None:
    result = _sample_result()

    items = result.diff_items()

    assert [item.kind for item in items] == ["added", "removed", "changed"]
    assert [item.item_id for item in items] == ["added-1", "removed-1", "changed-1"]

    added, removed, changed = items
    assert added.left is None
    assert added.right_index == 1
    assert added.left_index is None
    assert added.right == {"order_id": "A003", "pay_amount": "8.80"}
    assert added.delta == 8.8
    assert added.abs_delta == 8.8
    assert added.time_left is None
    assert added.time_right == "2026-11-01 23:00:00"
    assert added.changes == ()

    assert removed.left == {"order_id": "A002", "amount": "5.50"}
    assert removed.right is None
    assert removed.left_index == 1
    assert removed.right_index is None
    assert removed.delta == -5.5
    assert removed.abs_delta == 5.5
    assert removed.time_left is None
    assert removed.time_right is None

    assert changed.left_index == 0
    assert changed.right_index == 0
    assert changed.delta == 2.5
    assert changed.abs_delta == 2.5
    assert changed.time_left == "2026-11-01 10:00:00"
    assert changed.time_right == "2026-11-01 10:00:01"
    assert len(changed.changes) == 2
    assert changed.changes[0].numeric is True
    assert changed.changes[1].numeric is False


def test_empty_diff_result_and_minimal_from_dict() -> None:
    result = DiffResult.from_dict({})

    assert result.left_name == "left"
    assert result.right_name == "right"
    assert result.left_file == ""
    assert result.right_file == ""
    assert result.key_columns == []
    assert result.value_pairs == []
    assert result.added == []
    assert result.removed == []
    assert result.changed == []
    assert result.diff_count == 0
    assert result.has_differences is False
    assert result.diff_items() == []
    assert result.left_profile == SideProfile()
    assert result.right_profile == SideProfile()
    assert result.key_mode == "exact"

    payload = _json_round_trip(result.to_dict())
    assert DiffResult.from_dict(payload) == result


def test_value_pair_round_trip() -> None:
    pair = ValuePair("amount", "pay_amount")
    assert ValuePair.from_dict(pair.to_dict()) == pair


def test_side_profile_round_trip_and_defaults() -> None:
    assert SideProfile.from_dict(None) == SideProfile()
    assert SideProfile.from_dict({}) == SideProfile()

    profile = SideProfile(
        row_count=3,
        value_counts={"status": {"PAID": 2, "REFUNDED": 1}},
        hour_counts={"23": 2, "0": 1},
    )
    restored = SideProfile.from_dict(_json_round_trip(profile.to_dict()))
    assert restored == profile

    partial = SideProfile.from_dict({"value_counts": {"status": {"PAID": 1}}})
    assert partial.row_count == 0
    assert partial.hour_counts == {}
    assert partial.value_counts == {"status": {"PAID": 1}}


def test_explain_settings_round_trip_and_defaults() -> None:
    assert ExplainSettings.from_dict(None) == ExplainSettings()
    assert ExplainSettings().rules == list(DEFAULT_RULES)

    settings = ExplainSettings(
        rules=["grain", "rounding"],
        top_k=3,
        cutoff="2026-11-01 23:59:00",
        exchange_rates={"USD": 7.1},
        base_currency="CNY",
        min_share=0.75,
        rounding_cap=0.5,
        boundary_minutes=5,
    )
    restored = ExplainSettings.from_dict(_json_round_trip(settings.to_dict()))
    assert restored == settings

    without_cap = ExplainSettings.from_dict({"rounding_cap": None})
    assert without_cap.rounding_cap is None
    assert without_cap.top_k == 10
    assert without_cap.exchange_rates == {}


def test_explain_context_round_trip() -> None:
    context = ExplainContext(
        left_name="BI",
        right_name="ADS",
        key_columns=["order_id"],
        value_pairs=[ValuePair("amount", "pay_amount"), ValuePair("fee", "pay_fee")],
        time_column_left="created_at",
        time_column_right="pay_time",
        timezone_left="Asia/Shanghai",
        timezone_right="UTC",
        currency_column_left="currency",
        currency_column_right="curr",
        filters_left=["status != 'CANCELLED'"],
        filters_right=["status in ('PAID','SHIPPED')"],
        abs_tolerance=0.05,
        rel_tolerance=0.001,
        decimal_places=None,
        settings=ExplainSettings(rules=["grain"], top_k=4, base_currency="CNY"),
        left_profile=SideProfile(row_count=2, hour_counts={"23": 2}),
        right_profile=SideProfile(row_count=1, value_counts={"status": {"PAID": 1}}),
        left_columns=["order_id", "amount", "fee"],
        right_columns=["order_id", "pay_amount", "pay_fee"],
    )

    payload = _json_round_trip(context.to_dict())
    restored = ExplainContext.from_dict(
        payload,
        left_profile=context.left_profile,
        right_profile=context.right_profile,
    )

    assert restored == context
    assert restored.primary_left_value == "amount"
    assert restored.primary_right_value == "pay_amount"
    assert restored.decimal_places is None
    assert restored.settings.top_k == 4
    assert restored.left_profile == context.left_profile
    assert restored.right_profile == context.right_profile


def test_explain_context_from_dict_defaults() -> None:
    context = ExplainContext.from_dict(
        {"value_pairs": []},
        left_profile=SideProfile(),
        right_profile=SideProfile(),
    )

    assert context.left_name == "left"
    assert context.right_name == "right"
    assert context.key_columns == []
    assert context.value_pairs == []
    assert context.filters_left == []
    assert context.filters_right == []
    assert context.left_columns == []
    assert context.right_columns == []
    assert context.abs_tolerance == 0.01
    assert context.rel_tolerance == 0.0
    assert context.decimal_places is None
    assert context.settings == ExplainSettings()
    assert context.primary_left_value is None
    assert context.primary_right_value is None


def test_explanation_and_attribution_result_round_trip() -> None:
    explanation = Explanation(
        rule="filter_membership",
        title="退款行过滤差异",
        explained_amount=12880.0,
        net_amount=-12880.0,
        explained_ratio=1.0,
        confidence=0.95,
        item_count=37,
        item_ids=["removed-1", "removed-2"],
        evidence=[{"status": "REFUNDED", "count": 37}],
        suggestion="核对两侧 status 过滤条件是否一致",
        details={"status_value": "REFUNDED"},
    )
    result = AttributionResult(
        explanations=[explanation],
        total_abs_delta=12880.0,
        total_amount_delta=-12880.0,
        explained_amount=12880.0,
        explained_net_amount=-12880.0,
        explained_ratio=1.0,
        residual_amount=0.0,
        residual_net_amount=0.0,
        residual_ratio=0.0,
        residual_item_ids=[],
        rule_notes=[{"rule": "grain", "note": "无候选"}],
    )

    restored = AttributionResult.from_dict(_json_round_trip(result.to_dict()))
    assert restored == result
    assert restored.explanations[0].item_ids == ["removed-1", "removed-2"]
    assert restored.explanations[0].details == {"status_value": "REFUNDED"}
    assert restored.rule_notes == [{"rule": "grain", "note": "无候选"}]


def test_explanation_and_attribution_defaults() -> None:
    explanation = Explanation.from_dict({"rule": "grain", "title": "粒度不一致"})
    assert explanation.explained_amount == 0.0
    assert explanation.net_amount == 0.0
    assert explanation.explained_ratio == 0.0
    assert explanation.confidence == 0.0
    assert explanation.item_count == 0
    assert explanation.item_ids == []
    assert explanation.evidence == []
    assert explanation.suggestion == ""
    assert explanation.details == {}

    empty = AttributionResult.from_dict({})
    assert empty.explanations == []
    assert empty.total_abs_delta == 0.0
    assert empty.total_amount_delta == 0.0
    assert empty.explained_amount == 0.0
    assert empty.explained_net_amount == 0.0
    assert empty.explained_ratio == 0.0
    assert empty.residual_amount == 0.0
    assert empty.residual_net_amount == 0.0
    assert empty.residual_ratio == 0.0
    assert empty.residual_item_ids == []
    assert empty.rule_notes == []
    assert AttributionResult.from_dict(_json_round_trip(empty.to_dict())) == empty
