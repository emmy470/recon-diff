from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from recon_diff.align.normalize import (
    NULL_TOKENS,
    canonical_category,
    canonical_decimal,
    format_datetime,
    is_null,
    normalize_key_value,
    normalize_text,
    parse_datetime,
    parse_decimal,
    parse_number,
    round_half_up,
    to_width_half,
)

# ---------------------------------------------------------------------------
# to_width_half / is_null
# ---------------------------------------------------------------------------


def test_to_width_half_converts_fullwidth_ascii_and_space() -> None:
    assert to_width_half("ＡＢＣ１２３！？　￥") == "ABC123!? ¥"
    assert to_width_half("１２．５０％") == "12.50%"
    assert to_width_half("already ascii 123") == "already ascii 123"
    assert to_width_half("中文保持不变") == "中文保持不变"


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "   ",
        "\u3000",
        "-",
        " -- ",
        "NA",
        "na",
        "N/A",
        "n/a",
        "NULL",
        "None",
        "NaN",
        "nil",
        "ＮＡ",
        "－",
        float("nan"),
    ],
)
def test_is_null_true_for_null_tokens(value: object) -> None:
    assert is_null(value) is True


@pytest.mark.parametrize(
    "value",
    ["0", 0, 0.0, "false", "False", "NA1", "n.a.", "nonee", "nil2", "1,000", "¥0", "abc"],
)
def test_is_null_false_for_non_null_values(value: object) -> None:
    assert is_null(value) is False


def test_null_tokens_constant() -> None:
    assert frozenset({"", "-", "--", "na", "n/a", "null", "none", "nan", "nil"}) == NULL_TOKENS


# ---------------------------------------------------------------------------
# parse_decimal / canonical_decimal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (12, Decimal("12")),
        (-7, Decimal("-7")),
        (12.5, Decimal("12.5")),
        (Decimal("0.10"), Decimal("0.10")),
        ("12.50", Decimal("12.5")),
        ("0012.50", Decimal("12.5")),
        ("+12.5", Decimal("12.5")),
        (".5", Decimal("0.5")),
        ("1,234.56", Decimal("1234.56")),
        ("1,234,567", Decimal("1234567")),
        ("1e3", Decimal("1000")),
        ("1.5E-2", Decimal("0.015")),
        ("¥1,234.50", Decimal("1234.5")),
        ("￥ 89.90", Decimal("89.9")),
        ("$100", Decimal("100")),
        ("€ 1.5", Decimal("1.5")),
        ("£0.99", Decimal("0.99")),
        ("-¥1,234.50", Decimal("-1234.5")),
        ("¥-1,234.50", Decimal("-1234.5")),
        ("−12.5", Decimal("-12.5")),
        ("﹣12.5", Decimal("-12.5")),
        ("－12.5", Decimal("-12.5")),
        ("(123.45)", Decimal("-123.45")),
        ("(1,234.50)", Decimal("-1234.5")),
        ("($12.5)", Decimal("-12.5")),
        ("１２．５０", Decimal("12.5")),
        ("１２３４５", Decimal("12345")),
        ("１，２３４．５", Decimal("1234.5")),
        ("  42  ", Decimal("42")),
    ],
)
def test_parse_decimal_valid_inputs(raw: object, expected: Decimal) -> None:
    assert parse_decimal(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        True,
        False,
        "",
        "   ",
        "NA",
        "null",
        "--",
        "abc",
        "12abc",
        "12.3.4",
        "1,23",
        "12%",
        "(12",
        "12)",
        "¥",
        "(--5)",
        "--5",
        "(-12.5)",
        "1 234",
        "12.5元",
        float("nan"),
        float("inf"),
        float("-inf"),
        Decimal("NaN"),
        Decimal("Infinity"),
        [],
        {},
    ],
)
def test_parse_decimal_invalid_inputs(raw: object) -> None:
    assert parse_decimal(raw) is None


def test_parse_decimal_negative_zero_is_canonical_zero() -> None:
    result = parse_decimal("-0.00")
    assert result == 0
    assert result is not None
    assert result.is_signed() is False


def test_parse_number_is_alias_of_parse_decimal() -> None:
    assert parse_number("¥1,234.50") == Decimal("1234.5")
    assert parse_number("abc") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (Decimal("12.50"), "12.5"),
        (Decimal("100.00"), "100"),
        (Decimal("1000"), "1000"),
        (Decimal("0.000"), "0"),
        (Decimal("-0.00"), "0"),
        (Decimal("0.0000001"), "0.0000001"),
        (Decimal("1E+3"), "1000"),
        (Decimal("-12.3400"), "-12.34"),
        (Decimal("12345678901234567890.000"), "12345678901234567890"),
    ],
)
def test_canonical_decimal(raw: Decimal, expected: str) -> None:
    assert canonical_decimal(raw) == expected


