"""CSV / TSV / XLSX / Parquet / DuckDB 读取器：统一返回「全字符串」DataFrame 与读取元信息。

- 所有单元格按字符串读入（数值 / 日期解析交给 compare / align 层）；
- CSV / TSV 自动探测编码：UTF-8 BOM → UTF-16 BOM → UTF-8 → GB18030（兼容 GBK / GB2312）；
- 列名去首尾空白、去 BOM；空列名或重复列名直接报错（带文件路径）；
- Excel 通过 openpyxl 读取指定 sheet（默认第一个），空文件 / 空 sheet 给出明确中文错误。
- Parquet 与 .duckdb / .ddb 通过可选的 DuckDB 依赖只读读取；数据库输入只接受表 / 视图名。
"""

from __future__ import annotations

import codecs
import csv
import io as stdlib_io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from recon_diff.errors import InputError
from recon_diff.io.blocks import (
    BlockSelector,
    InvalidBlock,
    TableBlock,
    blocks_with_metadata,
    cell_text,
    effective_table_blocks,
    extract_table_blocks,
    parse_block_selector,
    select_table_block,
)
from recon_diff.io.sources import (
    DUCKDB_SUFFIXES,
    PARQUET_SUFFIXES,
    open_duckdb_source,
)
from recon_diff.io.sources import clean_columns as _clean_columns

SUPPORTED_SUFFIXES: tuple[str, ...] = (
    ".csv",
    ".tsv",
    ".xlsx",
    *PARQUET_SUFFIXES,
    *DUCKDB_SUFFIXES,
)
_DELIMITER_CANDIDATES: tuple[str, ...] = (",", "\t", ";", "|")


@dataclass
class LoadedTable:
    """读取结果：字符串 DataFrame 与元信息。"""

    frame: pd.DataFrame
    columns: list[str]
    path: str
    format: str
    encoding: str | None = None
    delimiter: str | None = None
    sheet: str | None = None
    sheets: list[str] = field(default_factory=list)
    bom: bool = False
    table: str | None = None
    total_rows: int | None = None
    block_index: int | None = None
    block_count: int | None = None
    block_start_row: int | None = None
    block_start_col: int | None = None
    block_end_row: int | None = None
    block_end_col: int | None = None

    @property
    def row_count(self) -> int:
        if self.total_rows is not None:
            return int(self.total_rows)
        return int(len(self.frame))

    @property
    def block_anchor(self) -> str | None:
        if self.block_start_row is None or self.block_start_col is None:
            return None
        return f"{get_column_letter(self.block_start_col)}{self.block_start_row}"

    def meta(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "encoding": self.encoding,
            "delimiter": self.delimiter,
            "sheet": self.sheet,
            "sheets": self.sheets,
            "bom": self.bom,
            "table": self.table,
            "rows": self.row_count,
            "columns": self.columns,
            "block": (
                None
                if self.block_start_row is None or self.block_start_col is None
                else {
                    "index": self.block_index,
                    "count": self.block_count,
                    "anchor": self.block_anchor,
                    "start_row": self.block_start_row,
                    "start_column": self.block_start_col,
                    "end_row": self.block_end_row,
                    "end_column": self.block_end_col,
                }
            ),
        }


@dataclass
class BlockReadResult:
    """按数据块读取的结果：有效块与无法解析表头的含数据区域。"""

    tables: list[LoadedTable]
    invalid_blocks: list[InvalidBlock] = field(default_factory=list)
    sheet: str | None = None


def detect_encoding(raw: bytes) -> tuple[str, bool]:
    """探测字节串编码，返回 ``(encoding, has_bom)``。

    顺序：UTF-8 BOM → UTF-16 BOM → 严格 UTF-8 → GB18030（GBK / GB2312 超集）。
    """
    if raw.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", True
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16", True
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        return "utf-8", False
    try:
        raw.decode("gb18030")
    except UnicodeDecodeError as exc:
        raise ValueError(
            "无法识别文件编码（支持 UTF-8 / UTF-8-SIG / UTF-16 / GBK/GB18030），"
            "请在配置中显式指定 encoding"
        ) from exc
    return "gb18030", False


