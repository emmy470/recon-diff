from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

import pytest

from recon_diff.compare.tolerance import (
    ToleranceSpec,
    ValueComparison,
    compare_values,
    decimal_to_float,
)


def _spec(**kwargs: Any) -> ToleranceSpec:
    return ToleranceSpec.from_options(**kwargs)


def test_default_tolerance_spec() -> None:
    spec = ToleranceSpec.from_options()

    assert spec == ToleranceSpec(
        abs_tolerance=Decimal("0.01"),
        rel_tolerance=Decimal("0"),
        null_equal=False,
        decimal_places=2,
    )
    assert ToleranceSpec() == spec


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"abs_tolerance": -0.01}, "abs_tolerance 必须是 ≥ 0 的有限数值"),
        ({"rel_tolerance": -1.0}, "rel_tolerance 必须是 ≥ 0 的有限数值"),
        ({"abs_tolerance": float("nan")}, "abs_tolerance 必须是 ≥ 0 的有限数值"),
        ({"rel_tolerance": float("inf")}, "rel_tolerance 必须是 ≥ 0 的有限数值"),
        ({"decimal_places": -1}, "decimal_places 必须是 0–12 的整数或 null"),
        ({"decimal_places": 13}, "decimal_places 必须是 0–12 的整数或 null"),
        ({"decimal_places": True}, "decimal_places 必须是 0–12 的整数或 null"),
    ],
)
def test_tolerance_spec_rejects_invalid_options(kwargs: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        ToleranceSpec.from_options(**kwargs)


def test_tolerance_spec_allows_boundary_values() -> None:
    spec = ToleranceSpec.from_options(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=0)
    assert spec.abs_tolerance == Decimal("0")
    assert spec.decimal_places == 0

    no_rounding = ToleranceSpec.from_options(decimal_places=None)
    assert no_rounding.decimal_places is None
    assert ToleranceSpec.from_options(decimal_places=12).decimal_places == 12


def test_decimal_to_float_normalizes_negative_zero() -> None:
    assert decimal_to_float(Decimal("-0.00")) == 0.0
    assert math.copysign(1.0, decimal_to_float(Decimal("-0.00"))) == 1.0
    assert math.copysign(1.0, float(Decimal("-0.00"))) == -1.0
    assert decimal_to_float(Decimal("12.34")) == 12.34


def test_both_null_follows_null_equal() -> None:
    for left, right in [(None, None), ("", "NA"), ("-", "null"), ("  ", "n/a")]:
        strict = compare_values(left, right, _spec(null_equal=False))
        assert strict == ValueComparison(equal=False, numeric=False, delta=None)

        loose = compare_values(left, right, _spec(null_equal=True))
        assert loose == ValueComparison(equal=True, numeric=False, delta=Decimal("0"))


def test_one_side_null_is_always_different() -> None:
    spec_strict = _spec(null_equal=False)
    spec_loose = _spec(null_equal=True)

    for spec in (spec_strict, spec_loose):
        right_num = compare_values(None, "100.00", spec)
        assert right_num == ValueComparison(equal=False, numeric=True, delta=Decimal("100.00"))

        left_num = compare_values("50.00", "NA", spec)
        assert left_num == ValueComparison(equal=False, numeric=True, delta=Decimal("-50.00"))

        zero_num = compare_values("", "0.00", spec)
        assert zero_num.equal is False
        assert zero_num.numeric is True
        assert zero_num.delta == 0

        text = compare_values(None, "PAID", spec)
        assert text == ValueComparison(equal=False, numeric=False, delta=None)

        text_left = compare_values("PAID", None, spec)
        assert text_left == ValueComparison(equal=False, numeric=False, delta=None)


def test_abs_tolerance_boundary_is_inclusive() -> None:
    spec = _spec(abs_tolerance=0.01, rel_tolerance=0.0, decimal_places=None)

    at_boundary = compare_values("10.00", "10.01", spec)
    assert at_boundary.equal is True
    assert at_boundary.numeric is True
    assert at_boundary.delta == Decimal("0.01")

    inside = compare_values("10.00", "10.009", spec)
    assert inside.equal is True

    outside = compare_values("10.00", "10.02", spec)
    assert outside.equal is False
    assert outside.delta == Decimal("0.02")

    outside_negative = compare_values("10.01", "10.00", spec)
    assert outside_negative.equal is True
    assert outside_negative.delta == Decimal("-0.01")


def test_zero_tolerance_requires_exact_numeric_equality() -> None:
    spec = _spec(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=None)

    assert compare_values("10.00", "10.00", spec).equal is True
    assert compare_values("10.00", "10.01", spec).equal is False
    assert compare_values("¥1,000.00", "1000", spec).equal is True
    assert compare_values("１２．５", "12.50", spec).equal is True
    assert compare_values("-0.00", "0", spec).equal is True


def test_relative_tolerance_uses_max_abs_scale() -> None:
    spec = _spec(abs_tolerance=0.0, rel_tolerance=0.01, decimal_places=None)

    assert compare_values("100.00", "101.00", spec).equal is True
    assert compare_values("100.00", "102.00", spec).equal is False
    # 负数的 max(|左|,|右|) = 101，差 1 <= 1.01
    assert compare_values("-100.00", "-101.00", spec).equal is True
    assert compare_values("0", "0.005", spec).equal is False


def test_abs_and_rel_tolerances_are_or_combined() -> None:
    spec = _spec(abs_tolerance=0.5, rel_tolerance=0.001, decimal_places=None)
    # 相对容差 0.001 × 1000.5 ≈ 1.0005，绝对容差 0.5 也满足
    assert compare_values("1000", "1000.4", spec).equal is True
    # 差 0.6：绝对容差不够，但相对容差 0.6 <= 1.0006 满足
    assert compare_values("1000", "1000.6", spec).equal is True
    assert compare_values("1000", "1002", spec).equal is False


def test_decimal_places_rounds_half_up_before_comparison() -> None:
    spec = _spec(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=2)

    assert compare_values("1.004", "1.001", spec).equal is True
    assert compare_values("1.005", "1.004", spec).equal is False
    assert compare_values("2.675", "2.68", spec).equal is True
    assert compare_values("-1.005", "-1.01", spec).equal is True
    assert compare_values("1.0049", "1.0051", spec).equal is False


def test_decimal_places_none_compares_raw_values() -> None:
    spec = _spec(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=None)
    assert compare_values("1.004", "1.001", spec).equal is False

    tolerant = _spec(abs_tolerance=0.01, rel_tolerance=0.0, decimal_places=None)
    assert compare_values("1.004", "1.001", tolerant).equal is True


def test_delta_uses_raw_values_not_rounded_values() -> None:
    spec = _spec(abs_tolerance=0.0, rel_tolerance=0.0, decimal_places=2)

    result = compare_values("1.004", "1.006", spec)

    assert result.equal is False
    assert result.numeric is True
    assert result.delta == Decimal("0.002")


def test_non_numeric_strings_compare_after_strip() -> None:
    spec = _spec(abs_tolerance=1000.0, rel_tolerance=1.0)

    assert compare_values("PAID", "PAID", spec) == ValueComparison(
        equal=True, numeric=False, delta=None
    )
    assert compare_values(" PAID ", "PAID", spec).equal is True
    assert compare_values("PAID", "paid", spec).equal is False
    assert compare_values("100", "100元", spec) == ValueComparison(
        equal=False, numeric=False, delta=None
    )
    assert compare_values("abc", "12.5", spec).equal is False
    assert compare_values("ABC", "ABD", spec).equal is False
