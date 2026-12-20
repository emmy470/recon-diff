from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from recon_diff.compare import (
    MAX_PROFILE_CATEGORIES,
    CompareRun,
    ToleranceSpec,
    diff_tables,
    resolve_value_pairs,
    run_compare,
)
from recon_diff.config import CompareOptions, ReconConfig, load_config, resolve_compare_options
from recon_diff.errors import ConfigError, InputError
from recon_diff.io.readers import LoadedTable
from recon_diff.models import ValuePair

BENCH_DIR = Path(__file__).resolve().parents[1] / "examples" / "benchmarks"


def _table(
    columns: list[str],
    rows: list[dict[str, Any]],
    *,
    path: str = "t.csv",
) -> LoadedTable:
    if rows:
        frame = pd.DataFrame(rows, columns=columns).fillna("")
    else:
        frame = pd.DataFrame({column: pd.Series([], dtype=str) for column in columns})
    frame = frame.astype(str).reset_index(drop=True)
    return LoadedTable(frame=frame, columns=list(columns), path=path, format="csv")


def _options(payload: dict[str, Any] | None = None, **kwargs: Any) -> CompareOptions:
    data: dict[str, Any] = {"version": 1, "key": {"columns": ["order_id"]}}
    if payload:
        data.update(payload)
    config = ReconConfig.model_validate(data)
    kwargs.setdefault("left", Path("left.csv"))
    kwargs.setdefault("right", Path("right.csv"))
    return resolve_compare_options(config, **kwargs)


def _basic_options(**comparison: Any) -> CompareOptions:
    payload: dict[str, Any] = {
        "left": {"value_columns": ["amount"]},
        "right": {"value_columns": ["amount"]},
    }
    if comparison:
        payload["comparison"] = comparison
    return _options(payload)


# ---------------------------------------------------------------------------
# 基准分类与金额汇总
# ---------------------------------------------------------------------------


def test_identical_tables_have_no_differences_and_auto_value_pairs() -> None:
    columns = ["order_id", "created_at", "status", "amount"]
    rows = [
        {
            "order_id": "A001",
            "created_at": "2026-11-01 10:00:00",
            "status": "PAID",
            "amount": "100.00",
        },
        {
            "order_id": "A002",
            "created_at": "2026-11-01 11:00:00",
            "status": "SHIPPED",
            "amount": "200.00",
        },
    ]
    options = _options(
        {
            "left": {"time_column": "created_at", "timezone": "Asia/Shanghai"},
            "right": {"time_column": "created_at", "timezone": "Asia/Shanghai"},
        }
    )

    run = diff_tables(_table(columns, rows), _table(columns, rows), options)
    result = run.result

    assert isinstance(run, CompareRun)
    # 数值列优先作为主金额列，其余公共列保持原顺序
    assert result.value_pairs == [
        ValuePair("amount", "amount"),
        ValuePair("created_at", "created_at"),
        ValuePair("status", "status"),
    ]
    assert result.diff_count == 0
    assert result.has_differences is False
    assert result.matched_rows == 2
    assert result.unchanged_rows == 2
    assert result.total_rows_left == 2
    assert result.total_rows_right == 2
    assert result.total_amount_left == 300.0
    assert result.total_amount_right == 300.0
    assert result.total_amount_delta == 0.0
    assert result.total_abs_delta == 0.0
    assert result.unmatched_key_rate == 0.0
    assert run.context.value_pairs == result.value_pairs
    assert run.context.time_column_left == "created_at"
    assert run.context.decimal_places == 2


