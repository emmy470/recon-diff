from __future__ import annotations

import time
from typing import Any

import pandas as pd
import pytest

import recon_diff.align as align_pkg
from recon_diff.align import FUZZY_THRESHOLD, KeySpec, build_keys, match_keys
from recon_diff.align import matcher as matcher_module
from recon_diff.align.matcher import KeyGroup, KeyPair, MatchResult, group_by_key
from recon_diff.errors import ConfigError


def test_group_by_key_preserves_order_and_duplicates() -> None:
    groups = group_by_key([("A",), ("B",), ("A",), ("C",), ("B",)])

    assert list(groups.items()) == [
        (("A",), [0, 2]),
        (("B",), [1, 4]),
        (("C",), [3]),
    ]
    assert group_by_key([]) == {}


def test_exact_match_pairs_groups_and_unmatched() -> None:
    left = [("A",), ("B",), ("A",), ("C",)]
    right = [("B",), ("A",), ("D",)]

    result = match_keys(left, right)

    assert isinstance(result, MatchResult)
    assert [pair.left_key for pair in result.pairs] == [("A",), ("B",)]
    assert [pair.right_key for pair in result.pairs] == [("A",), ("B",)]

    a_pair, b_pair = result.pairs
    assert a_pair == KeyPair(
        left_key=("A",),
        right_key=("A",),
        left_indices=(0, 2),
        right_indices=(1,),
        similarity=100.0,
        fuzzy=False,
    )
    assert b_pair.left_indices == (1,)
    assert b_pair.right_indices == (0,)
    assert b_pair.fuzzy is False
    assert result.left_only == (KeyGroup(("C",), (3,)),)
    assert result.right_only == (KeyGroup(("D",), (2,)),)


def test_exact_with_empty_and_single_sided_inputs() -> None:
    empty = match_keys([], [])
    assert empty.pairs == ()
    assert empty.left_only == ()
    assert empty.right_only == ()

    only_left = match_keys([("A",), ("B",)], [])
    assert only_left.pairs == ()
    assert only_left.left_only == (KeyGroup(("A",), (0,)), KeyGroup(("B",), (1,)))
    assert only_left.right_only == ()

    only_right = match_keys([], [("A",), ("A",)])
    assert only_right.pairs == ()
    assert only_right.left_only == ()
    assert only_right.right_only == (KeyGroup(("A",), (0, 1)),)


def test_exact_pairs_multi_column_keys() -> None:
    left = [("A", "1"), ("A", "2"), ("A", "1")]
    right = [("A", "1")]

    result = match_keys(left, right)

    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert pair.left_key == ("A", "1")
    assert pair.left_indices == (0, 2)
    assert pair.right_indices == (0,)
    assert result.left_only == (KeyGroup(("A", "2"), (1,)),)
    assert result.right_only == ()


def test_fuzzy_matches_only_leftover_keys() -> None:
    left = [("CUSTOMER-10001",), ("CUSTOMER-20002",), ("UNIQUE-AAAA",)]
    right = [("CUSTOMER-10002",), ("CUSTOMER-20002",), ("UNIQUE-BBBB",)]

    result = match_keys(left, right, mode="fuzzy")

    assert len(result.pairs) == 2
    fuzzy_pair, exact_pair = result.pairs
    assert fuzzy_pair.left_key == ("CUSTOMER-10001",)
    assert fuzzy_pair.right_key == ("CUSTOMER-10002",)
    assert fuzzy_pair.left_indices == (0,)
    assert fuzzy_pair.right_indices == (0,)
    assert fuzzy_pair.fuzzy is True
    assert fuzzy_pair.similarity == pytest.approx(92.85714285714286)
    assert fuzzy_pair.similarity >= FUZZY_THRESHOLD

    assert exact_pair.left_key == ("CUSTOMER-20002",)
    assert exact_pair.right_key == ("CUSTOMER-20002",)
    assert exact_pair.fuzzy is False
    assert exact_pair.similarity == 100.0

    assert result.left_only == (KeyGroup(("UNIQUE-AAAA",), (2,)),)
    assert result.right_only == (KeyGroup(("UNIQUE-BBBB",), (2,)),)


def test_fuzzy_does_not_reuse_exact_matched_keys() -> None:
    left = [("ORDER-AAAA-01",)]
    right = [("ORDER-AAAA-01",), ("ORDER-AAAA-02",)]

    result = match_keys(left, right, mode="fuzzy")

    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert pair.right_key == ("ORDER-AAAA-01",)
    assert pair.fuzzy is False
    assert result.right_only == (KeyGroup(("ORDER-AAAA-02",), (1,)),)
    assert result.left_only == ()


def test_fuzzy_threshold_boundary_is_inclusive() -> None:
    left = [("ABCDEFGHIJ",), ("KLMNOPQRST",)]
    right = [("ABCDEFGHIX",), ("KLMNOPQR99",)]

    result = match_keys(left, right, mode="fuzzy")

    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert pair.left_key == ("ABCDEFGHIJ",)
    assert pair.right_key == ("ABCDEFGHIX",)
    assert pair.similarity == pytest.approx(90.0)
    assert pair.fuzzy is True
    assert result.left_only == (KeyGroup(("KLMNOPQRST",), (1,)),)
    assert result.right_only == (KeyGroup(("KLMNOPQR99",), (1,)),)


def test_fuzzy_threshold_can_be_overridden() -> None:
    left = [("KLMNOPQRST",)]
    right = [("KLMNOPQR99",)]

    assert match_keys(left, right, mode="fuzzy").pairs == ()

    relaxed = match_keys(left, right, mode="fuzzy", fuzzy_threshold=80.0)

    assert len(relaxed.pairs) == 1
    assert relaxed.pairs[0].fuzzy is True
    assert relaxed.pairs[0].similarity == pytest.approx(80.0)
    assert relaxed.left_only == ()
    assert relaxed.right_only == ()


