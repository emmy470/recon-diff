"""生成 examples/benchmarks 下的合成对账基准（全部数据为程序合成，不含真实企业数据）。

用法：
    .venv\\Scripts\\python.exe scripts\\generate_benchmarks.py

每个 case 目录包含：
    left.csv / right.csv / config.yaml / case.yaml
"""

from __future__ import annotations

import csv
import random
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "examples" / "benchmarks"

ALL_RULES = [
    "time_window",
    "filter_membership",
    "currency",
    "dedup_key",
    "grain",
    "rounding",
    "late_arrival",
]

BASE_COLUMNS = ["order_id", "created_at", "status", "channel", "currency", "amount"]
CHANNELS = ["APP", "WEB", "STORE", "MINI"]


@dataclass
class BuiltCase:
    id: str
    title: str
    anchor: bool
    known_root_cause: str
    expected_rule: str | None
    expected_rules: list[str]
    expected_exit_code: int
    expected_total_delta: float
    expected_abs_delta: float
    expected_diff: dict[str, int]
    left_columns: list[str]
    right_columns: list[str]
    left_rows: list[dict[str, str]]
    right_rows: list[dict[str, str]]
    config: dict[str, Any]
    notes: str = ""


def _make_config(
    *,
    left_name: str = "左表（BI 导出）",
    right_name: str = "右表（数仓 ADS）",
    left_time: str | None = "created_at",
    right_time: str | None = "created_at",
    left_values: tuple[str, ...] = ("amount",),
    right_values: tuple[str, ...] = ("amount",),
    left_currency: str | None = "currency",
    right_currency: str | None = "currency",
    abs_tolerance: float = 0.01,
    rel_tolerance: float = 0.0,
    decimal_places: int | None = 2,
    null_equal: bool = False,
    left_filters: list[str] | None = None,
    right_filters: list[str] | None = None,
    key_mode: str = "exact",
    normalize: list[str] | None = None,
    rules: list[str] | None = None,
    extra_explain: dict[str, Any] | None = None,
) -> dict[str, Any]:
    explain: dict[str, Any] = {
        "rules": rules if rules is not None else list(ALL_RULES),
        "top_k": 10,
    }
    if extra_explain:
        explain.update(extra_explain)
    return {
        "version": 1,
        "left": {
            "name": left_name,
            "file": "left.csv",
            "time_column": left_time,
            "timezone": "Asia/Shanghai",
            "filters": left_filters or [],
            "currency_column": left_currency,
            "value_columns": list(left_values),
        },
        "right": {
            "name": right_name,
            "file": "right.csv",
            "time_column": right_time,
            "timezone": "Asia/Shanghai",
            "filters": right_filters or [],
            "currency_column": right_currency,
            "value_columns": list(right_values),
        },
        "key": {
            "columns": ["order_id"],
            "mode": key_mode,
            "normalize": list(normalize or []),
        },
        "comparison": {
            "abs_tolerance": abs_tolerance,
            "rel_tolerance": rel_tolerance,
            "null_equal": null_equal,
            "decimal_places": decimal_places,
        },
        "explain": explain,
    }


def _ts(hour: int, minute: int, second: int = 0, day: int = 1) -> str:
    return f"2026-11-{day:02d} {hour:02d}:{minute:02d}:{second:02d}"


def _money(value: float) -> str:
    return f"{value:.2f}"


