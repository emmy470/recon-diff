"""表格数据块识别：从原始二维网格中分离数据块并推断表头行。

识别规则（启发式，面向常见报表导出）：

- 被整行空白或整列空白分隔的连续非空区域视为不同数据块（可上下 / 左右排列）；
- 块顶部只占一个单元格的标题行、说明行会被跳过，取下方占满表格宽度的第一行作为表头；
- 左侧 / 顶部空行空列不参与数据，块坐标统一使用 1 起始的绝对坐标（如 ``B3``）；
- 列名仍走统一的清洗与校验（空列名、占位列名、重复列名报错）。
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from openpyxl.utils import column_index_from_string, get_column_letter

from recon_diff.errors import InputError
from recon_diff.io.sources import clean_columns

BlockMode = Literal["auto", "none", "index", "cell"]

_CELL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([1-9][0-9]*)$")
_INDEX_RE = re.compile(r"^[1-9][0-9]*$")
_MAX_COLUMN = 16384
_MAX_ROW = 1048576
_HEADER_SCAN_ROWS = 8


@dataclass(frozen=True)
class BlockSelector:
    """解析后的数据块选择器。"""

    mode: BlockMode
    raw: str
    index: int | None = None
    row: int | None = None
    column: int | None = None

    @property
    def canonical(self) -> str:
        if self.mode in ("auto", "none"):
            return self.mode
        if self.mode == "index":
            assert self.index is not None
            return str(self.index)
        assert self.row is not None and self.column is not None
        return f"{get_column_letter(self.column)}{self.row}"


def parse_block_selector(value: str | int | None) -> BlockSelector:
    """解析数据块选择器：``auto`` / ``none`` / 正整数序号 / Excel A1 坐标。"""
    if value is None:
        return BlockSelector(mode="auto", raw="auto")
    if isinstance(value, bool):
        raise ValueError("block 选择器不能是布尔值")
    if isinstance(value, int):
        if value < 1:
            raise ValueError("数据块序号必须从 1 开始")
        return BlockSelector(mode="index", raw=str(value), index=value)
    text = str(value).strip()
    if not text:
        raise ValueError("block 选择器不能为空（可选 auto / none / 正整数序号 / A1 坐标）")
    lowered = text.lower()
    if lowered == "auto":
        return BlockSelector(mode="auto", raw="auto")
    if lowered == "none":
        return BlockSelector(mode="none", raw="none")
    if _INDEX_RE.fullmatch(text):
        index = int(text)
        return BlockSelector(mode="index", raw=text, index=index)
    match = _CELL_RE.fullmatch(text)
    if match:
        letters, row_text = match.groups()
        row = int(row_text)
        column = column_index_from_string(letters.upper())
        if row > _MAX_ROW or column > _MAX_COLUMN:
            raise ValueError("数据块坐标超出 Excel 工作表范围")
        return BlockSelector(mode="cell", raw=text, row=row, column=column)
    raise ValueError(
        f"无法识别的 block 选择器: {value!r}（可选 auto / none / 正整数序号 / A1 坐标，如 C3）"
    )


@dataclass(frozen=True)
class BlockRegion:
    """原始矩形区域（0 起始、含边界），由空行 / 空列切分得到。"""

    min_row: int
    max_row: int
    min_col: int
    max_col: int


@dataclass(frozen=True)
class TableBlock:
    """已完成表头推断与列名校验的数据块。"""

    header_row: int
    start_col: int
    end_row: int
    end_col: int
    columns: tuple[str, ...]
    frame: pd.DataFrame

    @property
    def anchor(self) -> str:
        return f"{get_column_letter(self.start_col)}{self.header_row}"

    @property
    def has_data(self) -> bool:
        return not self.frame.empty


@dataclass(frozen=True)
class InvalidBlock:
    """含数据但无法通过表头校验的候选数据块。"""

    header_row: int
    start_col: int
    end_row: int
    end_col: int
    has_data: bool
    error: InputError
    columns: tuple[str, ...] = ()
    row_count: int = 0

    @property
    def anchor(self) -> str:
        return f"{get_column_letter(self.start_col)}{self.header_row}"

    @property
    def reason(self) -> str:
        return self.error.message

    def __str__(self) -> str:
        return str(self.error)


def cell_text(value: Any) -> str:
    """把原始单元格值统一成字符串；空值（None / NaN / NA）转成空串。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        missing = False
    try:
        if bool(missing):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value)


def _is_blank(value: str) -> bool:
    return not value.strip()


