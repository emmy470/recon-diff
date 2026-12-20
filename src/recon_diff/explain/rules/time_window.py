"""time_window 归因规则：差异行集中在某小时/日切边界，或左右时间列存在系统性偏移。"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any

from recon_diff.align import parse_datetime
from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    MIN_CLUSTER_ITEMS,
    make_explanation,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "time_window"
_OFFSET_MIN_ITEMS = 2


def _parse_time(text: str | None, tz_name: str | None) -> dt.datetime | None:
    if not text or not text.strip():
        return None
    try:
        return parse_datetime(text, tz_name)
    except ValueError:
        return None


def _single_side_time(item: DiffItem, context: ExplainContext) -> dt.datetime | None:
    """缺失行取左表时间，新增行取右表时间；变更行不参与单侧时间聚集判定。"""
    if item.kind == "removed":
        return _parse_time(item.time_left, context.timezone_left)
    if item.kind == "added":
        return _parse_time(item.time_right, context.timezone_right)
    return None


def _raw_time(item: DiffItem) -> str | None:
    return item.time_left if item.kind == "removed" else item.time_right


def _near_midnight(parsed: dt.datetime, boundary_minutes: int) -> bool:
    if boundary_minutes <= 0:
        return False
    seconds = parsed.hour * 3600 + parsed.minute * 60 + parsed.second
    limit = boundary_minutes * 60
    return seconds < limit or seconds >= 24 * 3600 - limit


def _time_filters(context: ExplainContext) -> dict[str, list[str]]:
    return {
        "filters_left": list(context.filters_left),
        "filters_right": list(context.filters_right),
    }


def _hour_cluster(
    timed: list[tuple[DiffItem, dt.datetime]],
    items: list[DiffItem],
    context: ExplainContext,
) -> Explanation | None:
    if not timed:
        return None
    counts = Counter(parsed.hour for _, parsed in timed)
    top_hour, top_count = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[0]
    share = top_count / len(items)
    if top_count < MIN_CLUSTER_ITEMS or share < context.settings.min_share:
        return None
    claimed = [item for item, parsed in timed if parsed.hour == top_hour]
    evidence = [
        {
            "item_id": item.item_id,
            "key": item.key,
            "kind": item.kind,
            "time": _raw_time(item),
            "hour": top_hour,
            "delta": item.delta,
        }
        for item, parsed in timed
        if parsed.hour == top_hour
    ][:EVIDENCE_LIMIT]
    title = f"时间窗口集中：{top_hour:02d} 时段差异占 {share:.1%}（{top_count}/{len(items)} 行）"
    suggestion = (
        f"差异集中在 {top_hour:02d}:00-{top_hour:02d}:59，核对两侧时间窗口/日切口径"
        "（可在配置 left.filters / right.filters 中声明）"
    )
    details: dict[str, Any] = {
        "criterion": "hour",
        "hour": top_hour,
        "count": top_count,
        "diff_count": len(items),
        "share": round(share, 6),
        **_time_filters(context),
    }
    return make_explanation(
        rule=RULE,
        title=title,
        covered=claimed,
        all_items=items,
        evidence=evidence,
        suggestion=suggestion,
        details=details,
    )


def _boundary_cluster(
    timed: list[tuple[DiffItem, dt.datetime]],
    items: list[DiffItem],
    context: ExplainContext,
) -> Explanation | None:
    boundary_minutes = context.settings.boundary_minutes
    if boundary_minutes <= 0 or not timed:
        return None
    boundary = [
        (item, parsed) for item, parsed in timed if _near_midnight(parsed, boundary_minutes)
    ]
    count = len(boundary)
    share = count / len(items)
    if count < MIN_CLUSTER_ITEMS or share < context.settings.min_share:
        return None
    claimed = [item for item, _ in boundary]
    evidence = [
        {
            "item_id": item.item_id,
            "key": item.key,
            "kind": item.kind,
            "time": _raw_time(item),
            "delta": item.delta,
        }
        for item, _ in boundary
    ][:EVIDENCE_LIMIT]
    title = (
        f"日切边界差异：00:00 前后 {boundary_minutes} 分钟内差异占 {share:.1%}"
        f"（{count}/{len(items)} 行）"
    )
    suggestion = (
        f"差异落在自然日切边界 ±{boundary_minutes} 分钟内，核对两侧按日截断的取数窗口是否一致"
    )
    details: dict[str, Any] = {
        "criterion": "boundary",
        "boundary_minutes": boundary_minutes,
        "count": count,
        "diff_count": len(items),
        "share": round(share, 6),
        **_time_filters(context),
    }
    return make_explanation(
        rule=RULE,
        title=title,
        covered=claimed,
        all_items=items,
        evidence=evidence,
        suggestion=suggestion,
        details=details,
    )


def _humanize_offset(seconds: int) -> str:
    if seconds % 3600 == 0:
        return f"{seconds // 3600:+d} 小时"
    if seconds % 60 == 0:
        return f"{seconds // 60:+d} 分钟"
    return f"{seconds:+d} 秒"


def _offset_cluster(items: list[DiffItem], context: ExplainContext) -> Explanation | None:
    offsets: list[tuple[DiffItem, int]] = []
    for item in items:
        if item.kind != "changed":
            continue
        left_dt = _parse_time(item.time_left, context.timezone_left)
        right_dt = _parse_time(item.time_right, context.timezone_right)
        if left_dt is None or right_dt is None:
            continue
        if (left_dt.tzinfo is None) != (right_dt.tzinfo is None):
            if left_dt.tzinfo is None:
                left_dt = left_dt.replace(tzinfo=right_dt.tzinfo)
            else:
                right_dt = right_dt.replace(tzinfo=left_dt.tzinfo)
        offsets.append((item, int(round((right_dt - left_dt).total_seconds()))))
    if not offsets:
        return None
    counts = Counter(offset for _, offset in offsets)
    mode, mode_count = sorted(counts.items(), key=lambda pair: (-pair[1], abs(pair[0]), pair[0]))[0]
    share = mode_count / len(items)
    if mode == 0 or mode_count < _OFFSET_MIN_ITEMS or share < context.settings.min_share:
        return None
    claimed = [item for item, offset in offsets if offset == mode]
    evidence = [
        {
            "item_id": item.item_id,
            "key": item.key,
            "kind": item.kind,
            "time_left": item.time_left,
            "time_right": item.time_right,
            "offset_seconds": offset,
            "delta": item.delta,
        }
        for item, offset in offsets
        if offset == mode
    ][:EVIDENCE_LIMIT]
    title = (
        f"时间列系统性偏移：右表比左表统一 {_humanize_offset(mode)}（{mode_count}/{len(items)} 行）"
    )
    suggestion = (
        "核对两侧时间列"
        f"（{context.time_column_left or '左表时间'} / {context.time_column_right or '右表时间'}）"
        "的时区与取数时刻是否一致，右表时间疑似统一偏移"
    )
    details: dict[str, Any] = {
        "criterion": "offset",
        "offset_seconds": mode,
        "count": mode_count,
        "diff_count": len(items),
        "share": round(share, 6),
        **_time_filters(context),
    }
    return make_explanation(
        rule=RULE,
        title=title,
        covered=claimed,
        all_items=items,
        evidence=evidence,
        suggestion=suggestion,
        details=details,
    )


def time_window_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测时间窗口类差异：小时集中 / 日切边界 / 左右时间列系统性偏移（取证据最强的一条）。"""
    if not items:
        return []
    timed: list[tuple[DiffItem, dt.datetime]] = []
    for item in items:
        parsed = _single_side_time(item, context)
        if parsed is not None:
            timed.append((item, parsed))
    candidates = [
        explanation
        for explanation in (
            _hour_cluster(timed, items, context),
            _boundary_cluster(timed, items, context),
            _offset_cluster(items, context),
        )
        if explanation is not None
    ]
    if not candidates:
        return []
    candidates.sort(key=lambda explanation: -explanation.explained_amount)
    return [candidates[0]]


__all__ = ["RULE", "time_window_rule"]
