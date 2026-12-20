"""currency 归因规则：变更行左右币种不同，按汇率折算到基准币种后各值列一致。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from recon_diff.align import canonical_category, canonical_decimal, parse_decimal
from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    amounts_close,
    make_explanation,
    to_float,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "currency"


def _currency_code(value: Any) -> str:
    """币种代码规范化：全角转半角、去空白并转大写；空值返回 ""。"""
    return canonical_category(value).upper()


def _rate_table(context: ExplainContext) -> dict[str, Decimal]:
    """币种 → 折算到基准币种的汇率（基准币种自身为 1）。"""
    rates: dict[str, Decimal] = {}
    for code, rate in context.settings.exchange_rates.items():
        normalized = str(code).strip().upper()
        if normalized:
            rates[normalized] = Decimal(str(rate))
    base = context.settings.base_currency
    if base and base.strip():
        rates.setdefault(base.strip().upper(), Decimal(1))
    return rates


def _format_ratio(value: float) -> str:
    return canonical_decimal(Decimal(str(round(value, 6))))


def _converted_changes(
    item: DiffItem,
    rate_left: Decimal,
    rate_right: Decimal,
    context: ExplainContext,
) -> list[dict[str, Any]] | None:
    """逐值列折算并比对；任一值列非数值或折算后不一致则返回 None。"""
    converted: list[dict[str, Any]] = []
    scale = max(float(rate_left), float(rate_right), 1.0)
    for change in item.changes:
        if not change.numeric or change.delta is None:
            return None
        raw_left = parse_decimal(change.left)
        raw_right = parse_decimal(change.right)
        if raw_left is None or raw_right is None:
            return None
        left_base = raw_left * rate_left
        right_base = raw_right * rate_right
        if not amounts_close(left_base, right_base, context, scale=scale):
            return None
        converted.append(
            {
                "column": change.column,
                "left": change.left,
                "right": change.right,
                "left_base": to_float(left_base),
                "right_base": to_float(right_base),
                "delta_base": to_float(right_base - left_base),
            }
        )
    return converted or None


def currency_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测币种口径差异：变更行左右币种不同，按汇率折算到基准币种后各值列一致。"""
    left_column = context.currency_column_left
    right_column = context.currency_column_right
    if not items or not left_column or not right_column:
        return []
    rates = _rate_table(context)
    if not rates:
        return []
    changed_items = [item for item in items if item.kind == "changed"]
    if not changed_items:
        return []

    groups: dict[tuple[str, str], list[tuple[DiffItem, list[dict[str, Any]]]]] = {}
    for item in changed_items:
        if item.left is None or item.right is None or not item.changes:
            continue
        left_code = _currency_code(item.left.get(left_column))
        right_code = _currency_code(item.right.get(right_column))
        if not left_code or not right_code or left_code == right_code:
            continue
        rate_left = rates.get(left_code)
        rate_right = rates.get(right_code)
        if rate_left is None or rate_right is None:
            continue
        converted = _converted_changes(item, rate_left, rate_right, context)
        if converted is None:
            continue
        groups.setdefault((left_code, right_code), []).append((item, converted))

    base = context.settings.base_currency
    base_code = base.strip().upper() if base and base.strip() else None
    explanations: list[Explanation] = []
    for (left_code, right_code), entries in sorted(groups.items()):
        claimed = [item for item, _ in entries]
        rate_left = rates[left_code]
        rate_right = rates[right_code]
        ratio = float(rate_right / rate_left)
        ratio_text = _format_ratio(ratio)
        evidence = [
            {
                "item_id": item.item_id,
                "key": item.key,
                "kind": item.kind,
                "left_currency": left_code,
                "right_currency": right_code,
                "delta": item.delta,
                "changes": converted,
            }
            for item, converted in entries[:EVIDENCE_LIMIT]
        ]
        title = (
            f"币种不一致：左表 {left_code} 对右表 {right_code}，"
            f"按 1 {right_code} = {ratio_text} {left_code} 折算后一致（{len(claimed)} 行）"
        )
        suggestion = (
            f"核对币种口径：右表 {right_code} 金额按 1 {right_code} = {ratio_text} {left_code} "
            "折算后与左表一致；确认两侧币种列是否应统一，或在导出时完成汇率折算"
        )
        details: dict[str, Any] = {
            "base_currency": base_code,
            "left_currency": left_code,
            "right_currency": right_code,
            "rate_left": to_float(rate_left),
            "rate_right": to_float(rate_right),
            "conversion_ratio": round(ratio, 6),
            "count": len(claimed),
            "changed_count": len(changed_items),
            "value_pairs": [pair.to_dict() for pair in context.value_pairs],
        }
        explanations.append(
            make_explanation(
                rule=RULE,
                title=title,
                covered=claimed,
                all_items=items,
                evidence=evidence,
                suggestion=suggestion,
                details=details,
            )
        )
    explanations.sort(key=lambda explanation: (-explanation.explained_amount, explanation.title))
    return explanations


__all__ = ["RULE", "currency_rule"]
