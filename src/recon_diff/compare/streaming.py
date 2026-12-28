"""大文件精确流式对账引擎：分块读取 → 临时 DuckDB 暂存排序 → 按键归并比较。

与内存引擎（``diff_tables``）保持相同的差异语义：
- 主键归一化与重复键配对规则一致；
- 容差、空值、舍入、画像（低基数分类计数与小时分布）一致；
- 不把左右两张全表同时装入内存；内存占用主要为当前分块与差异结果本身。
"""

from __future__ import annotations

import contextlib
import json
import tempfile
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from recon_diff.align import (
    KeySpec,
    canonical_category,
    display_key,
    format_datetime,
    is_null,
    normalize_key_value,
    parse_datetime,
    parse_decimal,
)
from recon_diff.compare.differ import (
    MAX_PROFILE_CATEGORIES,
    CompareRun,
    _check_columns,
    build_changed_from_rows,
    resolve_value_pairs_from_columns,
    rows_equal_from_rows,
)
from recon_diff.compare.tolerance import ToleranceSpec, decimal_to_float
from recon_diff.config import CompareOptions, build_explain_context
from recon_diff.errors import ConfigError, InputError
from recon_diff.io.readers import LoadedTable
from recon_diff.io.sources import (
    CSVStreamSource,
    DuckDBSource,
    load_duckdb,
    open_stream_source,
)
from recon_diff.models import DiffResult, RowChange, RowRef, SideProfile, ValuePair

ZERO = Decimal(0)
_STREAM_BATCH_SIZE = 20_000
_STREAM_MEMORY_LIMIT = "512MB"
_NUMERIC_SAMPLE_SIZE = 200
_TIME_CACHE_LIMIT = 4096
_Source = CSVStreamSource | DuckDBSource


class _ProfileBuilder:
    """流式构造与 ``diff_tables._build_profile`` 同口径的轻量画像。"""

    def __init__(
        self,
        columns: Sequence[str],
        key_columns: Sequence[str],
        time_column: str | None,
        tz_name: str | None,
    ) -> None:
        key_set = set(key_columns)
        self._column_index = {column: index for index, column in enumerate(columns)}
        self._columns_order = [
            column for column in columns if column not in key_set and column != time_column
        ]
        self._raw_counts: dict[str, dict[str, int] | None] = {
            column: {} for column in self._columns_order
        }
        self._time_index = self._column_index.get(time_column) if time_column else None
        self._tz_name = tz_name
        self._hour_counts: dict[str, int] = {}
        self._time_cache: dict[str, str | None] = {}
        self.row_count = 0

    def update(self, cells: Sequence[str]) -> None:
        self.row_count += 1
        for column in self._columns_order:
            counts = self._raw_counts[column]
            if counts is None:
                continue
            value = cells[self._column_index[column]]
            if value in counts:
                counts[value] += 1
            elif len(counts) >= MAX_PROFILE_CATEGORIES:
                self._raw_counts[column] = None
            else:
                counts[value] = 1
        if self._time_index is not None:
            raw = cells[self._time_index]
            if raw in self._time_cache:
                hour = self._time_cache[raw]
            else:
                if len(self._time_cache) >= _TIME_CACHE_LIMIT:
                    self._time_cache.clear()
                parsed = None if is_null(raw) else parse_datetime(raw, self._tz_name)
                hour = None if parsed is None else str(parsed.hour)
                self._time_cache[raw] = hour
            if hour is not None:
                self._hour_counts[hour] = self._hour_counts.get(hour, 0) + 1

    def finish(self) -> SideProfile:
        value_counts: dict[str, dict[str, int]] = {}
        for column in self._columns_order:
            raw_counts = self._raw_counts[column]
            if raw_counts is None:
                continue
            merged: dict[str, int] = {}
            for raw_value, count in sorted(raw_counts.items(), key=lambda item: -item[1]):
                category = canonical_category(raw_value)
                merged[category] = merged.get(category, 0) + count
            value_counts[column] = merged
        return SideProfile(
            row_count=self.row_count,
            value_counts=value_counts,
            hour_counts=dict(self._hour_counts),
        )


