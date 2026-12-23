"""自定义归因规则插件公开 API。

第三方包通过 Python entry point 组 ``recon_diff.rules`` 暴露规则函数：

    [project.entry-points."recon_diff.rules"]
    sign_flip = "my_package.rules:sign_flip_rule"

用户必须在配置中显式启用并选用插件规则（默认不加载任何第三方规则）：

    explain:
      plugins: [sign_flip]
      rules: [sign_flip, filter_membership]

插件函数接收差异项列表与归因上下文，返回候选 ``Explanation`` 列表；引擎会与内置规则
共用排序、认领去重、``top_k``、解释率与残差口径。
"""

from __future__ import annotations

from collections.abc import Sequence
from importlib.metadata import EntryPoint, entry_points
from typing import Protocol, cast, runtime_checkable

from recon_diff.errors import RulePluginError
from recon_diff.explain.rules import RULE_REGISTRY
from recon_diff.explain.rules.common import (
    EVIDENCE_LIMIT,
    MIN_CLUSTER_ITEMS,
    amounts_close,
    item_row,
    make_explanation,
    parse_optional_time,
    row_signature,
    sum_abs,
    sum_signed,
    to_float,
)
from recon_diff.models import DiffItem, ExplainContext, Explanation

RULE_ENTRY_POINT_GROUP = "recon_diff.rules"


@runtime_checkable
class RuleFn(Protocol):
    """归因规则插件协议：接收差异项列表与上下文，返回候选归因列表。"""

    def __call__(self, items: list[DiffItem], context: ExplainContext) -> list[Explanation]:
        """返回该规则认领的候选归因（未命中时返回空列表）。"""


def discover_rule_entry_points() -> dict[str, EntryPoint]:
    """返回已安装的 ``recon_diff.rules`` entry point（名称 → EntryPoint）。"""
    discovered: dict[str, EntryPoint] = {}
    for entry_point in entry_points(group=RULE_ENTRY_POINT_GROUP):
        if entry_point.name in discovered:
            raise RulePluginError(f"归因规则插件名称重复: {entry_point.name}")
        discovered[entry_point.name] = entry_point
    return discovered


def _load_entry_point(name: str, entry_point: EntryPoint) -> RuleFn:
    try:
        loaded = entry_point.load()
    except Exception as exc:  # noqa: BLE001 - 第三方插件加载失败统一转为用户可读错误
        raise RulePluginError(f"加载归因规则插件 {name} 失败: {exc}") from exc
    if not callable(loaded):
        raise RulePluginError(
            f"归因规则插件 {name} 不是可调用对象（entry point: {entry_point.value}）"
        )
    return cast(RuleFn, loaded)


def load_rule_plugins(plugin_names: Sequence[str]) -> dict[str, RuleFn]:
    """按名称加载显式启用的归因规则插件；未找到、重名或冲突时抛出 RulePluginError。"""
    requested = list(dict.fromkeys(name.strip() for name in plugin_names if name.strip()))
    if not requested:
        return {}
    available = discover_rule_entry_points()
    loaded: dict[str, RuleFn] = {}
    for name in requested:
        if name in RULE_REGISTRY:
            raise RulePluginError(f"归因规则插件名与内置规则冲突: {name}")
        entry_point = available.get(name)
        if entry_point is None:
            raise RulePluginError(
                f"未找到归因规则插件: {name}（entry point 组 {RULE_ENTRY_POINT_GROUP}）"
            )
        loaded[name] = _load_entry_point(name, entry_point)
    return loaded


__all__ = [
    "EVIDENCE_LIMIT",
    "MIN_CLUSTER_ITEMS",
    "RULE_ENTRY_POINT_GROUP",
    "RuleFn",
    "amounts_close",
    "discover_rule_entry_points",
    "item_row",
    "load_rule_plugins",
    "make_explanation",
    "parse_optional_time",
    "row_signature",
    "sum_abs",
    "sum_signed",
    "to_float",
]