def _sniff_delimiter(text_sample: str, default: str) -> str:
    lines = [line for line in text_sample.splitlines() if line.strip()][:50]
    if not lines:
        return default
    counts = {
        cand: max((line.count(cand) for line in lines), default=0) for cand in _DELIMITER_CANDIDATES
    }
    best = max(_DELIMITER_CANDIDATES, key=lambda cand: counts[cand])
    if counts[best] == 0 or default == best or counts[default] == counts[best]:
        return default
    return best


def _validate_csv_structure(text: str, sep: str, path: Path) -> list[str]:
    """逐条校验记录字段数并返回清洗后的表头。

    pandas 的 C 解析器在数据行字段多于表头时会静默错位、少于表头时补空值；
    对账工具不能接受这种静默改数，因此先用 csv 模块严格校验每条记录的字段数。
    """
    reader = csv.reader(stdlib_io.StringIO(text), delimiter=sep)
    header: list[str] | None = None
    try:
        for row in reader:
            if not row or (len(row) == 1 and row[0].strip() == ""):
                continue
            if header is None:
                header = row
                continue
            if len(row) != len(header):
                raise InputError(
                    f"第 {reader.line_num} 行有 {len(row)} 个字段，与表头 {len(header)} 列不一致",
                    path=str(path),
                )
    except csv.Error as exc:
        raise InputError(f"CSV 解析失败: {exc}", path=str(path)) from exc
    if header is None:
        raise InputError("文件为空（没有表头）", path=str(path))
    return _clean_columns(header, path)


def _decode_csv(path: Path, *, encoding: str | None) -> tuple[str, str, bool]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputError(f"无法读取文件: {exc}", path=str(path)) from exc
    if not raw.strip():
        raise InputError("文件为空", path=str(path))

    bom = False
    if encoding is not None:
        enc = encoding
        if enc.lower().replace("_", "-") == "utf-8-sig" or raw.startswith(codecs.BOM_UTF8):
            bom = True
    else:
        try:
            enc, bom = detect_encoding(raw)
        except ValueError as exc:
            raise InputError(str(exc), path=str(path)) from exc
    try:
        text = raw.decode(enc)
    except (UnicodeDecodeError, LookupError) as exc:
        raise InputError(f"按编码 {enc} 解码失败: {exc}", path=str(path)) from exc
    return text, enc, bom


def _read_csv_legacy(path: Path, *, text: str, sep: str, encoding: str, bom: bool) -> LoadedTable:
    columns = _validate_csv_structure(text, sep, path)
    try:
        frame = pd.read_csv(
            stdlib_io.StringIO(text),
            sep=sep,
            dtype=str,
            keep_default_na=False,
            na_filter=False,
            skip_blank_lines=True,
        )
    except pd.errors.EmptyDataError as exc:
        raise InputError("文件为空（没有表头）", path=str(path)) from exc
    except pd.errors.ParserError as exc:
        raise InputError(f"CSV 解析失败: {exc}", path=str(path)) from exc
    frame = frame.fillna("")
    frame.columns = columns
    return LoadedTable(
        frame=frame.reset_index(drop=True),
        columns=[str(col) for col in frame.columns],
        path=str(path),
        format="tsv" if path.suffix.lower() == ".tsv" else "csv",
        encoding=encoding,
        delimiter=sep,
        bom=bom,
    )


def _nonblank_record(row: list[str]) -> bool:
    return bool(row) and not (len(row) == 1 and row[0].strip() == "")


def _all_after_same_width(records: list[tuple[int, list[str]]], start_index: int) -> bool:
    header_len = len(records[start_index][1])
    for index in range(start_index + 1, len(records)):
        row = records[index][1]
        if not _nonblank_record(row):
            continue
        if len(row) != header_len:
            return False
    return True


def _choose_csv_header(records: list[tuple[int, list[str]]], path: Path) -> int:
    nonblank = [index for index, (_, row) in enumerate(records) if _nonblank_record(row)]
    if not nonblank:
        raise InputError("文件为空（没有表头）", path=str(path))
    first = nonblank[0]
    if _all_after_same_width(records, first):
        return first

    cursor = first
    while cursor < len(records):
        row = records[cursor][1]
        if not _nonblank_record(row) or sum(1 for cell in row if cell.strip()) <= 1:
            cursor += 1
            continue
        break
    if cursor > first and cursor < len(records) and len(records[cursor][1]) >= 2:
        header_len = len(records[cursor][1])
        for index in range(cursor + 1, len(records)):
            line_num, row = records[index]
            if not _nonblank_record(row):
                continue
            if len(row) != header_len:
                raise InputError(
                    f"第 {line_num} 行有 {len(row)} 个字段，与表头 {header_len} 列不一致",
                    path=str(path),
                )
        return cursor

    header = records[first][1]
    header_len = len(header)
    for index in range(first + 1, len(records)):
        line_num, row = records[index]
        if not _nonblank_record(row):
            continue
        if len(row) != header_len:
            raise InputError(
                f"第 {line_num} 行有 {len(row)} 个字段，与表头 {header_len} 列不一致",
                path=str(path),
            )
    return first