@pytest.mark.parametrize("raw", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_canonical_decimal_rejects_non_finite(raw: Decimal) -> None:
    with pytest.raises(ValueError, match="有限数值"):
        canonical_decimal(raw)


# ---------------------------------------------------------------------------
# round_half_up
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "places", "expected"),
    [
        ("2.675", 2, Decimal("2.68")),
        (1.005, 2, Decimal("1.01")),
        (2.5, 0, Decimal("3")),
        (-2.5, 0, Decimal("-3")),
        ("1.004", 2, Decimal("1.00")),
        ("¥1,234.565", 2, Decimal("1234.57")),
        (Decimal("10.005"), 2, Decimal("10.01")),
        (1234.5678, 3, Decimal("1234.568")),
        (1234, 2, Decimal("1234.00")),
        ("123456789012345678901234567890.555", 2, Decimal("123456789012345678901234567890.56")),
    ],
)
def test_round_half_up(raw: object, places: int, expected: Decimal) -> None:
    assert round_half_up(raw, places) == expected  # type: ignore[arg-type]


def test_round_half_up_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError, match="非负整数"):
        round_half_up("1.23", -1)
    with pytest.raises(ValueError, match="无法解析为数值"):
        round_half_up("abc", 2)
    with pytest.raises(ValueError, match="非有限数值"):
        round_half_up(float("nan"), 2)
    with pytest.raises(ValueError, match="非有限数值"):
        round_half_up(Decimal("Infinity"), 2)
    with pytest.raises(TypeError, match="布尔值"):
        round_half_up(True, 2)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="不支持的数值类型"):
        round_half_up(object(), 2)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# normalize_text / normalize_key_value / canonical_category
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "ops", "expected"),
    [
        ("  Abc  ", ["trim"], "Abc"),
        ("ＡＢＣ１２３", ["width"], "ABC123"),
        ("AbC", ["case"], "abc"),
        ("  ＡＢＣ  ", ["trim", "width", "case"], "abc"),
        ("\u3000ＡＢＣ\u3000", ["trim", "width"], "ABC"),
        ("0012.50", ["number"], "12.5"),
        ("1,234.00", ["number"], "1234"),
        ("¥1,234.50", ["number"], "1234.5"),
        ("－１２．５０", ["width", "number"], "-12.5"),
        ("abc", ["number"], "abc"),
        ("NA", ["number"], "NA"),
        ("  ABC  ", [], "  ABC  "),
        (None, [], ""),
        (None, ["trim"], ""),
        (123, [], "123"),
        (12.50, ["number"], "12.5"),
        ("  Mixed CASE  ", ["trim", "case"], "mixed case"),
    ],
)
def test_normalize_text(value: object, ops: list[str], expected: str) -> None:
    assert normalize_text(value, ops) == expected


def test_normalize_text_unknown_operation() -> None:
    with pytest.raises(ValueError, match="未知归一化操作: lower"):
        normalize_text("abc", ["trim", "lower"])


@pytest.mark.parametrize(
    ("value", "ops", "expected"),
    [
        ("NA", [], ""),
        ("  na  ", ["trim"], ""),
        ("nil", ["case"], ""),
        (None, [], ""),
        ("  ab ", ["trim"], "ab"),
        ("\u3000ＡＢＣ１２３\u3000", ["trim", "width", "case"], "abc123"),
        ("0012.50", ["number"], "12.5"),
        ("¥1,234.00", ["number"], "1234"),
        (" - ", [], ""),
        ("－", [], ""),
        (0, [], "0"),
    ],
)
def test_normalize_key_value(value: object, ops: list[str], expected: str) -> None:
    assert normalize_key_value(value, ops) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        ("NA", ""),
        ("  ", ""),
        ("\u3000", ""),
        ("  ＡＰＰ ", "APP"),
        ("Refunded", "Refunded"),
        ("refunded", "refunded"),
        (12, "12"),
    ],
)
def test_canonical_category(value: object, expected: str) -> None:
    assert canonical_category(value) == expected


