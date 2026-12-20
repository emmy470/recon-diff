"""filter_membership 归因规则：差异行集中在某分类列取值，且该取值在对侧几乎不存在。"""

from __future__ import annotations

from typing import Any

from recon_diff.align import canonical_category
from recon_diff.explain.rules.common import EVIDENCE_LIMIT, make_explanation
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "filter_membership"
#: 对侧该取值行占比不超过此值时，视为「对侧没有这个取值」
OTHER_SIDE_MAX_SHARE = 0.02


def _candidate_columns(context: ExplainContext) -> list[str]:
    """两侧画像共有的低基数分类列（排除主键、时间列、币种列与值列）。"""
    excluded: set[str] = set(context.key_columns)
    for pair in context.value_pairs:
        excluded.add(pair.left)
        excluded.add(pair.right)
    for column in (
        context.time_column_left,
        context.time_column_right,
        context.currency_column_left,
        context.currency_column_right,
    ):
        if column:
            excluded.add(column)
    common = (
        set(context.left_profile.value_counts) & set(context.right_profile.value_counts)
    ) - excluded
    ordered = [column for column in context.left_columns if column in common]
    for column in sorted(common):
        if column not in ordered:
            ordered.append(column)
    return ordered


def _build_explanation(
    *,
    column: str,
    value: str,
    claimed: list[DiffItem],
    all_items: list[DiffItem],
    context: ExplainContext,
    side: str,
    other_side: str,
) -> Explanation:
    share = len(claimed) / len(all_items)
    other_profile = context.right_profile if other_side == "right" else context.left_profile
    own_profile = context.left_profile if side == "left" else context.right_profile
    other_count = int(other_profile.value_counts.get(column, {}).get(value, 0))
    other_share = other_count / other_profile.row_count if other_profile.row_count else 0.0
    own_count = int(own_profile.value_counts.get(column, {}).get(value, len(claimed)))
    side_label = "左侧" if side == "left" else "右侧"
    filters = context.filters_right if other_side == "right" else context.filters_left
    side_arg = "right" if other_side == "right" else "left"
    if filters:
        filter_hint = "；".join(filters)
        suggestion = (
            f"核对{('右表' if other_side == 'right' else '左表')}过滤条件是否排除了 "
            f"{column}={value}（当前声明：{filter_hint}）"
        )
    else:
        suggestion = (
            f"核对{('右表' if other_side == 'right' else '左表')}过滤条件是否排除了 "
            f"{column}={value}；如属有意口径，请在配置 {side_arg}.filters 中声明"
        )
    title = (
        f"过滤口径差异：{column}={value}（{side_label}独有，"
        f"占差异行 {share:.1%}，{len(claimed)}/{len(all_items)}）"
    )
    evidence = [
        {
            "item_id": item.item_id,
            "key": item.key,
            "kind": item.kind,
            "column": column,
            "value": value,
            "delta": item.delta,
        }
        for item in claimed[:EVIDENCE_LIMIT]
    ]
    details: dict[str, Any] = {
        "column": column,
        "value": value,
        "side": side,
        "missing_side": other_side,
        "diff_share": round(share, 6),
        "side_count": own_count,
        "missing_side_count": other_count,
        "missing_side_share": round(other_share, 6),
        "filters_left": list(context.filters_left),
        "filters_right": list(context.filters_right),
    }
    return make_explanation(
        rule=RULE,
        title=title,
        covered=claimed,
        all_items=all_items,
        evidence=evidence,
        suggestion=suggestion,
        details=details,
    )


def _evaluate_column(
    column: str, items: list[DiffItem], context: ExplainContext
) -> list[Explanation]:
    buckets: dict[str, dict[str, list[DiffItem]]] = {}
    for item in items:
        if item.kind == "removed" and item.left is not None:
            value = canonical_category(item.left.get(column))
            bucket_side = "removed"
        elif item.kind == "added" and item.right is not None:
            value = canonical_category(item.right.get(column))
            bucket_side = "added"
        else:
            continue
        if not value:
            continue
        buckets.setdefault(value, {"removed": [], "added": []})[bucket_side].append(item)

    min_share = context.settings.min_share
    explanations: list[Explanation] = []
    for value in sorted(buckets):
        bucket = buckets[value]
        for kind, side, other_side, profile in (
            ("removed", "left", "right", context.right_profile),
            ("added", "right", "left", context.left_profile),
        ):
            claimed = bucket[kind]
            if not claimed:
                continue
            share = len(claimed) / len(items)
            if share < min_share:
                continue
            other_count = int(profile.value_counts.get(column, {}).get(value, 0))
            other_share = other_count / profile.row_count if profile.row_count else 0.0
            if other_count > 0 and other_share > OTHER_SIDE_MAX_SHARE:
                continue
            explanations.append(
                _build_explanation(
                    column=column,
                    value=value,
                    claimed=claimed,
                    all_items=items,
                    context=context,
                    side=side,
                    other_side=other_side,
                )
            )
    return explanations


def filter_membership_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测过滤口径差异：差异行集中在某分类列取值且该取值在对侧几乎不存在。"""
    if not items:
        return []
    explanations: list[Explanation] = []
    for column in _candidate_columns(context):
        explanations.extend(_evaluate_column(column, items, context))
    explanations.sort(key=lambda item: (-item.explained_amount, item.title))
    return explanations


__all__ = ["OTHER_SIDE_MAX_SHARE", "RULE", "filter_membership_rule"]