def test_fuzzy_greedy_conflict_is_deterministic() -> None:
    left = [("CUSTOMER-10001",), ("CUSTOMER-10002",)]
    right = [("CUSTOMER-10003",)]

    result = match_keys(left, right, mode="fuzzy")

    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert pair.left_key == ("CUSTOMER-10001",)
    assert pair.right_key == ("CUSTOMER-10003",)
    assert pair.fuzzy is True
    assert pair.similarity == pytest.approx(92.85714285714286)
    assert result.left_only == (KeyGroup(("CUSTOMER-10002",), (1,)),)
    assert result.right_only == ()


def test_fuzzy_matches_composite_keys() -> None:
    left = [("ORD", "20261101", "A001")]
    right = [("ORD", "20261101", "A002")]

    result = match_keys(left, right, mode="fuzzy")

    assert len(result.pairs) == 1
    assert result.pairs[0].fuzzy is True
    assert result.pairs[0].similarity >= FUZZY_THRESHOLD
    assert result.pairs[0].left_key == ("ORD", "20261101", "A001")
    assert result.pairs[0].right_key == ("ORD", "20261101", "A002")


def test_fuzzy_missing_rapidfuzz_raises_config_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_import_error() -> Any:
        raise ImportError("No module named 'rapidfuzz'")

    monkeypatch.setattr(matcher_module, "_import_rapidfuzz", _raise_import_error)

    with pytest.raises(ConfigError) as exc_info:
        match_keys([("CUSTOMER-10001",)], [("CUSTOMER-10002",)], mode="fuzzy")

    message = str(exc_info.value)
    assert "rapidfuzz" in message
    assert "recon-diff[fuzzy]" in message
    assert exc_info.value.exit_code == 2


def test_fuzzy_mode_without_leftovers_does_not_require_rapidfuzz(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_import_error() -> Any:
        raise AssertionError("不应导入 rapidfuzz")

    monkeypatch.setattr(matcher_module, "_import_rapidfuzz", _raise_import_error)

    result = match_keys([("A",)], [("A",), ("B",)], mode="fuzzy")

    assert len(result.pairs) == 1
    assert result.right_only == (KeyGroup(("B",), (1,)),)


def test_invalid_mode_and_threshold_raise_config_error() -> None:
    with pytest.raises(ConfigError, match="未知主键匹配模式: regex"):
        match_keys([("A",)], [("A",)], mode="regex")

    with pytest.raises(ConfigError, match="fuzzy_threshold 必须在 0–100 之间"):
        match_keys([("A",)], [("A",)], mode="fuzzy", fuzzy_threshold=101.0)

    with pytest.raises(ConfigError, match="fuzzy_threshold 必须在 0–100 之间"):
        match_keys([("A",)], [("A",)], fuzzy_threshold=-0.1)


def test_match_keys_integrates_with_normalized_dataframe_keys() -> None:
    left_frame = pd.DataFrame({"order_id": [" ＣＵＳＴＯＭＥＲ-10001 ", "CUSTOMER-20002"]})
    right_frame = pd.DataFrame({"order_id": ["CUSTOMER-10002", "customer-20002"]})
    spec = KeySpec(["order_id"], ["trim", "width", "case"])

    left_keys = build_keys(left_frame, spec)
    right_keys = build_keys(right_frame, spec)
    result = match_keys(left_keys, right_keys, mode="fuzzy")

    assert len(result.pairs) == 2
    assert result.pairs[0].fuzzy is True
    assert result.pairs[0].left_key == ("customer-10001",)
    assert result.pairs[0].right_key == ("customer-10002",)
    assert result.pairs[1].fuzzy is False
    assert result.pairs[1].left_key == ("customer-20002",)
    assert result.pairs[1].right_key == ("customer-20002",)
    assert result.left_only == ()
    assert result.right_only == ()


def test_align_package_exports_matcher() -> None:
    assert align_pkg.match_keys is match_keys
    assert align_pkg.KeyPair is KeyPair
    assert align_pkg.KeyGroup is KeyGroup
    assert align_pkg.MatchResult is MatchResult
    assert align_pkg.FUZZY_THRESHOLD == FUZZY_THRESHOLD
    assert "match_keys" in align_pkg.__all__
    assert "KeyPair" in align_pkg.__all__


@pytest.mark.slow
def test_exact_match_one_million_rows_within_60_seconds() -> None:
    row_count = 1_000_000
    ids = [f"ORD-{index:08d}" for index in range(row_count)]
    left = pd.DataFrame({"order_id": ids, "shop_id": ["S1"] * row_count})
    right = pd.DataFrame(
        {
            "order_id": ids[100:] + [f"EXTRA-{index:05d}" for index in range(100)],
            "shop_id": ["S1"] * row_count,
        }
    )
    spec = KeySpec(["order_id", "shop_id"])

    started = time.perf_counter()
    left_keys = build_keys(left, spec)
    right_keys = build_keys(right, spec)
    result = match_keys(left_keys, right_keys, mode="exact")
    elapsed = time.perf_counter() - started

    assert elapsed <= 60.0, f"100 万行 exact 匹配耗时 {elapsed:.2f}s，超过 60s 验收线"
    assert len(result.pairs) == row_count - 100
    assert len(result.left_only) == 100
    assert len(result.right_only) == 100
    assert result.left_only[0] == KeyGroup((ids[0], "S1"), (0,))
    assert result.right_only[-1] == KeyGroup(("EXTRA-00099", "S1"), (row_count - 1,))
