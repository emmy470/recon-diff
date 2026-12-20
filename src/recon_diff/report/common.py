"""报告层公共视图：终端 / Markdown / HTML / Excel 共用同一份事实数据，保证口径与数字一致。"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from recon_diff.align import parse_decimal
from recon_diff.models import (
    AttributionResult,
    ColumnChange,
    DiffItem,
    DiffResult,
    ExplainContext,
    Explanation,
)

KIND_LABELS: dict[str, str] = {"added": "新增", "removed": "缺失", "changed": "变更"}
RESIDUAL_ID_LIMIT = 50

_CENT = Decimal("0.01")
_PERCENT = Decimal("0.01")
_ZERO = Decimal(0)


def format_amount(value: float | None, *, signed: bool = False, missing: str = "—") -> str:
    """把金额格式化为两位小数文本；``signed=True`` 时正数带 ``+``，零不带符号。"""
    if value is None:
        return missing
    amount = Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)
    if amount == _ZERO:
        return "0.00"
    if signed and amount > _ZERO:
        return f"+{amount:.2f}"
    return f"{amount:.2f}"


def format_ratio(value: float | None, *, missing: str = "—") -> str:
    """把 0–1 的比例格式化为百分比文本（两位小数）。"""
    if value is None:
        return missing
    percent = (Decimal(str(value)) * Decimal(100)).quantize(_PERCENT, rounding=ROUND_HALF_UP)
    return f"{percent:.2f}%"


def text_value(value: Any) -> str:
    """把任意单元格值转成可打印文本（空值为空串，容器转为 JSON）。"""
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def json_text(data: Any) -> str:
    """稳定的 JSON 文本（中文不转义），用于证据 / 详情展示。"""
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


@dataclass(frozen=True)
class ReportExplanation:
    """报告中的一条归因（由 Explanation 派生，附带统一格式文本）。"""

    rule: str
    title: str
    explained_amount: float
    net_amount: float
    explained_ratio: float
    confidence: float
    item_count: int
    item_ids: tuple[str, ...]
    evidence: tuple[dict[str, Any], ...]
    suggestion: str
    details: dict[str, Any]

    @property
    def explained_amount_text(self) -> str:
        return format_amount(self.explained_amount)

    @property
    def net_amount_text(self) -> str:
        return format_amount(self.net_amount, signed=True)

    @property
    def ratio_text(self) -> str:
        return format_ratio(self.explained_ratio)

    @property
    def confidence_text(self) -> str:
        return format_ratio(self.confidence)

    @property
    def item_ids_text(self) -> str:
        return ", ".join(self.item_ids)

    @property
    def evidence_json(self) -> str:
        return json_text(list(self.evidence))

    @property
    def details_json(self) -> str:
        return json_text(self.details)


@dataclass(frozen=True)
class ReportItem:
    """报告中的一条差异项（由 DiffItem 派生，附带统一格式文本）。"""

    item_id: str
    kind: str
    kind_label: str
    key: str
    delta: float
    delta_text: str
    amount: float | None
    amount_text: str
    left_index: int | None
    right_index: int | None
    time_left: str | None
    time_right: str | None
    detail: str
    changes: tuple[ColumnChange, ...]

    @property
    def left_index_text(self) -> str:
        return "—" if self.left_index is None else str(self.left_index)

    @property
    def right_index_text(self) -> str:
        return "—" if self.right_index is None else str(self.right_index)


def _row_amount(data: dict[str, Any] | None, column: str | None) -> float | None:
    if data is None or column is None:
        return None
    raw = data.get(column)
    if raw is None:
        return None
    parsed = parse_decimal(raw)
    return float(parsed) if parsed is not None else None


def _change_detail(changes: tuple[ColumnChange, ...]) -> str:
    if not changes:
        return "值列不同"
    parts: list[str] = []
    for change in changes:
        left = text_value(change.left) or "(空)"
        right = text_value(change.right) or "(空)"
        if change.numeric and change.delta is not None:
            parts.append(
                f"{change.column}: {left} → {right}"
                f"（差额 {format_amount(change.delta, signed=True)}）"
            )
        else:
            parts.append(f"{change.column}: {left} → {right}")
    return "；".join(parts)


def _build_item(item: DiffItem, result: DiffResult) -> ReportItem:
    primary_left = result.value_pairs[0].left if result.value_pairs else None
    primary_right = result.value_pairs[0].right if result.value_pairs else None
    if item.kind == "added":
        amount = _row_amount(item.right, primary_right)
        detail = "右表多出整行"
        if amount is not None:
            detail += f"，金额 {format_amount(amount)}"
    elif item.kind == "removed":
        amount = _row_amount(item.left, primary_left)
        detail = "左表多出整行"
        if amount is not None:
            detail += f"，金额 {format_amount(amount)}"
    else:
        amount = _row_amount(item.left, primary_left)
        detail = _change_detail(item.changes)
    return ReportItem(
        item_id=item.item_id,
        kind=item.kind,
        kind_label=KIND_LABELS.get(item.kind, item.kind),
        key=item.key,
        delta=item.delta,
        delta_text=format_amount(item.delta, signed=True),
        amount=amount,
        amount_text=format_amount(amount),
        left_index=item.left_index,
        right_index=item.right_index,
        time_left=item.time_left,
        time_right=item.time_right,
        detail=detail,
        changes=item.changes,
    )


def _build_explanation(explanation: Explanation) -> ReportExplanation:
    return ReportExplanation(
        rule=explanation.rule,
        title=explanation.title,
        explained_amount=explanation.explained_amount,
        net_amount=explanation.net_amount,
        explained_ratio=explanation.explained_ratio,
        confidence=explanation.confidence,
        item_count=explanation.item_count,
        item_ids=tuple(explanation.item_ids),
        evidence=tuple(explanation.evidence),
        suggestion=explanation.suggestion,
        details=dict(explanation.details),
    )


@dataclass(frozen=True)
class ReportView:
    """一份对账结果的完整报告视图：所有输出格式都只读这一个对象。"""

    result: DiffResult
    attribution: AttributionResult | None
    context: ExplainContext | None
    items: tuple[ReportItem, ...]
    explanations: tuple[ReportExplanation, ...]
    rule_notes: tuple[tuple[str, str], ...]

    @property
    def added_count(self) -> int:
        return len(self.result.added)

    @property
    def removed_count(self) -> int:
        return len(self.result.removed)

    @property
    def changed_count(self) -> int:
        return len(self.result.changed)

    @property
    def diff_count(self) -> int:
        return len(self.items)

    @property
    def has_differences(self) -> bool:
        return self.result.has_differences

    @property
    def has_attribution(self) -> bool:
        return self.attribution is not None

    @property
    def left_amount_text(self) -> str:
        return format_amount(self.result.total_amount_left)

    @property
    def right_amount_text(self) -> str:
        return format_amount(self.result.total_amount_right)

    @property
    def amount_delta_text(self) -> str:
        return format_amount(self.result.total_amount_delta, signed=True)

    @property
    def abs_delta_text(self) -> str:
        return format_amount(self.result.total_abs_delta)

    @property
    def unmatched_rate_text(self) -> str:
        return format_ratio(self.result.unmatched_key_rate)

    @property
    def explained_amount_text(self) -> str:
        if self.attribution is None:
            return "—"
        return format_amount(self.attribution.explained_amount)

    @property
    def explained_net_amount_text(self) -> str:
        if self.attribution is None:
            return "—"
        return format_amount(self.attribution.explained_net_amount, signed=True)

    @property
    def explained_ratio_text(self) -> str:
        if self.attribution is None:
            return "—"
        return format_ratio(self.attribution.explained_ratio)

    @property
    def residual_amount_text(self) -> str:
        if self.attribution is None:
            return "—"
        return format_amount(self.attribution.residual_amount)

    @property
    def residual_net_amount_text(self) -> str:
        if self.attribution is None:
            return "—"
        return format_amount(self.attribution.residual_net_amount, signed=True)

    @property
    def residual_ratio_text(self) -> str:
        if self.attribution is None:
            return "—"
        return format_ratio(self.attribution.residual_ratio)

    @property
    def residual_item_ids(self) -> tuple[str, ...]:
        if self.attribution is None:
            return ()
        return tuple(self.attribution.residual_item_ids)

    @property
    def residual_items(self) -> tuple[ReportItem, ...]:
        if self.attribution is None:
            return ()
        wanted = set(self.attribution.residual_item_ids)
        return tuple(item for item in self.items if item.item_id in wanted)

    @property
    def summary_text(self) -> str:
        result = self.result
        head = (
            f"左表「{result.left_name}」（{result.total_rows_left} 行）与"
            f"右表「{result.right_name}」（{result.total_rows_right} 行）按主键对齐："
            f"匹配 {result.matched_rows} 行，其中一致 {result.unchanged_rows} 行；"
            f"差异 {self.diff_count} 项（新增 {self.added_count} / 缺失 {self.removed_count} / "
            f"变更 {self.changed_count}）。"
            f"主金额合计：左表 {self.left_amount_text}、右表 {self.right_amount_text}，"
            f"总差额（右−左）{self.amount_delta_text}，绝对差额 {self.abs_delta_text}。"
        )
        if self.attribution is None:
            return head + "本次未执行归因（--no-explain）。"
        if not self.has_differences:
            return head + "两表无差异，未产生归因。"
        if self.explanations:
            top = self.explanations[0]
            tail = (
                f"归因：采纳 {len(self.explanations)} 条候选归因，"
                f"已解释绝对差额 {self.explained_amount_text}（解释率 {self.explained_ratio_text}）；"
                f"首要归因为 {top.rule}「{top.title}」（解释金额 {top.explained_amount_text}）；"
                f"未解释残差 {self.residual_amount_text}（{self.residual_ratio_text}）。"
            )
        else:
            tail = (
                "归因：没有规则命中，全部差异列为未解释残差"
                f"（{self.residual_amount_text}，{self.residual_ratio_text}）。"
            )
        return head + tail

    def overview_rows(self) -> list[tuple[str, str]]:
        """「对比结果」指标行：四格式共用同一组标签与数值文本。"""
        result = self.result
        return [
            ("左表行数", str(result.total_rows_left)),
            ("右表行数", str(result.total_rows_right)),
            ("匹配行数", str(result.matched_rows)),
            ("一致行数", str(result.unchanged_rows)),
            ("新增（右表多出）", str(self.added_count)),
            ("缺失（左表多出）", str(self.removed_count)),
            ("变更（值不同）", str(self.changed_count)),
            ("差异合计", str(self.diff_count)),
            ("左表主金额合计", self.left_amount_text),
            ("右表主金额合计", self.right_amount_text),
            ("总差额（右−左）", self.amount_delta_text),
            ("绝对差额", self.abs_delta_text),
            ("未匹配主键占比", self.unmatched_rate_text),
        ]

    def attribution_rows(self) -> list[tuple[str, str]]:
        """「归因汇总」指标行：四格式共用同一组标签与数值文本。"""
        if self.attribution is None:
            return [("归因状态", "未执行（--no-explain）")]
        if not self.has_differences:
            status = "无差异"
        elif self.explanations:
            status = "已命中规则"
        else:
            status = "未命中规则"
        return [
            ("归因状态", status),
            ("采纳候选归因数", str(len(self.explanations))),
            ("已解释绝对差额", self.explained_amount_text),
            ("已解释净额", self.explained_net_amount_text),
            ("解释率", self.explained_ratio_text),
            ("残差绝对额", self.residual_amount_text),
            ("残差净额", self.residual_net_amount_text),
            ("残差占比", self.residual_ratio_text),
            ("残差条目数", str(len(self.residual_item_ids))),
        ]

    def scope_rows(self) -> list[tuple[str, str]]:
        """「口径」行：主键、值列与容差。"""
        result = self.result
        rows = [
            ("主键列", "、".join(result.key_columns) or "—"),
            ("主键匹配模式", result.key_mode),
            (
                "值列对",
                "；".join(f"{pair.left} → {pair.right}" for pair in result.value_pairs) or "—",
            ),
            ("左表文件", result.left_file),
            ("右表文件", result.right_file),
        ]
        if self.context is not None:
            context = self.context
            rows.extend(
                [
                    ("绝对容差", f"{context.abs_tolerance:g}"),
                    ("相对容差", f"{context.rel_tolerance:g}"),
                    (
                        "小数位",
                        "不预先舍入"
                        if context.decimal_places is None
                        else str(context.decimal_places),
                    ),
                ]
            )
        return rows

    def residual_ids_text(self, limit: int = RESIDUAL_ID_LIMIT) -> str:
        """残差条目编号列表；超出上限时截断并注明。"""
        ids = self.residual_item_ids
        if len(ids) <= limit:
            return ", ".join(ids)
        return f"{', '.join(ids[:limit])} …（共 {len(ids)} 项，其余见 diff.xlsx 的「残差」工作表）"

    def key_facts(self) -> dict[str, str]:
        """跨格式一致性核对用的关键事实文本。"""
        return {
            "left_name": self.result.left_name,
            "right_name": self.result.right_name,
            "summary": self.summary_text,
            "counts": f"新增 {self.added_count} / 缺失 {self.removed_count} / 变更 {self.changed_count}",
            "total_rows": f"{self.result.total_rows_left} / {self.result.total_rows_right}",
            "matched_rows": str(self.result.matched_rows),
            "unchanged_rows": str(self.result.unchanged_rows),
            "total_amount_left": self.left_amount_text,
            "total_amount_right": self.right_amount_text,
            "total_amount_delta": self.amount_delta_text,
            "total_abs_delta": self.abs_delta_text,
            "unmatched_key_rate": self.unmatched_rate_text,
            "explained_amount": self.explained_amount_text,
            "explained_ratio": self.explained_ratio_text,
            "residual_amount": self.residual_amount_text,
            "residual_ratio": self.residual_ratio_text,
        }


def build_report(
    result: DiffResult,
    attribution: AttributionResult | None = None,
    context: ExplainContext | None = None,
) -> ReportView:
    """从差异结果与归因结果构造四格式共用的报告视图。"""
    return ReportView(
        result=result,
        attribution=attribution,
        context=context,
        items=tuple(_build_item(item, result) for item in result.diff_items()),
        explanations=tuple(
            _build_explanation(explanation)
            for explanation in (attribution.explanations if attribution else [])
        ),
        rule_notes=tuple(
            (str(note.get("rule", "")), str(note.get("note", "")))
            for note in (attribution.rule_notes if attribution else [])
        ),
    )


__all__ = [
    "KIND_LABELS",
    "RESIDUAL_ID_LIMIT",
    "ReportExplanation",
    "ReportItem",
    "ReportView",
    "build_report",
    "format_amount",
    "format_ratio",
    "json_text",
    "text_value",
]
