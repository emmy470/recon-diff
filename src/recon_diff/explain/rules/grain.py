"""grain 归因规则：同一主键两侧行数不同（粒度拆分 / 汇总）但主金额合计一致。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from recon_diff.align import parse_decimal
from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    amounts_close,
    make_explanation,
    row_signature,
    to_float,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "grain"
SAMPLE_KEYS_LIMIT = 20


def _has_duplicate_rows(items: list[DiffItem], side: str) -> bool:
    signatures: list[tuple[str, ...]] = []
    for item in items:
        row = item.left if side == "left" else item.right
        if row is not None:
            signatures.append(row_signature(row))
    return len(signatures) != len(set(signatures))


def _primary_total(items: list[DiffItem], side: str, context: ExplainContext) -> Decimal | None:
    """单侧某主键全部差异行的主金额列合计；主金额缺失或无法解析时返回 None。"""
    column = context.primary_left_value if side == "left" else context.primary_right_value
    if column is None or not items:
        return None
    total = Decimal(0)
    for item in items:
        row = item.left if side == "left" else item.right
        if row is None or column not in row:
            return None
        value = parse_decimal(row.get(column))
        if value is None:
            return None
        total += value
    return total


def grain_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测粒度不一致：同一主键两侧行数不同、无整行重复，且主金额合计在容差内相等。"""
    if not items or context.primary_left_value is None or context.primary_right_value is None:
        return []
    removed_by_key: dict[str, list[DiffItem]] = {}
    added_by_key: dict[str, list[DiffItem]] = {}
    for item in items:
        if item.kind == "removed" and item.left is not None:
            removed_by_key.setdefault(item.key, []).append(item)
        elif item.kind == "added" and item.right is not None:
            added_by_key.setdefault(item.key, []).append(item)

    claimed_keys: list[str] = []
    evidence: list[dict[str, Any]] = []
    total_left = Decimal(0)
    total_right = Decimal(0)
    rows_left = 0
    rows_right = 0
    for key in sorted(set(removed_by_key) & set(added_by_key)):
        left_items = removed_by_key[key]
        right_items = added_by_key[key]
        if len(left_items) == len(right_items):
            continue
        if _has_duplicate_rows(left_items, "left") or _has_duplicate_rows(right_items, "right"):
            continue
        left_amount = _primary_total(left_items, "left", context)
        right_amount = _primary_total(right_items, "right", context)
        if left_amount is None or right_amount is None:
            continue
        if not amounts_close(left_amount, right_amount, context):
            continue
        claimed_keys.append(key)
        total_left += left_amount
        total_right += right_amount
        rows_left += len(left_items)
        rows_right += len(right_items)
        if len(evidence) < EVIDENCE_LIMIT:
            evidence.append(
                {
                    "item_id": left_items[0].item_id,
                    "key": key,
                    "left_rows": len(left_items),
                    "right_rows": len(right_items),
                    "left_total": to_float(left_amount),
                    "right_total": to_float(right_amount),
                }
            )

    if not claimed_keys:
        return []
    key_set = set(claimed_keys)
    claimed = [item for item in items if item.kind in ("added", "removed") and item.key in key_set]
    key_samples = [
        {
            "key": key,
            "left_rows": len(removed_by_key[key]),
            "right_rows": len(added_by_key[key]),
        }
        for key in claimed_keys[:SAMPLE_KEYS_LIMIT]
    ]
    title = (
        f"粒度不一致：{len(claimed_keys)} 个主键两侧行数不同但主金额合计一致"
        f"（左表 {rows_left} 行 / 右表 {rows_right} 行）"
    )
    suggestion = (
        "核对两侧明细粒度（如一侧按主键汇总为 1 行、另一侧拆成多行子单）；"
        "先按主键汇总到同一粒度再对账，或明确两侧粒度口径"
    )
    details: dict[str, Any] = {
        "key_count": len(claimed_keys),
        "keys": key_samples,
        "keys_truncated": len(claimed_keys) > SAMPLE_KEYS_LIMIT,
        "left_rows": rows_left,
        "right_rows": rows_right,
        "left_total": to_float(total_left),
        "right_total": to_float(total_right),
        "diff_item_count": len(claimed),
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


__all__ = ["RULE", "SAMPLE_KEYS_LIMIT", "grain_rule"]
