"""dedup_key 归因规则：同一主键一侧多出的行是整行重复（去重键不一致）。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    make_explanation,
    row_signature,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "dedup_key"
SAMPLE_KEYS_LIMIT = 20


def _signatures(items: list[DiffItem], side: str) -> Counter[tuple[str, ...]]:
    counter: Counter[tuple[str, ...]] = Counter()
    for item in items:
        row = item.left if side == "left" else item.right
        if row is not None:
            counter[row_signature(row)] += 1
    return counter


def _direction_text(extra_left: int, extra_right: int) -> str:
    if extra_right and not extra_left:
        return f"右表多出 {extra_right} 行"
    if extra_left and not extra_right:
        return f"左表多出 {extra_left} 行"
    return f"左表多出 {extra_left} 行、右表多出 {extra_right} 行"


def _suggestion(extra_left: int, extra_right: int) -> str:
    if extra_right and not extra_left:
        target = "右表"
    elif extra_left and not extra_right:
        target = "左表"
    else:
        target = "两侧"
    return (
        f"核对{target}是否缺少去重步骤：同一主键出现多行完全相同的记录；"
        "在取数逻辑中按主键去重（或改用唯一的明细主键）后再对账"
    )


def dedup_key_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测去重键不一致：同一主键两侧行数不同，且去重后的整行集合完全相同。"""
    del context
    if not items:
        return []
    removed_by_key: dict[str, list[DiffItem]] = {}
    added_by_key: dict[str, list[DiffItem]] = {}
    for item in items:
        if item.kind == "removed" and item.left is not None:
            removed_by_key.setdefault(item.key, []).append(item)
        elif item.kind == "added" and item.right is not None:
            added_by_key.setdefault(item.key, []).append(item)

    claimed_keys: list[str] = []
    key_samples: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    extra_left = 0
    extra_right = 0
    rows_left = 0
    rows_right = 0
    for key in sorted(set(removed_by_key) & set(added_by_key)):
        left_items = removed_by_key[key]
        right_items = added_by_key[key]
        if len(left_items) == len(right_items):
            continue
        left_signatures = _signatures(left_items, "left")
        right_signatures = _signatures(right_items, "right")
        if set(left_signatures) != set(right_signatures):
            continue
        duplicate_side = "right" if len(right_items) > len(left_items) else "left"
        extra = abs(len(right_items) - len(left_items))
        if duplicate_side == "right":
            extra_right += extra
        else:
            extra_left += extra
        rows_left += len(left_items)
        rows_right += len(right_items)
        claimed_keys.append(key)
        if len(key_samples) < SAMPLE_KEYS_LIMIT:
            key_samples.append(
                {
                    "key": key,
                    "left_rows": len(left_items),
                    "right_rows": len(right_items),
                    "extra_rows": extra,
                    "duplicate_side": duplicate_side,
                }
            )
        if len(evidence) < EVIDENCE_LIMIT:
            example = (right_items if duplicate_side == "right" else left_items)[0]
            evidence.append(
                {
                    "item_id": example.item_id,
                    "key": key,
                    "duplicate_side": duplicate_side,
                    "left_rows": len(left_items),
                    "right_rows": len(right_items),
                    "extra_rows": extra,
                    "delta": example.delta,
                }
            )

    if not claimed_keys:
        return []
    key_set = set(claimed_keys)
    claimed = [item for item in items if item.kind in ("added", "removed") and item.key in key_set]
    direction = _direction_text(extra_left, extra_right)
    title = (
        f"重复行未去重：{len(claimed_keys)} 个主键存在整行重复（{direction}，"
        f"左表 {rows_left} 行 / 右表 {rows_right} 行）"
    )
    details: dict[str, Any] = {
        "key_count": len(claimed_keys),
        "duplicate_keys": claimed_keys[:SAMPLE_KEYS_LIMIT],
        "duplicate_keys_truncated": len(claimed_keys) > SAMPLE_KEYS_LIMIT,
        "extra_rows_left": extra_left,
        "extra_rows_right": extra_right,
        "extra_rows": extra_left + extra_right,
        "rows_left": rows_left,
        "rows_right": rows_right,
        "diff_item_count": len(claimed),
    }
    return [
        make_explanation(
            rule=RULE,
            title=title,
            covered=claimed,
            all_items=items,
            evidence=evidence,
            suggestion=_suggestion(extra_left, extra_right),
            details=details,
        )
    ]


__all__ = ["RULE", "SAMPLE_KEYS_LIMIT", "dedup_key_rule"]
