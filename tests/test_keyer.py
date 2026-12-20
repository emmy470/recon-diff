from __future__ import annotations

from dataclasses import FrozenInstanceError

import pandas as pd
import pytest

import recon_diff.align as align_pkg
from recon_diff.align import KeySpec, build_key, build_keys, display_key
from recon_diff.align.keyer import KeySpec as KeySpecDirect
from recon_diff.align.normalize import normalize_text


def test_keyspec_normalizes_columns_and_dedupes_ops() -> None:
    spec = KeySpec([" order_id ", "shop_id "], ["trim", "width", "trim"])

    assert spec.columns == ("order_id", "shop_id")
    assert spec.normalize == ("trim", "width")
    assert spec == KeySpec(("order_id", "shop_id"), ("trim", "width"))
    assert hash(spec) == hash(KeySpec(("order_id", "shop_id"), ("trim", "width")))
    assert len({spec, KeySpec(("order_id", "shop_id"), ("trim", "width"))}) == 1


@pytest.mark.parametrize(
    ("columns", "normalize", "fragment"),
    [
        ([], [], "主键列不能为空"),
        (["id", " "], [], "主键列名不能为空字符串"),
        (["id", "id"], [], "主键列存在重复项"),
        (["id"], ["trim", "lower"], "未知归一化操作: lower"),
    ],
)
def test_keyspec_rejects_invalid_input(
    columns: list[str], normalize: list[str], fragment: str
) -> None:
    with pytest.raises(ValueError, match=fragment):
        KeySpec(columns, normalize)


def test_keyspec_is_frozen() -> None:
    spec = KeySpec(["id"])
    with pytest.raises(FrozenInstanceError):
        spec.columns = ("other",)  # type: ignore[misc]


def test_build_key_single_and_composite_columns() -> None:
    single = KeySpec(["order_id"], ["trim", "width", "case"])
    assert build_key({"order_id": "  ＡＢ００１ "}, single) == ("ab001",)

    composite = KeySpec(["order_id", "shop_id"], ["trim", "number", "width"])
    row = {"order_id": " 0012.50 ", "shop_id": "ＳＨ０１"}
    assert build_key(row, composite) == ("12.5", "SH01")


def test_build_key_maps_null_tokens_to_empty_strings() -> None:
    spec = KeySpec(["id", "sub"], ["trim", "case"])

    assert build_key({"id": " NA ", "sub": None}, spec) == ("", "")
    assert build_key({"id": "nil", "sub": "－"}, spec) == ("", "")
    assert build_key({"id": " Null ", "sub": "--"}, spec) == ("", "")
    assert build_key({"id": "Ab", "sub": "X"}, spec) == ("ab", "x")


def test_build_key_missing_column_raises_keyerror() -> None:
    spec = KeySpec(["order_id", "shop_id"])
    with pytest.raises(KeyError, match="缺少主键列: shop_id"):
        build_key({"order_id": "A001"}, spec)


def test_build_keys_from_dataframe_preserves_order_and_duplicates() -> None:
    frame = pd.DataFrame(
        {
            "order_id": [" A001 ", "Ａ００２", None, "A001"],
            "shop_id": ["S1", "S2", "S3", "S1"],
            "amount": ["1", "2", "3", "4"],
        }
    )
    spec = KeySpec(["order_id", "shop_id"], ["trim", "width"])

    keys = build_keys(frame, spec)

    assert keys == [("A001", "S1"), ("A002", "S2"), ("", "S3"), ("A001", "S1")]
    assert len(keys) == len(frame)
    assert list(frame.columns) == ["order_id", "shop_id", "amount"]


def test_build_keys_single_column_and_nan() -> None:
    frame = pd.DataFrame({"order_id": [" 0012.50 ", "12.5", float("nan"), "ABC"]})
    spec = KeySpec(["order_id"], ["trim", "number", "case"])

    keys = build_keys(frame, spec)

    assert keys == [("12.5",), ("12.5",), ("",), ("abc",)]


def test_build_keys_empty_frame() -> None:
    frame = pd.DataFrame({"order_id": pd.Series([], dtype=str)})
    assert build_keys(frame, KeySpec(["order_id"])) == []


def test_build_keys_missing_column_raises_keyerror() -> None:
    frame = pd.DataFrame({"order_id": ["A001"]})

    with pytest.raises(KeyError, match="数据缺少主键列: shop_id"):
        build_keys(frame, KeySpec(["order_id", "shop_id"]))


def test_display_key_joins_raw_values() -> None:
    row = {"order_id": "A001", "shop_id": "S1", "amount": 12.5}
    assert display_key(row, ["order_id", "shop_id"]) == "A001|S1"
    assert display_key(row, ["order_id"]) == "A001"
    assert display_key(row, ["order_id", "amount"]) == "A001|12.5"
    assert display_key({"order_id": None}, ["order_id", "shop_id"]) == "|"
    assert display_key({}, ["order_id"]) == ""


def test_align_package_exports() -> None:
    assert align_pkg.KeySpec is KeySpecDirect
    assert align_pkg.normalize_text is normalize_text
    assert align_pkg.build_key is build_key
    assert align_pkg.build_keys is build_keys
    assert align_pkg.display_key is display_key
    assert "KeySpec" in align_pkg.__all__
    assert "parse_decimal" in align_pkg.__all__