def _read_csv_table(
    path: Path,
    *,
    encoding: str | None,
    delimiter: str | None,
    block_selector: BlockSelector,
) -> LoadedTable:
    text, enc, bom = _decode_csv(path, encoding=encoding)

    default_delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    sep = delimiter or _sniff_delimiter(text[:65536], default_delimiter)
    if len(sep) != 1:
        raise InputError(f"delimiter 必须是单个字符，收到: {sep!r}", path=str(path))

    if block_selector.mode == "none":
        return _read_csv_legacy(path, text=text, sep=sep, encoding=enc, bom=bom)

    try:
        reader = csv.reader(stdlib_io.StringIO(text), delimiter=sep)
        records: list[tuple[int, list[str]]] = []
        for row in reader:
            records.append((reader.line_num, row))
    except csv.Error as exc:
        raise InputError(f"CSV 解析失败: {exc}", path=str(path)) from exc

    header_index = _choose_csv_header(records, path)
    header = records[header_index][1]
    width = len(header)
    data_records = [
        (index, line_num, row)
        for index, (line_num, row) in enumerate(records)
        if index > header_index and _nonblank_record(row)
    ]
    for _index, line_num, row in data_records:
        if len(row) != width:
            raise InputError(
                f"第 {line_num} 行有 {len(row)} 个字段，与表头 {width} 列不一致",
                path=str(path),
            )

    all_rows = [header] + [row for _index, _line_num, row in data_records]
    occupied_cols = [
        column for column in range(width) if any(row[column].strip() for row in all_rows)
    ]
    if occupied_cols:
        first_col, last_col = occupied_cols[0], occupied_cols[-1]
    else:
        first_col, last_col = 0, width - 1
    anchor = f"{get_column_letter(first_col + 1)}{header_index + 1}"
    if block_selector.mode == "index" and block_selector.index != 1:
        raise InputError(
            f"CSV / TSV 仅识别到 1 个数据块（{anchor}），序号 {block_selector.index} 超出范围",
            path=str(path),
        )
    if block_selector.mode == "cell":
        assert block_selector.row is not None and block_selector.column is not None
        if (block_selector.row, block_selector.column) != (
            header_index + 1,
            first_col + 1,
        ):
            raise InputError(
                f"未找到坐标 {block_selector.canonical} 的数据块（可用数据块：{anchor}）",
                path=str(path),
            )
    columns = _clean_columns(header[first_col : last_col + 1], path)
    row_values = [
        [row[column] for column in range(first_col, last_col + 1)]
        for _index, _line_num, row in data_records
    ]
    if row_values:
        frame = pd.DataFrame(row_values, columns=columns, dtype=str)
    else:
        frame = pd.DataFrame({column: [] for column in columns}, dtype=str)
    end_row = data_records[-1][0] + 1 if data_records else header_index + 1
    return LoadedTable(
        frame=frame.reset_index(drop=True),
        columns=[str(col) for col in columns],
        path=str(path),
        format="tsv" if path.suffix.lower() == ".tsv" else "csv",
        encoding=enc,
        delimiter=sep,
        bom=bom,
        block_index=1,
        block_count=1,
        block_start_row=header_index + 1,
        block_start_col=first_col + 1,
        block_end_row=end_row,
        block_end_col=last_col + 1,
    )


def _resolve_sheet(
    excel: pd.ExcelFile, sheet: str | int | None, path: Path
) -> tuple[str, list[str]]:
    sheet_names = [str(name) for name in excel.sheet_names]
    if not sheet_names:
        raise InputError("Excel 文件没有任何工作表", path=str(path))
    if sheet is None:
        return sheet_names[0], sheet_names
    if isinstance(sheet, int):
        if sheet < 0 or sheet >= len(sheet_names):
            raise InputError(
                f"工作表索引 {sheet} 超出范围（共 {len(sheet_names)} 个: {', '.join(sheet_names)}）",
                path=str(path),
            )
        return sheet_names[sheet], sheet_names
    if sheet not in sheet_names:
        raise InputError(
            f"工作表 '{sheet}' 不存在（可用: {', '.join(sheet_names)}）", path=str(path)
        )
    return sheet, sheet_names


