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
from openpyxl.utils.exceptions import InvalidFileException

from recon_diff.errors import InputError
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

    @property
    def row_count(self) -> int:
        if self.total_rows is not None:
            return int(self.total_rows)
        return int(len(self.frame))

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
        }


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
    lines = [line for line in text_sample.splitlines() if line.strip()]
    if not lines:
        return default
    header = lines[0]
    counts = {cand: header.count(cand) for cand in _DELIMITER_CANDIDATES}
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


def _read_csv_table(path: Path, *, encoding: str | None, delimiter: str | None) -> LoadedTable:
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

    default_delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    sep = delimiter or _sniff_delimiter(text[:65536], default_delimiter)
    if len(sep) != 1:
        raise InputError(f"delimiter 必须是单个字符，收到: {sep!r}", path=str(path))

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
        encoding=enc,
        delimiter=sep,
        bom=bom,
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


def _read_excel_table(path: Path, *, sheet: str | int | None) -> LoadedTable:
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
    header = [cell for cell in raw_frame.iloc[0].tolist()]
    columns = _clean_columns(header, path)
    frame = raw_frame.iloc[1:].copy()
    frame.columns = columns
    frame = frame.fillna("").reset_index(drop=True)
    return LoadedTable(
        frame=frame,
        columns=columns,
        path=str(path),
        format="xlsx",
        sheet=sheet_name,
        sheets=sheet_names,
    )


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


def read_table(
    path: str | Path,
    *,
    sheet: str | int | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    table: str | None = None,
) -> LoadedTable:
    """读取 CSV / TSV / XLSX / Parquet / DuckDB 为字符串 DataFrame。"""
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
    if suffix == ".xlsx":
        return _read_excel_table(file_path, sheet=sheet)
    if suffix in PARQUET_SUFFIXES or suffix in DUCKDB_SUFFIXES:
        return _read_duckdb_table(file_path, table=table)
    return _read_csv_table(file_path, encoding=encoding, delimiter=delimiter)
