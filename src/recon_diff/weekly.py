"""周报：汇总多份 diff-result.json 快照，输出逐期概览、相邻期变化、高频差异与规则累计。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from recon_diff.baseline import (
    BaselineEntry,
    RuleDelta,
    build_baseline,
    diff_identities,
)
from recon_diff.errors import ConfigError
from recon_diff.models import ValuePair

if TYPE_CHECKING:
    from recon_diff.io.writers import StoredDiffResult

DIFF_RESULT_FILENAME = "diff-result.json"


@dataclass(frozen=True)
class WeeklyInput:
    """周报的单个快照输入：标签与 diff-result.json 路径。"""

    label: str
    path: Path


@dataclass
class WeeklySnapshot:
    """单份快照的概览指标。"""

    label: str
    path: str
    diff_count: int
    added_count: int
    removed_count: int
    changed_count: int
    total_amount_delta: float
    total_abs_delta: float
    has_attribution: bool
    explained_amount: float | None
    explained_ratio: float | None
    residual_amount: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "path": self.path,
            "diff_count": self.diff_count,
            "added_count": self.added_count,
            "removed_count": self.removed_count,
            "changed_count": self.changed_count,
            "total_amount_delta": self.total_amount_delta,
            "total_abs_delta": self.total_abs_delta,
            "has_attribution": self.has_attribution,
            "explained_amount": self.explained_amount,
            "explained_ratio": self.explained_ratio,
            "residual_amount": self.residual_amount,
        }


@dataclass
class WeeklyTransition:
    """相邻两份快照之间的基线变化。"""

    previous_label: str
    current_label: str
    previous_diff_count: int
    current_diff_count: int
    new_count: int
    resolved_count: int
    persistent_count: int
    persistent_changed_count: int
    previous_total_abs_delta: float
    current_total_abs_delta: float
    abs_delta_change: float
    amount_delta_change: float
    previous_explained_ratio: float | None
    current_explained_ratio: float | None
    rule_comparable: bool
    has_new_differences: bool
    new_entries: list[BaselineEntry]
    rule_changes: list[RuleDelta]
    persistent_identities: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "previous_label": self.previous_label,
            "current_label": self.current_label,
            "previous_diff_count": self.previous_diff_count,
            "current_diff_count": self.current_diff_count,
            "new_count": self.new_count,
            "resolved_count": self.resolved_count,
            "persistent_count": self.persistent_count,
            "persistent_changed_count": self.persistent_changed_count,
            "previous_total_abs_delta": self.previous_total_abs_delta,
            "current_total_abs_delta": self.current_total_abs_delta,
            "abs_delta_change": self.abs_delta_change,
            "amount_delta_change": self.amount_delta_change,
            "previous_explained_ratio": self.previous_explained_ratio,
            "current_explained_ratio": self.current_explained_ratio,
            "rule_comparable": self.rule_comparable,
            "has_new_differences": self.has_new_differences,
            "new_entries": [entry.to_dict() for entry in self.new_entries],
            "rule_changes": [item.to_dict() for item in self.rule_changes],
            "persistent_identities": list(self.persistent_identities),
        }


@dataclass
class FrequentItem:
    """跨期重复出现的差异项（至少出现在两份快照中）。"""

    identity: str
    kind: str
    key: str
    snapshot_count: int
    persistent_count: int
    latest_delta: float | None
    total_abs_delta: float
    max_abs_delta: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "kind": self.kind,
            "key": self.key,
            "snapshot_count": self.snapshot_count,
            "persistent_count": self.persistent_count,
            "latest_delta": self.latest_delta,
            "total_abs_delta": self.total_abs_delta,
            "max_abs_delta": self.max_abs_delta,
        }


@dataclass
class WeeklyRuleSummary:
    """单条归因规则在多份快照中的解释金额汇总。"""

    rule: str
    snapshot_count: int
    total_explained_amount: float
    latest_explained_amount: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "snapshot_count": self.snapshot_count,
            "total_explained_amount": self.total_explained_amount,
            "latest_explained_amount": self.latest_explained_amount,
        }


@dataclass
class WeeklyResult:
    """多份 diff-result.json 快照的周报汇总结果。"""

    snapshots: list[WeeklySnapshot]
    transitions: list[WeeklyTransition]
    recurring_items: list[FrequentItem]
    rule_summaries: list[WeeklyRuleSummary]
    left_name: str
    right_name: str
    key_columns: list[str]
    value_pairs: list[ValuePair]
    key_mode: str
    attribution_snapshot_count: int

    @property
    def snapshot_count(self) -> int:
        return len(self.snapshots)

    @property
    def first_snapshot(self) -> WeeklySnapshot:
        return self.snapshots[0]

    @property
    def latest_snapshot(self) -> WeeklySnapshot:
        return self.snapshots[-1]

    @property
    def attribution_complete(self) -> bool:
        return self.attribution_snapshot_count == len(self.snapshots)

    @property
    def new_total(self) -> int:
        return sum(transition.new_count for transition in self.transitions)

    @property
    def resolved_total(self) -> int:
        return sum(transition.resolved_count for transition in self.transitions)

    @property
    def persistent_total(self) -> int:
        return sum(transition.persistent_count for transition in self.transitions)

    @property
    def persistent_changed_total(self) -> int:
        return sum(transition.persistent_changed_count for transition in self.transitions)

    @property
    def has_new_differences(self) -> bool:
        return any(transition.has_new_differences for transition in self.transitions)

    @property
    def latest_new_count(self) -> int:
        return self.transitions[-1].new_count if self.transitions else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_count": len(self.snapshots),
            "left_name": self.left_name,
            "right_name": self.right_name,
            "key_columns": list(self.key_columns),
            "value_pairs": [pair.to_dict() for pair in self.value_pairs],
            "key_mode": self.key_mode,
            "attribution_snapshot_count": self.attribution_snapshot_count,
            "attribution_complete": self.attribution_complete,
            "new_total": self.new_total,
            "resolved_total": self.resolved_total,
            "persistent_total": self.persistent_total,
            "persistent_changed_total": self.persistent_changed_total,
            "has_new_differences": self.has_new_differences,
            "latest_new_count": self.latest_new_count,
            "snapshots": [snapshot.to_dict() for snapshot in self.snapshots],
            "transitions": [transition.to_dict() for transition in self.transitions],
            "rule_summaries": [item.to_dict() for item in self.rule_summaries],
            "recurring_items": [item.to_dict() for item in self.recurring_items],
        }


def _label_from_path(path: Path) -> str:
    if path.name == DIFF_RESULT_FILENAME:
        parent = path.resolve().parent.name
        return parent or "root"
    return path.stem or path.name


def parse_weekly_inputs(
    inputs: Sequence[str], directory: str | Path | None = None
) -> list[WeeklyInput]:
    """解析 --input 与 --dir，返回至少 2 份、标签唯一的快照输入列表。"""
    parsed: list[WeeklyInput] = []
    for spec in inputs:
        text = spec.strip()
        if not text:
            raise ConfigError("--input 不能为空，格式为 LABEL=PATH 或 PATH")
        if "=" in text:
            label, raw_path = text.split("=", 1)
            label = label.strip()
            raw_path = raw_path.strip()
            if not label or not raw_path:
                raise ConfigError(f"--input 格式应为 LABEL=PATH 或 PATH，收到: {spec}")
            parsed.append(WeeklyInput(label=label, path=Path(raw_path)))
        else:
            path = Path(text)
            parsed.append(WeeklyInput(label=_label_from_path(path), path=path))

    if directory is not None:
        root = Path(directory)
        if not root.exists():
            raise ConfigError(f"快照目录不存在: {root}", path=str(root))
        if not root.is_dir():
            raise ConfigError(f"快照目录不是文件夹: {root}", path=str(root))
        found = sorted(
            (candidate for candidate in root.rglob(DIFF_RESULT_FILENAME) if candidate.is_file()),
            key=lambda candidate: candidate.relative_to(root).as_posix(),
        )
        if not found:
            raise ConfigError(
                f"快照目录中没有 {DIFF_RESULT_FILENAME}: {root}",
                path=str(root),
            )
        for candidate in found:
            relative_parent = candidate.relative_to(root).parent.as_posix()
            label = (root.resolve().name or "root") if relative_parent == "." else relative_parent
            parsed.append(WeeklyInput(label=label, path=candidate))

    seen: set[str] = set()
    duplicates: list[str] = []
    for item in parsed:
        if item.label in seen and item.label not in duplicates:
            duplicates.append(item.label)
        seen.add(item.label)
    if duplicates:
        raise ConfigError(f"快照标签必须唯一，重复：{'、'.join(duplicates)}")
    if len(parsed) < 2:
        raise ConfigError(
            f"周报至少需要 2 份 {DIFF_RESULT_FILENAME} 快照（--input 可重复，或用 --dir 扫描目录）"
        )
    return parsed


def _snapshot_from_stored(label: str, path: str, stored: StoredDiffResult) -> WeeklySnapshot:
    result = stored.result
    attribution = stored.attribution
    return WeeklySnapshot(
        label=label,
        path=path,
        diff_count=result.diff_count,
        added_count=len(result.added),
        removed_count=len(result.removed),
        changed_count=len(result.changed),
        total_amount_delta=result.total_amount_delta,
        total_abs_delta=result.total_abs_delta,
        has_attribution=attribution is not None,
        explained_amount=attribution.explained_amount if attribution is not None else None,
        explained_ratio=attribution.explained_ratio if attribution is not None else None,
        residual_amount=attribution.residual_amount if attribution is not None else None,
    )


@dataclass
class _SeenItem:
    kind: str
    key: str
    snapshot_count: int = 0
    persistent_count: int = 0
    latest_delta: float | None = None
    total_abs_delta: float = 0.0
    max_abs_delta: float = 0.0


def _recurring_items(
    loaded: Sequence[StoredDiffResult], transitions: Sequence[WeeklyTransition]
) -> list[FrequentItem]:
    seen: dict[str, _SeenItem] = {}
    for stored in loaded:
        for identity, item in diff_identities(stored.result):
            record = seen.get(identity)
            if record is None:
                record = _SeenItem(kind=item.kind, key=item.key)
                seen[identity] = record
            record.snapshot_count += 1
            record.latest_delta = item.delta
            absolute = abs(item.delta)
            record.total_abs_delta += absolute
            record.max_abs_delta = max(record.max_abs_delta, absolute)
    for transition in transitions:
        for identity in transition.persistent_identities:
            if identity in seen:
                seen[identity].persistent_count += 1
    items = [
        FrequentItem(
            identity=identity,
            kind=record.kind,
            key=record.key,
            snapshot_count=record.snapshot_count,
            persistent_count=record.persistent_count,
            latest_delta=record.latest_delta,
            total_abs_delta=record.total_abs_delta,
            max_abs_delta=record.max_abs_delta,
        )
        for identity, record in seen.items()
        if record.snapshot_count >= 2
    ]
    items.sort(
        key=lambda item: (
            -item.snapshot_count,
            -item.persistent_count,
            -item.total_abs_delta,
            item.identity,
        )
    )
    return items


def _rule_summaries(loaded: Sequence[StoredDiffResult]) -> list[WeeklyRuleSummary]:
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}
    latest_amounts: dict[str, float] = {}
    for stored in loaded:
        if stored.attribution is None:
            continue
        per_rule: dict[str, float] = {}
        for explanation in stored.attribution.explanations:
            per_rule[explanation.rule] = (
                per_rule.get(explanation.rule, 0.0) + explanation.explained_amount
            )
        latest_amounts = per_rule
        for rule, amount in per_rule.items():
            totals[rule] = totals.get(rule, 0.0) + amount
            counts[rule] = counts.get(rule, 0) + 1
    summaries = [
        WeeklyRuleSummary(
            rule=rule,
            snapshot_count=counts[rule],
            total_explained_amount=totals[rule],
            latest_explained_amount=latest_amounts.get(rule, 0.0),
        )
        for rule in totals
    ]
    summaries.sort(key=lambda item: (-item.total_explained_amount, item.rule))
    return summaries


def build_weekly(snapshots: Sequence[tuple[WeeklyInput, StoredDiffResult]]) -> WeeklyResult:
    """由已加载的快照构造周报结果；全部快照必须口径一致。"""
    if len(snapshots) < 2:
        raise ConfigError(f"周报至少需要 2 份 {DIFF_RESULT_FILENAME} 快照")
    first_input, first_stored = snapshots[0]
    for item, stored in snapshots[1:]:
        try:
            build_baseline(first_stored, stored)
        except ConfigError as exc:
            raise ConfigError(
                f"周报要求全部快照口径一致，快照「{item.label}」与「{first_input.label}」"
                f"不兼容：{exc}"
            ) from exc

    snapshot_rows = [
        _snapshot_from_stored(item.label, str(item.path), stored) for item, stored in snapshots
    ]
    transitions: list[WeeklyTransition] = []
    for (previous_input, previous_stored), (current_input, current_stored) in zip(
        snapshots[:-1], snapshots[1:], strict=True
    ):
        baseline = build_baseline(
            previous_stored,
            current_stored,
            previous_file=str(previous_input.path),
            current_file=str(current_input.path),
        )
        transitions.append(
            WeeklyTransition(
                previous_label=previous_input.label,
                current_label=current_input.label,
                previous_diff_count=baseline.previous_diff_count,
                current_diff_count=baseline.current_diff_count,
                new_count=len(baseline.new_entries),
                resolved_count=len(baseline.resolved_entries),
                persistent_count=len(baseline.persistent_entries),
                persistent_changed_count=baseline.persistent_changed_count,
                previous_total_abs_delta=baseline.previous_total_abs_delta,
                current_total_abs_delta=baseline.current_total_abs_delta,
                abs_delta_change=baseline.abs_delta_change,
                amount_delta_change=baseline.amount_delta_change,
                previous_explained_ratio=baseline.previous_explained_ratio,
                current_explained_ratio=baseline.current_explained_ratio,
                rule_comparable=baseline.rule_comparable,
                has_new_differences=baseline.has_new_differences,
                new_entries=list(baseline.new_entries),
                rule_changes=list(baseline.rule_changes),
                persistent_identities=[entry.identity for entry in baseline.persistent_entries],
            )
        )

    loaded = [stored for _, stored in snapshots]
    first_result = first_stored.result
    return WeeklyResult(
        snapshots=snapshot_rows,
        transitions=transitions,
        recurring_items=_recurring_items(loaded, transitions),
        rule_summaries=_rule_summaries(loaded),
        left_name=first_result.left_name,
        right_name=first_result.right_name,
        key_columns=list(first_result.key_columns),
        value_pairs=list(first_result.value_pairs),
        key_mode=first_result.key_mode,
        attribution_snapshot_count=sum(1 for stored in loaded if stored.attribution is not None),
    )


def run_weekly(inputs: Sequence[WeeklyInput]) -> WeeklyResult:
    """读取全部快照 diff-result.json 并生成周报结果。"""
    from recon_diff.io.writers import load_diff_result_json

    if len(inputs) < 2:
        raise ConfigError(f"周报至少需要 2 份 {DIFF_RESULT_FILENAME} 快照")
    loaded = [(item, load_diff_result_json(item.path)) for item in inputs]
    return build_weekly(loaded)


__all__ = [
    "DIFF_RESULT_FILENAME",
    "FrequentItem",
    "WeeklyInput",
    "WeeklyResult",
    "WeeklyRuleSummary",
    "WeeklySnapshot",
    "WeeklyTransition",
    "build_weekly",
    "parse_weekly_inputs",
    "run_weekly",
]
