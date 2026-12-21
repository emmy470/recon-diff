"""基线对比：比较两份 diff-result.json，输出新增 / 已解决 / 持续差异与规则贡献变化。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from recon_diff.errors import ConfigError
from recon_diff.models import DiffItem, DiffResult, ValuePair

if TYPE_CHECKING:
    from recon_diff.io.writers import StoredDiffResult

BaselineStatus = Literal["new", "resolved", "persistent"]


@dataclass(frozen=True)
class _IdentifiedItem:
    identity: str
    item_id: str
    item: DiffItem


@dataclass
class BaselineEntry:
    """一条差异项在基线对比中的状态（新增 / 已解决 / 持续）。"""

    status: BaselineStatus
    identity: str
    kind: str
    key: str
    previous_item_id: str | None
    current_item_id: str | None
    previous_delta: float | None
    current_delta: float | None
    delta_change: float | None
    amount_changed: bool
    detail_changed: bool
    previous_detail: str
    current_detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "identity": self.identity,
            "kind": self.kind,
            "key": self.key,
            "previous_item_id": self.previous_item_id,
            "current_item_id": self.current_item_id,
            "previous_delta": self.previous_delta,
            "current_delta": self.current_delta,
            "delta_change": self.delta_change,
            "amount_changed": self.amount_changed,
            "detail_changed": self.detail_changed,
            "previous_detail": self.previous_detail,
            "current_detail": self.current_detail,
        }


@dataclass
class RuleDelta:
    """某条归因规则在旧 / 新快照中的解释金额变化。"""

    rule: str
    previous_amount: float
    current_amount: float
    change: float
    status: BaselineStatus

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "previous_amount": self.previous_amount,
            "current_amount": self.current_amount,
            "change": self.change,
            "status": self.status,
        }


@dataclass
class BaselineResult:
    """两份 diff-result.json 的基线对比结果。"""

    previous_file: str
    current_file: str
    left_name: str
    right_name: str
    key_columns: list[str]
    value_pairs: list[ValuePair]
    key_mode: str
    entries: list[BaselineEntry]
    previous_diff_count: int
    current_diff_count: int
    previous_total_abs_delta: float
    current_total_abs_delta: float
    previous_total_amount_delta: float
    current_total_amount_delta: float
    previous_explained_ratio: float | None
    current_explained_ratio: float | None
    rule_comparable: bool
    rule_changes: list[RuleDelta]

    @property
    def new_entries(self) -> list[BaselineEntry]:
        return [entry for entry in self.entries if entry.status == "new"]

    @property
    def resolved_entries(self) -> list[BaselineEntry]:
        return [entry for entry in self.entries if entry.status == "resolved"]

    @property
    def persistent_entries(self) -> list[BaselineEntry]:
        return [entry for entry in self.entries if entry.status == "persistent"]

    @property
    def persistent_changed_count(self) -> int:
        return sum(
            1
            for entry in self.entries
            if entry.status == "persistent" and (entry.amount_changed or entry.detail_changed)
        )

    @property
    def abs_delta_change(self) -> float:
        return self.current_total_abs_delta - self.previous_total_abs_delta

    @property
    def amount_delta_change(self) -> float:
        return self.current_total_amount_delta - self.previous_total_amount_delta

    @property
    def has_new_differences(self) -> bool:
        return any(entry.status == "new" for entry in self.entries)

    def to_dict(self) -> dict[str, Any]:
        return {
            "previous_file": self.previous_file,
            "current_file": self.current_file,
            "left_name": self.left_name,
            "right_name": self.right_name,
            "key_columns": list(self.key_columns),
            "value_pairs": [pair.to_dict() for pair in self.value_pairs],
            "key_mode": self.key_mode,
            "previous_diff_count": self.previous_diff_count,
            "current_diff_count": self.current_diff_count,
            "new_count": len(self.new_entries),
            "resolved_count": len(self.resolved_entries),
            "persistent_count": len(self.persistent_entries),
            "persistent_changed_count": self.persistent_changed_count,
            "previous_total_abs_delta": self.previous_total_abs_delta,
            "current_total_abs_delta": self.current_total_abs_delta,
            "abs_delta_change": self.abs_delta_change,
            "previous_total_amount_delta": self.previous_total_amount_delta,
            "current_total_amount_delta": self.current_total_amount_delta,
            "amount_delta_change": self.amount_delta_change,
            "previous_explained_ratio": self.previous_explained_ratio,
            "current_explained_ratio": self.current_explained_ratio,
            "rule_comparable": self.rule_comparable,
            "rule_changes": [item.to_dict() for item in self.rule_changes],
            "has_new_differences": self.has_new_differences,
            "entries": [entry.to_dict() for entry in self.entries],
        }


def _normalize_zero(value: float) -> float:
    return 0.0 if value == 0 else value


def _money_text(value: float) -> str:
    amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return "0.00" if amount == 0 else f"{amount:.2f}"


def _check_compatible(previous: DiffResult, current: DiffResult) -> None:
    if list(previous.key_columns) != list(current.key_columns):
        raise ConfigError(
            "基线对比要求两份 diff-result.json 的主键列一致："
            f"旧 {previous.key_columns}，新 {current.key_columns}"
        )
    if previous.key_mode != current.key_mode:
        raise ConfigError(
            "基线对比要求两份 diff-result.json 的主键匹配模式一致："
            f"旧 {previous.key_mode}，新 {current.key_mode}"
        )
    previous_pairs = [(pair.left, pair.right) for pair in previous.value_pairs]
    current_pairs = [(pair.left, pair.right) for pair in current.value_pairs]
    if previous_pairs != current_pairs:
        raise ConfigError(
            "基线对比要求两份 diff-result.json 的值列对一致："
            f"旧 {previous_pairs}，新 {current_pairs}"
        )


def diff_identities(result: DiffResult) -> list[tuple[str, DiffItem]]:
    """按 (kind, key, 同键出现序号) 生成稳定身份，保持差异项原有顺序。"""
    counts: dict[tuple[str, str], int] = {}
    identified: list[tuple[str, DiffItem]] = []
    for item in result.diff_items():
        bucket = (item.kind, item.key)
        occurrence = counts.get(bucket, 0) + 1
        counts[bucket] = occurrence
        identity = f"{item.kind}:{item.key}#{occurrence}"
        identified.append((identity, item))
    return identified


def _identify(result: DiffResult) -> dict[str, _IdentifiedItem]:
    """按稳定身份索引差异项，不依赖会随行序变化的 item_id。"""
    mapping: dict[str, _IdentifiedItem] = {}
    for identity, item in diff_identities(result):
        mapping[identity] = _IdentifiedItem(identity=identity, item_id=item.item_id, item=item)
    return mapping


def _details(result: DiffResult) -> dict[str, str]:
    from recon_diff.report.common import build_report

    return {item.item_id: item.detail for item in build_report(result).items}


def _rule_totals(stored: StoredDiffResult) -> dict[str, float] | None:
    if stored.attribution is None:
        return None
    totals: dict[str, float] = {}
    for explanation in stored.attribution.explanations:
        totals[explanation.rule] = totals.get(explanation.rule, 0.0) + explanation.explained_amount
    return totals


def build_baseline(
    previous: StoredDiffResult,
    current: StoredDiffResult,
    *,
    previous_file: str = "",
    current_file: str = "",
) -> BaselineResult:
    """对比两份已加载的 diff-result，生成新增 / 已解决 / 持续差异与规则变化。"""
    _check_compatible(previous.result, current.result)
    previous_map = _identify(previous.result)
    current_map = _identify(current.result)
    previous_details = _details(previous.result)
    current_details = _details(current.result)

    entries: list[BaselineEntry] = []
    for identity, identified in current_map.items():
        if identity in previous_map:
            continue
        entries.append(
            BaselineEntry(
                status="new",
                identity=identity,
                kind=identified.item.kind,
                key=identified.item.key,
                previous_item_id=None,
                current_item_id=identified.item_id,
                previous_delta=None,
                current_delta=identified.item.delta,
                delta_change=None,
                amount_changed=False,
                detail_changed=False,
                previous_detail="",
                current_detail=current_details.get(identified.item_id, ""),
            )
        )
    for identity, identified in previous_map.items():
        if identity in current_map:
            continue
        entries.append(
            BaselineEntry(
                status="resolved",
                identity=identity,
                kind=identified.item.kind,
                key=identified.item.key,
                previous_item_id=identified.item_id,
                current_item_id=None,
                previous_delta=identified.item.delta,
                current_delta=None,
                delta_change=None,
                amount_changed=False,
                detail_changed=False,
                previous_detail=previous_details.get(identified.item_id, ""),
                current_detail="",
            )
        )
    for identity, current_identified in current_map.items():
        previous_identified = previous_map.get(identity)
        if previous_identified is None:
            continue
        previous_detail = previous_details.get(previous_identified.item_id, "")
        current_detail = current_details.get(current_identified.item_id, "")
        entries.append(
            BaselineEntry(
                status="persistent",
                identity=identity,
                kind=current_identified.item.kind,
                key=current_identified.item.key,
                previous_item_id=previous_identified.item_id,
                current_item_id=current_identified.item_id,
                previous_delta=previous_identified.item.delta,
                current_delta=current_identified.item.delta,
                delta_change=_normalize_zero(
                    current_identified.item.delta - previous_identified.item.delta
                ),
                amount_changed=(
                    _money_text(previous_identified.item.delta)
                    != _money_text(current_identified.item.delta)
                ),
                detail_changed=previous_detail != current_detail,
                previous_detail=previous_detail,
                current_detail=current_detail,
            )
        )

    previous_totals = _rule_totals(previous)
    current_totals = _rule_totals(current)
    rule_comparable = previous_totals is not None and current_totals is not None
    rule_changes: list[RuleDelta] = []
    if previous_totals is not None and current_totals is not None:
        for rule in set(previous_totals) | set(current_totals):
            previous_amount = previous_totals.get(rule, 0.0)
            current_amount = current_totals.get(rule, 0.0)
            if rule not in previous_totals:
                status: BaselineStatus = "new"
            elif rule not in current_totals:
                status = "resolved"
            else:
                status = "persistent"
            rule_changes.append(
                RuleDelta(
                    rule=rule,
                    previous_amount=previous_amount,
                    current_amount=current_amount,
                    change=_normalize_zero(current_amount - previous_amount),
                    status=status,
                )
            )
        rule_changes.sort(key=lambda item: (-abs(item.change), item.rule))

    return BaselineResult(
        previous_file=previous_file,
        current_file=current_file,
        left_name=current.result.left_name,
        right_name=current.result.right_name,
        key_columns=list(current.result.key_columns),
        value_pairs=list(current.result.value_pairs),
        key_mode=current.result.key_mode,
        entries=entries,
        previous_diff_count=previous.result.diff_count,
        current_diff_count=current.result.diff_count,
        previous_total_abs_delta=previous.result.total_abs_delta,
        current_total_abs_delta=current.result.total_abs_delta,
        previous_total_amount_delta=previous.result.total_amount_delta,
        current_total_amount_delta=current.result.total_amount_delta,
        previous_explained_ratio=(
            previous.attribution.explained_ratio if previous.attribution is not None else None
        ),
        current_explained_ratio=(
            current.attribution.explained_ratio if current.attribution is not None else None
        ),
        rule_comparable=rule_comparable,
        rule_changes=rule_changes,
    )


def compare_baseline_files(previous_path: str | Path, current_path: str | Path) -> BaselineResult:
    """读取旧 / 新 diff-result.json 并执行基线对比。"""
    from recon_diff.io.writers import load_diff_result_json

    previous_file = Path(previous_path)
    current_file = Path(current_path)
    previous = load_diff_result_json(previous_file)
    current = load_diff_result_json(current_file)
    return build_baseline(
        previous,
        current,
        previous_file=str(previous_file),
        current_file=str(current_file),
    )


__all__ = [
    "BaselineEntry",
    "BaselineResult",
    "BaselineStatus",
    "RuleDelta",
    "build_baseline",
    "compare_baseline_files",
    "diff_identities",
]
