"""归因规则共用工具：金额汇总、容差判断、解释对象构造与样例裁剪。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any, Literal

from recon_diff.models import DiffItem, ExplainContext, Explanation

EVIDENCE_LIMIT = 5
MIN_CLUSTER_ITEMS = 3

RuleFn = Callable[[list[DiffItem], ExplainContext], list[Explanation]]
Side = Literal["left", "right"]


def item_row(item: DiffItem, side: Side) -> dict[str, Any] | None:
    """返回差异项在指定一侧的行数据（该侧不存在该行时为 None）。"""
    return item.left if side == "left" else item.right


def sum_abs(items: Sequence[DiffItem]) -> Decimal:
    """差异项主值列差额绝对值的合计（Decimal 精度）。"""
    total = Decimal(0)
    for item in items:
        total += abs(Decimal(str(item.delta)))
    return total


def sum_signed(items: Sequence[DiffItem]) -> Decimal:
    """差异项主值列差额的有符号合计（Decimal 精度）。"""
    total = Decimal(0)
    for item in items:
        total += Decimal(str(item.delta))
    return total


def to_float(value: Decimal) -> float:
    """Decimal 转 float，并把 -0.0 归零。"""
    number = float(value)
    return 0.0 if number == 0 else number


def make_explanation(
    *,
    rule: str,
    title: str,
    covered: Sequence[DiffItem],
    all_items: Sequence[DiffItem],
    evidence: list[dict[str, Any]],
    suggestion: str,
    details: dict[str, Any] | None = None,
) -> Explanation:
    """用被规则覆盖的差异项构造 Explanation（解释率与置信度均按金额占比口径）。"""
    gross = sum_abs(covered)
    net = sum_signed(covered)
    total = sum_abs(all_items)
    ratio = float(gross / total) if total > 0 else 0.0
    ratio = min(max(ratio, 0.0), 1.0)
    return Explanation(
        rule=rule,
        title=title,
        explained_amount=to_float(gross),
        net_amount=to_float(net),
        explained_ratio=ratio,
        confidence=ratio,
        item_count=len(covered),
        item_ids=[item.item_id for item in covered],
        evidence=list(evidence[:EVIDENCE_LIMIT]),
        suggestion=suggestion,
        details=dict(details or {}),
    )


def amounts_close(
    left: Decimal,
    right: Decimal,
    context: ExplainContext,
    *,
    scale: float = 1.0,
) -> bool:
    """金额是否在归因容差内一致（至少 0.01，按 scale 放大后叠加相对容差）。"""
    difference = abs(left - right)
    if difference.is_zero():
        return True
    base_tolerance = Decimal(str(max(context.abs_tolerance, 0.01))) * Decimal(str(max(1.0, scale)))
    relative_tolerance = Decimal(str(context.rel_tolerance)) * max(abs(left), abs(right))
    return difference <= base_tolerance + relative_tolerance


__all__ = [
    "EVIDENCE_LIMIT",
    "MIN_CLUSTER_ITEMS",
    "RuleFn",
    "Side",
    "amounts_close",
    "item_row",
    "make_explanation",
    "sum_abs",
    "sum_signed",
    "to_float",
]