def _cents_text(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    value = abs(cents)
    return f"{sign}{value // 100}.{value % 100:02d}"


def _cents_float(cents: int) -> float:
    return round(cents / 100.0, 2)


# ---------------------------------------------------------------------------
# 锚点样例 01-05（第 0 天先落地的 5 组「已知根因」样例）
# ---------------------------------------------------------------------------


def case_01_refund_filter() -> BuiltCase:
    """左侧含 REFUNDED 行、右侧按状态过滤：filter_membership。"""
    rng = random.Random(101)
    refund_amounts = [300.00] * 20 + [400.00] * 10 + [500.00] * 5 + [190.00] * 2
    assert len(refund_amounts) == 37
    assert round(sum(refund_amounts), 2) == 12880.00

    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(120):
        order_id = f"ORD-1{i + 1:03d}"
        if i < 60:
            status = "PAID"
        elif i < 83:
            status = "SHIPPED"
        else:
            status = "REFUNDED"
        channel = CHANNELS[i % 4]
        if status == "REFUNDED":
            amount = refund_amounts[i - 83]
            # 退款行的小时按 8..21 循环分布，避免被 time_window 误判为时段集中
            hour = 8 + ((i * 7) % 14)
            ts = _ts(hour, rng.randrange(0, 60), rng.randrange(0, 60))
        else:
            amount = round(rng.uniform(50, 1800), 2)
            ts = _ts(rng.randrange(8, 23), rng.randrange(0, 60), rng.randrange(0, 60))
        left.append(
            {
                "order_id": order_id,
                "created_at": ts,
                "status": status,
                "channel": channel,
                "currency": "CNY",
                "amount": _money(amount),
            }
        )
        if status != "REFUNDED":
            right.append(
                {
                    "order_id": order_id,
                    "pay_time": ts,
                    "status": status,
                    "channel": channel,
                    "currency": "CNY",
                    "pay_amount": _money(amount),
                }
            )

    config = _make_config(
        left_values=("amount",),
        right_values=("pay_amount",),
        left_time="created_at",
        right_time="pay_time",
        left_filters=["status in ('PAID','SHIPPED','REFUNDED')"],
        right_filters=["status in ('PAID','SHIPPED')"],
    )
    return BuiltCase(
        id="case-01-refund-filter",
        title="退款行过滤差异（左表含 37 行 REFUNDED）",
        anchor=True,
        known_root_cause=(
            "左侧 BI 导出包含 37 行 status=REFUNDED，右侧数仓已按 status in ('PAID','SHIPPED') 过滤，"
            "37 行在右表缺失，合计差额 -12880.00；退款行在时间与渠道上分散，仅状态值集中。"
        ),
        expected_rule="filter_membership",
        expected_rules=["filter_membership"],
        expected_exit_code=1,
        expected_total_delta=-12880.00,
        expected_abs_delta=12880.00,
        expected_diff={"added": 0, "removed": 37, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=["order_id", "pay_time", "status", "channel", "currency", "pay_amount"],
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_02_time_window_eod() -> BuiltCase:
    """右侧按 23:00 截断，缺失 6 行 23:10-23:58 的订单：time_window。"""
    rng = random.Random(202)
    late_amounts = [320.00, 480.00, 260.00, 540.00, 410.00, 90.00]
    assert round(sum(late_amounts), 2) == 2100.00
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(90):
        order_id = f"ORD-2{i + 1:03d}"
        channel = CHANNELS[i % 4]
        if i < 84:
            amount = round(rng.uniform(60, 1500), 2)
            ts = _ts(8 + (i % 15), rng.randrange(0, 60), rng.randrange(0, 60))
        else:
            j = i - 84
            amount = late_amounts[j]
            ts = _ts(23, 10 + j * 9, rng.randrange(0, 60))
        left.append(
            {
                "order_id": order_id,
                "created_at": ts,
                "status": "PAID",
                "channel": channel,
                "currency": "CNY",
                "amount": _money(amount),
            }
        )
        if i < 84:
            right.append(dict(left[-1]))

    config = _make_config(
        left_filters=["created_at < '2026-11-02'"],
        right_filters=["created_at < '2026-11-01 23:00:00'"],
    )
    return BuiltCase(
        id="case-02-time-window-eod",
        title="日切时间窗截断（右表 23:00 截止，缺失 6 行 23 点订单）",
        anchor=True,
        known_root_cause=(
            "右侧数仓在 23:00 截断当日数据，左表 6 行 created_at 落在 23:10-23:58，"
            "右表缺失，合计差额 -2100.00；差异行 100% 集中在 23 时。"
        ),
        expected_rule="time_window",
        expected_rules=["time_window"],
        expected_exit_code=1,
        expected_total_delta=-2100.00,
        expected_abs_delta=2100.00,
        expected_diff={"added": 0, "removed": 6, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_03_rounding() -> BuiltCase:
    """18 行只有 0.01 / 0.05 级别的差额：rounding。"""
    rng = random.Random(303)
    changed_indices = [2, 5, 8, 11, 14, 17, 20, 23, 26, 29, 32, 35, 38, 41, 44, 47, 4, 19]
    deltas = [0.01] * 12 + [-0.01] * 4 + [0.05, -0.05]
    delta_by_index = dict(zip(changed_indices, deltas, strict=True))
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(50):
        order_id = f"ORD-3{i + 1:03d}"
        amount = round(rng.uniform(30, 900), 2)
        ts = _ts(8 + ((i * 7) % 15), rng.randrange(0, 60), rng.randrange(0, 60))
        status = "PAID" if i % 3 else "SHIPPED"
        row = {
            "order_id": order_id,
            "created_at": ts,
            "status": status,
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _money(amount),
        }
        left.append(row)
        right_amount = round(amount + delta_by_index.get(i, 0.0), 2)
        right.append(dict(row, amount=_money(right_amount)))

    config = _make_config(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=None)
    return BuiltCase(
        id="case-03-rounding",
        title="舍入差异（18 行 0.01 / 0.05 级别差额）",
        anchor=True,
        known_root_cause=(
            "两侧金额保留位数/舍入方式不同，18 行出现 0.01 或 0.05 的微小差额，"
            "净差额 +0.08、绝对差额 0.26；容差设为 0。"
        ),
        expected_rule="rounding",
        expected_rules=["rounding"],
        expected_exit_code=1,
        expected_total_delta=0.08,
        expected_abs_delta=0.26,
        expected_diff={"added": 0, "removed": 0, "changed": 18},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_04_currency_usd() -> BuiltCase:
    """3 行左右币种不同（CNY vs USD），按 7.1 折算后差额消失：currency。"""
    rng = random.Random(404)
    special = {5: (710.00, 100.00), 12: (1420.00, 200.00), 21: (355.00, 50.00)}
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(24):
        order_id = f"ORD-4{i + 1:03d}"
        ts = _ts(8 + (i % 15), rng.randrange(0, 60), rng.randrange(0, 60))
        channel = CHANNELS[i % 4]
        if i in special:
            cny, usd = special[i]
            left.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": "PAID",
                    "channel": channel,
                    "currency": "CNY",
                    "amount": _money(cny),
                }
            )
            right.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": "PAID",
                    "channel": channel,
                    "currency": "USD",
                    "amount": _money(usd),
                }
            )
        else:
            amount = round(rng.uniform(80, 900), 2)
            row = {
                "order_id": order_id,
                "created_at": ts,
                "status": "PAID",
                "channel": channel,
                "currency": "CNY",
                "amount": _money(amount),
            }
            left.append(row)
            right.append(dict(row))

    config = _make_config(
        extra_explain={"base_currency": "CNY", "exchange_rates": {"USD": 7.1}},
    )
    return BuiltCase(
        id="case-04-currency-usd",
        title="币种不一致（3 行 USD，按 7.1 折算后差额消失）",
        anchor=True,
        known_root_cause=(
            "3 行左表为 CNY（710.00 / 1420.00 / 355.00），右表为 USD（100.00 / 200.00 / 50.00），"
            "按 USD→CNY 汇率 7.1 折算后金额完全一致；未折算差额 -2135.00。"
        ),
        expected_rule="currency",
        expected_rules=["currency"],
        expected_exit_code=1,
        expected_total_delta=-2135.00,
        expected_abs_delta=2135.00,
        expected_diff={"added": 0, "removed": 0, "changed": 3},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_05_grain_split() -> BuiltCase:
    """左表 1 行 1000.00，右表同一主键拆成 3 行 400+350+250：grain。"""
    rng = random.Random(505)
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(40):
        order_id = f"ORD-5{i + 1:03d}"
        status = "PAID"
        channel = CHANNELS[i % 4]
        if i == 4:
            left.append(
                {
                    "order_id": order_id,
                    "created_at": _ts(10, 5),
                    "status": status,
                    "channel": "MINI",
                    "currency": "CNY",
                    "amount": "1000.00",
                }
            )
            for amount, (hour, minute), sub_channel in (
                (400.00, (9, 20), "APP"),
                (350.00, (11, 45), "WEB"),
                (250.00, (15, 10), "STORE"),
            ):
                right.append(
                    {
                        "order_id": order_id,
                        "created_at": _ts(hour, minute),
                        "status": status,
                        "channel": sub_channel,
                        "currency": "CNY",
                        "amount": _money(amount),
                    }
                )
            continue
        amount = round(rng.uniform(60, 1200), 2)
        row = {
            "order_id": order_id,
            "created_at": _ts(8 + (i % 15), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": status,
            "channel": channel,
            "currency": "CNY",
            "amount": _money(amount),
        }
        left.append(row)
        right.append(dict(row))

    config = _make_config()
    return BuiltCase(
        id="case-05-grain-split",
        title="粒度不一致（左表 1 行 1000，右表同一主键拆成 3 行子单）",
        anchor=True,
        known_root_cause=(
            "主键 ORD-5005 在左表为 1 行 1000.00，右表为 3 行子单（400.00+350.00+250.00=1000.00）；"
            "净差额 0.00，但行级绝对差额 2000.00（1 行缺失 + 3 行新增）。"
        ),
        expected_rule="grain",
        expected_rules=["grain"],
        expected_exit_code=1,
        expected_total_delta=0.00,
        expected_abs_delta=2000.00,
        expected_diff={"added": 3, "removed": 1, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


# ---------------------------------------------------------------------------
# 06-20：在 D5 后、D6 前冻结的 20 组合成基准（覆盖 7 条规则、混合、多值列、
# 模糊主键、全一致退出码 0、随机无归因防误报）
# ---------------------------------------------------------------------------


def case_06_late_arrival_cutoff() -> BuiltCase:
    """未声明 23 点截止，而是对账截止 20:00；10 行 20-21 点订单右表缺失：late_arrival。"""
    rng = random.Random(606)
    late_amounts = [120, 230, 340, 450, 560, 150, 260, 370, 480, 590]
    assert sum(late_amounts) == 3550
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(40):
        row = {
            "order_id": f"ORD-6{i + 1:03d}",
            "created_at": _ts(8 + (i % 10), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _money(rng.uniform(40, 900)),
        }
        left.append(row)
        right.append(dict(row))
    for j, amount in enumerate(late_amounts):
        hour = 20 if j < 5 else 21
        minute = 5 + (j % 5) * 12
        left.append(
            {
                "order_id": f"ORD-6L{j + 1:02d}",
                "created_at": _ts(hour, minute, rng.randrange(0, 60)),
                "status": "PAID",
                "channel": CHANNELS[j % 4],
                "currency": "CNY",
                "amount": _money(float(amount)),
            }
        )

    config = _make_config(extra_explain={"cutoff": "2026-11-01 20:00:00"})
    return BuiltCase(
        id="case-06-late-arrival-cutoff",
        title="迟到数据（右表 20:00 截止，缺失 10 行 20-21 点订单）",
        anchor=False,
        known_root_cause=(
            "对账截止时刻为 2026-11-01 20:00:00，左表 10 行 created_at 落在 20:05-21:53，"
            "右表缺失，合计差额 -3550.00；差异在 20 点与 21 点各 5 行（50%），不构成单小时集中。"
        ),
        expected_rule="late_arrival",
        expected_rules=["late_arrival"],
        expected_exit_code=1,
        expected_total_delta=-3550.00,
        expected_abs_delta=3550.00,
        expected_diff={"added": 0, "removed": 10, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_07_dedup_duplicates() -> BuiltCase:
    """右表对 12 个主键各多复制了 1 行（每键右 2 行 / 左 1 行）：dedup_key。"""
    rng = random.Random(707)
    dup_indices = [2, 7, 13, 18, 24, 29, 35, 40, 46, 51, 56, 59]
    amount_cents = [rng.randrange(4000, 90001) for _ in range(60)]
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(60):
        row = {
            "order_id": f"ORD-7{i + 1:03d}",
            "created_at": _ts(8 + (i % 12), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID" if i % 2 else "SHIPPED",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(amount_cents[i]),
        }
        left.append(row)
        right.append(dict(row))
        if i in dup_indices:
            right.append(dict(row))
    dup_sum = sum(amount_cents[i] for i in dup_indices)

    config = _make_config()
    return BuiltCase(
        id="case-07-dedup-duplicates",
        title="去重键不一致（右表 12 个主键各重复 1 行）",
        anchor=False,
        known_root_cause=(
            "右表有 12 个 order_id 各出现 2 行（整行完全相同），左表各 1 行；"
            "按主键行数不一致整体判为缺失+新增，右表多出的 12 行合计贡献 +"
            f"{_cents_text(dup_sum)}，行级绝对差额 {_cents_text(3 * dup_sum)}。"
        ),
        expected_rule="dedup_key",
        expected_rules=["dedup_key"],
        expected_exit_code=1,
        expected_total_delta=_cents_float(dup_sum),
        expected_abs_delta=_cents_float(3 * dup_sum),
        expected_diff={"added": 24, "removed": 12, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
        notes="重复键在状态/渠道/小时上分散，避免 filter_membership / time_window 误触发。",
    )


def case_08_grain_two_way() -> BuiltCase:
    """左 1 行 520.00，右表同一主键拆成 300.00 + 220.00 两行：grain。"""
    rng = random.Random(808)
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(45):
        order_id = f"ORD-8{i + 1:03d}"
        if i == 10:
            left.append(
                {
                    "order_id": order_id,
                    "created_at": _ts(10, 0),
                    "status": "PAID",
                    "channel": "MINI",
                    "currency": "CNY",
                    "amount": "520.00",
                }
            )
            for cents, (hour, minute), channel in (
                (30000, (9, 30), "APP"),
                (22000, (11, 15), "WEB"),
            ):
                right.append(
                    {
                        "order_id": order_id,
                        "created_at": _ts(hour, minute),
                        "status": "PAID",
                        "channel": channel,
                        "currency": "CNY",
                        "amount": _cents_text(cents),
                    }
                )
            continue
        row = {
            "order_id": order_id,
            "created_at": _ts(8 + (i % 12), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(rng.randrange(5000, 120001)),
        }
        left.append(row)
        right.append(dict(row))

    config = _make_config()
    return BuiltCase(
        id="case-08-grain-two-way",
        title="粒度不一致（左表 1 行 520，右表同一主键拆成 2 行子单）",
        anchor=False,
        known_root_cause=(
            "主键 ORD-8011 在左表 1 行 520.00，右表 2 行子单（300.00+220.00=520.00）；"
            "净差额 0.00，行级绝对差额 1040.00（1 行缺失 + 2 行新增）。"
        ),
        expected_rule="grain",
        expected_rules=["grain"],
        expected_exit_code=1,
        expected_total_delta=0.00,
        expected_abs_delta=1040.00,
        expected_diff={"added": 2, "removed": 1, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_09_rounding_small() -> BuiltCase:
    """25 行只有 0.01 / 0.02 的微小差额：rounding。"""
    rng = random.Random(909)
    changed_indices = list(range(1, 50, 2))
    assert len(changed_indices) == 25
    delta_cents = [1] * 10 + [-1] * 10 + [2] * 2 + [-2] * 3
    assert sum(delta_cents) == -2
    assert sum(abs(value) for value in delta_cents) == 30
    delta_by_index = dict(zip(changed_indices, delta_cents, strict=True))
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(60):
        base_cents = rng.randrange(3000, 90001)
        hour = 8 + ((i * 7) % 15)
        row = {
            "order_id": f"ORD-9{i + 1:03d}",
            "created_at": _ts(hour, rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID" if i % 3 else "SHIPPED",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(base_cents),
        }
        left.append(row)
        right.append(dict(row, amount=_cents_text(base_cents + delta_by_index.get(i, 0))))

    config = _make_config(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=None)
    return BuiltCase(
        id="case-09-rounding-small",
        title="舍入差异（25 行 0.01 / 0.02 级别差额，容差为 0）",
        anchor=False,
        known_root_cause=(
            "两侧金额保留位数不同，25 行出现 0.01 或 0.02 的微小差额，净差额 -0.02、"
            "绝对差额 0.30；差异行在状态/渠道/小时上分散。"
        ),
        expected_rule="rounding",
        expected_rules=["rounding"],
        expected_exit_code=1,
        expected_total_delta=-0.02,
        expected_abs_delta=0.30,
        expected_diff={"added": 0, "removed": 0, "changed": 25},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_10_currency_multi() -> BuiltCase:
    """EUR / USD 两种币种共 4 行，按汇率折算后差额消失：currency。"""
    rng = random.Random(1010)
    special: dict[int, tuple[str, str, str]] = {
        3: ("EUR", "100.00", "780.00"),
        9: ("EUR", "50.00", "390.00"),
        15: ("USD", "50.00", "355.00"),
        22: ("USD", "30.00", "213.00"),
    }
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(30):
        order_id = f"ORD-10{i + 1:03d}"
        ts = _ts(8 + ((i * 5) % 14), rng.randrange(0, 60), rng.randrange(0, 60))
        channel = CHANNELS[i % 4]
        status = "PAID" if i % 2 else "SHIPPED"
        if i in special:
            code, foreign, cny = special[i]
            left.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": status,
                    "channel": channel,
                    "currency": "CNY",
                    "amount": cny,
                }
            )
            right.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": status,
                    "channel": channel,
                    "currency": code,
                    "amount": foreign,
                }
            )
        else:
            row = {
                "order_id": order_id,
                "created_at": ts,
                "status": status,
                "channel": channel,
                "currency": "CNY",
                "amount": _cents_text(rng.randrange(5000, 90001)),
            }
            left.append(row)
            right.append(dict(row))

    config = _make_config(
        extra_explain={"base_currency": "CNY", "exchange_rates": {"USD": 7.1, "EUR": 7.8}}
    )
    return BuiltCase(
        id="case-10-currency-multi",
        title="多币种不一致（2 行 EUR + 2 行 USD，按 7.8 / 7.1 折算后一致）",
        anchor=False,
        known_root_cause=(
            "2 行左表 CNY（780.00 / 390.00）对右表 EUR（100.00 / 50.00，汇率 7.8），"
            "2 行左表 CNY（355.00 / 213.00）对右表 USD（50.00 / 30.00，汇率 7.1）；"
            "折算后金额完全一致，未折算差额 -1508.00。"
        ),
        expected_rule="currency",
        expected_rules=["currency"],
        expected_exit_code=1,
        expected_total_delta=-1508.00,
        expected_abs_delta=1508.00,
        expected_diff={"added": 0, "removed": 0, "changed": 4},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_11_filter_cancelled() -> BuiltCase:
    """左表含 20 行 CANCELLED，右表按状态过滤：filter_membership。"""
    rng = random.Random(1111)
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(100):
        order_id = f"ORD-11{i + 1:03d}"
        ts = _ts(8 + ((i * 5) % 14), rng.randrange(0, 60), rng.randrange(0, 60))
        channel = CHANNELS[i % 4]
        if i < 80:
            status = "PAID" if i < 40 else "SHIPPED"
            amount = _cents_text(rng.randrange(5000, 90001))
        else:
            status = "CANCELLED"
            amount = "150.00"
        row = {
            "order_id": order_id,
            "created_at": ts,
            "status": status,
            "channel": channel,
            "currency": "CNY",
            "amount": amount,
        }
        left.append(row)
        if status != "CANCELLED":
            right.append(dict(row))

    config = _make_config(
        left_filters=["status in ('PAID','SHIPPED','CANCELLED')"],
        right_filters=["status in ('PAID','SHIPPED')"],
    )
    return BuiltCase(
        id="case-11-filter-cancelled",
        title="取消单过滤差异（左表含 20 行 CANCELLED）",
        anchor=False,
        known_root_cause=(
            "左侧导出包含 20 行 status=CANCELLED（渠道/小时分散），右侧按 "
            "status in ('PAID','SHIPPED') 过滤，20 行在右表缺失，合计差额 -3000.00。"
        ),
        expected_rule="filter_membership",
        expected_rules=["filter_membership"],
        expected_exit_code=1,
        expected_total_delta=-3000.00,
        expected_abs_delta=3000.00,
        expected_diff={"added": 0, "removed": 20, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_12_time_window_midnight() -> BuiltCase:
    """左表包含跨日 00:01-00:12 的 8 行，右表按日切缺失：time_window。"""
    rng = random.Random(1212)
    boundary_cents = [21000, 32000, 43000, 15000, 26000, 37000, 18000, 10000]
    assert sum(boundary_cents) == 202000
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(72):
        row = {
            "order_id": f"ORD-12{i + 1:03d}",
            "created_at": _ts(8 + (i % 14), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(rng.randrange(5000, 90001)),
        }
        left.append(row)
        right.append(dict(row))
    for j, cents in enumerate(boundary_cents):
        minute = [1, 2, 4, 6, 8, 9, 10, 12][j]
        left.append(
            {
                "order_id": f"ORD-12B{j + 1:02d}",
                "created_at": _ts(0, minute, rng.randrange(0, 60), day=2),
                "status": "PAID",
                "channel": CHANNELS[j % 4],
                "currency": "CNY",
                "amount": _cents_text(cents),
            }
        )

    config = _make_config(
        left_filters=["created_at < '2026-11-03'"],
        right_filters=["created_at < '2026-11-02'"],
    )
    return BuiltCase(
        id="case-12-time-window-midnight",
        title="日切边界截断（右表缺失 8 行次日 00:01-00:12 订单）",
        anchor=False,
        known_root_cause=(
            "右侧按 2026-11-02 日切截断，左表 8 行 created_at 落在 2026-11-02 00:01-00:12"
            "（均在日切边界 ±15 分钟内），合计差额 -2020.00。"
        ),
        expected_rule="time_window",
        expected_rules=["time_window"],
        expected_exit_code=1,
        expected_total_delta=-2020.00,
        expected_abs_delta=2020.00,
        expected_diff={"added": 0, "removed": 8, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_13_late_arrival_added() -> BuiltCase:
    """右表多出 7 行晚于截止 18:00 的订单（18-19 点分散）：late_arrival。"""
    rng = random.Random(1313)
    extra = [
        ("18:02", 21000),
        ("18:17", 32000),
        ("18:41", 43000),
        ("18:56", 54000),
        ("19:05", 15000),
        ("19:23", 26000),
        ("19:47", 37000),
    ]
    assert sum(cents for _, cents in extra) == 228000
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(60):
        row = {
            "order_id": f"ORD-13{i + 1:03d}",
            "created_at": _ts(8 + (i % 10), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(rng.randrange(5000, 90001)),
        }
        left.append(row)
        right.append(dict(row))
    for j, (clock, cents) in enumerate(extra):
        hour, minute = (int(part) for part in clock.split(":"))
        right.append(
            {
                "order_id": f"ORD-13L{j + 1:02d}",
                "created_at": _ts(hour, minute, rng.randrange(0, 60)),
                "status": "PAID",
                "channel": CHANNELS[j % 4],
                "currency": "CNY",
                "amount": _cents_text(cents),
            }
        )

    config = _make_config(extra_explain={"cutoff": "2026-11-01 18:00:00"})
    return BuiltCase(
        id="case-13-late-arrival-added",
        title="迟到数据新增（右表多出 7 行 18-19 点订单，晚于截止 18:00）",
        anchor=False,
        known_root_cause=(
            "对账截止时刻为 2026-11-01 18:00:00，右表比左表多出 7 行 created_at 落在 "
            "18:02-19:47 的迟到订单，合计差额 +2280.00；差异在 18 点 4 行、19 点 3 行，"
            "不构成单小时 ≥60% 集中。"
        ),
        expected_rule="late_arrival",
        expected_rules=["late_arrival"],
        expected_exit_code=1,
        expected_total_delta=2280.00,
        expected_abs_delta=2280.00,
        expected_diff={"added": 7, "removed": 0, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_14_identical_clean() -> BuiltCase:
    """两侧 30 行完全一致：退出码 0。"""
    rng = random.Random(1414)
    rows: list[dict[str, str]] = []
    for i in range(30):
        rows.append(
            {
                "order_id": f"ORD-14{i + 1:03d}",
                "created_at": _ts(8 + (i % 10), rng.randrange(0, 60), rng.randrange(0, 60)),
                "status": "PAID" if i % 2 else "SHIPPED",
                "channel": CHANNELS[i % 4],
                "currency": "CNY",
                "amount": _cents_text(rng.randrange(2000, 90001)),
            }
        )
    right = [dict(row) for row in rows]
    config = _make_config()
    return BuiltCase(
        id="case-14-identical-clean",
        title="完全一致（30 行两侧无差异）",
        anchor=False,
        known_root_cause="两侧 30 行完全一致，无任何差异。",
        expected_rule=None,
        expected_rules=[],
        expected_exit_code=0,
        expected_total_delta=0.00,
        expected_abs_delta=0.00,
        expected_diff={"added": 0, "removed": 0, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=rows,
        right_rows=right,
        config=config,
    )


def case_15_random_unexplained() -> BuiltCase:
    """随机差异（15 新增 / 25 缺失 / 20 变更），7 条规则均不命中：防误报。"""
    rng = random.Random(1515)
    base_count = 90
    base_rows: list[dict[str, str]] = []
    base_cents: list[int] = []
    for i in range(base_count):
        cents = rng.randrange(5000, 150001)
        base_cents.append(cents)
        base_rows.append(
            {
                "order_id": f"ORD-15{i + 1:03d}",
                "created_at": _ts(8 + ((i * 7) % 15), rng.randrange(0, 60), rng.randrange(0, 60)),
                "status": ["PAID", "SHIPPED", "REFUNDED"][i % 3],
                "channel": CHANNELS[i % 4],
                "currency": "CNY",
                "amount": _cents_text(cents),
            }
        )
    picked = rng.sample(range(base_count), 45)
    changed_indices = sorted(picked[:20])
    removed_indices = sorted(picked[20:])
    changed_set = set(changed_indices)
    removed_set = set(removed_indices)
    changed_deltas: dict[int, int] = {}
    total_abs_cents = 0
    net_cents = 0
    for i in changed_indices:
        delta = rng.choice([-1, 1]) * rng.randrange(500, 50001)
        if base_cents[i] + delta < 100:
            delta = abs(delta)
        changed_deltas[i] = delta
        total_abs_cents += abs(delta)
        net_cents += delta
    added_rows: list[dict[str, str]] = []
    for j in range(15):
        cents = rng.randrange(2000, 90001)
        added_rows.append(
            {
                "order_id": f"ORD-15X{j + 1:02d}",
                "created_at": _ts(8 + ((j * 5) % 15), rng.randrange(0, 60), rng.randrange(0, 60)),
                "status": ["PAID", "SHIPPED", "REFUNDED"][j % 3],
                "channel": CHANNELS[j % 4],
                "currency": "CNY",
                "amount": _cents_text(cents),
            }
        )
        total_abs_cents += cents
        net_cents += cents
    right_rows: list[dict[str, str]] = []
    for i, row in enumerate(base_rows):
        if i in removed_set:
            total_abs_cents += base_cents[i]
            net_cents -= base_cents[i]
            continue
        if i in changed_set:
            right_rows.append(dict(row, amount=_cents_text(base_cents[i] + changed_deltas[i])))
        else:
            right_rows.append(dict(row))
    right_rows.extend(added_rows)

    # 防误报自检：差异行的 status / channel / 小时最大占比均必须 < 60%
    diff_left_rows = [base_rows[i] for i in changed_indices + removed_indices]
    for column in ("status", "channel"):
        counts = Counter(row[column] for row in diff_left_rows)
        assert max(counts.values()) / len(diff_left_rows) < 0.6, (column, counts)
    hour_counts = Counter(row["created_at"][11:13] for row in diff_left_rows)
    assert max(hour_counts.values()) / len(diff_left_rows) < 0.6, hour_counts

    config = _make_config()
    return BuiltCase(
        id="case-15-random-unexplained",
        title="随机差异无明确归因（防误报：7 条规则均不应命中）",
        anchor=False,
        known_root_cause=(
            "15 行右表新增、25 行右表缺失、20 行金额随机变更（单行 |差额| ≥ 5.00）；"
            "差异在状态/渠道/小时上分散（最大占比 <60%），无重复键、无粒度拆分、"
            "无币种/舍入/迟到特征，属于无法归因的残余差异。"
        ),
        expected_rule=None,
        expected_rules=[],
        expected_exit_code=1,
        expected_total_delta=_cents_float(net_cents),
        expected_abs_delta=_cents_float(total_abs_cents),
        expected_diff={"added": 15, "removed": 25, "changed": 20},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=[dict(row) for row in base_rows],
        right_rows=right_rows,
        config=config,
        notes="用于验证归因引擎不会把随机差异硬凑成候选归因；expected_rules 为空。",
    )


def case_16_mixed_filter_rounding() -> BuiltCase:
    """混合归因：15 行 REFUNDED 缺失（filter_membership）+ 8 行微小舍入（rounding）。"""
    rng = random.Random(1616)
    rounding_indices = [2, 6, 10, 14, 18, 22, 26, 30]
    rounding_deltas = [1, 1, 1, 1, -1, -1, -1, -1]
    delta_map = dict(zip(rounding_indices, rounding_deltas, strict=True))
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(70):
        order_id = f"ORD-16{i + 1:03d}"
        ts = _ts(8 + ((i * 5) % 14), rng.randrange(0, 60), rng.randrange(0, 60))
        channel = CHANNELS[i % 4]
        if i >= 55:
            left.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": "REFUNDED",
                    "channel": channel,
                    "currency": "CNY",
                    "amount": "300.00",
                }
            )
            continue
        base_cents = rng.randrange(5000, 90001)
        row = {
            "order_id": order_id,
            "created_at": ts,
            "status": "PAID" if i % 2 else "SHIPPED",
            "channel": channel,
            "currency": "CNY",
            "amount": _cents_text(base_cents),
        }
        left.append(row)
        right.append(dict(row, amount=_cents_text(base_cents + delta_map.get(i, 0))))

    config = _make_config(
        abs_tolerance=0.0,
        rel_tolerance=0.0,
        decimal_places=None,
        left_filters=["status in ('PAID','SHIPPED','REFUNDED')"],
        right_filters=["status in ('PAID','SHIPPED')"],
    )
    return BuiltCase(
        id="case-16-mixed-filter-rounding",
        title="混合归因：取消单过滤（15 行，-4500）+ 舍入差异（8 行，绝对 0.08）",
        anchor=False,
        known_root_cause=(
            "左侧含 15 行 REFUNDED 被右表过滤（净差额 -4500.00）；另有 8 行 0.01 级舍入差异"
            "（净差额 0.00、绝对差额 0.08）。首要归因为 filter_membership，其次 rounding。"
        ),
        expected_rule="filter_membership",
        expected_rules=["filter_membership", "rounding"],
        expected_exit_code=1,
        expected_total_delta=-4500.00,
        expected_abs_delta=4500.08,
        expected_diff={"added": 0, "removed": 15, "changed": 8},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_17_mixed_time_currency() -> BuiltCase:
    """混合归因：6 行 23 点缺失（time_window，-2400）+ 2 行 USD 币种（currency，-1830）。"""
    rng = random.Random(1717)
    late_cents = [42000, 38000, 35000, 45000, 40000, 40000]
    assert sum(late_cents) == 240000
    late_minutes = [10, 18, 27, 36, 45, 54]
    currency_rows: dict[int, tuple[str, str]] = {8: ("1420.00", "200.00"), 18: ("710.00", "100.00")}
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(58):
        order_id = f"ORD-17{i + 1:03d}"
        ts = _ts(8 + ((i * 5) % 13), rng.randrange(0, 60), rng.randrange(0, 60))
        channel = CHANNELS[i % 4]
        if i in currency_rows:
            cny, usd = currency_rows[i]
            left.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": "PAID",
                    "channel": channel,
                    "currency": "CNY",
                    "amount": cny,
                }
            )
            right.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": "PAID",
                    "channel": channel,
                    "currency": "USD",
                    "amount": usd,
                }
            )
        else:
            row = {
                "order_id": order_id,
                "created_at": ts,
                "status": "PAID",
                "channel": channel,
                "currency": "CNY",
                "amount": _cents_text(rng.randrange(5000, 90001)),
            }
            left.append(row)
            right.append(dict(row))
    for j, cents in enumerate(late_cents):
        left.append(
            {
                "order_id": f"ORD-17L{j + 1:02d}",
                "created_at": _ts(23, late_minutes[j], rng.randrange(0, 60)),
                "status": "PAID",
                "channel": CHANNELS[j % 4],
                "currency": "CNY",
                "amount": _cents_text(cents),
            }
        )

    config = _make_config(extra_explain={"base_currency": "CNY", "exchange_rates": {"USD": 7.1}})
    return BuiltCase(
        id="case-17-mixed-time-currency",
        title="混合归因：23 点截断（6 行，-2400）+ USD 币种（2 行，-1830）",
        anchor=False,
        known_root_cause=(
            "右侧缺失 6 行 23:10-23:54 的订单（time_window，差额 -2400.00）；"
            "另有 2 行左表 CNY 对右表 USD（1420.00↔200.00、710.00↔100.00，汇率 7.1，"
            "currency，差额 -1830.00）。首要归因为 time_window，其次 currency。"
        ),
        expected_rule="time_window",
        expected_rules=["time_window", "currency"],
        expected_exit_code=1,
        expected_total_delta=-4230.00,
        expected_abs_delta=4230.00,
        expected_diff={"added": 0, "removed": 6, "changed": 2},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_18_multi_value_currency() -> BuiltCase:
    """多值列 + 币种：amount 与 fee 两对值列在 4 行 USD 上同时不一致：currency。"""
    rng = random.Random(1818)
    columns = BASE_COLUMNS + ["fee"]
    special: dict[int, tuple[str, str, str, str]] = {
        4: ("710.00", "71.00", "100.00", "10.00"),
        10: ("1420.00", "142.00", "200.00", "20.00"),
        16: ("355.00", "35.50", "50.00", "5.00"),
        21: ("213.00", "21.30", "30.00", "3.00"),
    }
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(26):
        order_id = f"ORD-18{i + 1:03d}"
        ts = _ts(8 + ((i * 5) % 14), rng.randrange(0, 60), rng.randrange(0, 60))
        channel = CHANNELS[i % 4]
        status = "PAID" if i % 2 else "SHIPPED"
        if i in special:
            amount, fee, right_amount, right_fee = special[i]
            left.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": status,
                    "channel": channel,
                    "currency": "CNY",
                    "amount": amount,
                    "fee": fee,
                }
            )
            right.append(
                {
                    "order_id": order_id,
                    "created_at": ts,
                    "status": status,
                    "channel": channel,
                    "currency": "USD",
                    "amount": right_amount,
                    "fee": right_fee,
                }
            )
        else:
            row = {
                "order_id": order_id,
                "created_at": ts,
                "status": status,
                "channel": channel,
                "currency": "CNY",
                "amount": _cents_text(rng.randrange(5000, 90001)),
                "fee": _cents_text(rng.randrange(0, 3000)),
            }
            left.append(row)
            right.append(dict(row))

    config = _make_config(
        left_values=("amount", "fee"),
        right_values=("amount", "fee"),
        extra_explain={"base_currency": "CNY", "exchange_rates": {"USD": 7.1}},
    )
    return BuiltCase(
        id="case-18-multi-value-currency",
        title="多值列 + 币种（amount 与 fee 两对值列在 4 行 USD 上同时不同）",
        anchor=False,
        known_root_cause=(
            "4 行左表 CNY 对右表 USD（汇率 7.1）：amount 主值列折算后一致"
            "（710↔100、1420↔200、355↔50、213↔30），fee 副值列同样折算后一致"
            "（71↔10、142↔20、35.5↔5、21.3↔3）；未折算 amount 差额 -2318.00、"
            "fee 差额 -231.80，每行产生 2 个 ColumnChange。"
        ),
        expected_rule="currency",
        expected_rules=["currency"],
        expected_exit_code=1,
        expected_total_delta=-2318.00,
        expected_abs_delta=2318.00,
        expected_diff={"added": 0, "removed": 0, "changed": 4},
        left_columns=columns,
        right_columns=columns,
        left_rows=left,
        right_rows=right,
        config=config,
    )


def case_19_fuzzy_key_typos() -> BuiltCase:
    """fuzzy 主键 + 归一化：20 行 exact + 5 对单字符差异近似主键，全部一致 → 退出码 0。"""
    rng = random.Random(1919)
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(20):
        row = {
            "order_id": f"  ＣＵＳＴ-20261101-{i:04d} ",
            "created_at": _ts(8 + (i % 10), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(rng.randrange(5000, 90001)),
        }
        left.append(row)
        right.append(dict(row, order_id=f"cust-20261101-{i:04d}"))
    for j in range(5):
        row = {
            "order_id": f"  ＣＵＳＴ-20261101-X00{j} ",
            "created_at": _ts(9 + j, rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "SHIPPED",
            "channel": CHANNELS[j % 4],
            "currency": "CNY",
            "amount": _cents_text(rng.randrange(5000, 90001)),
        }
        left.append(row)
        right.append(dict(row, order_id=f"cust-20261101-y00{j}"))

    config = _make_config(key_mode="fuzzy", normalize=["trim", "width", "case"])
    return BuiltCase(
        id="case-19-fuzzy-key-typos",
        title="fuzzy 近似主键 + 归一化（5 对单字符差异主键按 ≥90 相似度配对，全一致）",
        anchor=False,
        known_root_cause=(
            "20 行主键经 trim/width/case 归一化后完全一致；另 5 行左表主键为 "
            "CUST-20261101-X000..X004，右表为 CUST-20261101-Y000..Y004（单字符差异，"
            "相似度 94.4 ≥ 90），按 fuzzy 模式配对后金额一致，无差异，退出码 0。"
        ),
        expected_rule=None,
        expected_rules=[],
        expected_exit_code=0,
        expected_total_delta=0.00,
        expected_abs_delta=0.00,
        expected_diff={"added": 0, "removed": 0, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
        notes="验证 fuzzy 匹配器与 trim/width/case 归一化协同；全部配对成功时为退出码 0。",
    )


def case_20_dedup_triple_copies() -> BuiltCase:
    """右表 9 个主键各出现 3 行（整行相同），左表各 1 行：dedup_key。"""
    rng = random.Random(2020)
    dup_indices = [3, 8, 14, 19, 25, 30, 36, 41, 47]
    amount_cents = [rng.randrange(4000, 90001) for _ in range(50)]
    left: list[dict[str, str]] = []
    right: list[dict[str, str]] = []
    for i in range(50):
        row = {
            "order_id": f"ORD-20{i + 1:03d}",
            "created_at": _ts(8 + ((i * 5) % 14), rng.randrange(0, 60), rng.randrange(0, 60)),
            "status": "PAID" if i % 2 else "SHIPPED",
            "channel": CHANNELS[i % 4],
            "currency": "CNY",
            "amount": _cents_text(amount_cents[i]),
        }
        left.append(row)
        right.append(dict(row))
        if i in dup_indices:
            right.append(dict(row))
            right.append(dict(row))
    dup_sum = sum(amount_cents[i] for i in dup_indices)

    config = _make_config()
    return BuiltCase(
        id="case-20-dedup-triple-copies",
        title="去重键不一致升级版（右表 9 个主键各重复 2 行，共 3 行）",
        anchor=False,
        known_root_cause=(
            "右表有 9 个 order_id 各出现 3 行（整行完全相同），左表各 1 行；"
            f"右表多出的 2 份合计贡献 +{_cents_text(2 * dup_sum)}，行级绝对差额 "
            f"{_cents_text(4 * dup_sum)}（9 行缺失 + 27 行新增）。"
        ),
        expected_rule="dedup_key",
        expected_rules=["dedup_key"],
        expected_exit_code=1,
        expected_total_delta=_cents_float(2 * dup_sum),
        expected_abs_delta=_cents_float(4 * dup_sum),
        expected_diff={"added": 27, "removed": 9, "changed": 0},
        left_columns=BASE_COLUMNS,
        right_columns=BASE_COLUMNS,
        left_rows=left,
        right_rows=right,
        config=config,
        notes="重复键的状态/渠道/小时最大占比均 <60%，用于区分 dedup_key 与 filter_membership。",
    )


CASE_BUILDERS = [
    case_01_refund_filter,
    case_02_time_window_eod,
    case_03_rounding,
    case_04_currency_usd,
    case_05_grain_split,
    case_06_late_arrival_cutoff,
    case_07_dedup_duplicates,
    case_08_grain_two_way,
    case_09_rounding_small,
    case_10_currency_multi,
    case_11_filter_cancelled,
    case_12_time_window_midnight,
    case_13_late_arrival_added,
    case_14_identical_clean,
    case_15_random_unexplained,
    case_16_mixed_filter_rounding,
    case_17_mixed_time_currency,
    case_18_multi_value_currency,
    case_19_fuzzy_key_typos,
    case_20_dedup_triple_copies,
]


def _write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_yaml(path: Path, payload: dict[str, Any]) -> None:
    text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=110)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_case(case: BuiltCase) -> None:
    case_dir = BENCH_DIR / case.id
    if case_dir.exists():
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True)
    _write_csv(case_dir / "left.csv", case.left_columns, case.left_rows)
    _write_csv(case_dir / "right.csv", case.right_columns, case.right_rows)
    _write_yaml(case_dir / "config.yaml", case.config)
    meta: dict[str, Any] = {
        "id": case.id,
        "title": case.title,
        "anchor": case.anchor,
        "known_root_cause": case.known_root_cause,
        "expected_rule": case.expected_rule,
        "expected_rules": case.expected_rules,
        "expected_exit_code": case.expected_exit_code,
        "expected_total_delta": case.expected_total_delta,
        "expected_abs_delta": case.expected_abs_delta,
        "expected_diff": case.expected_diff,
    }
    if case.notes:
        meta["notes"] = case.notes
    _write_yaml(case_dir / "case.yaml", meta)


def write_readme(cases: list[BuiltCase]) -> None:
    lines = [
        "# 合成对账基准（examples/benchmarks）",
        "",
        "> 全部数据由 `scripts/generate_benchmarks.py` 程序合成，是虚拟订单，不含任何企业真实数据。",
        "> 每个 case 目录包含 `left.csv`、`right.csv`、`config.yaml` 与 `case.yaml`（已知根因与期望结果）。",
        ">",
        "> 另有两组独立的业务示例：[GMV 对账（过滤 + 币种）](../gmv-recon/README.md) 与",
        "> [订单粒度对账（列名映射 + 粒度）](../orders-recon/README.md)。",
        "",
        "运行单个用例：",
        "",
        "```powershell",
        "recon-diff compare --left examples/benchmarks/<case>/left.csv `",
        "  --right examples/benchmarks/<case>/right.csv `",
        "  --config examples/benchmarks/<case>/config.yaml --out out/<case>",
        "```",
        "",
        "| 编号 | 场景 | 已知根因（期望首要归因） | 期望退出码 | 期望差额（右−左） | 期望差异行（新增/缺失/变更） |",
        "|---|---|---|---|---|---|",
    ]
    for case in cases:
        diff = case.expected_diff
        lines.append(
            f"| `{case.id}` | {case.title} | `{case.expected_rule or '—'}` | "
            f"{case.expected_exit_code} | {case.expected_total_delta:+.2f} | "
            f"{diff['added']} / {diff['removed']} / {diff['changed']} |"
        )
    lines.append("")
    (BENCH_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> None:
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    cases = [builder() for builder in CASE_BUILDERS]
    for case in cases:
        write_case(case)
        print(f"written {case.id}: left={len(case.left_rows)} right={len(case.right_rows)}")
    write_readme(cases)
    print(f"total cases: {len(cases)}")


if __name__ == "__main__":
    main()