def test_added_removed_changed_classification_and_totals() -> None:
    columns = ["order_id", "created_at", "amount"]
    left_rows = [
        {"order_id": "A", "created_at": "2026-11-01 10:00:00", "amount": "100.00"},
        {"order_id": "B", "created_at": "2026-11-01 11:00:00", "amount": "200.00"},
        {"order_id": "C", "created_at": "2026-11-01 12:00:00", "amount": "300.00"},
    ]
    right_rows = [
        {"order_id": "A", "created_at": "2026-11-01 10:00:00", "amount": "100.00"},
        {"order_id": "B", "created_at": "2026-11-01 11:00:00", "amount": "250.00"},
        {"order_id": "D", "created_at": "2026-11-01 13:00:00", "amount": "50.00"},
    ]
    options = _options(
        {
            "left": {
                "value_columns": ["amount"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
            "right": {
                "value_columns": ["amount"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
        }
    )

    result = diff_tables(_table(columns, left_rows), _table(columns, right_rows), options).result

    assert len(result.added) == 1
    assert len(result.removed) == 1
    assert len(result.changed) == 1
    assert result.diff_count == 3
    assert result.has_differences is True
    assert result.matched_rows == 2
    assert result.unchanged_rows == 1
    assert result.total_amount_left == 600.0
    assert result.total_amount_right == 400.0
    assert result.total_amount_delta == -200.0
    assert result.total_abs_delta == 400.0
    # 左侧 3 个主键、右侧 3 个主键，2 对匹配、左右各 1 个独有 → 4 个逻辑主键里 2 个未匹配
    assert result.unmatched_key_rate == pytest.approx(0.5)

    added = result.added[0]
    assert added.item_id == "added-1"
    assert added.key == "D"
    assert added.row_index == 2
    assert added.amount == 50.0
    assert added.delta == 50.0
    assert added.time == "2026-11-01 13:00:00"
    assert added.data == {
        "order_id": "D",
        "created_at": "2026-11-01 13:00:00",
        "amount": "50.00",
    }

    removed = result.removed[0]
    assert removed.item_id == "removed-1"
    assert removed.key == "C"
    assert removed.row_index == 2
    assert removed.amount == 300.0
    assert removed.delta == -300.0
    assert removed.time == "2026-11-01 12:00:00"

    changed = result.changed[0]
    assert changed.item_id == "changed-1"
    assert changed.key == "B"
    assert changed.left_index == 1
    assert changed.right_index == 1
    assert changed.amount_delta == 50.0
    assert changed.time_left == "2026-11-01 11:00:00"
    assert changed.time_right == "2026-11-01 11:00:00"
    assert len(changed.changes) == 1
    column_change = changed.changes[0]
    assert column_change.column == "amount"
    assert column_change.left_column == "amount"
    assert column_change.right_column == "amount"
    assert column_change.left == "200.00"
    assert column_change.right == "250.00"
    assert column_change.delta == 50.0
    assert column_change.numeric is True


def test_item_ids_follow_original_row_order_after_sorting() -> None:
    columns = ["order_id", "amount"]
    left_rows = [
        {"order_id": "L2", "amount": "20.00"},
        {"order_id": "K1", "amount": "10.00"},
        {"order_id": "L1", "amount": "30.00"},
    ]
    right_rows = [
        {"order_id": "R2", "amount": "5.00"},
        {"order_id": "K1", "amount": "11.00"},
        {"order_id": "R1", "amount": "7.00"},
    ]

    result = diff_tables(
        _table(columns, left_rows), _table(columns, right_rows), _basic_options()
    ).result

    assert [(item.item_id, item.key, item.row_index) for item in result.removed] == [
        ("removed-1", "L2", 0),
        ("removed-2", "L1", 2),
    ]
    assert [(item.item_id, item.key, item.row_index) for item in result.added] == [
        ("added-1", "R2", 0),
        ("added-2", "R1", 2),
    ]
    assert result.changed[0].item_id == "changed-1"
    assert result.changed[0].key == "K1"


# ---------------------------------------------------------------------------
# 5 组锚点基准
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "case_dir",
    sorted(path for path in BENCH_DIR.iterdir() if path.is_dir()),
    ids=lambda path: path.name,
)
def test_anchor_benchmarks_match_expected(case_dir: Path) -> None:
    if not (case_dir / "case.yaml").exists():
        pytest.skip("非基准目录")
    case = yaml.safe_load((case_dir / "case.yaml").read_text(encoding="utf-8"))
    config = load_config(case_dir / "config.yaml")
    options = resolve_compare_options(
        config,
        left=case_dir / "left.csv",
        right=case_dir / "right.csv",
    )

    run = run_compare(options)
    result = run.result

    assert {
        "added": len(result.added),
        "removed": len(result.removed),
        "changed": len(result.changed),
    } == case["expected_diff"]
    assert result.total_amount_delta == pytest.approx(case["expected_total_delta"], abs=1e-9)
    assert result.total_abs_delta == pytest.approx(case["expected_abs_delta"], abs=1e-9)
    assert result.matched_rows == result.unchanged_rows + len(result.changed)
    assert result.total_rows_left == result.matched_rows + len(result.removed)
    assert result.total_rows_right == result.matched_rows + len(result.added)
    assert result.left_file == str(case_dir / "left.csv")
    assert result.right_file == str(case_dir / "right.csv")


def test_grain_anchor_items_and_rate() -> None:
    case_dir = BENCH_DIR / "case-05-grain-split"
    config = load_config(case_dir / "config.yaml")
    options = resolve_compare_options(
        config,
        left=case_dir / "left.csv",
        right=case_dir / "right.csv",
    )

    result = run_compare(options).result

    assert [item.key for item in result.removed] == ["ORD-5005"]
    assert result.removed[0].delta == -1000.0
    assert [item.key for item in result.added] == ["ORD-5005", "ORD-5005", "ORD-5005"]
    assert [item.delta for item in result.added] == [400.0, 350.0, 250.0]
    assert sum(item.delta for item in result.added) + result.removed[0].delta == 0.0
    # 主键 ORD-5005 在左右两侧都存在，只是行数不一致 → 未匹配主键率为 0
    assert result.unmatched_key_rate == 0.0


def test_currency_anchor_changed_rows() -> None:
    case_dir = BENCH_DIR / "case-04-currency-usd"
    config = load_config(case_dir / "config.yaml")
    options = resolve_compare_options(
        config,
        left=case_dir / "left.csv",
        right=case_dir / "right.csv",
    )

    result = run_compare(options).result

    assert len(result.changed) == 3
    assert sorted(change.amount_delta for change in result.changed) == [
        -1220.0,
        -610.0,
        -305.0,
    ]
    assert sum(change.amount_delta for change in result.changed) == pytest.approx(-2135.0)


# ---------------------------------------------------------------------------
# 重复键 / 粒度
# ---------------------------------------------------------------------------


def test_key_count_mismatch_treats_all_rows_as_unmatched() -> None:
    columns = ["order_id", "amount"]
    left_rows = [{"order_id": "K1", "amount": "1000.00"}]
    right_rows = [
        {"order_id": "K1", "amount": "400.00"},
        {"order_id": "K1", "amount": "350.00"},
        {"order_id": "K1", "amount": "250.00"},
    ]

    result = diff_tables(
        _table(columns, left_rows), _table(columns, right_rows), _basic_options()
    ).result

    assert len(result.added) == 3
    assert len(result.removed) == 1
    assert len(result.changed) == 0
    assert result.matched_rows == 0
    assert result.unchanged_rows == 0
    assert result.total_amount_delta == 0.0
    assert result.total_abs_delta == 2000.0
    assert [item.delta for item in result.added] == [400.0, 350.0, 250.0]
    assert result.removed[0].delta == -1000.0
    assert result.unmatched_key_rate == 0.0


def test_duplicate_identical_rows_on_right_are_added_and_left_removed() -> None:
    columns = ["order_id", "amount"]
    left_rows = [{"order_id": "K2", "amount": "100.00"}]
    right_rows = [
        {"order_id": "K2", "amount": "100.00"},
        {"order_id": "K2", "amount": "100.00"},
    ]

    result = diff_tables(
        _table(columns, left_rows), _table(columns, right_rows), _basic_options()
    ).result

    assert len(result.added) == 2
    assert len(result.removed) == 1
    assert len(result.changed) == 0
    assert [item.item_id for item in result.added] == ["added-1", "added-2"]
    assert [item.key for item in result.added] == ["K2", "K2"]
    assert result.total_amount_delta == 100.0
    assert result.total_abs_delta == 300.0


def test_equal_count_duplicate_keys_pair_identical_then_changed() -> None:
    columns = ["order_id", "amount"]

    mixed = diff_tables(
        _table(
            columns,
            [{"order_id": "K1", "amount": "100.00"}, {"order_id": "K1", "amount": "200.00"}],
        ),
        _table(
            columns,
            [{"order_id": "K1", "amount": "100.00"}, {"order_id": "K1", "amount": "250.00"}],
        ),
        _basic_options(),
    ).result
    assert mixed.matched_rows == 2
    assert mixed.unchanged_rows == 1
    assert len(mixed.changed) == 1
    assert mixed.changed[0].amount_delta == 50.0
    assert mixed.total_amount_delta == 50.0
    assert mixed.total_abs_delta == 50.0

    ordered = diff_tables(
        _table(
            columns,
            [{"order_id": "K1", "amount": "100.00"}, {"order_id": "K1", "amount": "200.00"}],
        ),
        _table(
            columns,
            [{"order_id": "K1", "amount": "150.00"}, {"order_id": "K1", "amount": "260.00"}],
        ),
        _basic_options(),
    ).result
    assert ordered.matched_rows == 2
    assert ordered.unchanged_rows == 0
    assert len(ordered.changed) == 2
    assert [change.amount_delta for change in ordered.changed] == [50.0, 60.0]
    assert ordered.total_abs_delta == 110.0

    same = diff_tables(
        _table(
            columns,
            [{"order_id": "K1", "amount": "100.00"}, {"order_id": "K1", "amount": "100.00"}],
        ),
        _table(
            columns,
            [{"order_id": "K1", "amount": "100.00"}, {"order_id": "K1", "amount": "100.00"}],
        ),
        _basic_options(),
    ).result
    assert same.unchanged_rows == 2
    assert same.diff_count == 0


# ---------------------------------------------------------------------------
# 空值 / 容差 / 多值列 / 列映射
# ---------------------------------------------------------------------------


def test_null_semantics_in_changed_rows() -> None:
    columns = ["order_id", "amount"]
    left = _table(columns, [{"order_id": "A", "amount": ""}])

    strict_right = _table(columns, [{"order_id": "A", "amount": "100.00"}])
    strict = diff_tables(left, strict_right, _basic_options(null_equal=False)).result
    assert len(strict.changed) == 1
    change = strict.changed[0]
    assert change.amount_delta == 100.0
    assert change.changes[0].numeric is True
    assert change.changes[0].delta == 100.0
    assert change.changes[0].left == ""
    assert change.changes[0].right == "100.00"
    assert strict.total_amount_delta == 100.0
    assert strict.total_abs_delta == 100.0

    text_right = _table(columns, [{"order_id": "A", "amount": "NA"}])
    both_null_strict = diff_tables(left, text_right, _basic_options(null_equal=False)).result
    assert len(both_null_strict.changed) == 1
    null_change = both_null_strict.changed[0]
    assert null_change.amount_delta == 0.0
    assert null_change.changes[0].numeric is False
    assert null_change.changes[0].delta is None
    assert both_null_strict.total_abs_delta == 0.0

    both_null_loose = diff_tables(left, text_right, _basic_options(null_equal=True)).result
    assert both_null_loose.diff_count == 0
    assert both_null_loose.unchanged_rows == 1

    null_vs_zero = diff_tables(
        left, _table(columns, [{"order_id": "A", "amount": "0.00"}]), _basic_options()
    ).result
    assert null_vs_zero.diff_count == 1
    assert null_vs_zero.changed[0].amount_delta == 0.0


def test_tolerance_options_change_classification() -> None:
    columns = ["order_id", "amount"]
    left = _table(columns, [{"order_id": "A", "amount": "10.00"}])
    right = _table(columns, [{"order_id": "A", "amount": "10.01"}])

    exact = diff_tables(left, right, _basic_options(abs_tolerance=0.0, decimal_places=None)).result
    assert exact.diff_count == 1
    assert exact.changed[0].amount_delta == 0.01

    within_abs = diff_tables(
        left, right, _basic_options(abs_tolerance=0.01, decimal_places=None)
    ).result
    assert within_abs.diff_count == 0
    assert within_abs.total_amount_delta == 0.01
    assert within_abs.total_abs_delta == 0.0

    rel_options = _options(
        {
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["amount"]},
            "comparison": {
                "abs_tolerance": 0.0,
                "rel_tolerance": 0.0,
                "pct_tolerance": 1.0,
                "decimal_places": None,
            },
        }
    )
    percent_right = _table(columns, [{"order_id": "A", "amount": "10.09"}])
    percent = diff_tables(left, percent_right, rel_options).result
    assert percent.diff_count == 0
    assert rel_options.rel_tolerance == pytest.approx(0.01)

    percent_out = diff_tables(
        left, _table(columns, [{"order_id": "A", "amount": "10.20"}]), rel_options
    ).result
    assert percent_out.diff_count == 1


def test_renamed_value_columns_and_column_change_labels() -> None:
    left = _table(["order_id", "amount"], [{"order_id": "A", "amount": "100.00"}])
    right = _table(["order_id", "pay_amount"], [{"order_id": "A", "pay_amount": "120.00"}])
    options = _options(
        {
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["pay_amount"]},
        }
    )

    result = diff_tables(left, right, options).result

    assert result.value_pairs == [ValuePair("amount", "pay_amount")]
    assert len(result.changed) == 1
    change = result.changed[0].changes[0]
    assert change.column == "amount→pay_amount"
    assert change.left_column == "amount"
    assert change.right_column == "pay_amount"
    assert change.left == "100.00"
    assert change.right == "120.00"
    assert change.delta == 20.0
    assert result.total_amount_left == 100.0
    assert result.total_amount_right == 120.0
    assert result.total_amount_delta == 20.0


def test_multiple_value_pairs_capture_all_changed_columns() -> None:
    columns = ["order_id", "amount", "fee"]
    options = _options(
        {
            "left": {"value_columns": ["amount", "fee"]},
            "right": {"value_columns": ["amount", "fee"]},
        }
    )
    left = _table(
        columns,
        [
            {"order_id": "A", "amount": "100.00", "fee": "5.00"},
            {"order_id": "B", "amount": "100.00", "fee": "5.00"},
        ],
    )
    right = _table(
        columns,
        [
            {"order_id": "A", "amount": "100.00", "fee": "7.00"},
            {"order_id": "B", "amount": "120.00", "fee": "8.00"},
        ],
    )

    result = diff_tables(left, right, options).result

    assert len(result.changed) == 2
    by_key = {change.key: change for change in result.changed}

    fee_only = by_key["A"]
    assert [change.column for change in fee_only.changes] == ["fee"]
    assert fee_only.amount_delta == 0.0
    assert fee_only.changes[0].delta == 2.0

    both = by_key["B"]
    assert [change.column for change in both.changes] == ["amount", "fee"]
    assert [change.delta for change in both.changes] == [20.0, 3.0]
    assert both.amount_delta == 20.0
    assert result.total_abs_delta == 20.0
    assert result.total_amount_delta == 20.0


def test_non_numeric_primary_value_column_has_zero_amounts() -> None:
    columns = ["order_id", "status"]
    left = _table(columns, [{"order_id": "A", "status": "PAID"}])
    right = _table(columns, [{"order_id": "A", "status": "SHIPPED"}])
    options = _options(
        {
            "left": {"value_columns": ["status"]},
            "right": {"value_columns": ["status"]},
        }
    )

    result = diff_tables(left, right, options).result

    assert len(result.changed) == 1
    change = result.changed[0]
    assert change.amount_delta == 0.0
    assert change.changes[0].numeric is False
    assert change.changes[0].delta is None
    assert result.total_amount_left == 0.0
    assert result.total_amount_right == 0.0
    assert result.total_amount_delta == 0.0
    assert result.total_abs_delta == 0.0


def test_null_amount_on_added_or_removed_row() -> None:
    columns = ["order_id", "amount"]
    left = _table(columns, [{"order_id": "A", "amount": "NA"}])
    right = _table(columns, [{"order_id": "B", "amount": "50.00"}])

    result = diff_tables(left, right, _basic_options()).result

    assert len(result.removed) == 1
    assert result.removed[0].amount is None
    assert result.removed[0].delta == 0.0
    assert len(result.added) == 1
    assert result.added[0].amount == 50.0
    assert result.added[0].delta == 50.0
    assert result.total_amount_delta == 50.0
    assert result.total_abs_delta == 50.0


# ---------------------------------------------------------------------------
# 自动值列推断与列校验
# ---------------------------------------------------------------------------


def test_auto_value_pairs_numeric_first_and_compare_text_columns() -> None:
    columns = ["order_id", "created_at", "status", "amount"]
    left = _table(
        columns,
        [
            {
                "order_id": "A",
                "created_at": "2026-11-01 10:00:00",
                "status": "PAID",
                "amount": "100.00",
            },
            {
                "order_id": "B",
                "created_at": "2026-11-01 11:00:00",
                "status": "PAID",
                "amount": "200.00",
            },
        ],
    )
    right = _table(
        columns,
        [
            {
                "order_id": "A",
                "created_at": "2026-11-01 10:00:00",
                "status": "PAID",
                "amount": "100.00",
            },
            {
                "order_id": "B",
                "created_at": "2026-11-01 11:00:00",
                "status": "SHIPPED",
                "amount": "200.00",
            },
        ],
    )

    result = diff_tables(left, right, _options()).result

    assert result.value_pairs == [
        ValuePair("amount", "amount"),
        ValuePair("created_at", "created_at"),
        ValuePair("status", "status"),
    ]
    assert len(result.changed) == 1
    change = result.changed[0]
    assert [item.column for item in change.changes] == ["status"]
    assert change.changes[0].numeric is False
    assert change.changes[0].delta is None
    assert change.amount_delta == 0.0
    assert result.total_abs_delta == 0.0


def test_auto_value_pairs_requires_common_non_key_column() -> None:
    left = _table(["order_id", "amount"], [{"order_id": "A", "amount": "1.00"}])
    right = _table(["order_id", "pay_amount"], [{"order_id": "A", "pay_amount": "1.00"}])

    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right, _options())

    assert "未找到可比较的值列" in str(exc_info.value)


