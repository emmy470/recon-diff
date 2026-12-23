"""recon-diff 自定义归因规则插件示例：sign_flip（正负号录反）。

当两表同一主键的非零金额互为相反数（在容差内）时，判定为一方按方向记账、
另一方按绝对值记账导致的正负号口径差异。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from recon_diff.align import parse_decimal
from recon_diff.models import DiffItem, ExplainContext, Explanation
from recon_diff.rules import EVIDENCE_LIMIT, amounts_close, make_explanation

RULE_NAME = "sign_flip"


def _amount(row: dict[str, Any] | None, column: str | None) -> Decimal | None:
    if row is None or column is None:
        return None
    return parse_decimal(row.get(column))


def sign_flip_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """认领左右金额符号相反且绝对值一致的差异项。"""
    left_column = context.primary_left_value
    right_column = context.primary_right_value
    if left_column is None or right_column is None:
        return []

    covered: list[DiffItem] = []
    evidence: list[dict[str, Any]] = []
    for item in items:
        left = _amount(item.left, left_column)
        right = _amount(item.right, right_column)
        if left is None or right is None or left == 0 or right == 0:
            continue
        if (left > 0) == (right > 0):
            continue
        if not amounts_close(left, -right, context):
            continue
        covered.append(item)
        if len(evidence) < EVIDENCE_LIMIT:
            evidence.append(
                {
                    "key": item.key,
                    "left": str(left),
                    "right": str(right),
                }
            )

    if not covered:
        return []
    return [
        make_explanation(
            rule=RULE_NAME,
            title="正负号录反",
            covered=covered,
            all_items=items,
            evidence=evidence,
            suggestion="核对两表金额正负号口径，确认是否一方按方向记账、另一方按绝对值记账。",
        )
    ]


__all__ = ["RULE_NAME", "sign_flip_rule"]
