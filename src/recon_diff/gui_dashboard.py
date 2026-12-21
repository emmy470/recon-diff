"""Headless dashboard model for the desktop visualizer (no Tk dependency)."""

from __future__ import annotations

from dataclasses import dataclass

from recon_diff.report import ReportView

SEGMENT_ORDER: tuple[str, ...] = ("unchanged", "changed", "removed", "added")
SEGMENT_LABELS: dict[str, str] = {
    "unchanged": "一致",
    "changed": "变更",
    "removed": "缺失",
    "added": "新增",
}
SEGMENT_COLORS: dict[str, str] = {
    "unchanged": "#1a7f37",
    "added": "#0969da",
    "removed": "#bc4c00",
    "changed": "#8250df",
}
KIND_COLORS: dict[str, str] = {
    "added": SEGMENT_COLORS["added"],
    "removed": SEGMENT_COLORS["removed"],
    "changed": SEGMENT_COLORS["changed"],
}
RESIDUAL_COLOR = "#6e7781"
ACCENT_COLOR = "#0f6b66"
POSITIVE_COLOR = "#1a7f37"
NEGATIVE_COLOR = "#cf222e"


@dataclass(frozen=True)
class DashboardData:
    """Summary values rendered by the desktop cards and composition bar."""

    total_rows_left: int
    total_rows_right: int
    matched: int
    unchanged: int
    added: int
    removed: int
    changed: int
    diff_count: int
    total_delta: float
    abs_delta: float
    total_delta_text: str
    abs_delta_text: str
    left_amount_text: str
    right_amount_text: str
    has_differences: bool
    has_attribution: bool
    explanation_count: int
    explained_amount_text: str
    explained_ratio: float | None
    explained_ratio_text: str
    residual_amount_text: str
    residual_ratio_text: str
    segments: tuple[tuple[str, int], ...]

    @property
    def segment_total(self) -> int:
        return sum(count for _, count in self.segments)


def build_dashboard(view: ReportView) -> DashboardData:
    """Summarize a report view into values the Tk canvas and cards can render."""

    result = view.result
    attribution = view.attribution
    return DashboardData(
        total_rows_left=result.total_rows_left,
        total_rows_right=result.total_rows_right,
        matched=result.matched_rows,
        unchanged=result.unchanged_rows,
        added=view.added_count,
        removed=view.removed_count,
        changed=view.changed_count,
        diff_count=view.diff_count,
        total_delta=result.total_amount_delta,
        abs_delta=result.total_abs_delta,
        total_delta_text=view.amount_delta_text,
        abs_delta_text=view.abs_delta_text,
        left_amount_text=view.left_amount_text,
        right_amount_text=view.right_amount_text,
        has_differences=view.has_differences,
        has_attribution=attribution is not None,
        explanation_count=len(view.explanations),
        explained_amount_text=view.explained_amount_text,
        explained_ratio=attribution.explained_ratio if attribution is not None else None,
        explained_ratio_text=view.explained_ratio_text,
        residual_amount_text=view.residual_amount_text,
        residual_ratio_text=view.residual_ratio_text,
        segments=(
            ("unchanged", result.unchanged_rows),
            ("changed", view.changed_count),
            ("removed", view.removed_count),
            ("added", view.added_count),
        ),
    )


def health_text(data: DashboardData) -> str:
    """One-line plain-language summary shown next to the dashboard title."""

    if not data.has_differences:
        return f"两表一致 · 一致 {data.unchanged} 行 · 无差异"
    parts = [f"匹配 {data.matched} 行（一致 {data.unchanged}）"]
    if not data.has_attribution:
        parts.append("未执行归因")
    else:
        parts.extend(
            [
                f"已解释 {data.explained_amount_text}（{data.explained_ratio_text}）",
                f"残差 {data.residual_amount_text}（{data.residual_ratio_text}）",
                f"采纳归因 {data.explanation_count} 条",
            ]
        )
    return " · ".join(parts)


def delta_color(value: float) -> str:
    """Color for a signed delta: red for negative, green for positive/zero."""

    return NEGATIVE_COLOR if value < 0 else POSITIVE_COLOR


__all__ = [
    "ACCENT_COLOR",
    "DashboardData",
    "KIND_COLORS",
    "NEGATIVE_COLOR",
    "POSITIVE_COLOR",
    "RESIDUAL_COLOR",
    "SEGMENT_COLORS",
    "SEGMENT_LABELS",
    "SEGMENT_ORDER",
    "build_dashboard",
    "delta_color",
    "health_text",
]
