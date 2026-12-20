"""差异归因层：候选归因规则与归因引擎。"""

from recon_diff.explain.engine import explain_diff, explain_run
from recon_diff.explain.rules import RULE_REGISTRY, get_rule

__all__ = ["RULE_REGISTRY", "explain_diff", "explain_run", "get_rule"]
