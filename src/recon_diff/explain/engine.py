"""归因引擎：逐条调用规则、去重合并候选归因，输出排序、解释率与残差。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import TYPE_CHECKING

from recon_diff.errors import RulePluginError
from recon_diff.explain.rules import get_rule
from recon_diff.explain.rules.common import sum_abs, sum_signed, to_float
from recon_diff.models import (
    AttributionResult,
    DiffItem,
    DiffResult,
    ExplainContext,
    Explanation,
)

if TYPE_CHECKING:
    from recon_diff.compare.differ import CompareRun


def _empty_result() -> AttributionResult:
    return AttributionResult(
        explanations=[],
        total_abs_delta=0.0,
        total_amount_delta=0.0,
        explained_amount=0.0,
        explained_net_amount=0.0,
        explained_ratio=0.0,
        residual_amount=0.0,
        residual_net_amount=0.0,
        residual_ratio=0.0,
        residual_item_ids=[],
        rule_notes=[],
    )


def _restrict(
    explanation: Explanation,
    remaining: list[DiffItem],
    total_abs: Decimal,
) -> Explanation:
    gross = sum_abs(remaining)
    net = sum_signed(remaining)
    ratio = float(gross / total_abs) if total_abs > 0 else 0.0
    ratio = min(max(ratio, 0.0), 1.0)
    return replace(
        explanation,
        explained_amount=to_float(gross),
        net_amount=to_float(net),
        explained_ratio=ratio,
        confidence=ratio,
        item_count=len(remaining),
        item_ids=[item.item_id for item in remaining],
    )


def explain_diff(result: DiffResult, context: ExplainContext) -> AttributionResult:
    """对一份 DiffResult 运行已配置的归因规则，返回候选归因、解释率与未解释残差。"""
    from recon_diff.rules import load_rule_plugins

    items = result.diff_items()
    if not items:
        return _empty_result()

    item_by_id = {item.item_id: item for item in items}
    total_abs = Decimal(str(result.total_abs_delta))
    total_net = Decimal(str(result.total_amount_delta))
    settings = context.settings
    rule_order = {name: index for index, name in enumerate(settings.rules)}

    candidates: list[Explanation] = []
    notes: list[dict[str, str]] = []
    plugin_rules = load_rule_plugins(settings.plugins) if settings.plugins else {}
    for rule_name in settings.rules:
        builtin_rule = get_rule(rule_name)
        rule_fn = builtin_rule if builtin_rule is not None else plugin_rules.get(rule_name)
        if rule_fn is None:
            notes.append({"rule": rule_name, "note": "规则尚未实现或未知，已跳过"})
            continue
        if builtin_rule is None:
            try:
                produced = rule_fn(items, context)
            except Exception as exc:  # noqa: BLE001 - 第三方插件运行时异常转为用户可读错误
                raise RulePluginError(f"归因规则插件 {rule_name} 执行失败: {exc}") from exc
            if not isinstance(produced, list) or not all(
                isinstance(explanation, Explanation) for explanation in produced
            ):
                raise RulePluginError(f"归因规则插件 {rule_name} 返回值必须是 Explanation 列表")
        else:
            produced = rule_fn(items, context)
        if produced:
            candidates.extend(produced)
        else:
            notes.append({"rule": rule_name, "note": "未命中"})

    candidates.sort(
        key=lambda item: (
            -item.explained_amount,
            rule_order.get(item.rule, len(rule_order)),
            item.title,
        )
    )

    claimed: set[str] = set()
    accepted: list[Explanation] = []
    for candidate in candidates:
        remaining = [
            item_by_id[item_id]
            for item_id in candidate.item_ids
            if item_id in item_by_id and item_id not in claimed
        ]
        if not remaining:
            notes.append(
                {
                    "rule": candidate.rule,
                    "note": f"候选「{candidate.title}」与已采纳归因重叠，未重复计入",
                }
            )
            continue
        if len(remaining) != len(candidate.item_ids):
            candidate = _restrict(candidate, remaining, total_abs)
        if candidate.explained_amount <= 0:
            notes.append(
                {
                    "rule": candidate.rule,
                    "note": f"候选「{candidate.title}」解释金额为 0，未计入",
                }
            )
            continue
        accepted.append(candidate)
        claimed.update(candidate.item_ids)

    limit = max(1, settings.top_k)
    if len(accepted) > limit:
        dropped = accepted[limit:]
        accepted = accepted[:limit]
        claimed = {item_id for explanation in accepted for item_id in explanation.item_ids}
        notes.append(
            {
                "rule": "top_k",
                "note": f"另有 {len(dropped)} 条候选归因因 top_k={limit} 未展示",
            }
        )

    explained_abs = sum(
        (Decimal(str(explanation.explained_amount)) for explanation in accepted),
        Decimal(0),
    )
    explained_net = sum(
        (Decimal(str(explanation.net_amount)) for explanation in accepted),
        Decimal(0),
    )
    residual_abs = max(total_abs - explained_abs, Decimal(0))
    residual_net = total_net - explained_net
    explained_ratio = float(explained_abs / total_abs) if total_abs > 0 else 0.0
    residual_ratio = float(residual_abs / total_abs) if total_abs > 0 else 0.0
    residual_item_ids = [item.item_id for item in items if item.item_id not in claimed]

    return AttributionResult(
        explanations=accepted,
        total_abs_delta=to_float(total_abs),
        total_amount_delta=to_float(total_net),
        explained_amount=to_float(explained_abs),
        explained_net_amount=to_float(explained_net),
        explained_ratio=min(max(explained_ratio, 0.0), 1.0),
        residual_amount=to_float(residual_abs),
        residual_net_amount=to_float(residual_net),
        residual_ratio=min(max(residual_ratio, 0.0), 1.0),
        residual_item_ids=residual_item_ids,
        rule_notes=notes,
    )


def explain_run(run: CompareRun) -> AttributionResult:
    """对一次已经完成的对账（CompareRun）执行归因。"""
    return explain_diff(run.result, run.context)


__all__ = ["explain_diff", "explain_run"]
