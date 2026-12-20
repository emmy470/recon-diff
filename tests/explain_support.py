"""归因规则单测的共用构造器（不从生产代码导入测试辅助）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from recon_diff.align import canonical_category, parse_datetime
from recon_diff.compare import CompareRun, run_compare
from recon_diff.config import load_config, resolve_compare_options
from recon_diff.models import (
    ColumnChange,
    DiffItem,
    DiffKind,
    ExplainContext,
    ExplainSettings,
    SideProfile,
    ValuePair,
)

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "examples" / "benchmarks"


def profile_from_rows(
    rows: list[dict[str, Any]],
    *,
    key_columns: tuple[str, ...] = ("order_id",),
    time_column: str | None = "created_at",
    timezone: str | None = "Asia/Shanghai",
    max_categories: int = 50,
) -> SideProfile:
    """按 diff 引擎 SideProfile 的口径从行数据构造画像。"""
    value_counts: dict[str, dict[str, int]] = {}
    columns = list(rows[0].keys()) if rows else []
    for column in columns:
        if column in key_columns or column == time_column:
            continue
        counts: dict[str, int] = {}
        for row in rows:
            category = canonical_category(row.get(column))
            counts[category] = counts.get(category, 0) + 1
        if len(counts) <= max_categories:
            value_counts[column] = counts
    hour_counts: dict[str, int] = {}
    if time_column is not None:
        for row in rows:
            parsed = parse_datetime(row.get(time_column), timezone)
            if parsed is not None:
                hour = str(parsed.hour)
                hour_counts[hour] = hour_counts.get(hour, 0) + 1
    return SideProfile(row_count=len(rows), value_counts=value_counts, hour_counts=hour_counts)


def make_item(
    item_id: str,
    kind: DiffKind,
    *,
    delta: float,
    key: str | None = None,
    left: dict[str, Any] | None = None,
    right: dict[str, Any] | None = None,
    time_left: str | None = None,
    time_right: str | None = None,
    changes: tuple[ColumnChange, ...] | list[ColumnChange] = (),
) -> DiffItem:
    return DiffItem(
        item_id=item_id,
        kind=kind,
        key=key or f"{kind}-{item_id}",
        left_index=0 if left is not None else None,
        right_index=0 if right is not None else None,
        left=left,
        right=right,
        delta=delta,
        time_left=time_left,
        time_right=time_right,
        changes=tuple(changes),
    )


def make_context(
    items: list[DiffItem],
    *,
    left_rows: list[dict[str, Any]] | None = None,
    right_rows: list[dict[str, Any]] | None = None,
    value_pairs: list[ValuePair] | None = None,
    left_time: str | None = "created_at",
    right_time: str | None = "created_at",
    left_tz: str | None = "Asia/Shanghai",
    right_tz: str | None = "Asia/Shanghai",
    left_currency: str | None = "currency",
    right_currency: str | None = "currency",
    filters_left: list[str] | None = None,
    filters_right: list[str] | None = None,
    settings: ExplainSettings | None = None,
    left_profile: SideProfile | None = None,
    right_profile: SideProfile | None = None,
) -> ExplainContext:
    if left_rows is None:
        left_rows = [item.left for item in items if item.left is not None]
    if right_rows is None:
        right_rows = [item.right for item in items if item.right is not None]
    if value_pairs is None:
        value_pairs = [ValuePair("amount", "amount")]
    if left_profile is None:
        left_profile = profile_from_rows(left_rows, time_column=left_time, timezone=left_tz)
    if right_profile is None:
        right_profile = profile_from_rows(right_rows, time_column=right_time, timezone=right_tz)
    left_columns = list(left_rows[0].keys()) if left_rows else []
    right_columns = list(right_rows[0].keys()) if right_rows else []
    return ExplainContext(
        left_name="左表",
        right_name="右表",
        key_columns=["order_id"],
        value_pairs=value_pairs,
        time_column_left=left_time,
        time_column_right=right_time,
        timezone_left=left_tz,
        timezone_right=right_tz,
        currency_column_left=left_currency,
        currency_column_right=right_currency,
        filters_left=list(filters_left or []),
        filters_right=list(filters_right or []),
        abs_tolerance=0.01,
        rel_tolerance=0.0,
        decimal_places=2,
        settings=settings or ExplainSettings(),
        left_profile=left_profile,
        right_profile=right_profile,
        left_columns=left_columns,
        right_columns=right_columns,
    )


def load_benchmark(case_id: str) -> CompareRun:
    case_dir = BENCH_DIR / case_id
    config = load_config(case_dir / "config.yaml")
    options = resolve_compare_options(
        config, left=case_dir / "left.csv", right=case_dir / "right.csv"
    )
    return run_compare(options)


__all__: list[str] = [
    "BENCH_DIR",
    "ROOT",
    "load_benchmark",
    "make_context",
    "make_item",
    "profile_from_rows",
]
