"""主键构造：把一行记录按主键列与归一化操作转换为可比较的键元组。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from recon_diff.align.normalize import NORMALIZE_OPS, normalize_key_value

if TYPE_CHECKING:
    import pandas as pd


@dataclass(frozen=True, init=False)
class KeySpec:
    """主键声明：列名元组 + 归一化操作元组（自动去重并校验）。"""

    columns: tuple[str, ...]
    normalize: tuple[str, ...]

    def __init__(self, columns: Sequence[str], normalize: Sequence[str] = ()) -> None:
        cleaned = tuple(str(column).strip() for column in columns)
        if not cleaned:
            raise ValueError("主键列不能为空")
        if any(not column for column in cleaned):
            raise ValueError("主键列名不能为空字符串")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError(f"主键列存在重复项: {', '.join(cleaned)}")
        ops = tuple(dict.fromkeys(normalize))
        unknown = [op for op in ops if op not in NORMALIZE_OPS]
        if unknown:
            raise ValueError(f"未知归一化操作: {', '.join(unknown)}")
        object.__setattr__(self, "columns", cleaned)
        object.__setattr__(self, "normalize", ops)


def build_key(row: Mapping[str, Any], spec: KeySpec) -> tuple[str, ...]:
    """从一行映射构造归一化后的主键元组；缺主键列时抛 KeyError。"""
    parts: list[str] = []
    for column in spec.columns:
        if column not in row:
            raise KeyError(f"行数据缺少主键列: {column}")
        parts.append(normalize_key_value(row[column], spec.normalize))
    return tuple(parts)


def build_keys(frame: pd.DataFrame, spec: KeySpec) -> list[tuple[str, ...]]:
    """按 DataFrame 行顺序批量构造主键元组（保留重复键与原始顺序）。"""
    missing = [column for column in spec.columns if column not in frame.columns]
    if missing:
        raise KeyError(f"数据缺少主键列: {', '.join(missing)}")
    columns_values = [frame[column].tolist() for column in spec.columns]
    ops = spec.normalize
    if len(columns_values) == 1:
        return [(normalize_key_value(value, ops),) for value in columns_values[0]]
    keys: list[tuple[str, ...]] = []
    for row_values in zip(*columns_values, strict=True):
        keys.append(tuple(normalize_key_value(value, ops) for value in row_values))
    return keys


def display_key(row: Mapping[str, Any], columns: Sequence[str]) -> str:
    """人类可读的主键展示串：原始值用 ``|`` 连接，空值/缺失列为空串。"""
    parts = []
    for column in columns:
        value = row.get(column)
        parts.append("" if value is None else str(value))
    return "|".join(parts)


__all__ = ["KeySpec", "build_key", "build_keys", "display_key"]
