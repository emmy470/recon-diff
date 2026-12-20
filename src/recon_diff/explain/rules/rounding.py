"""rounding 归因规则：变更行的全部值列只有舍入级别的微小差额。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from recon_diff.align import canonical_decimal
from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    make_explanation,
    sum_abs,
    to_float,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "rounding"
DEFAULT_MIN_CAP = 0.5
DEFAULT_TOLERANCE_MULTIPLIER = 20.0


def resolve_rounding_cap(context: ExplainContext) -> float:
    """rounding 规则的绝对差额上限：显式配置优先，否则 max(0.5, 20 × abs_tolerance)。"""
    if context.settings.rounding_cap is not None:
        return float(context.settings.rounding_cap)
    return max(DEFAULT_MIN_CAP, DEFAULT_TOLERANCE_MULTIPLIER * float(context.abs_tolerance))


def rounding_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测舍入差异：变更行全部值列的绝对差额均不超过 rounding_cap。"""
    changed = [item for item in items if item.kind == "changed"]
    if not changed:
        return []
    cap = resolve_rounding_cap(context)
    cap_decimal = Decimal(str(cap))
    claimed: list[DiffItem] = []
    max_abs = Decimal(0)
    for item in changed:
        if not item.changes:
            continue
        qualifies = True
        item_max = Decimal(0)
        for change in item.changes:
            if not change.numeric or change.delta is None:
                qualifies = False
                break
            magnitude = abs(Decimal(str(change.delta)))
            if magnitude > cap_decimal:
                qualifies = False
                break
            item_max = max(item_max, magnitude)
        if not qualifies:
            continue
        claimed.append(item)
        max_abs = max(max_abs, item_max)
    if not claimed:
        return []
    total_abs = sum_abs(claimed)
    if total_abs <= 0:
        return []
    evidence = [
        {
            "item_id": item.item_id,
            "key": item.key,
            "kind": item.kind,
            "delta": item.delta,
            "changes": [
                {
                    "column": change.column,
                    "left": change.left,
                    "right": change.right,
                    "delta": change.delta,
                }
                for change in item.changes
            ],
        }
        for item in claimed[:EVIDENCE_LIMIT]
    ]
    title = (
        f"舍入差异：{len(claimed)} 行金额差额均不超过 {canonical_decimal(cap_decimal)}"
        f"（单项最大 {canonical_decimal(max_abs)}，绝对差额合计 {canonical_decimal(total_abs)}）"
    )
    suggestion = (
        "核对两侧金额的保留位数与舍入方式（四舍五入 / 截断 / 银行家舍入）是否一致；"
        "必要时统一按分或更高精度计算后再对账"
    )
    details: dict[str, Any] = {
        "rounding_cap": cap,
        "cap_from_config": context.settings.rounding_cap is not None,
        "abs_tolerance": context.abs_tolerance,
        "count": len(claimed),
        "changed_count": len(changed),
        "max_abs_delta": to_float(max_abs),
        "total_abs_delta": to_float(total_abs),
    }
    return [
        make_explanation(
            rule=RULE,
            title=title,
            covered=claimed,
            all_items=items,
            evidence=evidence,
            suggestion=suggestion,
            details=details,
        )
    ]


__all__ = [
    "DEFAULT_MIN_CAP",
    "DEFAULT_TOLERANCE_MULTIPLIER",
    "RULE",
    "resolve_rounding_cap",
    "rounding_rule",
]