def test_auto_value_pairs_treats_all_null_column_as_non_numeric() -> None:
    columns = ["order_id", "amount", "memo"]
    rows = [{"order_id": "A", "amount": "10.00", "memo": ""}]
    result = diff_tables(_table(columns, rows), _table(columns, rows), _options()).result
    assert result.value_pairs == [
        ValuePair("amount", "amount"),
        ValuePair("memo", "memo"),
    ]


def test_auto_value_pairs_samples_more_than_200_rows_for_numeric_columns() -> None:
    columns = ["order_id", "amount"]
    rows = [{"order_id": f"K{index:04d}", "amount": f"{index + 1}.00"} for index in range(250)]

    result = diff_tables(_table(columns, rows), _table(columns, rows), _options()).result

    assert result.value_pairs == [ValuePair("amount", "amount")]
    assert result.diff_count == 0
    assert result.matched_rows == 250


def test_null_or_unparseable_time_values_become_none() -> None:
    columns = ["order_id", "created_at", "amount"]
    left = _table(columns, [{"order_id": "A", "created_at": "", "amount": "10.00"}])
    right = _table(columns, [{"order_id": "A", "created_at": "bad-time", "amount": "12.00"}])
    options = _options(
        {
            "left": {
                "value_columns": ["amount"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
            "right": {
                "value_columns": ["amount"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
        }
    )

    result = diff_tables(left, right, options).result

    assert result.changed[0].time_left is None
    assert result.changed[0].time_right is None


def test_resolve_value_pairs_errors() -> None:
    left = _table(["order_id", "amount"], [{"order_id": "A", "amount": "1.00"}])
    right = _table(["order_id", "pay_amount"], [{"order_id": "A", "pay_amount": "1.00"}])
    options = _options(
        {
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["pay_amount"]},
        }
    )

    missing_xor = replace(options, right_value_columns=None)
    with pytest.raises(ConfigError, match="必须同时声明"):
        resolve_value_pairs(left, right, missing_xor)

    mismatched = replace(options, left_value_columns=["amount", "pay_amount"])
    with pytest.raises(ConfigError, match="值列数量必须一致"):
        resolve_value_pairs(left, right, mismatched)

    missing_left = replace(options, left_value_columns=["missing_col"])
    with pytest.raises(ConfigError) as exc_info:
        resolve_value_pairs(left, right, missing_left)
    assert "左表缺少值列: missing_col" in str(exc_info.value)
    assert "可用列" in str(exc_info.value)

    missing_right = replace(options, right_value_columns=["missing_col"])
    with pytest.raises(ConfigError) as exc_info:
        resolve_value_pairs(left, right, missing_right)
    assert "右表缺少值列: missing_col" in str(exc_info.value)


def test_diff_tables_validates_key_time_and_currency_columns() -> None:
    columns = ["order_id", "created_at", "currency", "amount"]
    rows = [
        {
            "order_id": "A",
            "created_at": "2026-11-01 10:00:00",
            "currency": "CNY",
            "amount": "10.00",
        }
    ]
    left = _table(columns, rows)
    right = _table(columns, rows)

    bad_key = replace(_basic_options(), key_columns=["missing_key"])
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right, bad_key)
    assert "左表缺少主键列: missing_key" in str(exc_info.value)

    bad_time = replace(_basic_options(), left_time_column="missing_time")
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right, bad_time)
    assert "左表缺少时间列: missing_time" in str(exc_info.value)

    bad_right_time = replace(_basic_options(), right_time_column="missing_time")
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right, bad_right_time)
    assert "右表缺少时间列: missing_time" in str(exc_info.value)

    bad_currency = replace(_basic_options(), left_currency_column="missing_currency")
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right, bad_currency)
    assert "左表缺少币种列: missing_currency" in str(exc_info.value)

    bad_right_currency = replace(_basic_options(), right_currency_column="missing_currency")
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right, bad_right_currency)
    assert "右表缺少币种列: missing_currency" in str(exc_info.value)

    left_missing_key = _table(["amount"], [{"amount": "10.00"}])
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left_missing_key, right, _basic_options())
    assert "左表缺少主键列: order_id" in str(exc_info.value)

    right_missing_key = _table(["amount"], [{"amount": "10.00"}])
    with pytest.raises(ConfigError) as exc_info:
        diff_tables(left, right_missing_key, _basic_options())
    assert "右表缺少主键列: order_id" in str(exc_info.value)


