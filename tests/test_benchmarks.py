from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from recon_diff.compare import run_compare
from recon_diff.config import load_config, resolve_compare_options

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "examples" / "benchmarks"
GENERATOR_PATH = ROOT / "scripts" / "generate_benchmarks.py"

ALL_RULES = [
    "time_window",
    "filter_membership",
    "currency",
    "dedup_key",
    "grain",
    "rounding",
    "late_arrival",
]
ANCHOR_IDS = [
    "case-01-refund-filter",
    "case-02-time-window-eod",
    "case-03-rounding",
    "case-04-currency-usd",
    "case-05-grain-split",
]


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("recon_diff_benchmark_generator", GENERATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GENERATOR = _load_generator()
BUILT_CASES = [builder() for builder in GENERATOR.CASE_BUILDERS]
BUILT_BY_ID = {case.id: case for case in BUILT_CASES}
CASE_DIRS = sorted(
    path for path in BENCH_DIR.iterdir() if path.is_dir() and path.name != "__pycache__"
)


def _case_meta(case_dir: Path) -> dict[str, Any]:
    return yaml.safe_load((case_dir / "case.yaml").read_text(encoding="utf-8"))


def _run_case(case_dir: Path) -> Any:
    config = load_config(case_dir / "config.yaml")
    options = resolve_compare_options(
        config, left=case_dir / "left.csv", right=case_dir / "right.csv"
    )
    return run_compare(options).result


def test_generator_builds_twenty_unique_cases() -> None:
    ids = [case.id for case in BUILT_CASES]
    assert len(ids) == 20
    assert len(set(ids)) == 20
    assert [case.id for case in BUILT_CASES if case.anchor] == ANCHOR_IDS
    assert [case.id for case in BUILT_CASES if not case.anchor] == [
        "case-06-late-arrival-cutoff",
        "case-07-dedup-duplicates",
        "case-08-grain-two-way",
        "case-09-rounding-small",
        "case-10-currency-multi",
        "case-11-filter-cancelled",
        "case-12-time-window-midnight",
        "case-13-late-arrival-added",
        "case-14-identical-clean",
        "case-15-random-unexplained",
        "case-16-mixed-filter-rounding",
        "case-17-mixed-time-currency",
        "case-18-multi-value-currency",
        "case-19-fuzzy-key-typos",
        "case-20-dedup-triple-copies",
    ]


def test_benchmark_directories_are_complete() -> None:
    assert [path.name for path in CASE_DIRS] == sorted(BUILT_BY_ID)
    assert (BENCH_DIR / "README.md").is_file()
    for case_dir in CASE_DIRS:
        for filename in ("left.csv", "right.csv", "config.yaml", "case.yaml"):
            assert (case_dir / filename).is_file(), f"{case_dir.name} 缺少 {filename}"
        meta = _case_meta(case_dir)
        assert meta["id"] == case_dir.name
        assert meta["anchor"] is BUILT_BY_ID[case_dir.name].anchor
        assert meta["title"]
        assert meta["known_root_cause"]
        assert meta["expected_rule"] == BUILT_BY_ID[case_dir.name].expected_rule
        assert meta["expected_rules"] == BUILT_BY_ID[case_dir.name].expected_rules
        assert meta["expected_exit_code"] == BUILT_BY_ID[case_dir.name].expected_exit_code
        assert meta["expected_total_delta"] == pytest.approx(
            BUILT_BY_ID[case_dir.name].expected_total_delta, abs=1e-9
        )
        assert meta["expected_abs_delta"] == pytest.approx(
            BUILT_BY_ID[case_dir.name].expected_abs_delta, abs=1e-9
        )
        assert meta["expected_diff"] == BUILT_BY_ID[case_dir.name].expected_diff


@pytest.mark.parametrize("case_dir", CASE_DIRS, ids=lambda path: path.name)
def test_benchmark_metadata_is_self_consistent(case_dir: Path) -> None:
    meta = _case_meta(case_dir)
    rules = meta["expected_rules"]
    assert len(rules) == len(set(rules))
    assert set(rules) <= set(ALL_RULES)
    diff = meta["expected_diff"]
    has_diff = diff["added"] + diff["removed"] + diff["changed"] > 0
    assert meta["expected_exit_code"] == (1 if has_diff else 0)
    if has_diff:
        if meta["id"] == "case-15-random-unexplained":
            assert rules == []
            assert meta["expected_rule"] is None
        else:
            assert rules, "存在差异的基准必须标注期望归因规则"
            assert meta["expected_rule"] == rules[0]
    else:
        assert meta["expected_rule"] is None and rules == []
        assert meta["expected_total_delta"] == 0.0
        assert meta["expected_abs_delta"] == 0.0


def test_generator_is_idempotent_and_matches_checked_in_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = tmp_path / "benchmarks"
    out_dir.mkdir()
    monkeypatch.setattr(GENERATOR, "BENCH_DIR", out_dir)
    cases = [builder() for builder in GENERATOR.CASE_BUILDERS]
    for case in cases:
        GENERATOR.write_case(case)
    GENERATOR.write_readme(cases)

    expected_names = {"README.md", *BUILT_BY_ID}
    assert {path.name for path in out_dir.iterdir()} == expected_names
    for case in cases:
        for filename in ("left.csv", "right.csv", "config.yaml", "case.yaml"):
            # 统一换行符后再比较：Windows CI 的 git checkout 可能把 LF 转成 CRLF
            generated = (out_dir / case.id / filename).read_text(encoding="utf-8")
            checked_in = (BENCH_DIR / case.id / filename).read_text(encoding="utf-8")
            assert generated == checked_in, f"{case.id}/{filename} 与生成器输出不一致"
    assert (out_dir / "README.md").read_text(encoding="utf-8") == (
        BENCH_DIR / "README.md"
    ).read_text(encoding="utf-8")


def test_mixed_cases_declare_primary_and_secondary_rules() -> None:
    expected = {
        "case-16-mixed-filter-rounding": ("filter_membership", ["filter_membership", "rounding"]),
        "case-17-mixed-time-currency": ("time_window", ["time_window", "currency"]),
    }
    for case_id, (primary, rules) in expected.items():
        meta = _case_meta(BENCH_DIR / case_id)
        assert meta["expected_rule"] == primary
        assert meta["expected_rules"] == rules


def test_unexplained_case_has_no_rule_and_dispersed_differences() -> None:
    meta = _case_meta(BENCH_DIR / "case-15-random-unexplained")
    assert meta["expected_rule"] is None
    assert meta["expected_rules"] == []
    assert meta["expected_diff"] == {"added": 15, "removed": 25, "changed": 20}
    result = _run_case(BENCH_DIR / "case-15-random-unexplained")
    items = result.diff_items()
    left_rows = [item.left for item in items if item.left is not None]
    assert len(left_rows) == 45
    for column in ("status", "channel"):
        counts: dict[str, int] = {}
        for row in left_rows:
            value = str(row.get(column, ""))
            counts[value] = counts.get(value, 0) + 1
        assert max(counts.values()) / len(left_rows) < 0.6
    hours: dict[str, int] = {}
    for row in left_rows:
        hour = str(row.get("created_at", ""))[11:13]
        hours[hour] = hours.get(hour, 0) + 1
    assert max(hours.values()) / len(left_rows) < 0.6


def test_multi_value_currency_case_has_two_column_changes_per_row() -> None:
    case_dir = BENCH_DIR / "case-18-multi-value-currency"
    result = _run_case(case_dir)
    assert len(result.changed) == 4
    for change in result.changed:
        assert sorted(item.column for item in change.changes) == ["amount", "fee"]
        assert all(item.numeric for item in change.changes)
        assert all(item.delta is not None for item in change.changes)


def test_clean_and_fuzzy_cases_have_no_differences() -> None:
    for case_id in ("case-14-identical-clean", "case-19-fuzzy-key-typos"):
        case_dir = BENCH_DIR / case_id
        meta = _case_meta(case_dir)
        result = _run_case(case_dir)
        assert not result.has_differences
        assert result.diff_count == 0
        assert result.total_amount_delta == 0.0
        assert result.total_abs_delta == 0.0
        assert meta["expected_exit_code"] == 0
    fuzzy = _run_case(BENCH_DIR / "case-19-fuzzy-key-typos")
    assert fuzzy.matched_rows == 25
    assert fuzzy.unchanged_rows == 25
    assert fuzzy.unmatched_key_rate == 0.0
