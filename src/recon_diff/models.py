"""recon-diff 的核心数据模型（dataclass）与 JSON 序列化辅助。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

DiffKind = Literal["added", "removed", "changed"]

DEFAULT_RULES: tuple[str, ...] = (
    "time_window",
    "filter_membership",
    "currency",
    "dedup_key",
    "grain",
    "rounding",
    "late_arrival",
)


@dataclass
class ValuePair:
    """一组左右对应的值列（按位置配对，第一组为主金额列）。"""

    left: str
    right: str

    def to_dict(self) -> dict[str, str]:
        return {"left": self.left, "right": self.right}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ValuePair:
        return cls(left=str(payload["left"]), right=str(payload["right"]))


@dataclass
class ColumnChange:
    """一行内某一对值列的差异。"""

    column: str
    left_column: str
    right_column: str
    left: Any
    right: Any
    delta: float | None = None
    numeric: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "left_column": self.left_column,
            "right_column": self.right_column,
            "left": self.left,
            "right": self.right,
            "delta": self.delta,
            "numeric": self.numeric,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ColumnChange:
        delta = payload.get("delta")
        return cls(
            column=str(payload["column"]),
            left_column=str(payload["left_column"]),
            right_column=str(payload["right_column"]),
            left=payload.get("left"),
            right=payload.get("right"),
            delta=float(delta) if delta is not None else None,
            numeric=bool(payload.get("numeric", False)),
        )


@dataclass
class RowRef:
    """右表多出（added）或左表多出（removed）的一行。"""

    item_id: str
    key: str
    row_index: int
    data: dict[str, Any]
    amount: float | None
    delta: float
    time: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "key": self.key,
            "row_index": self.row_index,
            "data": self.data,
            "amount": self.amount,
            "delta": self.delta,
            "time": self.time,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RowRef:
        amount = payload.get("amount")
        return cls(
            item_id=str(payload["item_id"]),
            key=str(payload["key"]),
            row_index=int(payload["row_index"]),
            data=dict(payload.get("data") or {}),
            amount=float(amount) if amount is not None else None,
            delta=float(payload.get("delta", 0.0)),
            time=payload.get("time"),
        )


@dataclass
class RowChange:
    """同一主键下左右各一行、但至少一对值列不同。"""

    item_id: str
    key: str
    left_index: int
    right_index: int
    left: dict[str, Any]
    right: dict[str, Any]
    changes: list[ColumnChange]
    amount_delta: float
    time_left: str | None = None
    time_right: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "key": self.key,
            "left_index": self.left_index,
            "right_index": self.right_index,
            "left": self.left,
            "right": self.right,
            "changes": [change.to_dict() for change in self.changes],
            "amount_delta": self.amount_delta,
            "time_left": self.time_left,
            "time_right": self.time_right,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RowChange:
        return cls(
            item_id=str(payload["item_id"]),
            key=str(payload["key"]),
            left_index=int(payload["left_index"]),
            right_index=int(payload["right_index"]),
            left=dict(payload.get("left") or {}),
            right=dict(payload.get("right") or {}),
            changes=[ColumnChange.from_dict(item) for item in payload.get("changes", [])],
            amount_delta=float(payload.get("amount_delta", 0.0)),
            time_left=payload.get("time_left"),
            time_right=payload.get("time_right"),
        )


@dataclass(frozen=True)
class DiffItem:
    """归因规则与引擎使用的统一差异项视图。"""

    item_id: str
    kind: DiffKind
    key: str
    left_index: int | None
    right_index: int | None
    left: dict[str, Any] | None
    right: dict[str, Any] | None
    delta: float
    time_left: str | None
    time_right: str | None
    changes: tuple[ColumnChange, ...] = ()

    @property
    def abs_delta(self) -> float:
        return abs(self.delta)


@dataclass
class SideProfile:
    """单侧全量数据的轻量画像：供归因规则计算基线占比（可从 diff-result.json 复原）。"""

    row_count: int = 0
    value_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    hour_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_count": self.row_count,
            "value_counts": self.value_counts,
            "hour_counts": self.hour_counts,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> SideProfile:
        payload = payload or {}
        value_counts = {
            str(col): {str(key): int(count) for key, count in counts.items()}
            for col, counts in (payload.get("value_counts") or {}).items()
        }
        hour_counts = {
            str(key): int(count) for key, count in (payload.get("hour_counts") or {}).items()
        }
        return cls(
            row_count=int(payload.get("row_count", 0)),
            value_counts=value_counts,
            hour_counts=hour_counts,
        )


@dataclass
class DiffResult:
    """两份报表的完整差异结果。"""

    left_name: str
    right_name: str
    left_file: str
    right_file: str
    key_columns: list[str]
    value_pairs: list[ValuePair]
    total_rows_left: int
    total_rows_right: int
    matched_rows: int
    unchanged_rows: int
    added: list[RowRef]
    removed: list[RowRef]
    changed: list[RowChange]
    total_amount_left: float
    total_amount_right: float
    total_amount_delta: float
    total_abs_delta: float
    unmatched_key_rate: float
    key_mode: str = "exact"
    left_profile: SideProfile = field(default_factory=SideProfile)
    right_profile: SideProfile = field(default_factory=SideProfile)

    @property
    def diff_count(self) -> int:
        return len(self.added) + len(self.removed) + len(self.changed)

    @property
    def has_differences(self) -> bool:
        return self.diff_count > 0

    def diff_items(self) -> list[DiffItem]:
        """按 added → removed → changed 的稳定顺序返回统一差异项视图。"""
        items: list[DiffItem] = []
        for ref in self.added:
            items.append(
                DiffItem(
                    item_id=ref.item_id,
                    kind="added",
                    key=ref.key,
                    left_index=None,
                    right_index=ref.row_index,
                    left=None,
                    right=ref.data,
                    delta=ref.delta,
                    time_left=None,
                    time_right=ref.time,
                )
            )
        for ref in self.removed:
            items.append(
                DiffItem(
                    item_id=ref.item_id,
                    kind="removed",
                    key=ref.key,
                    left_index=ref.row_index,
                    right_index=None,
                    left=ref.data,
                    right=None,
                    delta=ref.delta,
                    time_left=ref.time,
                    time_right=None,
                )
            )
        for change in self.changed:
            items.append(
                DiffItem(
                    item_id=change.item_id,
                    kind="changed",
                    key=change.key,
                    left_index=change.left_index,
                    right_index=change.right_index,
                    left=change.left,
                    right=change.right,
                    delta=change.amount_delta,
                    time_left=change.time_left,
                    time_right=change.time_right,
                    changes=tuple(change.changes),
                )
            )
        return items

    def to_dict(self) -> dict[str, Any]:
        return {
            "left_name": self.left_name,
            "right_name": self.right_name,
            "left_file": self.left_file,
            "right_file": self.right_file,
            "key_columns": self.key_columns,
            "value_pairs": [pair.to_dict() for pair in self.value_pairs],
            "total_rows_left": self.total_rows_left,
            "total_rows_right": self.total_rows_right,
            "matched_rows": self.matched_rows,
            "unchanged_rows": self.unchanged_rows,
            "added": [ref.to_dict() for ref in self.added],
            "removed": [ref.to_dict() for ref in self.removed],
            "changed": [change.to_dict() for change in self.changed],
            "total_amount_left": self.total_amount_left,
            "total_amount_right": self.total_amount_right,
            "total_amount_delta": self.total_amount_delta,
            "total_abs_delta": self.total_abs_delta,
            "unmatched_key_rate": self.unmatched_key_rate,
            "key_mode": self.key_mode,
            "left_profile": self.left_profile.to_dict(),
            "right_profile": self.right_profile.to_dict(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> DiffResult:
        return cls(
            left_name=str(payload.get("left_name", "left")),
            right_name=str(payload.get("right_name", "right")),
            left_file=str(payload.get("left_file", "")),
            right_file=str(payload.get("right_file", "")),
            key_columns=[str(col) for col in payload.get("key_columns", [])],
            value_pairs=[ValuePair.from_dict(item) for item in payload.get("value_pairs", [])],
            total_rows_left=int(payload.get("total_rows_left", 0)),
            total_rows_right=int(payload.get("total_rows_right", 0)),
            matched_rows=int(payload.get("matched_rows", 0)),
            unchanged_rows=int(payload.get("unchanged_rows", 0)),
            added=[RowRef.from_dict(item) for item in payload.get("added", [])],
            removed=[RowRef.from_dict(item) for item in payload.get("removed", [])],
            changed=[RowChange.from_dict(item) for item in payload.get("changed", [])],
            total_amount_left=float(payload.get("total_amount_left", 0.0)),
            total_amount_right=float(payload.get("total_amount_right", 0.0)),
            total_amount_delta=float(payload.get("total_amount_delta", 0.0)),
            total_abs_delta=float(payload.get("total_abs_delta", 0.0)),
            unmatched_key_rate=float(payload.get("unmatched_key_rate", 0.0)),
            key_mode=str(payload.get("key_mode", "exact")),
            left_profile=SideProfile.from_dict(payload.get("left_profile")),
            right_profile=SideProfile.from_dict(payload.get("right_profile")),
        )


@dataclass
class ExplainSettings:
    """归因引擎参数（可由配置 [explain] 段或 diff-result.json 快照提供）。"""

    rules: list[str] = field(default_factory=lambda: list(DEFAULT_RULES))
    plugins: list[str] = field(default_factory=list)
    top_k: int = 10
    cutoff: str | None = None
    exchange_rates: dict[str, float] = field(default_factory=dict)
    base_currency: str | None = None
    min_share: float = 0.6
    rounding_cap: float | None = None
    boundary_minutes: int = 15

    def to_dict(self) -> dict[str, Any]:
        return {
            "rules": list(self.rules),
            "plugins": list(self.plugins),
            "top_k": self.top_k,
            "cutoff": self.cutoff,
            "exchange_rates": dict(self.exchange_rates),
            "base_currency": self.base_currency,
            "min_share": self.min_share,
            "rounding_cap": self.rounding_cap,
            "boundary_minutes": self.boundary_minutes,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> ExplainSettings:
        payload = payload or {}
        rates = payload.get("exchange_rates") or {}
        return cls(
            rules=[str(rule) for rule in payload.get("rules", list(DEFAULT_RULES))],
            plugins=[str(plugin) for plugin in payload.get("plugins", [])],
            top_k=int(payload.get("top_k", 10)),
            cutoff=payload.get("cutoff"),
            exchange_rates={str(key): float(value) for key, value in rates.items()},
            base_currency=payload.get("base_currency"),
            min_share=float(payload.get("min_share", 0.6)),
            rounding_cap=(
                float(payload["rounding_cap"]) if payload.get("rounding_cap") is not None else None
            ),
            boundary_minutes=int(payload.get("boundary_minutes", 15)),
        )


@dataclass
class ExplainContext:
    """归因所需的上下文：列映射、时区、口径声明与两侧画像。"""

    left_name: str
    right_name: str
    key_columns: list[str]
    value_pairs: list[ValuePair]
    time_column_left: str | None = None
    time_column_right: str | None = None
    timezone_left: str | None = None
    timezone_right: str | None = None
    currency_column_left: str | None = None
    currency_column_right: str | None = None
    filters_left: list[str] = field(default_factory=list)
    filters_right: list[str] = field(default_factory=list)
    abs_tolerance: float = 0.01
    rel_tolerance: float = 0.0
    decimal_places: int | None = 2
    settings: ExplainSettings = field(default_factory=ExplainSettings)
    left_profile: SideProfile = field(default_factory=SideProfile)
    right_profile: SideProfile = field(default_factory=SideProfile)
    left_columns: list[str] = field(default_factory=list)
    right_columns: list[str] = field(default_factory=list)

    @property
    def primary_left_value(self) -> str | None:
        return self.value_pairs[0].left if self.value_pairs else None

    @property
    def primary_right_value(self) -> str | None:
        return self.value_pairs[0].right if self.value_pairs else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "left_name": self.left_name,
            "right_name": self.right_name,
            "key_columns": self.key_columns,
            "value_pairs": [pair.to_dict() for pair in self.value_pairs],
            "time_column_left": self.time_column_left,
            "time_column_right": self.time_column_right,
            "timezone_left": self.timezone_left,
            "timezone_right": self.timezone_right,
            "currency_column_left": self.currency_column_left,
            "currency_column_right": self.currency_column_right,
            "filters_left": self.filters_left,
            "filters_right": self.filters_right,
            "abs_tolerance": self.abs_tolerance,
            "rel_tolerance": self.rel_tolerance,
            "decimal_places": self.decimal_places,
            "settings": self.settings.to_dict(),
            "left_columns": self.left_columns,
            "right_columns": self.right_columns,
        }

    @classmethod
    def from_dict(
        cls, payload: dict[str, Any], *, left_profile: SideProfile, right_profile: SideProfile
    ) -> ExplainContext:
        return cls(
            left_name=str(payload.get("left_name", "left")),
            right_name=str(payload.get("right_name", "right")),
            key_columns=[str(col) for col in payload.get("key_columns", [])],
            value_pairs=[ValuePair.from_dict(item) for item in payload.get("value_pairs", [])],
            time_column_left=payload.get("time_column_left"),
            time_column_right=payload.get("time_column_right"),
            timezone_left=payload.get("timezone_left"),
            timezone_right=payload.get("timezone_right"),
            currency_column_left=payload.get("currency_column_left"),
            currency_column_right=payload.get("currency_column_right"),
            filters_left=list(payload.get("filters_left") or []),
            filters_right=list(payload.get("filters_right") or []),
            abs_tolerance=float(payload.get("abs_tolerance", 0.01)),
            rel_tolerance=float(payload.get("rel_tolerance", 0.0)),
            decimal_places=payload.get("decimal_places"),
            settings=ExplainSettings.from_dict(payload.get("settings")),
            left_profile=left_profile,
            right_profile=right_profile,
            left_columns=list(payload.get("left_columns") or []),
            right_columns=list(payload.get("right_columns") or []),
        )


@dataclass
class Explanation:
    """一条候选归因：金额贡献、证据、置信度与核对建议。"""

    rule: str
    title: str
    explained_amount: float
    net_amount: float
    explained_ratio: float
    confidence: float
    item_count: int
    item_ids: list[str]
    evidence: list[dict[str, Any]]
    suggestion: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "title": self.title,
            "explained_amount": self.explained_amount,
            "net_amount": self.net_amount,
            "explained_ratio": self.explained_ratio,
            "confidence": self.confidence,
            "item_count": self.item_count,
            "item_ids": self.item_ids,
            "evidence": self.evidence,
            "suggestion": self.suggestion,
            "details": self.details,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Explanation:
        return cls(
            rule=str(payload["rule"]),
            title=str(payload["title"]),
            explained_amount=float(payload.get("explained_amount", 0.0)),
            net_amount=float(payload.get("net_amount", 0.0)),
            explained_ratio=float(payload.get("explained_ratio", 0.0)),
            confidence=float(payload.get("confidence", 0.0)),
            item_count=int(payload.get("item_count", 0)),
            item_ids=[str(item) for item in payload.get("item_ids", [])],
            evidence=list(payload.get("evidence") or []),
            suggestion=str(payload.get("suggestion", "")),
            details=dict(payload.get("details") or {}),
        )


@dataclass
class AttributionResult:
    """归因引擎的完整输出：已排序的归因列表 + 未解释部分。"""

    explanations: list[Explanation]
    total_abs_delta: float
    total_amount_delta: float
    explained_amount: float
    explained_net_amount: float
    explained_ratio: float
    residual_amount: float
    residual_net_amount: float
    residual_ratio: float
    residual_item_ids: list[str]
    rule_notes: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "explanations": [item.to_dict() for item in self.explanations],
            "total_abs_delta": self.total_abs_delta,
            "total_amount_delta": self.total_amount_delta,
            "explained_amount": self.explained_amount,
            "explained_net_amount": self.explained_net_amount,
            "explained_ratio": self.explained_ratio,
            "residual_amount": self.residual_amount,
            "residual_net_amount": self.residual_net_amount,
            "residual_ratio": self.residual_ratio,
            "residual_item_ids": self.residual_item_ids,
            "rule_notes": self.rule_notes,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> AttributionResult:
        return cls(
            explanations=[Explanation.from_dict(item) for item in payload.get("explanations", [])],
            total_abs_delta=float(payload.get("total_abs_delta", 0.0)),
            total_amount_delta=float(payload.get("total_amount_delta", 0.0)),
            explained_amount=float(payload.get("explained_amount", 0.0)),
            explained_net_amount=float(payload.get("explained_net_amount", 0.0)),
            explained_ratio=float(payload.get("explained_ratio", 0.0)),
            residual_amount=float(payload.get("residual_amount", 0.0)),
            residual_net_amount=float(payload.get("residual_net_amount", 0.0)),
            residual_ratio=float(payload.get("residual_ratio", 0.0)),
            residual_item_ids=[str(item) for item in payload.get("residual_item_ids", [])],
            rule_notes=list(payload.get("rule_notes") or []),
        )
