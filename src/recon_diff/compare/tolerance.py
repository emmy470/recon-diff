"""值比较与容差：数值解析、空值策略、绝对/相对容差、舍入与非数值列比较。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from recon_diff.align.normalize import is_null, parse_decimal, round_half_up

ZERO = Decimal(0)


@dataclass(frozen=True)
class ToleranceSpec:
    """预先转成 Decimal 的比较参数，避免逐单元格重复转换浮点容差。"""

    abs_tolerance: Decimal = Decimal("0.01")
    rel_tolerance: Decimal = Decimal("0")
    null_equal: bool = False
    decimal_places: int | None = 2

    @classmethod
    def from_options(
        cls,
        *,
        abs_tolerance: float = 0.01,
        rel_tolerance: float = 0.0,
        null_equal: bool = False,
        decimal_places: int | None = 2,
    ) -> ToleranceSpec:
        for label, value in (
            ("abs_tolerance", abs_tolerance),
            ("rel_tolerance", rel_tolerance),
        ):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{label} 必须是 ≥ 0 的有限数值，收到: {value}")
        if decimal_places is not None and (
            isinstance(decimal_places, bool)
            or not isinstance(decimal_places, int)
            or not 0 <= decimal_places <= 12
        ):
            raise ValueError(f"decimal_places 必须是 0–12 的整数或 null，收到: {decimal_places}")
        return cls(
            abs_tolerance=Decimal(str(abs_tolerance)),
            rel_tolerance=Decimal(str(rel_tolerance)),
            null_equal=null_equal,
            decimal_places=decimal_places,
        )


@dataclass(frozen=True)
class ValueComparison:
    """一对值的比较结果：是否相等、是否按数值比较、右减左的数值差额（Decimal）。"""

    equal: bool
    numeric: bool
    delta: Decimal | None


def decimal_to_float(value: Decimal) -> float:
    """Decimal → float，并把 -0.0 规范为 0.0。"""
    result = float(value)
    return 0.0 if result == 0 else result


def compare_values(left: object, right: object, spec: ToleranceSpec) -> ValueComparison:
    """比较一对值。

    - 两侧都为空值：``null_equal`` 为 True 时相等，否则算差异；
    - 一侧为空、另一侧非空：始终算差异；若非空侧为数值，仍给出以 0 为基准的数值差额；
    - 两侧都是数值：先按 ``decimal_places`` 四舍五入（若有），再判断
      ``|右−左| <= abs_tolerance`` 或 ``|右−左| <= rel_tolerance × max(|左|,|右|)``；
      ``delta`` 保留原始（未舍入）数值的右减左差额；
    - 其余情况按去首尾空白后的字符串比较，``delta`` 为 None。
    """
    left_null = is_null(left)
    right_null = is_null(right)
    if left_null and right_null:
        if spec.null_equal:
            return ValueComparison(equal=True, numeric=False, delta=ZERO)
        return ValueComparison(equal=False, numeric=False, delta=None)

    left_dec = None if left_null else parse_decimal(left)
    right_dec = None if right_null else parse_decimal(right)

    if left_null or right_null:
        other_dec = right_dec if left_null else left_dec
        if other_dec is None:
            return ValueComparison(equal=False, numeric=False, delta=None)
        delta = other_dec if left_null else -other_dec
        if delta.is_zero():
            delta = ZERO
        return ValueComparison(equal=False, numeric=True, delta=delta)

    if left_dec is not None and right_dec is not None:
        raw_delta = right_dec - left_dec
        if raw_delta.is_zero():
            raw_delta = ZERO
        if spec.decimal_places is not None:
            cmp_left = round_half_up(left_dec, spec.decimal_places)
            cmp_right = round_half_up(right_dec, spec.decimal_places)
        else:
            cmp_left = left_dec
            cmp_right = right_dec
        abs_diff = abs(cmp_right - cmp_left)
        scale = max(abs(cmp_left), abs(cmp_right))
        equal = abs_diff <= spec.abs_tolerance or (
            spec.rel_tolerance > 0 and abs_diff <= spec.rel_tolerance * scale
        )
        return ValueComparison(equal=equal, numeric=True, delta=raw_delta)

    left_text = "" if left_null else str(left).strip()
    right_text = "" if right_null else str(right).strip()
    return ValueComparison(equal=left_text == right_text, numeric=False, delta=None)


__all__ = ["ToleranceSpec", "ValueComparison", "compare_values", "decimal_to_float"]
