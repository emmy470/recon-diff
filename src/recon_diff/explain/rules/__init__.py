"""归因规则注册表（随开发进度逐步增补规则）。"""

from __future__ import annotations

from recon_diff.explain.rules.common import RuleFn
from recon_diff.explain.rules.filter_membership import filter_membership_rule
from recon_diff.explain.rules.time_window import time_window_rule

RULE_REGISTRY: dict[str, RuleFn] = {
    "filter_membership": filter_membership_rule,
    "time_window": time_window_rule,
}


def get_rule(name: str) -> RuleFn | None:
    """按规则名取规则函数；未实现/未知规则返回 None。"""
    return RULE_REGISTRY.get(name)


__all__ = ["RULE_REGISTRY", "RuleFn", "get_rule"]
