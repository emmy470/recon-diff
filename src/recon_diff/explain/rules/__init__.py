"""归因规则注册表：7 条候选归因规则。"""

from __future__ import annotations

from recon_diff.explain.rules.common import RuleFn
from recon_diff.explain.rules.currency import currency_rule
from recon_diff.explain.rules.dedup_key import dedup_key_rule
from recon_diff.explain.rules.filter_membership import filter_membership_rule
from recon_diff.explain.rules.grain import grain_rule
from recon_diff.explain.rules.late_arrival import late_arrival_rule
from recon_diff.explain.rules.rounding import rounding_rule
from recon_diff.explain.rules.time_window import time_window_rule

RULE_REGISTRY: dict[str, RuleFn] = {
    "time_window": time_window_rule,
    "filter_membership": filter_membership_rule,
    "currency": currency_rule,
    "dedup_key": dedup_key_rule,
    "grain": grain_rule,
    "rounding": rounding_rule,
    "late_arrival": late_arrival_rule,
}


def get_rule(name: str) -> RuleFn | None:
    """按规则名取规则函数；未知规则返回 None。"""
    return RULE_REGISTRY.get(name)


__all__ = ["RULE_REGISTRY", "RuleFn", "get_rule"]
