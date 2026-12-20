from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from explain_support import BENCH_DIR, load_benchmark
from recon_diff.explain import RULE_REGISTRY, explain_diff, get_rule
from recon_diff.models import DEFAULT_RULES

CASE_DIRS = sorted(path for path in BENCH_DIR.iterdir() if path.is_dir())


def _meta(case_dir: Path) -> dict[str, Any]:
    payload = yaml.safe_load((case_dir / "case.yaml").read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_registry_contains_all_seven_rules_in_config_order() -> None:
    assert list(RULE_REGISTRY) == list(DEFAULT_RULES)
    assert len(RULE_REGISTRY) == 7
    for name in DEFAULT_RULES:
        assert get_rule(name) is RULE_REGISTRY[name]
    assert get_rule("unknown_rule") is None


@pytest.mark.parametrize("case_dir", CASE_DIRS, ids=lambda path: path.name)
def test_benchmark_expected_rule_sequence(case_dir: Path) -> None:
    meta = _meta(case_dir)
    expected_rules = list(meta.get("expected_rules") or [])
    run = load_benchmark(case_dir.name)

    outcome = explain_diff(run.result, run.context)

    rules = list(dict.fromkeys(item.rule for item in outcome.explanations))
    assert rules == expected_rules
    assert all(item.rule in expected_rules for item in outcome.explanations)
    assert all(item.explained_amount > 0 for item in outcome.explanations)
    if expected_rules:
        assert outcome.explanations[0].rule == meta["expected_rule"]
        assert outcome.explained_ratio == pytest.approx(1.0, abs=1e-9)
        assert outcome.residual_ratio == pytest.approx(0.0, abs=1e-9)
        assert outcome.residual_amount == pytest.approx(0.0, abs=1e-9)
        assert outcome.residual_item_ids == []
        assert outcome.explained_amount == pytest.approx(meta["expected_abs_delta"], abs=1e-6)
        assert outcome.explained_net_amount == pytest.approx(meta["expected_total_delta"], abs=1e-6)
    else:
        assert outcome.explanations == []
        assert outcome.explained_amount == 0.0
        assert outcome.explained_ratio == 0.0
        if meta["expected_exit_code"] == 0:
            # 无差异：case-14 / case-19
            assert outcome.total_abs_delta == 0.0
            assert outcome.residual_item_ids == []
        else:
            # 有差异但无归因：case-15，残差应覆盖全部差异
            assert outcome.residual_item_ids


def test_case_15_unexplained_differences_become_full_residual() -> None:
    run = load_benchmark("case-15-random-unexplained")

    outcome = explain_diff(run.result, run.context)

    assert outcome.explanations == []
    assert outcome.explained_amount == 0.0
    assert outcome.explained_net_amount == 0.0
    assert outcome.explained_ratio == 0.0
    assert outcome.total_abs_delta == pytest.approx(29829.49)
    assert outcome.total_amount_delta == pytest.approx(-11823.09)
    assert outcome.residual_amount == pytest.approx(29829.49)
    assert outcome.residual_net_amount == pytest.approx(-11823.09)
    assert outcome.residual_ratio == pytest.approx(1.0)
    assert len(outcome.residual_item_ids) == 60
    assert len(set(outcome.residual_item_ids)) == 60
    assert [note["rule"] for note in outcome.rule_notes] == list(DEFAULT_RULES)
    assert all(note["note"] == "未命中" for note in outcome.rule_notes)


def test_every_rule_is_exercised_by_at_least_one_benchmark() -> None:
    hit_rules: set[str] = set()
    for case_dir in CASE_DIRS:
        run = load_benchmark(case_dir.name)
        outcome = explain_diff(run.result, run.context)
        hit_rules.update(item.rule for item in outcome.explanations)

    assert hit_rules == set(DEFAULT_RULES)


def test_explanations_are_sorted_and_item_ids_do_not_overlap() -> None:
    for case_dir in CASE_DIRS:
        run = load_benchmark(case_dir.name)
        outcome = explain_diff(run.result, run.context)
        amounts = [item.explained_amount for item in outcome.explanations]
        assert amounts == sorted(amounts, reverse=True), case_dir.name
        claimed_ids = [item_id for item in outcome.explanations for item_id in item.item_ids]
        assert len(claimed_ids) == len(set(claimed_ids)), case_dir.name
        total = sum(item.explained_amount for item in outcome.explanations)
        assert outcome.explained_amount == pytest.approx(total, abs=1e-6), case_dir.name
        total_net = sum(item.net_amount for item in outcome.explanations)
        assert outcome.explained_net_amount == pytest.approx(total_net, abs=1e-6), case_dir.name


def test_mixed_cases_explanations_follow_expected_priority() -> None:
    expected = {
        "case-16-mixed-filter-rounding": [("filter_membership", 4500.0), ("rounding", 0.08)],
        "case-17-mixed-time-currency": [("time_window", 2400.0), ("currency", 1830.0)],
    }
    for case_id, wanted in expected.items():
        run = load_benchmark(case_id)
        outcome = explain_diff(run.result, run.context)
        assert [(item.rule, item.explained_amount) for item in outcome.explanations] == [
            (rule, pytest.approx(amount)) for rule, amount in wanted
        ]
        assert outcome.explained_ratio == pytest.approx(1.0)
        assert outcome.residual_item_ids == []


def test_explanation_is_deterministic() -> None:
    run = load_benchmark("case-17-mixed-time-currency")
    first = explain_diff(run.result, run.context).to_dict()
    second = explain_diff(run.result, run.context).to_dict()
    assert first == second


def test_explanation_round_trips_through_dict() -> None:
    run = load_benchmark("case-10-currency-multi")
    outcome = explain_diff(run.result, run.context)
    restored = type(outcome).from_dict(outcome.to_dict())
    assert restored.to_dict() == outcome.to_dict()
