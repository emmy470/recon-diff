"""多方对账：2 方及以上报表按主键交叉核对，输出两两差异矩阵与逐主键一致性结论。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

from recon_diff.align import KeySpec, build_keys, display_key, is_null, parse_decimal
from recon_diff.compare import ToleranceSpec, compare_values, diff_tables
from recon_diff.config import resolve_compare_options
from recon_diff.errors import ConfigError
from recon_diff.io.readers import LoadedTable, read_table

IssueStatus = Literal["missing", "conflict"]


@dataclass(frozen=True)
class MultiInput:
    """多方对账的单个参与方输入。"""

    name: str
    path: Path
    table: str | None = None
    sheet: str | None = None


@dataclass
class MultiParty:
    """参与方元信息（名称、文件与总行数）。"""

    name: str
    path: str
    row_count: int

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "path": self.path, "row_count": self.row_count}


@dataclass
class PairDiff:
    """两两对比摘要（左 / 右按参与方输入顺序；新增 = 右方多出，缺失 = 左方多出）。"""

    left: str
    right: str
    total_rows_left: int
    total_rows_right: int
    matched_rows: int
    unchanged_rows: int
    added: int
    removed: int
    changed: int
    diff_count: int
    total_amount_delta: float
    total_abs_delta: float
    has_differences: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "left": self.left,
            "right": self.right,
            "total_rows_left": self.total_rows_left,
            "total_rows_right": self.total_rows_right,
            "matched_rows": self.matched_rows,
            "unchanged_rows": self.unchanged_rows,
            "added": self.added,
            "removed": self.removed,
            "changed": self.changed,
            "diff_count": self.diff_count,
            "total_amount_delta": self.total_amount_delta,
            "total_abs_delta": self.total_abs_delta,
            "has_differences": self.has_differences,
        }


@dataclass
class KeyIssue:
    """一个非一致主键的问题详情。"""

    key: str
    status: IssueStatus
    row_counts: dict[str, int]
    missing_parties: list[str]
    party_amounts: dict[str, float | None]
    max_amount_spread: float
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "status": self.status,
            "row_counts": dict(self.row_counts),
            "missing_parties": list(self.missing_parties),
            "party_amounts": dict(self.party_amounts),
            "max_amount_spread": self.max_amount_spread,
            "detail": self.detail,
        }


@dataclass
class MultiResult:
    """多方对账的完整结果：参与方、两两对比摘要与逐主键问题清单。"""

    parties: list[MultiParty]
    key_columns: list[str]
    value_columns: list[str]
    total_keys: int
    agree_keys: int
    missing_keys: int
    conflict_keys: int
    pairs: list[PairDiff]
    issues: list[KeyIssue]
    abs_tolerance: float
    rel_tolerance: float
    null_equal: bool
    normalize: list[str]
    key_mode: str = "exact"

    @property
    def has_differences(self) -> bool:
        return self.missing_keys + self.conflict_keys > 0

    @property
    def pair_diff_count(self) -> int:
        return sum(1 for pair in self.pairs if pair.has_differences)

    def to_dict(self) -> dict[str, Any]:
        return {
            "parties": [party.to_dict() for party in self.parties],
            "key_columns": list(self.key_columns),
            "value_columns": list(self.value_columns),
            "total_keys": self.total_keys,
            "agree_keys": self.agree_keys,
            "missing_keys": self.missing_keys,
            "conflict_keys": self.conflict_keys,
            "pairs": [pair.to_dict() for pair in self.pairs],
            "issues": [issue.to_dict() for issue in self.issues],
            "abs_tolerance": self.abs_tolerance,
            "rel_tolerance": self.rel_tolerance,
            "null_equal": self.null_equal,
            "normalize": list(self.normalize),
            "key_mode": self.key_mode,
        }


def _parse_assignments(specs: Sequence[str], *, option: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for spec in specs:
        if "=" not in spec:
            raise ConfigError(f"{option} 需要 NAME=VALUE 格式，收到: {spec}")
        name, value = (part.strip() for part in spec.split("=", 1))
        if not name or not value:
            raise ConfigError(f"{option} 的 NAME 与 VALUE 都不能为空，收到: {spec}")
        pairs.append((name, value))
    return pairs


def parse_multi_inputs(
    inputs: Sequence[str],
    *,
    tables: Sequence[str] = (),
    sheets: Sequence[str] = (),
) -> list[MultiInput]:
    """解析 ``--input NAME=PATH``（可简写 PATH）以及 ``--table`` / ``--sheet`` 覆盖。"""
    if len(inputs) < 2:
        raise ConfigError("multi 至少需要 2 个 --input（格式 NAME=PATH，可重复）")
    parsed: list[MultiInput] = []
    names: set[str] = set()
    for spec in inputs:
        raw = spec.strip()
        if not raw:
            raise ConfigError("--input 不能为空")
        if "=" in raw:
            name, raw_path = (part.strip() for part in raw.split("=", 1))
        else:
            raw_path = raw
            name = Path(raw).stem
        if not name or not raw_path:
            raise ConfigError(f"--input 需要 NAME=PATH（NAME 与 PATH 不能为空），收到: {spec}")
        if name in names:
            raise ConfigError(f"--input 名称重复: {name}")
        names.add(name)
        parsed.append(MultiInput(name=name, path=Path(raw_path)))
    by_name = {item.name: item for item in parsed}
    for option, specs, attribute in (
        ("--table", tables, "table"),
        ("--sheet", sheets, "sheet"),
    ):
        seen: set[str] = set()
        for name, value in _parse_assignments(specs, option=option):
            if name not in by_name:
                raise ConfigError(f"{option} 引用了未知的参与方名称: {name}")
            if name in seen:
                raise ConfigError(f"{option} 重复指定: {name}")
            seen.add(name)
            if attribute == "table":
                by_name[name] = replace(by_name[name], table=value)
            else:
                by_name[name] = replace(by_name[name], sheet=value)
    return [by_name[item.name] for item in parsed]


def _numeric_column(table: LoadedTable, column: str) -> bool:
    found = False
    for raw in table.frame[column].tolist():
        if is_null(raw):
            continue
        if parse_decimal(raw) is None:
            return False
        found = True
    return found


def _resolve_value_columns(
    loaded: list[tuple[MultiInput, LoadedTable]],
    key_columns: list[str],
    value_columns: Sequence[str] | None,
) -> list[str]:
    if value_columns is not None:
        cleaned = [str(column).strip() for column in value_columns if str(column).strip()]
        if not cleaned:
            raise ConfigError("值列不能为空")
        if len(set(cleaned)) != len(cleaned):
            raise ConfigError(f"值列存在重复项: {', '.join(cleaned)}")
        for item, table in loaded:
            missing = [column for column in cleaned if column not in table.columns]
            if missing:
                raise ConfigError(f"{item.name} 缺少值列: {', '.join(missing)}")
        return cleaned
    key_set = set(key_columns)
    first_columns = loaded[0][1].columns
    common = [
        column
        for column in first_columns
        if column not in key_set and all(column in table.columns for _, table in loaded[1:])
    ]
    if not common:
        raise ConfigError("未找到所有参与方共有的值列（排除主键列）；请通过 --value 指定")
    numeric = [
        column for column in common if all(_numeric_column(table, column) for _, table in loaded)
    ]
    numeric_set = set(numeric)
    return numeric + [column for column in common if column not in numeric_set]


def _rows_equal(
    ref_table: LoadedTable,
    ref_positions: Mapping[str, int],
    ref_index: int,
    other_table: LoadedTable,
    other_positions: Mapping[str, int],
    other_index: int,
    value_columns: Sequence[str],
    tolerance: ToleranceSpec,
) -> bool:
    for column in value_columns:
        left_value = ref_table.frame.iat[ref_index, ref_positions[column]]
        right_value = other_table.frame.iat[other_index, other_positions[column]]
        if not compare_values(left_value, right_value, tolerance).equal:
            return False
    return True


def _party_rows_equal(
    ref_table: LoadedTable,
    ref_positions: Mapping[str, int],
    ref_indices: list[int],
    other_table: LoadedTable,
    other_positions: Mapping[str, int],
    other_indices: list[int],
    value_columns: Sequence[str],
    tolerance: ToleranceSpec,
) -> bool:
    if len(ref_indices) != len(other_indices):
        return False
    remaining = list(other_indices)
    for ref_index in ref_indices:
        match_position: int | None = None
        for position, other_index in enumerate(remaining):
            if _rows_equal(
                ref_table,
                ref_positions,
                ref_index,
                other_table,
                other_positions,
                other_index,
                value_columns,
                tolerance,
            ):
                match_position = position
                break
        if match_position is None:
            return False
        remaining.pop(match_position)
    return True


def _party_amount(
    table: LoadedTable,
    positions: Mapping[str, int],
    indices: list[int],
    primary_column: str,
) -> float | None:
    total = Decimal(0)
    found = False
    position = positions[primary_column]
    for index in indices:
        raw = table.frame.iat[index, position]
        if is_null(raw):
            continue
        parsed = parse_decimal(raw)
        if parsed is None:
            return None
        total += parsed
        found = True
    return float(total) if found else None


def _value_text(value: Any) -> str:
    if value is None:
        return "(空)"
    text = str(value)
    return text if text.strip() else "(空)"


def _format_signed_delta(delta: Decimal) -> str:
    amount = delta.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount == 0:
        return "0.00"
    return f"{amount:+.2f}"


def _conflict_detail(
    ref_table: LoadedTable,
    ref_positions: Mapping[str, int],
    ref_indices: list[int],
    other_payload: list[tuple[MultiParty, LoadedTable, dict[str, int], list[int]]],
    value_columns: list[str],
    tolerance: ToleranceSpec,
) -> str:
    parts: list[str] = []
    for party, other_table, other_positions, other_indices in other_payload:
        if _party_rows_equal(
            ref_table,
            ref_positions,
            ref_indices,
            other_table,
            other_positions,
            other_indices,
            value_columns,
            tolerance,
        ):
            continue
        if len(ref_indices) != len(other_indices):
            parts.append(f"{party.name}：行数 {len(ref_indices)} → {len(other_indices)}")
            continue
        if len(ref_indices) == 1:
            ref_index = ref_indices[0]
            other_index = other_indices[0]
            diffs: list[str] = []
            for column in value_columns:
                left_value = ref_table.frame.iat[ref_index, ref_positions[column]]
                right_value = other_table.frame.iat[other_index, other_positions[column]]
                comparison = compare_values(left_value, right_value, tolerance)
                if comparison.equal:
                    continue
                text = f"{column}: {_value_text(left_value)} → {_value_text(right_value)}"
                if comparison.delta is not None:
                    text += f"（差额 {_format_signed_delta(comparison.delta)}）"
                diffs.append(text)
            if diffs:
                parts.append(f"{party.name}：" + "、".join(diffs))
            else:
                parts.append(f"{party.name}：行内容不同")
            continue
        parts.append(f"{party.name}：{len(other_indices)} 行内容不同")
    return "；".join(parts) if parts else "行内容不同"


def run_multi(
    inputs: Sequence[MultiInput],
    *,
    key_columns: Sequence[str],
    value_columns: Sequence[str] | None = None,
    abs_tolerance: float = 0.01,
    rel_tolerance: float = 0.0,
    null_equal: bool = False,
    normalize: Sequence[str] = (),
) -> MultiResult:
    """执行多方对账：两两差异矩阵 + 按主键的一致性判定（exact 主键）。"""
    items = list(inputs)
    if len(items) < 2:
        raise ConfigError("多方对账至少需要 2 个参与方")
    names = [item.name.strip() for item in items]
    if any(not name for name in names):
        raise ConfigError("参与方名称不能为空")
    if len(set(names)) != len(names):
        raise ConfigError("参与方名称不能重复")
    keys = [str(column).strip() for column in key_columns if str(column).strip()]
    if not keys:
        raise ConfigError("缺少主键列：请用 --key 指定")
    if len(set(keys)) != len(keys):
        raise ConfigError(f"主键列存在重复项: {', '.join(keys)}")

    loaded: list[tuple[MultiInput, LoadedTable]] = []
    for item in items:
        table = read_table(item.path, table=item.table, sheet=item.sheet)
        missing = [column for column in keys if column not in table.columns]
        if missing:
            raise ConfigError(f"{item.name} 缺少主键列: {', '.join(missing)}")
        loaded.append((item, table))
    values = _resolve_value_columns(loaded, keys, value_columns)

    base_options = resolve_compare_options(
        None,
        left=items[0].path,
        right=items[1].path,
        key=keys,
        value=values,
        abs_tolerance=abs_tolerance,
        rel_tolerance=rel_tolerance,
        null_equal=null_equal,
        normalize_add=list(normalize),
        no_explain=True,
    )
    tolerance = ToleranceSpec.from_options(
        abs_tolerance=base_options.abs_tolerance,
        rel_tolerance=base_options.rel_tolerance,
        null_equal=base_options.null_equal,
        decimal_places=base_options.decimal_places,
    )
    parties = [
        MultiParty(name=item.name, path=str(item.path), row_count=table.row_count)
        for item, table in loaded
    ]

    pairs: list[PairDiff] = []
    for left_index in range(len(loaded)):
        for right_index in range(left_index + 1, len(loaded)):
            left_item, left_table = loaded[left_index]
            right_item, right_table = loaded[right_index]
            options = replace(
                base_options,
                left_file=left_item.path,
                right_file=right_item.path,
                left_name=left_item.name,
                right_name=right_item.name,
            )
            run = diff_tables(left_table, right_table, options)
            result = run.result
            pairs.append(
                PairDiff(
                    left=left_item.name,
                    right=right_item.name,
                    total_rows_left=result.total_rows_left,
                    total_rows_right=result.total_rows_right,
                    matched_rows=result.matched_rows,
                    unchanged_rows=result.unchanged_rows,
                    added=len(result.added),
                    removed=len(result.removed),
                    changed=len(result.changed),
                    diff_count=result.diff_count,
                    total_amount_delta=result.total_amount_delta,
                    total_abs_delta=result.total_abs_delta,
                    has_differences=result.has_differences,
                )
            )

    key_spec = KeySpec(keys, list(base_options.normalize))
    needed = set(keys) | set(values)
    positions: list[dict[str, int]] = [
        {column: index for index, column in enumerate(table.columns) if column in needed}
        for _, table in loaded
    ]
    party_groups: list[dict[tuple[str, ...], list[int]]] = []
    ordered_keys: dict[tuple[str, ...], None] = {}
    for _, table in loaded:
        groups: dict[tuple[str, ...], list[int]] = {}
        for row_index, key_tuple in enumerate(build_keys(table.frame, key_spec)):
            groups.setdefault(key_tuple, []).append(row_index)
            ordered_keys.setdefault(key_tuple, None)
        party_groups.append(groups)

    primary_column = values[0]
    agree_keys = 0
    missing_keys = 0
    conflict_keys = 0
    issues: list[KeyIssue] = []
    for key_tuple in ordered_keys:
        indices_per_party = [groups.get(key_tuple, []) for groups in party_groups]
        row_counts = {
            party.name: len(indices)
            for party, indices in zip(parties, indices_per_party, strict=True)
        }
        first_present = next(index for index, indices in enumerate(indices_per_party) if indices)
        display_row = {
            column: loaded[first_present][1].frame.iat[
                indices_per_party[first_present][0], positions[first_present][column]
            ]
            for column in keys
        }
        display = display_key(display_row, keys)
        party_amounts = {
            party.name: (_party_amount(table, pos, indices, primary_column) if indices else None)
            for party, (_, table), pos, indices in zip(
                parties, loaded, positions, indices_per_party, strict=True
            )
        }
        present_amounts = [amount for amount in party_amounts.values() if amount is not None]
        spread = max(present_amounts) - min(present_amounts) if len(present_amounts) >= 2 else 0.0
        missing_parties = [
            party.name
            for party, indices in zip(parties, indices_per_party, strict=True)
            if not indices
        ]
        if missing_parties:
            missing_keys += 1
            counts_text = " / ".join(f"{name}={row_counts[name]}" for name in row_counts)
            detail = f"缺少方：{'、'.join(missing_parties)}（行数 {counts_text}）"
            issues.append(
                KeyIssue(
                    key=display,
                    status="missing",
                    row_counts=row_counts,
                    missing_parties=missing_parties,
                    party_amounts=party_amounts,
                    max_amount_spread=spread,
                    detail=detail,
                )
            )
            continue
        ref_table = loaded[0][1]
        ref_positions = positions[0]
        ref_indices = indices_per_party[0]
        other_payload = [
            (parties[index], loaded[index][1], positions[index], indices_per_party[index])
            for index in range(1, len(parties))
        ]
        conflict = any(
            not _party_rows_equal(
                ref_table,
                ref_positions,
                ref_indices,
                other_table,
                other_positions,
                other_indices,
                values,
                tolerance,
            )
            for _, other_table, other_positions, other_indices in other_payload
        )
        if conflict:
            conflict_keys += 1
            detail = _conflict_detail(
                ref_table, ref_positions, ref_indices, other_payload, values, tolerance
            )
            issues.append(
                KeyIssue(
                    key=display,
                    status="conflict",
                    row_counts=row_counts,
                    missing_parties=[],
                    party_amounts=party_amounts,
                    max_amount_spread=spread,
                    detail=detail,
                )
            )
        else:
            agree_keys += 1

    issues.sort(
        key=lambda issue: (
            0 if issue.status == "conflict" else 1,
            -issue.max_amount_spread,
            issue.key,
        )
    )
    return MultiResult(
        parties=parties,
        key_columns=keys,
        value_columns=values,
        total_keys=len(ordered_keys),
        agree_keys=agree_keys,
        missing_keys=missing_keys,
        conflict_keys=conflict_keys,
        pairs=pairs,
        issues=issues,
        abs_tolerance=base_options.abs_tolerance,
        rel_tolerance=base_options.rel_tolerance,
        null_equal=base_options.null_equal,
        normalize=list(base_options.normalize),
        key_mode=base_options.key_mode,
    )


__all__ = [
    "KeyIssue",
    "MultiInput",
    "MultiParty",
    "MultiResult",
    "PairDiff",
    "parse_multi_inputs",
    "run_multi",
]