# ---------------------------------------------------------------------------
# parse_datetime / format_datetime
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-11-01 23:59:50", dt.datetime(2026, 11, 1, 23, 59, 50)),
        ("2026-11-01T23:59:50", dt.datetime(2026, 11, 1, 23, 59, 50)),
        ("2026-11-01", dt.datetime(2026, 11, 1, 0, 0, 0)),
        ("2026/11/01 23:59:50", dt.datetime(2026, 11, 1, 23, 59, 50)),
        ("2026/11/01 23:59", dt.datetime(2026, 11, 1, 23, 59)),
        ("2026/11/01", dt.datetime(2026, 11, 1, 0, 0, 0)),
        ("2026.11.01 08:30:00", dt.datetime(2026, 11, 1, 8, 30, 0)),
        ("2026.11.01", dt.datetime(2026, 11, 1, 0, 0, 0)),
        ("2026年11月01日 23:59:50", dt.datetime(2026, 11, 1, 23, 59, 50)),
        ("2026年11月01日 23:59", dt.datetime(2026, 11, 1, 23, 59)),
        ("2026年11月01日", dt.datetime(2026, 11, 1, 0, 0, 0)),
        ("20261101 23:59:50", dt.datetime(2026, 11, 1, 23, 59, 50)),
        ("20261101235950", dt.datetime(2026, 11, 1, 23, 59, 50)),
        ("20261101", dt.datetime(2026, 11, 1, 0, 0, 0)),
        ("2026-11-01 23:59:50.123456", dt.datetime(2026, 11, 1, 23, 59, 50, 123456)),
        ("２０２６－１１－０１ ２３：５９：５０", dt.datetime(2026, 11, 1, 23, 59, 50)),
        (dt.datetime(2026, 11, 1, 10, 0, 0), dt.datetime(2026, 11, 1, 10, 0, 0)),
        (dt.date(2026, 11, 1), dt.datetime(2026, 11, 1, 0, 0, 0)),
    ],
)
def test_parse_datetime_naive_formats(raw: object, expected: dt.datetime) -> None:
    assert parse_datetime(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "NA", "not a date", "2026-13-01", "2026-02-30", 12345])
def test_parse_datetime_invalid_returns_none(raw: object) -> None:
    assert parse_datetime(raw) is None


def test_parse_datetime_respects_offsets_and_z() -> None:
    utc = parse_datetime("2026-11-01T23:59:50Z")
    assert utc is not None
    assert utc.utcoffset() == dt.timedelta(0)

    plus8 = parse_datetime("2026-11-01T23:59:50+08:00")
    assert plus8 is not None
    assert plus8.utcoffset() == dt.timedelta(hours=8)

    other = parse_datetime("2026-11-01T23:59:50+02:00")
    assert other is not None
    assert other.utcoffset() == dt.timedelta(hours=2)


def test_parse_datetime_timezone_attach_and_convert() -> None:
    attached = parse_datetime("2026-11-01 23:59:50", "Asia/Shanghai")
    assert attached is not None
    assert attached.tzinfo == ZoneInfo("Asia/Shanghai")
    assert attached.utcoffset() == dt.timedelta(hours=8)
    assert attached.hour == 23

    converted = parse_datetime("2026-11-01T15:59:50Z", "Asia/Shanghai")
    assert converted is not None
    assert converted.hour == 23
    assert converted.minute == 59
    assert converted.utcoffset() == dt.timedelta(hours=8)


def test_parse_datetime_unknown_timezone_raises() -> None:
    with pytest.raises(ValueError, match="未知时区"):
        parse_datetime("2026-11-01 23:59:50", "Mars/Olympus")


@pytest.mark.parametrize(
    ("raw", "tz_name", "expected"),
    [
        ("2026-11-01T23:59:50", None, "2026-11-01 23:59:50"),
        ("2026-11-01 23:59:50.123456", None, "2026-11-01 23:59:50.123456"),
        (dt.datetime(2026, 11, 1, 0, 0, 0), None, "2026-11-01 00:00:00"),
        (dt.date(2026, 11, 1), None, "2026-11-01 00:00:00"),
        ("2026-11-01T15:59:50Z", "Asia/Shanghai", "2026-11-01 23:59:50"),
        ("2026/11/01 08:30", None, "2026-11-01 08:30:00"),
    ],
)
def test_format_datetime(raw: object, tz_name: str | None, expected: str) -> None:
    assert format_datetime(raw, tz_name) == expected


@pytest.mark.parametrize("raw", [None, "NA", "bad"])
def test_format_datetime_invalid_returns_none(raw: object) -> None:
    assert format_datetime(raw) is None
