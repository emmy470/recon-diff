"""行级差异引擎：读取/接收两张表，按主键对齐、比较值列，产出 DiffResult 与归因上下文。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pandas as pd

from recon_diff.align import (
    KeySpec,
    build_keys,
    canonical_category,
    display_key,
    format_datetime,
    is_null,
    match_keys,
    parse_datetime,
    parse_decimal,
)
from recon_diff.compare.tolerance import ToleranceSpec, compare_values, decimal_to_float
from recon_diff.config import CompareOptions, build_explain_context
from recon_diff.errors import ConfigError
from recon_diff.io.readers import LoadedTable, read_table
from recon_diff.io.sources import duckdb_available
from recon_diff.models import (
    ColumnChange,
    DiffResult,
    ExplainContext,
    RowChange,
    RowRef,
    SideProfile,
    ValuePair,
)

MAX_PROFILE_CATEGORIES = 50
_NUMERIC_SAMPLE_SIZE = 200
ZERO = Decimal(0)
AUTO_STREAM_THRESHOLD_BYTES = 32 * 1024 * 1024
_STREAMABLE_SUFFIXES: tuple[str, ...] = (
    ".csv",
    ".tsv",
    ".parquet",
    ".duckdb",
    ".ddb",
)


@dataclass
class CompareRun:
    """一次对账的完整产物：差异结果、归因上下文、合并参数与读取的两张表。"""

    result: DiffResult
    context: ExplainContext
    options: CompareOptions
    left_table: LoadedTable
    right_table: LoadedTable


def _check_columns(
    side_label: str,
    available: Sequence[str],
    required: Sequence[str],
    kind: str,
) -> None:
    available_set = set(available)
    missing = [column for column in required if column not in available_set]
    if missing:
        raise ConfigError(
            f"{side_label}缺少{kind}: {', '.join(missing)}（可用列: {', '.join(available)}）"
        )


def _values_look_numeric(values: Iterable[Any]) -> bool:
    """抽样判断列是否整体为数值（至少出现一个非空数值，且样本内全部可解析）。"""
    seen = 0
    for raw in values:
        if is_null(raw):
            continue
        if parse_decimal(raw) is None:
            return False
        seen += 1
        if seen >= _NUMERIC_SAMPLE_SIZE:
            break
    return seen > 0


def _column_looks_numeric(series: pd.Series) -> bool:
    return _values_look_numeric(series.array)


def resolve_value_pairs_from_columns(
    left_columns: Sequence[str],
    right_columns: Sequence[str],
    options: CompareOptions,
    *,
    left_numeric: Mapping[str, bool],
    right_numeric: Mapping[str, bool],
) -> list[ValuePair]:
    """按列清单与数值探测结果确定值列配对（供内存与流式引擎共用）。"""
    left_values = options.left_value_columns
    right_values = options.right_value_columns
    if (left_values is None) != (right_values is None):
        raise ConfigError(
            "left.value_columns 与 right.value_columns 必须同时声明（或都留空自动推断）"
        )
    if left_values is not None and right_values is not None:
        if len(left_values) != len(right_values):
            raise ConfigError(
                "左表与右表的值列数量必须一致"
                f"（左 {len(left_values)} 列，右 {len(right_values)} 列）"
            )
        _check_columns("左表", left_columns, left_values, "值列")
        _check_columns("右表", right_columns, right_values, "值列")
        return [
            ValuePair(left_column, right_column)
            for left_column, right_column in zip(left_values, right_values, strict=True)
        ]

    key_set = set(options.key_columns)
    right_set = set(right_columns)
    common = [column for column in left_columns if column in right_set and column not in key_set]
    if not common:
        raise ConfigError(
            "未找到可比较的值列：左右表没有同名公共列（排除主键列）；"
            "请通过 --value 或配置 left/right.value_columns 指定"
        )
    numeric_columns = {
        column: bool(left_numeric.get(column, False) and right_numeric.get(column, False))
        for column in common
    }
    ordered = [column for column in common if numeric_columns[column]] + [
        column for column in common if not numeric_columns[column]
    ]
    return [ValuePair(column, column) for column in ordered]


def resolve_value_pairs(
    left: LoadedTable,
    right: LoadedTable,
    options: CompareOptions,
) -> list[ValuePair]:
    """确定左右值列的配对：显式声明优先；未声明时自动取同名公共列（排除主键列）。"""
    if options.left_value_columns is not None and options.right_value_columns is not None:
        return resolve_value_pairs_from_columns(
            left.columns,
            right.columns,
            options,
            left_numeric={},
            right_numeric={},
        )
    left_numeric = {column: _column_looks_numeric(left.frame[column]) for column in left.columns}
    right_numeric = {column: _column_looks_numeric(right.frame[column]) for column in right.columns}
    return resolve_value_pairs_from_columns(
        left.columns,
        right.columns,
        options,
        left_numeric=left_numeric,
        right_numeric=right_numeric,
    )


def _build_profile(
    frame: pd.DataFrame,
    columns: Sequence[str],
    key_columns: Sequence[str],
    time_column: str | None,
    tz_name: str | None,
) -> SideProfile:
    """构造单侧轻量画像：低基数分类列取值计数 + 时间列小时分布。"""
    value_counts: dict[str, dict[str, int]] = {}
    key_set = set(key_columns)
    for column in columns:
        if column in key_set or column == time_column or column not in frame.columns:
            continue
        series = frame[column]
        if int(series.nunique(dropna=False)) > MAX_PROFILE_CATEGORIES:
            continue
        raw_counts = series.value_counts(dropna=False)
        merged: dict[str, int] = {}
        for raw_value, count in raw_counts.items():
            value = None if bool(pd.isna(raw_value)) else raw_value
            category = canonical_category(value)
            merged[category] = merged.get(category, 0) + int(count)
        value_counts[str(column)] = merged

    hour_counts: dict[str, int] = {}
    if time_column is not None and time_column in frame.columns:
        cache: dict[str, str | None] = {}
        for raw in frame[time_column].array:
            cache_key = "" if raw is None else str(raw)
            if cache_key not in cache:
                parsed = None if is_null(raw) else parse_datetime(raw, tz_name)
                cache[cache_key] = None if parsed is None else str(parsed.hour)
            hour = cache[cache_key]
            if hour is not None:
                hour_counts[hour] = hour_counts.get(hour, 0) + 1
    return SideProfile(
        row_count=int(len(frame)),
        value_counts=value_counts,
        hour_counts=hour_counts,
    )


def _row_dict(columns: Sequence[str], data: dict[str, list[Any]], index: int) -> dict[str, Any]:
    return {column: data[column][index] for column in columns}


def _row_time(raw: Any, time_column: str | None, tz_name: str | None) -> str | None:
    if time_column is None or is_null(raw):
        return None
    return format_datetime(raw, tz_name)


def _sum_column(values: Sequence[Any]) -> Decimal:
    total = ZERO
    for raw in values:
        if is_null(raw):
            continue
        parsed = parse_decimal(raw)
        if parsed is not None:
            total += parsed
    return total


def _rows_equal(
    left_data: dict[str, list[Any]],
    right_data: dict[str, list[Any]],
    left_index: int,
    right_index: int,
    value_pairs: Sequence[ValuePair],
    tolerance: ToleranceSpec,
) -> bool:
    for pair in value_pairs:
        comparison = compare_values(
            left_data[pair.left][left_index],
            right_data[pair.right][right_index],
            tolerance,
        )
        if not comparison.equal:
            return False
    return True


def _build_changed(
    left_data: dict[str, list[Any]],
    right_data: dict[str, list[Any]],
    left_columns: Sequence[str],
    right_columns: Sequence[str],
    left_index: int,
    right_index: int,
    value_pairs: Sequence[ValuePair],
    tolerance: ToleranceSpec,
    options: CompareOptions,
) -> tuple[RowChange | None, Decimal]:
    changes: list[ColumnChange] = []
    primary_delta = ZERO
    for position, pair in enumerate(value_pairs):
        left_value = left_data[pair.left][left_index]
        right_value = right_data[pair.right][right_index]
        comparison = compare_values(left_value, right_value, tolerance)
        if comparison.equal:
            continue
        column_label = pair.left if pair.left == pair.right else f"{pair.left}→{pair.right}"
        delta_float = decimal_to_float(comparison.delta) if comparison.delta is not None else None
        changes.append(
            ColumnChange(
                column=column_label,
                left_column=pair.left,
                right_column=pair.right,
                left=left_value,
                right=right_value,
                delta=delta_float,
                numeric=comparison.numeric,
            )
        )
        if position == 0 and comparison.delta is not None:
            primary_delta = comparison.delta
    if not changes:
        return None, ZERO

    left_row = _row_dict(left_columns, left_data, left_index)
    right_row = _row_dict(right_columns, right_data, right_index)
    time_left = (
        _row_time(
            left_row.get(options.left_time_column), options.left_time_column, options.left_timezone
        )
        if options.left_time_column is not None
        else None
    )
    time_right = (
        _row_time(
            right_row.get(options.right_time_column),
            options.right_time_column,
            options.right_timezone,
        )
        if options.right_time_column is not None
        else None
    )
    change = RowChange(
        item_id="",
        key=display_key(left_row, options.key_columns),
        left_index=left_index,
        right_index=right_index,
        left=left_row,
        right=right_row,
        changes=changes,
        amount_delta=decimal_to_float(primary_delta),
        time_left=time_left,
        time_right=time_right,
    )
    return change, primary_delta


def build_changed_from_rows(
    left_row: dict[str, Any],
    right_row: dict[str, Any],
    left_index: int,
    right_index: int,
    value_pairs: Sequence[ValuePair],
    tolerance: ToleranceSpec,
    options: CompareOptions,
) -> tuple[RowChange | None, Decimal]:
    """按行字典构造变更项（供内存与流式引擎共用）。"""
    changes: list[ColumnChange] = []
    primary_delta = ZERO
    for position, pair in enumerate(value_pairs):
        left_value = left_row[pair.left]
        right_value = right_row[pair.right]
        comparison = compare_values(left_value, right_value, tolerance)
        if comparison.equal:
            continue
        column_label = pair.left if pair.left == pair.right else f"{pair.left}→{pair.right}"
        delta_float = decimal_to_float(comparison.delta) if comparison.delta is not None else None
        changes.append(
            ColumnChange(
                column=column_label,
                left_column=pair.left,
                right_column=pair.right,
                left=left_value,
                right=right_value,
                delta=delta_float,
                numeric=comparison.numeric,
            )
        )
        if position == 0 and comparison.delta is not None:
            primary_delta = comparison.delta
    if not changes:
        return None, ZERO

    time_left = (
        _row_time(
            left_row.get(options.left_time_column), options.left_time_column, options.left_timezone
        )
        if options.left_time_column is not None
        else None
    )
    time_right = (
        _row_time(
            right_row.get(options.right_time_column),
            options.right_time_column,
            options.right_timezone,
        )
        if options.right_time_column is not None
        else None
    )
    change = RowChange(
        item_id="",
        key=display_key(left_row, options.key_columns),
        left_index=left_index,
        right_index=right_index,
        left=left_row,
        right=right_row,
        changes=changes,
        amount_delta=decimal_to_float(primary_delta),
        time_left=time_left,
        time_right=time_right,
    )
    return change, primary_delta


def rows_equal_from_rows(
    left_row: dict[str, Any],
    right_row: dict[str, Any],
    value_pairs: Sequence[ValuePair],
    tolerance: ToleranceSpec,
) -> bool:
    """按行字典判断所有值列是否在容差内相等。"""
    for pair in value_pairs:
        comparison = compare_values(left_row[pair.left], right_row[pair.right], tolerance)
        if not comparison.equal:
            return False
    return True


def diff_tables(left: LoadedTable, right: LoadedTable, options: CompareOptions) -> CompareRun:
    """对两张已读取的表执行差异计算（不触碰文件系统）。"""
    _check_columns("左表", left.columns, options.key_columns, "主键列")
    _check_columns("右表", right.columns, options.key_columns, "主键列")
    if options.left_time_column is not None:
        _check_columns("左表", left.columns, [options.left_time_column], "时间列")
    if options.right_time_column is not None:
        _check_columns("右表", right.columns, [options.right_time_column], "时间列")
    if options.left_currency_column is not None:
        _check_columns("左表", left.columns, [options.left_currency_column], "币种列")
    if options.right_currency_column is not None:
        _check_columns("右表", right.columns, [options.right_currency_column], "币种列")

    value_pairs = resolve_value_pairs(left, right, options)
    key_spec = KeySpec(options.key_columns, options.normalize)
    left_keys = build_keys(left.frame, key_spec)
    right_keys = build_keys(right.frame, key_spec)
    key_match = match_keys(left_keys, right_keys, mode=options.key_mode)
    tolerance = ToleranceSpec.from_options(
        abs_tolerance=options.abs_tolerance,
        rel_tolerance=options.rel_tolerance,
        null_equal=options.null_equal,
        decimal_places=options.decimal_places,
    )

    left_columns = list(left.columns)
    right_columns = list(right.columns)
    left_data = {column: left.frame[column].tolist() for column in left_columns}
    right_data = {column: right.frame[column].tolist() for column in right_columns}
    key_columns = list(options.key_columns)
    primary_left = value_pairs[0].left
    primary_right = value_pairs[0].right

    left_total = _sum_column(left_data[primary_left])
    right_total = _sum_column(right_data[primary_right])

    def make_row_ref(
        side: str,
        columns: Sequence[str],
        data: dict[str, list[Any]],
        index: int,
    ) -> tuple[RowRef, Decimal]:
        row = _row_dict(columns, data, index)
        amount_column = primary_left if side == "left" else primary_right
        raw_amount = row.get(amount_column)
        amount_dec = None if is_null(raw_amount) else parse_decimal(raw_amount)
        amount_delta = (
            (amount_dec if side == "right" else -amount_dec) if amount_dec is not None else ZERO
        )
        time_column = options.left_time_column if side == "left" else options.right_time_column
        tz_name = options.left_timezone if side == "left" else options.right_timezone
        ref = RowRef(
            item_id="",
            key=display_key(row, key_columns),
            row_index=index,
            data=row,
            amount=decimal_to_float(amount_dec) if amount_dec is not None else None,
            delta=decimal_to_float(amount_delta),
            time=_row_time(row.get(time_column), time_column, tz_name) if time_column else None,
        )
        return ref, amount_delta

    added_items: list[RowRef] = []
    removed_items: list[RowRef] = []
    changed_items: list[RowChange] = []
    unchanged_rows = 0
    matched_rows = 0
    abs_delta_total = ZERO

    for pair in key_match.pairs:
        left_indices = list(pair.left_indices)
        right_indices = list(pair.right_indices)
        if len(left_indices) != len(right_indices):
            # 主键下左右行数不一致（粒度拆分 / 重复键）：全部按未匹配的缺失与新增处理
            for left_index in left_indices:
                ref, delta_dec = make_row_ref("left", left_columns, left_data, left_index)
                removed_items.append(ref)
                abs_delta_total += abs(delta_dec)
            for right_index in right_indices:
                ref, delta_dec = make_row_ref("right", right_columns, right_data, right_index)
                added_items.append(ref)
                abs_delta_total += abs(delta_dec)
            continue

        if len(left_indices) == 1:
            left_index = left_indices[0]
            right_index = right_indices[0]
            matched_rows += 1
            change, primary_delta = _build_changed(
                left_data,
                right_data,
                left_columns,
                right_columns,
                left_index,
                right_index,
                value_pairs,
                tolerance,
                options,
            )
            if change is None:
                unchanged_rows += 1
            else:
                changed_items.append(change)
                abs_delta_total += abs(primary_delta)
            continue

        # 左右行数相等且 > 1：先按值完全相等配对（unchanged），剩余按原顺序配对（changed）
        remaining_right = list(right_indices)
        unmatched_left: list[int] = []
        for left_index in left_indices:
            equal_position: int | None = None
            for position, right_index in enumerate(remaining_right):
                if _rows_equal(
                    left_data,
                    right_data,
                    left_index,
                    right_index,
                    value_pairs,
                    tolerance,
                ):
                    equal_position = position
                    break
            if equal_position is None:
                unmatched_left.append(left_index)
            else:
                remaining_right.pop(equal_position)
                matched_rows += 1
                unchanged_rows += 1
        for left_index, right_index in zip(unmatched_left, remaining_right, strict=True):
            matched_rows += 1
            change, primary_delta = _build_changed(
                left_data,
                right_data,
                left_columns,
                right_columns,
                left_index,
                right_index,
                value_pairs,
                tolerance,
                options,
            )
            if change is None:
                unchanged_rows += 1
            else:
                changed_items.append(change)
                abs_delta_total += abs(primary_delta)

    for group in key_match.left_only:
        for left_index in group.indices:
            ref, delta_dec = make_row_ref("left", left_columns, left_data, left_index)
            removed_items.append(ref)
            abs_delta_total += abs(delta_dec)

    for group in key_match.right_only:
        for right_index in group.indices:
            ref, delta_dec = make_row_ref("right", right_columns, right_data, right_index)
            added_items.append(ref)
            abs_delta_total += abs(delta_dec)

    added_items.sort(key=lambda item: item.row_index)
    removed_items.sort(key=lambda item: item.row_index)
    changed_items.sort(key=lambda item: (item.left_index, item.right_index))
    for position, added_item in enumerate(added_items, start=1):
        added_item.item_id = f"added-{position}"
    for position, removed_item in enumerate(removed_items, start=1):
        removed_item.item_id = f"removed-{position}"
    for position, changed_item in enumerate(changed_items, start=1):
        changed_item.item_id = f"changed-{position}"

    total_amount_delta_dec = right_total - left_total
    if total_amount_delta_dec.is_zero():
        total_amount_delta_dec = ZERO

    total_logical_groups = (
        len(key_match.pairs) + len(key_match.left_only) + len(key_match.right_only)
    )
    unmatched_groups = len(key_match.left_only) + len(key_match.right_only)
    unmatched_key_rate = unmatched_groups / total_logical_groups if total_logical_groups else 0.0

    left_profile = _build_profile(
        left.frame,
        left_columns,
        key_columns,
        options.left_time_column,
        options.left_timezone,
    )
    right_profile = _build_profile(
        right.frame,
        right_columns,
        key_columns,
        options.right_time_column,
        options.right_timezone,
    )

    result = DiffResult(
        left_name=options.left_name,
        right_name=options.right_name,
        left_file=str(options.left_file),
        right_file=str(options.right_file),
        key_columns=key_columns,
        value_pairs=value_pairs,
        total_rows_left=int(len(left.frame)),
        total_rows_right=int(len(right.frame)),
        matched_rows=matched_rows,
        unchanged_rows=unchanged_rows,
        added=added_items,
        removed=removed_items,
        changed=changed_items,
        total_amount_left=decimal_to_float(left_total),
        total_amount_right=decimal_to_float(right_total),
        total_amount_delta=decimal_to_float(total_amount_delta_dec),
        total_abs_delta=decimal_to_float(abs_delta_total),
        unmatched_key_rate=unmatched_key_rate,
        key_mode=options.key_mode,
        left_profile=left_profile,
        right_profile=right_profile,
    )
    context = build_explain_context(
        options,
        value_pairs=value_pairs,
        left_profile=left_profile,
        right_profile=right_profile,
        left_columns=left_columns,
        right_columns=right_columns,
    )
    return CompareRun(
        result=result,
        context=context,
        options=options,
        left_table=left,
        right_table=right,
    )


def run_compare(options: CompareOptions) -> CompareRun:
    """按合并后的选项读取左右文件并执行完整差异比较。"""
    if options.engine == "stream":
        if options.key_mode != "exact":
            raise ConfigError("流式引擎仅支持 exact 主键匹配；fuzzy 请使用 memory 引擎")
        if options.left_block not in ("auto", "none") or options.right_block not in (
            "auto",
            "none",
        ):
            raise ConfigError(
                "流式引擎不支持按序号或坐标选择数据块；请使用 --no-stream（engine: memory）"
            )
        from recon_diff.compare.streaming import stream_compare

        return stream_compare(options)
    if options.engine == "auto" and options.key_mode == "exact" and _auto_stream_needed(options):
        from recon_diff.compare.streaming import stream_compare

        return stream_compare(options)
    left_table = read_table(
        options.left_file,
        sheet=options.left_sheet,
        table=options.left_source_table,
        encoding=options.left_encoding,
        delimiter=options.left_delimiter,
        block=options.left_block,
    )
    right_table = read_table(
        options.right_file,
        sheet=options.right_sheet,
        table=options.right_source_table,
        encoding=options.right_encoding,
        delimiter=options.right_delimiter,
        block=options.right_block,
    )
    return diff_tables(left_table, right_table, options)


def _auto_stream_needed(options: CompareOptions) -> bool:
    if options.left_block != "auto" or options.right_block != "auto":
        return False
    left = options.left_file
    right = options.right_file
    if left.suffix.lower() not in _STREAMABLE_SUFFIXES:
        return False
    if right.suffix.lower() not in _STREAMABLE_SUFFIXES:
        return False
    try:
        total_size = left.stat().st_size + right.stat().st_size
    except OSError:
        return False
    if total_size < AUTO_STREAM_THRESHOLD_BYTES:
        return False
    return duckdb_available()


__all__ = [
    "MAX_PROFILE_CATEGORIES",
    "CompareRun",
    "diff_tables",
    "resolve_value_pairs",
    "run_compare",
]