def _read_excel_grid(
    path: Path, *, sheet: str | int | None
) -> tuple[str, list[str], list[list[str]]]:
    try:
        excel = pd.ExcelFile(path, engine="openpyxl")
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, InvalidFileException) as exc:
        raise InputError(f"无法读取 Excel 文件: {exc}", path=str(path)) from exc
    try:
        sheet_name, sheet_names = _resolve_sheet(excel, sheet, path)
        try:
            raw_frame = pd.read_excel(
                excel,
                sheet_name=sheet_name,
                header=None,
                dtype=str,
                keep_default_na=False,
                na_filter=False,
            )
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            raise InputError(f"读取工作表 '{sheet_name}' 失败: {exc}", path=str(path)) from exc
    finally:
        excel.close()

    if raw_frame.empty:
        raise InputError(f"工作表 '{sheet_name}' 为空", path=str(path))
    grid = [
        [cell_text(value) for value in row] for row in raw_frame.itertuples(index=False, name=None)
    ]
    return sheet_name, sheet_names, grid


def _loaded_from_block(
    path: Path,
    *,
    block: TableBlock,
    sheet_name: str | None,
    sheet_names: list[str],
    index: int | None,
    count: int | None,
    format: str = "xlsx",
) -> LoadedTable:
    return LoadedTable(
        frame=block.frame.copy(deep=True).reset_index(drop=True),
        columns=list(block.columns),
        path=str(path),
        format=format,
        sheet=sheet_name,
        sheets=sheet_names,
        block_index=index,
        block_count=count,
        block_start_row=block.header_row,
        block_start_col=block.start_col,
        block_end_row=block.end_row,
        block_end_col=block.end_col,
    )


def _legacy_excel_table(
    path: Path, *, sheet_name: str, sheet_names: list[str], grid: list[list[str]]
) -> LoadedTable:
    header = list(grid[0])
    columns = _clean_columns(header, path)
    rows = grid[1:]
    if rows:
        frame = pd.DataFrame(rows, columns=columns, dtype=str)
    else:
        frame = pd.DataFrame({column: [] for column in columns}, dtype=str)
    return LoadedTable(
        frame=frame.reset_index(drop=True),
        columns=columns,
        path=str(path),
        format="xlsx",
        sheet=sheet_name,
        sheets=sheet_names,
    )


def _select_effective_block(
    blocks: list[TableBlock],
    errors: list[InvalidBlock],
    selector: BlockSelector,
    *,
    path: Path,
    label: str,
) -> tuple[TableBlock, int, int]:
    chosen = select_table_block(
        blocks,
        selector,
        path=str(path),
        label=label,
        errors=errors,
    )
    effective = effective_table_blocks(blocks)
    for index, block in enumerate(effective, start=1):
        if block is chosen:
            return block, index, len(effective)
    raise InputError("数据块选择失败", path=str(path))


def _read_excel_table(
    path: Path, *, sheet: str | int | None, block_selector: BlockSelector
) -> LoadedTable:
    sheet_name, sheet_names, grid = _read_excel_grid(path, sheet=sheet)
    if block_selector.mode == "none":
        return _legacy_excel_table(path, sheet_name=sheet_name, sheet_names=sheet_names, grid=grid)
    blocks, errors = extract_table_blocks(grid, path=str(path))
    chosen, index, count = _select_effective_block(
        blocks,
        errors,
        block_selector,
        path=path,
        label=f"工作表 '{sheet_name}'",
    )
    return _loaded_from_block(
        path,
        block=chosen,
        sheet_name=sheet_name,
        sheet_names=sheet_names,
        index=index,
        count=count,
    )


