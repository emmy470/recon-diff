"""late_arrival 归因规则：差异行时间晚于对账截止时刻（一侧报表在更早时刻冻结）。"""

from __future__ import annotations

import datetime as dt
from typing import Any

from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    make_explanation,
    parse_optional_time,
    sum_abs,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE = "late_arrival"


def _parse_cutoff(text: str | None) -> dt.datetime | None:
    if not text or not text.strip():
        return None
    try:
        return dt.datetime.fromisoformat(text.strip())
    except ValueError:
        return None


def _at_side_timezone(value: dt.datetime, tz_name: str | None) -> dt.datetime:
    """把 cutoff 转换到指定一侧的时区；naive cutoff 按该侧时区解释。"""
    if tz_name is None:
        return value
    try:
        converted = parse_optional_time(value.isoformat(), tz_name)
    except ValueError:
        converted = None
    return converted if converted is not None else value


def _late_entries(
    items: list[DiffItem], context: ExplainContext, cutoff: dt.datetime
) -> list[tuple[DiffItem, dt.datetime]]:
    entries: list[tuple[DiffItem, dt.datetime]] = []
    for item in items:
        if item.kind == "removed":
            if not context.time_column_left:
                continue
            raw_time = item.time_left
            tz_name = context.timezone_left
        elif item.kind == "added":
            if not context.time_column_right:
                continue
            raw_time = item.time_right
            tz_name = context.timezone_right
        else:
            continue
        item_time = parse_optional_time(raw_time, tz_name)
        if item_time is None:
            continue
        cutoff_at_side = _at_side_timezone(cutoff, tz_name)
        if item_time.tzinfo is None and cutoff_at_side.tzinfo is not None:
            item_time = item_time.replace(tzinfo=cutoff_at_side.tzinfo)
        elif item_time.tzinfo is not None and cutoff_at_side.tzinfo is None:
            cutoff_at_side = cutoff_at_side.replace(tzinfo=item_time.tzinfo)
        if item_time > cutoff_at_side:
            entries.append((item, item_time))
    return entries


def late_arrival_rule(items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
    """检测迟到数据：缺失 / 新增行的时间晚于配置的 cutoff 截止时刻。"""
    if not items:
        return []
    cutoff = _parse_cutoff(context.settings.cutoff)
    if cutoff is None:
        return []
    entries = _late_entries(items, context, cutoff)
    if not entries:
        return []
    claimed = [item for item, _ in entries]
    total_abs = sum_abs(claimed)
    if total_abs <= 0:
        return []
    removed_count = sum(1 for item in claimed if item.kind == "removed")
    added_count = len(claimed) - removed_count
    cutoff_text = str(context.settings.cutoff).strip()
    evidence = [
        {
            "item_id": item.item_id,
            "key": item.key,
            "kind": item.kind,
            "time": item.time_left if item.kind == "removed" else item.time_right,
            "delta": item.delta,
        }
        for item, _ in entries[:EVIDENCE_LIMIT]
    ]
    wall_times = [stamp.replace(tzinfo=None) for _, stamp in entries]
    title = (
        f"迟到数据：{len(claimed)} 行差异晚于截止时刻 {cutoff_text}"
        f"（缺失 {removed_count} 行 / 新增 {added_count} 行）"
    )
    suggestion = (
        f"核对两侧取数截止时刻：差异行时间晚于配置的 cutoff（{cutoff_text}）；"
        "若一侧报表在更早时刻冻结，回补迟到数据或对齐截止时刻后再对账"
    )
    details: dict[str, Any] = {
        "cutoff": cutoff_text,
        "count": len(claimed),
        "removed_count": removed_count,
        "added_count": added_count,
        "earliest_late": min(wall_times).isoformat(sep=" "),
        "latest_late": max(wall_times).isoformat(sep=" "),
        "time_column_left": context.time_column_left,
        "time_column_right": context.time_column_right,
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


__all__ = ["RULE", "late_arrival_rule"]