def normalize_grid(grid: Sequence[Sequence[Any]]) -> list[list[str]]:
    """把任意二维网格统一为等宽字符串网格。"""
    rows = [[cell_text(value) for value in row] for row in grid]
    width = max((len(row) for row in rows), default=0)
    if width == 0:
        return []
    for row in rows:
        if len(row) < width:
            row.extend([""] * (width - len(row)))
    return rows


def _trim_bounds(
    grid: Sequence[Sequence[str]], r0: int, r1: int, c0: int, c1: int
) -> tuple[int, int, int, int] | None:
    while r0 <= r1 and all(_is_blank(grid[r0][c]) for c in range(c0, c1 + 1)):
        r0 += 1
    while r1 >= r0 and all(_is_blank(grid[r1][c]) for c in range(c0, c1 + 1)):
        r1 -= 1
    if r0 > r1:
        return None
    while c0 <= c1 and all(_is_blank(grid[r][c0]) for r in range(r0, r1 + 1)):
        c0 += 1
    while c1 >= c0 and all(_is_blank(grid[r][c1]) for r in range(r0, r1 + 1)):
        c1 -= 1
    if c0 > c1:
        return None
    return r0, r1, c0, c1


def detect_block_regions(
    grid: Sequence[Sequence[str]], *, split_columns: bool = True
) -> list[BlockRegion]:
    """按整行 / 整列空白切分二维网格，返回按行、列排序的数据块区域。"""
    if not grid:
        return []
    row_count = len(grid)
    col_count = len(grid[0])
    if row_count == 0 or col_count == 0:
        return []
    regions: list[BlockRegion] = []

    def partition(r0: int, r1: int, c0: int, c1: int) -> None:
        trimmed = _trim_bounds(grid, r0, r1, c0, c1)
        if trimmed is None:
            return
        r0, r1, c0, c1 = trimmed
        if split_columns:
            blank_cols = [
                c
                for c in range(c0, c1 + 1)
                if all(_is_blank(grid[r][c]) for r in range(r0, r1 + 1))
            ]
            if blank_cols:
                blanks = set(blank_cols)
                cursor = c0
                while cursor <= c1:
                    while cursor <= c1 and cursor in blanks:
                        cursor += 1
                    if cursor > c1:
                        break
                    start = cursor
                    while cursor <= c1 and cursor not in blanks:
                        cursor += 1
                    partition(r0, r1, start, cursor - 1)
                return
        blank_rows = [
            r for r in range(r0, r1 + 1) if all(_is_blank(grid[r][c]) for c in range(c0, c1 + 1))
        ]
        if blank_rows:
            blanks = set(blank_rows)
            cursor = r0
            while cursor <= r1:
                while cursor <= r1 and cursor in blanks:
                    cursor += 1
                if cursor > r1:
                    break
                start = cursor
                while cursor <= r1 and cursor not in blanks:
                    cursor += 1
                partition(start, cursor - 1, c0, c1)
            return
        regions.append(BlockRegion(min_row=r0, max_row=r1, min_col=c0, max_col=c1))

    partition(0, row_count - 1, 0, col_count - 1)
    regions.sort(key=lambda region: (region.min_row, region.min_col))
    return regions


def _row_extent(
    grid: Sequence[Sequence[str]], row: int, c0: int, c1: int
) -> tuple[int, int] | None:
    cols = [c for c in range(c0, c1 + 1) if not _is_blank(grid[row][c])]
    if not cols:
        return None
    return cols[0], cols[-1]