class _NumericTracker:
    """按 ``diff_tables`` 的 200 个非空样本规则流式判断列是否数值。"""

    def __init__(self, columns: Sequence[str], tracked: Sequence[str]) -> None:
        index = {column: position for position, column in enumerate(columns)}
        self._index = {column: index[column] for column in tracked}
        self._seen: dict[str, int] = {column: 0 for column in tracked}
        self._result: dict[str, bool | None] = {column: None for column in tracked}
        self._pending = len(tracked)

    def update(self, cells: Sequence[str]) -> None:
        if self._pending == 0:
            return
        for column, position in self._index.items():
            if self._result[column] is not None:
                continue
            raw = cells[position]
            if is_null(raw):
                continue
            if parse_decimal(raw) is None:
                self._result[column] = False
                self._pending -= 1
                continue
            self._seen[column] += 1
            if self._seen[column] >= _NUMERIC_SAMPLE_SIZE:
                self._result[column] = True
                self._pending -= 1

    def finish(self) -> dict[str, bool]:
        return {
            column: (
                bool(self._result[column])
                if self._result[column] is not None
                else self._seen[column] > 0
            )
            for column in self._index
        }


def _json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _stage_side(
    conn: Any,
    table_name: str,
    source: _Source,
    *,
    key_spec: KeySpec,
    key_indices: Sequence[int],
    profile: _ProfileBuilder,
    numeric_tracker: _NumericTracker | None,
    batch_size: int = _STREAM_BATCH_SIZE,
) -> int:
    columns = source.columns
    column_count = len(columns)
    row_index = 0
    conn.execute("BEGIN")
    try:
        for batch in source.iter_row_batches(batch_size):
            staged: list[tuple[str, int, str]] = []
            for cells in batch:
                if len(cells) != column_count:
                    raise InputError(
                        f"第 {row_index + 1} 行有 {len(cells)} 个字段，"
                        f"与表头 {column_count} 列不一致",
                        path=str(source.path),
                    )
                key_parts = tuple(
                    normalize_key_value(cells[position], key_spec.normalize)
                    for position in key_indices
                )
                staged.append((_json_compact(list(key_parts)), row_index, _json_compact(cells)))
                profile.update(cells)
                if numeric_tracker is not None:
                    numeric_tracker.update(cells)
                row_index += 1
            if staged:
                chunk = pd.DataFrame(staged, columns=["key_text", "row_index", "row_values"])
                conn.register("_recon_stream_chunk", chunk)
                try:
                    conn.execute(
                        f"INSERT INTO {table_name} "
                        "SELECT key_text, row_index, row_values FROM _recon_stream_chunk"
                    )
                finally:
                    conn.unregister("_recon_stream_chunk")
        conn.execute("COMMIT")
    except BaseException:
        with contextlib.suppress(Exception):
            conn.execute("ROLLBACK")
        raise
    return row_index


class _SortedRows:
    """按 key_text, row_index 流式拉取排序后的暂存行。"""

    def __init__(self, conn: Any, table_name: str) -> None:
        self._cursor = conn.cursor()
        self._cursor.execute(
            f"SELECT key_text, row_index, row_values FROM {table_name} ORDER BY key_text, row_index"
        )
        self._buffer: list[tuple[Any, ...]] = []
        self._position = 0
        self._current: tuple[Any, ...] | None = None
        self._advance()

    def _advance(self) -> None:
        if self._position >= len(self._buffer):
            self._buffer = self._cursor.fetchmany(_STREAM_BATCH_SIZE)
            self._position = 0
        if not self._buffer:
            self._current = None
            return
        self._current = self._buffer[self._position]
        self._position += 1

    def has_next(self) -> bool:
        return self._current is not None

    def peek_key(self) -> str:
        assert self._current is not None
        return str(self._current[0])

    def pop(self) -> tuple[int, str]:
        assert self._current is not None
        _, row_index, row_values = self._current
        self._advance()
        return int(row_index), str(row_values)

    def close(self) -> None:
        self._cursor.close()