def test_diff_tables_rejects_invalid_tolerance_options() -> None:
    columns = ["order_id", "amount"]
    rows = [{"order_id": "A", "amount": "1.00"}]
    bad_options = replace(_basic_options(), abs_tolerance=float("nan"))

    with pytest.raises(ValueError, match="abs_tolerance 必须是 ≥ 0 的有限数值"):
        diff_tables(_table(columns, rows), _table(columns, rows), bad_options)


# ---------------------------------------------------------------------------
# 画像 / 模糊匹配 / 空表 / 文件入口
# ---------------------------------------------------------------------------


def test_profiles_include_low_cardinality_columns_and_hour_counts() -> None:
    columns = ["order_id", "created_at", "status", "channel", "note", "amount"]
    rows = [
        {
            "order_id": "A",
            "created_at": "2026-11-01 23:10:00",
            "status": " PAID ",
            "channel": "APP",
            "note": "x",
            "amount": "10.00",
        },
        {
            "order_id": "B",
            "created_at": "2026-11-01 08:05:00",
            "status": "PAID",
            "channel": "WEB",
            "note": "y",
            "amount": "20.00",
        },
        {
            "order_id": "C",
            "created_at": "2026-11-01 23:50:00",
            "status": "",
            "channel": "APP",
            "note": "z",
            "amount": "30.00",
        },
    ]
    options = _options(
        {
            "left": {
                "value_columns": ["amount"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
            "right": {
                "value_columns": ["amount"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
        }
    )

    result = diff_tables(_table(columns, rows), _table(columns, rows), options).result
    profile = result.left_profile

    assert profile.row_count == 3
    assert "order_id" not in profile.value_counts
    assert profile.value_counts["status"] == {"PAID": 2, "": 1}
    assert profile.value_counts["channel"] == {"APP": 2, "WEB": 1}
    assert profile.value_counts["note"] == {"x": 1, "y": 1, "z": 1}
    assert profile.hour_counts == {"23": 2, "8": 1}
    assert result.right_profile == profile


def test_profile_skips_high_cardinality_columns_and_bad_times() -> None:
    count = MAX_PROFILE_CATEGORIES + 5
    columns = ["order_id", "created_at", "note", "amount"]
    rows = [
        {
            "order_id": f"K{index}",
            "created_at": "not-a-time" if index == 0 else "2026-11-01 10:00:00",
            "note": f"n{index}",
            "amount": "1.00",
        }
        for index in range(count)
    ]
    options = _options(
        {
            "left": {"value_columns": ["amount"], "time_column": "created_at"},
            "right": {"value_columns": ["amount"], "time_column": "created_at"},
        }
    )

    result = diff_tables(_table(columns, rows), _table(columns, rows), options).result

    assert "note" not in result.left_profile.value_counts
    assert "created_at" not in result.left_profile.value_counts
    assert result.left_profile.value_counts["amount"] == {"1.00": count}
    assert result.left_profile.hour_counts == {"10": count - 1}


def test_fuzzy_key_mode_matches_similar_keys() -> None:
    columns = ["order_id", "amount"]
    left = _table(
        columns,
        [
            {"order_id": "CUSTOMER-10001", "amount": "100.00"},
            {"order_id": "CUSTOMER-20002", "amount": "200.00"},
            {"order_id": "ONLY-LEFT-0001", "amount": "300.00"},
        ],
    )
    right = _table(
        columns,
        [
            {"order_id": "CUSTOMER-10002", "amount": "100.00"},
            {"order_id": "CUSTOMER-20002", "amount": "200.00"},
            {"order_id": "ONLY-RIGHT-9999", "amount": "400.00"},
        ],
    )
    options = _options(
        {
            "key": {"columns": ["order_id"], "mode": "fuzzy"},
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["amount"]},
        }
    )

    result = diff_tables(left, right, options).result

    assert result.key_mode == "fuzzy"
    assert result.matched_rows == 2
    assert result.unchanged_rows == 2
    assert len(result.removed) == 1
    assert result.removed[0].key == "ONLY-LEFT-0001"
    assert result.removed[0].delta == -300.0
    assert len(result.added) == 1
    assert result.added[0].key == "ONLY-RIGHT-9999"
    assert result.added[0].delta == 400.0
    assert result.total_amount_delta == 100.0
    assert result.total_abs_delta == 700.0
    # 2 对匹配 + 左独有 1 + 右独有 1 = 4 个逻辑主键，其中 2 个未匹配
    assert result.unmatched_key_rate == pytest.approx(0.5)


def test_key_normalization_aligns_width_and_case_variants() -> None:
    columns = ["order_id", "amount"]
    left = _table(columns, [{"order_id": " ＡＢ００１ ", "amount": "10.00"}])
    right = _table(columns, [{"order_id": "ab001", "amount": "10.00"}])
    options = _options(
        {
            "key": {
                "columns": ["order_id"],
                "mode": "exact",
                "normalize": ["trim", "width", "case"],
            },
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["amount"]},
        }
    )

    result = diff_tables(left, right, options).result

    assert result.diff_count == 0
    assert result.unchanged_rows == 1


def test_empty_and_single_sided_tables() -> None:
    columns = ["order_id", "amount"]
    left = _table(
        columns, [{"order_id": "A", "amount": "10.00"}, {"order_id": "B", "amount": "20.00"}]
    )
    empty = _table(columns, [])

    both_empty = diff_tables(empty, empty, _basic_options()).result
    assert both_empty.diff_count == 0
    assert both_empty.total_rows_left == 0
    assert both_empty.total_rows_right == 0
    assert both_empty.unmatched_key_rate == 0.0
    assert both_empty.left_profile.row_count == 0
    assert both_empty.right_profile.row_count == 0

    left_only = diff_tables(left, empty, _basic_options()).result
    assert len(left_only.removed) == 2
    assert left_only.added == []
    assert left_only.matched_rows == 0
    assert left_only.total_amount_left == 30.0
    assert left_only.total_amount_right == 0.0
    assert left_only.total_amount_delta == -30.0
    assert left_only.total_abs_delta == 30.0
    assert left_only.unmatched_key_rate == 1.0

    right_only = diff_tables(empty, left, _basic_options()).result
    assert len(right_only.added) == 2
    assert right_only.removed == []
    assert right_only.total_amount_left == 0.0
    assert right_only.total_amount_right == 30.0
    assert right_only.total_amount_delta == 30.0
    assert right_only.total_abs_delta == 30.0
    assert right_only.unmatched_key_rate == 1.0


def test_unmatched_key_rate_counts_logical_key_groups() -> None:
    columns = ["order_id", "amount"]
    left = _table(
        columns, [{"order_id": "A", "amount": "1.00"}, {"order_id": "B", "amount": "2.00"}]
    )
    right = _table(
        columns,
        [{"order_id": "A", "amount": "1.00"}, {"order_id": "C", "amount": "3.00"}],
    )

    result = diff_tables(left, right, _basic_options()).result

    assert result.unmatched_key_rate == pytest.approx(2 / 3)


def test_run_compare_reads_files_with_encodings(tmp_path: Path) -> None:
    left_path = tmp_path / "left.csv"
    right_path = tmp_path / "right.csv"
    left_path.write_bytes(
        "order_id,status,amount\nA,已支付,100.00\nB,已支付,200.00\n".encode("gbk")
    )
    right_path.write_bytes(
        b"\xef\xbb\xbf" + "order_id,status,amount\nA,已支付,100.00\nB,已支付,250.00\n".encode()
    )
    config = load_config_from_dict(
        {
            "version": 1,
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["amount"]},
            "key": {"columns": ["order_id"]},
        }
    )
    options = resolve_compare_options(config, left=left_path, right=right_path)

    run = run_compare(options)

    assert run.left_table.encoding == "gb18030"
    assert run.right_table.encoding == "utf-8-sig"
    assert run.left_table.row_count == 2
    assert run.right_table.row_count == 2
    assert len(run.result.changed) == 1
    assert run.result.changed[0].amount_delta == 50.0
    assert run.result.left_name == "left"
    assert run.result.right_name == "right"
    assert run.result.left_file == str(left_path)
    assert run.result.right_file == str(right_path)

    with pytest.raises(InputError, match="文件不存在"):
        run_compare(replace(options, left_file=tmp_path / "missing.csv"))


def load_config_from_dict(payload: dict[str, Any]) -> ReconConfig:
    return ReconConfig.model_validate(payload)


def test_tolerance_spec_reexported_from_compare_package() -> None:
    spec = ToleranceSpec.from_options(abs_tolerance=0.02)
    assert spec.abs_tolerance == Decimal("0.02")
    assert callable(diff_tables)
    assert callable(resolve_value_pairs)