def _extract_block(
    grid: Sequence[Sequence[str]],
    region: BlockRegion,
    *,
    path: str,
) -> TableBlock | InvalidBlock | None:
    rows = list(range(region.min_row, region.max_row + 1))
    extents: list[tuple[int, int]] = []
    for row in rows:
        extent = _row_extent(grid, row, region.min_col, region.max_col)
        if extent is not None:
            extents.append(extent)
    if not extents:
        return None
    max_span = max(last - first + 1 for first, last in extents)
    if max_span <= 1:
        header_pos = 0
    else:
        threshold = max(2, math.ceil(max_span * 0.9))
        header_pos = 0
        for pos in range(min(_HEADER_SCAN_ROWS, len(extents))):
            first, last = extents[pos]
            if last - first + 1 >= threshold:
                header_pos = pos
                break
    header_row_index = rows[header_pos]
    header_first, _header_last = extents[header_pos]
    start_col_index = header_first
    end_col_index = max(last for _first, last in extents[header_pos:])
    if end_col_index < start_col_index:
        end_col_index = start_col_index

    data_row_indices = [
        row
        for row in rows[header_pos + 1 :]
        if any(not _is_blank(grid[row][c]) for c in range(start_col_index, end_col_index + 1))
    ]
    header_values = [grid[header_row_index][c] for c in range(start_col_index, end_col_index + 1)]
    end_row_index = data_row_indices[-1] if data_row_indices else header_row_index
    try:
        columns = clean_columns(header_values, Path(path))
    except InputError as exc:
        return InvalidBlock(
            header_row=header_row_index + 1,
            start_col=start_col_index + 1,
            end_row=end_row_index + 1,
            end_col=end_col_index + 1,
            has_data=bool(data_row_indices),
            error=exc,
            columns=tuple(header_values),
            row_count=len(data_row_indices),
        )
    records = [
        [grid[row][c] for c in range(start_col_index, end_col_index + 1)]
        for row in data_row_indices
    ]
    if records:
        frame = pd.DataFrame(records, columns=columns, dtype=str)
    else:
        frame = pd.DataFrame({column: [] for column in columns}, dtype=str)
    return TableBlock(
        header_row=header_row_index + 1,
        start_col=start_col_index + 1,
        end_row=end_row_index + 1,
        end_col=end_col_index + 1,
        columns=tuple(columns),
        frame=frame.reset_index(drop=True),
    )


def extract_table_blocks(
    grid: Sequence[Sequence[Any]],
    *,
    path: str,
    split_columns: bool = True,
) -> tuple[list[TableBlock], list[InvalidBlock]]:
    """识别网格中的所有候选数据块；返回有效块与无法通过列名校验的块错误。"""
    normalized = normalize_grid(grid)
    if not normalized:
        return [], []
    blocks: list[TableBlock] = []
    errors: list[InvalidBlock] = []
    for region in detect_block_regions(normalized, split_columns=split_columns):
        if region.min_row == region.max_row and region.min_col == region.max_col:
            continue
        block = _extract_block(normalized, region, path=path)
        if isinstance(block, InvalidBlock):
            errors.append(block)
            continue
        if block is not None:
            blocks.append(block)
    blocks.sort(key=lambda block: (block.header_row, block.start_col))
    return blocks, errors


def effective_table_blocks(blocks: Sequence[TableBlock]) -> list[TableBlock]:
    """优先保留含数据行的块；整张表只有表头时退回全部块。"""
    with_data = [block for block in blocks if block.has_data]
    return with_data if with_data else list(blocks)


def select_table_block(
    blocks: Sequence[TableBlock],
    selector: BlockSelector,
    *,
    path: str,
    label: str = "工作表",
    errors: Sequence[InvalidBlock] = (),
) -> TableBlock:
    """按选择器从有效块中取出一个数据块。"""
    if selector.mode == "none":
        raise InputError("block=none 时不执行数据块选择", path=path)
    candidates = effective_table_blocks(blocks)
    if not candidates:
        if errors:
            raise errors[0].error
        raise InputError(
            f"{label}未识别到表格数据块（仅有空单元格、标题或说明行）",
            path=path,
        )
    if selector.mode == "auto":
        return candidates[0]
    if selector.mode == "index":
        assert selector.index is not None
        if selector.index > len(candidates):
            anchors = "、".join(block.anchor for block in candidates)
            raise InputError(
                f"数据块序号 {selector.index} 超出范围（共识别到 {len(candidates)} 个数据块：{anchors}）",
                path=path,
            )
        return candidates[selector.index - 1]
    assert selector.row is not None and selector.column is not None
    for block in candidates:
        if block.header_row == selector.row and block.start_col == selector.column:
            return block
    anchors = "、".join(block.anchor for block in candidates)
    raise InputError(
        f"未找到坐标 {selector.canonical} 的数据块（可用数据块：{anchors}）",
        path=path,
    )


def blocks_with_metadata(
    blocks: Sequence[TableBlock],
) -> list[tuple[int, int, TableBlock]]:
    """返回 ``(序号, 总数, 数据块)``，序号按从上到下、从左到右排列。"""
    effective = effective_table_blocks(blocks)
    total = len(effective)
    return [(index + 1, total, block) for index, block in enumerate(effective)]


__all__ = [
    "BlockMode",
    "BlockRegion",
    "BlockSelector",
    "InvalidBlock",
    "TableBlock",
    "blocks_with_metadata",
    "cell_text",
    "detect_block_regions",
    "effective_table_blocks",
    "extract_table_blocks",
    "normalize_grid",
    "parse_block_selector",
    "select_table_block",
]