def _collect_group(rows: _SortedRows, key: str) -> list[tuple[int, str]]:
    group: list[tuple[int, str]] = []
    while rows.has_next() and rows.peek_key() == key:
        group.append(rows.pop())
    return group


def _decode_row(columns: Sequence[str], payload: str) -> dict[str, str]:
    values = json.loads(payload)
    if not isinstance(values, list) or len(values) != len(columns):
        raise InputError("流式暂存行结构损坏")
    return dict(zip(columns, values, strict=True))


def _amount_decimal(row: Mapping[str, Any], column: str | None) -> Decimal | None:
    if column is None:
        return None
    raw = row.get(column)
    if is_null(raw):
        return None
    return parse_decimal(raw)


def _row_time(raw: Any, time_column: str | None, tz_name: str | None) -> str | None:
    if time_column is None or is_null(raw):
        return None
    return format_datetime(raw, tz_name)


def _make_row_ref(
    side: str,
    row_index: int,
    row: dict[str, str],
    *,
    options: CompareOptions,
    primary_amount_column: str,
) -> tuple[RowRef, Decimal]:
    amount_dec = _amount_decimal(row, primary_amount_column)
    amount_delta = (
        (amount_dec if side == "right" else -amount_dec) if amount_dec is not None else ZERO
    )
    time_column = options.left_time_column if side == "left" else options.right_time_column
    tz_name = options.left_timezone if side == "left" else options.right_timezone
    raw_time = row.get(time_column) if time_column is not None else None
    ref = RowRef(
        item_id="",
        key=display_key(row, options.key_columns),
        row_index=row_index,
        data=row,
        amount=decimal_to_float(amount_dec) if amount_dec is not None else None,
        delta=decimal_to_float(amount_delta),
        time=_row_time(raw_time, time_column, tz_name) if time_column is not None else None,
    )
    return ref, amount_delta


def _table_stub(source: _Source, *, total_rows: int) -> LoadedTable:
    frame = pd.DataFrame(columns=list(source.columns))
    if isinstance(source, CSVStreamSource):
        return LoadedTable.from_csv(source, frame, total_rows=total_rows)
    return LoadedTable(
        frame=frame,
        columns=list(source.columns),
        path=str(source.path),
        format=source.format,
        table=source.table,
        total_rows=total_rows,
    )


