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


CASE_BUILDERS = [
    case_01_refund_filter,
    case_02_time_window_eod,
    case_03_rounding,
    case_04_currency_usd,
    case_05_grain_split,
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