def _read_excel_blocks_with_errors(path: Path, *, sheet: str | int | None) -> BlockReadResult:
    sheet_name, sheet_names, grid = _read_excel_grid(path, sheet=sheet)
    blocks, invalid_blocks = extract_table_blocks(grid, path=str(path))
    entries = blocks_with_metadata(blocks)
    if not entries and not invalid_blocks:
        raise InputError(
            f"工作表 '{sheet_name}' 未识别到表格数据块（仅有空单元格、标题或说明行）",
            path=str(path),
        )
    tables: list[LoadedTable] = []
    for index, count, block in entries:
        tables.append(
            _loaded_from_block(
                path,
                block=block,
                sheet_name=sheet_name,
                sheet_names=sheet_names,
                index=index,
                count=count,
            )
        )
    return BlockReadResult(tables=tables, invalid_blocks=invalid_blocks, sheet=sheet_name)


def _read_duckdb_table(path: Path, *, table: str | None) -> LoadedTable:
    source = open_duckdb_source(path, table=table)
    rows: list[list[str]] = []
    for batch in source.iter_row_batches():
        rows.extend(batch)
    frame = pd.DataFrame(rows, columns=source.columns, dtype=str)
    if rows:
        frame = frame.fillna("")
    return LoadedTable(
        frame=frame.reset_index(drop=True),
        columns=list(source.columns),
        path=str(path),
        format=source.format,
        table=source.table,
    )


def _validate_source_path(path: str | Path, table: str | None) -> tuple[Path, str]:
    file_path = Path(path)
    if not file_path.exists():
        raise InputError("文件不存在", path=str(file_path))
    if file_path.is_dir():
        raise InputError("路径是目录，不是文件", path=str(file_path))
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise InputError(
            f"不支持的文件类型 '{suffix or '(无扩展名)'}'"
            "（支持 .csv / .tsv / .xlsx / .parquet / .duckdb / .ddb）",
            path=str(file_path),
        )
    if table is not None and suffix not in DUCKDB_SUFFIXES:
        raise InputError("table 仅适用于 .duckdb / .ddb 文件", path=str(file_path))
    return file_path, suffix


def read_table(
    path: str | Path,
    *,
    sheet: str | int | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    table: str | None = None,
    block: str | int | None = None,
) -> LoadedTable:
    """读取 CSV / TSV / XLSX / Parquet / DuckDB 为字符串 DataFrame。

    ``block`` 控制非 A1 起始表格的读取：默认 ``auto`` 自动识别首个数据块；
    ``none`` 关闭识别并沿用首行表头 / A1 起始；也可传 1 起始块序号或 ``C3`` 坐标。
    """
    file_path, suffix = _validate_source_path(path, table)
    try:
        selector = parse_block_selector(block)
    except ValueError as exc:
        raise InputError(str(exc), path=str(file_path)) from exc
    if suffix == ".xlsx":
        return _read_excel_table(file_path, sheet=sheet, block_selector=selector)
    if suffix in PARQUET_SUFFIXES or suffix in DUCKDB_SUFFIXES:
        if selector.mode not in ("auto", "none"):
            raise InputError(
                "block 数据块选择仅适用于 .csv / .tsv / .xlsx 文件",
                path=str(file_path),
            )
        return _read_duckdb_table(file_path, table=table)
    return _read_csv_table(
        file_path,
        encoding=encoding,
        delimiter=delimiter,
        block_selector=selector,
    )


def read_table_blocks_with_errors(
    path: str | Path,
    *,
    sheet: str | int | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    table: str | None = None,
) -> BlockReadResult:
    """读取全部有效数据块，并保留含数据但表头无效区域的诊断信息。"""
    file_path, suffix = _validate_source_path(path, table)
    if suffix == ".xlsx":
        return _read_excel_blocks_with_errors(file_path, sheet=sheet)
    if suffix in PARQUET_SUFFIXES or suffix in DUCKDB_SUFFIXES:
        return BlockReadResult(tables=[_read_duckdb_table(file_path, table=table)])
    return BlockReadResult(
        tables=[
            _read_csv_table(
                file_path,
                encoding=encoding,
                delimiter=delimiter,
                block_selector=BlockSelector(mode="auto", raw="auto"),
            )
        ]
    )


def read_table_blocks(
    path: str | Path,
    *,
    sheet: str | int | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    table: str | None = None,
) -> list[LoadedTable]:
    """读取文件中的全部有效数据块（按从上到下、从左到右排序）。"""
    result = read_table_blocks_with_errors(
        path,
        sheet=sheet,
        encoding=encoding,
        delimiter=delimiter,
        table=table,
    )
    if not result.tables and result.invalid_blocks:
        raise result.invalid_blocks[0].error
    return result.tables