def stream_compare(options: CompareOptions) -> CompareRun:
    """以流式方式读取左右数据并执行精确匹配对账。"""
    if options.key_mode != "exact":
        raise ConfigError("流式引擎仅支持 exact 主键匹配；fuzzy 请使用 memory 引擎")

    left_source = open_stream_source(
        options.left_file,
        table=options.left_source_table,
        encoding=options.left_encoding,
        delimiter=options.left_delimiter,
        block=options.left_block,
    )
    right_source = open_stream_source(
        options.right_file,
        table=options.right_source_table,
        encoding=options.right_encoding,
        delimiter=options.right_delimiter,
        block=options.right_block,
    )
    left_columns = list(left_source.columns)
    right_columns = list(right_source.columns)
    _check_columns("左表", left_columns, options.key_columns, "主键列")
    _check_columns("右表", right_columns, options.key_columns, "主键列")
    if options.left_time_column is not None:
        _check_columns("左表", left_columns, [options.left_time_column], "时间列")
    if options.right_time_column is not None:
        _check_columns("右表", right_columns, [options.right_time_column], "时间列")
    if options.left_currency_column is not None:
        _check_columns("左表", left_columns, [options.left_currency_column], "币种列")
    if options.right_currency_column is not None:
        _check_columns("右表", right_columns, [options.right_currency_column], "币种列")

    explicit_values = (
        options.left_value_columns is not None or options.right_value_columns is not None
    )
    presolved_pairs: list[ValuePair] | None = None
    if explicit_values:
        presolved_pairs = resolve_value_pairs_from_columns(
            left_columns,
            right_columns,
            options,
            left_numeric={},
            right_numeric={},
        )
        common_columns: list[str] = []
    else:
        resolve_value_pairs_from_columns(
            left_columns,
            right_columns,
            options,
            left_numeric={},
            right_numeric={},
        )
        key_set = set(options.key_columns)
        right_set = set(right_columns)
        common_columns = [
            column for column in left_columns if column in right_set and column not in key_set
        ]

    duckdb = load_duckdb()
    key_spec = KeySpec(options.key_columns, options.normalize)
    left_key_indices = [left_columns.index(column) for column in key_spec.columns]
    right_key_indices = [right_columns.index(column) for column in key_spec.columns]
    tolerance = ToleranceSpec.from_options(
        abs_tolerance=options.abs_tolerance,
        rel_tolerance=options.rel_tolerance,
        null_equal=options.null_equal,
        decimal_places=options.decimal_places,
    )
    left_profile_builder = _ProfileBuilder(
        left_columns,
        options.key_columns,
        options.left_time_column,
        options.left_timezone,
    )
    right_profile_builder = _ProfileBuilder(
        right_columns,
        options.key_columns,
        options.right_time_column,
        options.right_timezone,
    )
    left_numeric = _NumericTracker(left_columns, common_columns)
    right_numeric = _NumericTracker(right_columns, common_columns)

    with tempfile.TemporaryDirectory(prefix="recon-diff-stream-") as tmp:
        stage_path = Path(tmp) / "stage.duckdb"
        conn = duckdb.connect(
            str(stage_path),
            config={
                "temp_directory": str(Path(tmp) / "spill"),
                "memory_limit": _STREAM_MEMORY_LIMIT,
                "autoinstall_known_extensions": False,
                "autoload_known_extensions": False,
                "allow_community_extensions": False,
                "allow_unsigned_extensions": False,
            },
        )
        left_rows_cursor: _SortedRows | None = None
        right_rows_cursor: _SortedRows | None = None
        try:
            for table_name in ("left_rows", "right_rows"):
                conn.execute(
                    f"CREATE TABLE {table_name} ("
                    "key_text VARCHAR NOT NULL, "
                    "row_index BIGINT NOT NULL, "
                    "row_values VARCHAR NOT NULL)"
                )
            left_count = _stage_side(
                conn,
                "left_rows",
                left_source,
                key_spec=key_spec,
                key_indices=left_key_indices,
                profile=left_profile_builder,
                numeric_tracker=left_numeric if not explicit_values else None,
            )
            right_count = _stage_side(
                conn,
                "right_rows",
                right_source,
                key_spec=key_spec,
                key_indices=right_key_indices,
                profile=right_profile_builder,
                numeric_tracker=right_numeric if not explicit_values else None,
            )
            if presolved_pairs is not None:
                value_pairs = presolved_pairs
            else:
                value_pairs = resolve_value_pairs_from_columns(
                    left_columns,
                    right_columns,
                    options,
                    left_numeric=left_numeric.finish(),
                    right_numeric=right_numeric.finish(),
                )
            primary_left = value_pairs[0].left
            primary_right = value_pairs[0].right

            left_rows_cursor = _SortedRows(conn, "left_rows")
            right_rows_cursor = _SortedRows(conn, "right_rows")
            added_items: list[RowRef] = []
            removed_items: list[RowRef] = []
            changed_items: list[RowChange] = []
            matched_rows = 0
            unchanged_rows = 0
            abs_delta_total = ZERO
            left_total = ZERO
            right_total = ZERO
            paired_groups = 0
            left_only_groups = 0
            right_only_groups = 0

            def decode_group(
                columns: Sequence[str],
                group: Sequence[tuple[int, str]],
                primary_column: str,
                is_left: bool,
            ) -> list[tuple[int, dict[str, str]]]:
                nonlocal left_total, right_total
                decoded: list[tuple[int, dict[str, str]]] = []
                for row_index, payload in group:
                    row = _decode_row(columns, payload)
                    amount = _amount_decimal(row, primary_column)
                    if amount is not None:
                        if is_left:
                            left_total += amount
                        else:
                            right_total += amount
                    decoded.append((row_index, row))
                return decoded

            while left_rows_cursor.has_next() or right_rows_cursor.has_next():
                left_key = left_rows_cursor.peek_key() if left_rows_cursor.has_next() else None
                right_key = right_rows_cursor.peek_key() if right_rows_cursor.has_next() else None
                if right_key is None or (left_key is not None and left_key < right_key):
                    assert left_key is not None
                    left_only_groups += 1
                    group = _collect_group(left_rows_cursor, left_key)
                    for row_index, row in decode_group(left_columns, group, primary_left, True):
                        ref, delta_dec = _make_row_ref(
                            "left",
                            row_index,
                            row,
                            options=options,
                            primary_amount_column=primary_left,
                        )
                        removed_items.append(ref)
                        abs_delta_total += abs(delta_dec)
                    continue
                if left_key is None or right_key < left_key:
                    right_only_groups += 1
                    group = _collect_group(right_rows_cursor, right_key)
                    for row_index, row in decode_group(right_columns, group, primary_right, False):
                        ref, delta_dec = _make_row_ref(
                            "right",
                            row_index,
                            row,
                            options=options,
                            primary_amount_column=primary_right,
                        )
                        added_items.append(ref)
                        abs_delta_total += abs(delta_dec)
                    continue

                left_group = _collect_group(left_rows_cursor, left_key)
                right_group = _collect_group(right_rows_cursor, right_key)
                paired_groups += 1
                left_decoded = decode_group(left_columns, left_group, primary_left, True)
                right_decoded = decode_group(right_columns, right_group, primary_right, False)
                if len(left_decoded) != len(right_decoded):
                    for row_index, row in left_decoded:
                        ref, delta_dec = _make_row_ref(
                            "left",
                            row_index,
                            row,
                            options=options,
                            primary_amount_column=primary_left,
                        )
                        removed_items.append(ref)
                        abs_delta_total += abs(delta_dec)
                    for row_index, row in right_decoded:
                        ref, delta_dec = _make_row_ref(
                            "right",
                            row_index,
                            row,
                            options=options,
                            primary_amount_column=primary_right,
                        )
                        added_items.append(ref)
                        abs_delta_total += abs(delta_dec)
                    continue

                if len(left_decoded) == 1:
                    left_index, left_row = left_decoded[0]
                    right_index, right_row = right_decoded[0]
                    matched_rows += 1
                    change, primary_delta = build_changed_from_rows(
                        left_row,
                        right_row,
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

                remaining_right = list(right_decoded)
                unmatched_left: list[tuple[int, dict[str, str]]] = []
                for left_index, left_row in left_decoded:
                    equal_position: int | None = None
                    for position, (_, right_row) in enumerate(remaining_right):
                        if rows_equal_from_rows(left_row, right_row, value_pairs, tolerance):
                            equal_position = position
                            break
                    if equal_position is None:
                        unmatched_left.append((left_index, left_row))
                    else:
                        remaining_right.pop(equal_position)
                        matched_rows += 1
                        unchanged_rows += 1
                for (left_index, left_row), (right_index, right_row) in zip(
                    unmatched_left, remaining_right, strict=True
                ):
                    matched_rows += 1
                    change, primary_delta = build_changed_from_rows(
                        left_row,
                        right_row,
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
            total_logical_groups = paired_groups + left_only_groups + right_only_groups
            unmatched_groups = left_only_groups + right_only_groups
            unmatched_key_rate = (
                unmatched_groups / total_logical_groups if total_logical_groups else 0.0
            )
            left_profile = left_profile_builder.finish()
            right_profile = right_profile_builder.finish()
            result = DiffResult(
                left_name=options.left_name,
                right_name=options.right_name,
                left_file=str(options.left_file),
                right_file=str(options.right_file),
                key_columns=list(options.key_columns),
                value_pairs=value_pairs,
                total_rows_left=left_count,
                total_rows_right=right_count,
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
                left_table=_table_stub(left_source, total_rows=left_count),
                right_table=_table_stub(right_source, total_rows=right_count),
            )
        finally:
            if left_rows_cursor is not None:
                left_rows_cursor.close()
            if right_rows_cursor is not None:
                right_rows_cursor.close()
            conn.close()


__all__ = ["stream_compare"]
