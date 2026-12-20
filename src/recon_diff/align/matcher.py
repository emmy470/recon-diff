"""主键匹配：exact 精确匹配与 fuzzy 相似度匹配（rapidfuzz 可选依赖）。

匹配以「主键分组」为单位：相同归一化主键的行归为一个 KeyGroup（保留原始行号顺序）；
exact 模式配对左右同名主键；fuzzy 模式仅对 exact 未命中的主键按相似度 ≥ 阈值贪心配对。
行级的一对一/一对多处理由 compare/differ.py 负责。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from recon_diff.errors import ConfigError

FUZZY_THRESHOLD: float = 90.0
_KEY_SEP = "\x1f"

Key = tuple[str, ...]


@dataclass(frozen=True)
class KeyGroup:
    """同一主键下的全部行号（保持原始顺序）。"""

    key: Key
    indices: tuple[int, ...]


@dataclass(frozen=True)
class KeyPair:
    """一对已匹配的主键分组。"""

    left_key: Key
    right_key: Key
    left_indices: tuple[int, ...]
    right_indices: tuple[int, ...]
    similarity: float = 100.0
    fuzzy: bool = False


@dataclass(frozen=True)
class MatchResult:
    """主键匹配结果：已配对分组 + 左侧独有 + 右侧独有。"""

    pairs: tuple[KeyPair, ...]
    left_only: tuple[KeyGroup, ...]
    right_only: tuple[KeyGroup, ...]


def group_by_key(keys: Sequence[Key]) -> dict[Key, list[int]]:
    """按主键分组，行号按输入顺序保留，键按首次出现顺序排列。"""
    groups: dict[Key, list[int]] = {}
    for index, key in enumerate(keys):
        groups.setdefault(key, []).append(index)
    return groups


def _import_rapidfuzz() -> Any:
    """延迟导入可选依赖 rapidfuzz；未安装时抛出 ImportError。"""
    from rapidfuzz import fuzz, process

    return fuzz, process


def _fuzzy_pair_leftovers(
    left_keys: list[Key],
    right_keys: list[Key],
    threshold: float,
) -> dict[int, tuple[int, float]]:
    """为一对未精确命中的候选键计算最佳相似度配对（按分数降序贪心、同分按位置）。"""
    if not left_keys or not right_keys:
        return {}
    fuzz, process = _import_rapidfuzz()
    right_texts = [_KEY_SEP.join(key) for key in right_keys]
    candidates: list[tuple[float, int, int]] = []
    for left_pos, left_key in enumerate(left_keys):
        left_text = _KEY_SEP.join(left_key)
        best = process.extractOne(
            left_text,
            right_texts,
            scorer=fuzz.ratio,
            score_cutoff=threshold,
        )
        if best is not None:
            candidates.append((float(best[1]), left_pos, int(best[2])))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    assigned: dict[int, tuple[int, float]] = {}
    used_right: set[int] = set()
    for score, left_pos, right_pos in candidates:
        if left_pos in assigned or right_pos in used_right:
            continue
        assigned[left_pos] = (right_pos, score)
        used_right.add(right_pos)
    return assigned


def match_keys(
    left_keys: Sequence[Key],
    right_keys: Sequence[Key],
    *,
    mode: str = "exact",
    fuzzy_threshold: float = FUZZY_THRESHOLD,
) -> MatchResult:
    """按主键序列匹配左右两侧行。

    - ``exact``：归一化主键完全相等才配对；
    - ``fuzzy``：先做 exact 配对，再对两侧未命中的主键用 rapidfuzz ``fuzz.ratio``
      计算相似度（0–100），≥ ``fuzzy_threshold``（默认 90）的候选按相似度降序贪心配对；
    - 结果中的 ``pairs`` / ``left_only`` 按左侧主键首次出现顺序排列，
      ``right_only`` 按右侧主键首次出现顺序排列。
    """
    if mode not in ("exact", "fuzzy"):
        raise ConfigError(f"未知主键匹配模式: {mode}（可选: exact 或 fuzzy）")
    if not 0.0 <= fuzzy_threshold <= 100.0:
        raise ConfigError(f"fuzzy_threshold 必须在 0–100 之间，收到: {fuzzy_threshold}")

    left_groups = group_by_key(left_keys)
    right_groups = group_by_key(right_keys)
    left_items = list(left_groups.items())
    right_items = list(right_groups.items())
    right_pos_by_key = {key: pos for pos, (key, _) in enumerate(right_items)}

    used_right: set[int] = set()
    exact_partner: dict[int, int] = {}
    left_unmatched: list[int] = []
    for left_pos, (left_key, _) in enumerate(left_items):
        right_pos = right_pos_by_key.get(left_key)
        if right_pos is not None:
            exact_partner[left_pos] = right_pos
            used_right.add(right_pos)
        else:
            left_unmatched.append(left_pos)

    fuzzy_partner: dict[int, tuple[int, float]] = {}
    if mode == "fuzzy" and left_unmatched:
        right_unmatched = [pos for pos in range(len(right_items)) if pos not in used_right]
        if right_unmatched:
            remaining_left_keys = [left_items[pos][0] for pos in left_unmatched]
            remaining_right_keys = [right_items[pos][0] for pos in right_unmatched]
            try:
                fuzzy_matches = _fuzzy_pair_leftovers(
                    remaining_left_keys,
                    remaining_right_keys,
                    fuzzy_threshold,
                )
            except ImportError as exc:
                raise ConfigError(
                    'fuzzy 模式需要可选依赖 rapidfuzz，请安装: pip install "recon-diff[fuzzy]"'
                ) from exc
            for left_rel, (right_rel, score) in fuzzy_matches.items():
                left_pos = left_unmatched[left_rel]
                right_pos = right_unmatched[right_rel]
                fuzzy_partner[left_pos] = (right_pos, score)
                used_right.add(right_pos)

    pairs: list[KeyPair] = []
    left_only: list[KeyGroup] = []
    for left_pos, (left_key, left_indices) in enumerate(left_items):
        if left_pos in exact_partner:
            right_key, right_indices = right_items[exact_partner[left_pos]]
            pairs.append(
                KeyPair(
                    left_key=left_key,
                    right_key=right_key,
                    left_indices=tuple(left_indices),
                    right_indices=tuple(right_indices),
                    similarity=100.0,
                    fuzzy=False,
                )
            )
        elif left_pos in fuzzy_partner:
            right_pos, score = fuzzy_partner[left_pos]
            right_key, right_indices = right_items[right_pos]
            pairs.append(
                KeyPair(
                    left_key=left_key,
                    right_key=right_key,
                    left_indices=tuple(left_indices),
                    right_indices=tuple(right_indices),
                    similarity=score,
                    fuzzy=True,
                )
            )
        else:
            left_only.append(KeyGroup(left_key, tuple(left_indices)))

    right_only = tuple(
        KeyGroup(right_key, tuple(right_indices))
        for right_pos, (right_key, right_indices) in enumerate(right_items)
        if right_pos not in used_right
    )
    return MatchResult(pairs=tuple(pairs), left_only=tuple(left_only), right_only=right_only)


__all__ = [
    "FUZZY_THRESHOLD",
    "Key",
    "KeyGroup",
    "KeyPair",
    "MatchResult",
    "group_by_key",
    "match_keys",
]
