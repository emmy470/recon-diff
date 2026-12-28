"""分批读取 CSV / TSV、Parquet 文件与 .duckdb / .ddb 数据库中的表或视图。

安全边界：
- 打开数据库文件时使用 ``read_only=True``，并设置 ``enable_external_access=False``，
  阻断写文件、读取外部文件（含远程 URL）与扩展安装；
- 数据库输入只接受表名 / 视图名（table 或 schema.table），标识符按 DuckDB 规则转义，
  不执行用户提供的任意 SQL；
- Parquet 只接受本地文件路径，路径以参数形式传给 ``read_parquet(?)``，并关闭扩展自动安装。
"""

from __future__ import annotations

import codecs
import csv
import datetime as dt
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter

from recon_diff.errors import InputError

PARQUET_SUFFIXES: tuple[str, ...] = (".parquet",)
DUCKDB_SUFFIXES: tuple[str, ...] = (".duckdb", ".ddb")
DUCKDB_EXTRA_HINT = 'pip install "recon-diff[duckdb]"'
_SAFE_CONNECTION_CONFIG: dict[str, bool] = {
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
    "allow_community_extensions": False,
    "allow_unsigned_extensions": False,
}


def load_duckdb() -> Any:
    try:
        import duckdb
    except ImportError as exc:
        raise InputError(
            f"读取 Parquet / DuckDB 需要可选依赖 duckdb，请安装：{DUCKDB_EXTRA_HINT}"
        ) from exc
    return duckdb


def duckdb_available() -> bool:
    """仅探测 duckdb 是否可导入，不触发安装提示。"""
    try:
        import duckdb  # noqa: F401
    except ImportError:
        return False
    return True


def clean_columns(raw_columns: list[Any], path: Path) -> list[str]:
    """清洗列名并拒绝空列名、Unnamed 占位列名与重复列名。"""
    cleaned: list[str] = []
    for index, raw in enumerate(raw_columns):
        name = str(raw).lstrip("\ufeff").strip()
        if name == "" or name.lower().startswith("unnamed:"):
            raise InputError(f"第 {index + 1} 列的列名为空", path=str(path))
        cleaned.append(name)
    counts: dict[str, int] = {}
    for name in cleaned:
        counts[name] = counts.get(name, 0) + 1
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    if duplicates:
        raise InputError(f"列名重复: {', '.join(duplicates)}", path=str(path))
    return cleaned


def duckdb_value_to_string(value: Any) -> str:
    """把 DuckDB 返回的标量转换为对账使用的规范字符串。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        if not value.is_finite():
            return str(value)
        return format(value, "f")
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, (list, dict, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
    return str(value)


def _quote_identifier(name: str) -> str:
    return f'"{name.replace(chr(34), chr(34) * 2)}"'


def _available_tables_text(rows: list[tuple[Any, ...]]) -> str:
    names = [f"{schema}.{name}" for schema, name, _ in rows]
    if not names:
        return "（无）"
    shown = names[:30]
    suffix = f" 等 {len(names)} 个" if len(names) > len(shown) else ""
    return ", ".join(shown) + suffix


def _resolve_table(conn: Any, table: str, path: Path) -> tuple[str, str]:
    raw = table.strip()
    if not raw:
        raise InputError("table 不能为空", path=str(path))
    if "\x00" in raw:
        raise InputError("表名不能包含 NUL 字符", path=str(path))
    parts = raw.split(".")
    if len(parts) > 2:
        raise InputError(f"表名 '{raw}' 格式无效（应为 table 或 schema.table）", path=str(path))
    try:
        rows = conn.execute(
            "SELECT table_schema, table_name, table_type "
            "FROM information_schema.tables "
            "WHERE table_catalog = current_database() "
            "ORDER BY table_schema, table_name"
        ).fetchall()
    except Exception as exc:
        raise InputError(f"无法读取 DuckDB 元数据: {exc}", path=str(path)) from exc
    if not rows:
        raise InputError("DuckDB 文件中没有可读取的表或视图", path=str(path))

    candidates: list[tuple[str, str]] = []
    if len(parts) == 2:
        schema_part, name_part = parts
        candidates = [
            (str(schema), str(name))
            for schema, name, _ in rows
            if str(schema).casefold() == schema_part.casefold()
            and str(name).casefold() == name_part.casefold()
        ]
        if not candidates:
            candidates = [
                (str(schema), str(name))
                for schema, name, _ in rows
                if str(name).casefold() == raw.casefold()
            ]
    else:
        candidates = [
            (str(schema), str(name))
            for schema, name, _ in rows
            if str(name).casefold() == raw.casefold()
        ]

    if not candidates:
        raise InputError(
            f"表或视图 '{raw}' 不存在（可用: {_available_tables_text(rows)}）",
            path=str(path),
        )
    main_candidates = [pair for pair in candidates if pair[0].casefold() == "main"]
    if main_candidates:
        return main_candidates[0]
    if len(candidates) == 1:
        return candidates[0]
    available = ", ".join(f"{schema}.{name}" for schema, name in candidates)
    raise InputError(
        f"表或视图 '{raw}' 存在于多个 schema（{available}），请用 schema.table 指定",
        path=str(path),
    )


@dataclass
class DuckDBSource:
    """可由 DuckDB 只读读取的本地数据源（Parquet 或数据库表 / 视图）。"""

    path: Path
    columns: list[str]
    format: str
    table: str | None = None
    row_count: int | None = None

    def meta(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "encoding": None,
            "delimiter": None,
            "sheet": None,
            "sheets": [],
            "bom": False,
            "table": self.table,
            "rows": self.row_count,
            "columns": list(self.columns),
        }

    def iter_row_batches(self, batch_size: int = 50_000) -> Iterator[list[list[str]]]:
        """按批读取所有行，每个单元格已转换为字符串。"""
        if batch_size <= 0:
            raise ValueError("batch_size 必须大于 0")
        if self.format == "parquet":
            yield from self._iter_parquet(batch_size)
        else:
            yield from self._iter_duckdb_table(batch_size)

    def _iter_parquet(self, batch_size: int) -> Iterator[list[list[str]]]:
        duckdb = load_duckdb()
        conn: Any | None = None
        try:
            conn = duckdb.connect(config=dict(_SAFE_CONNECTION_CONFIG))
            cursor = conn.execute("SELECT * FROM read_parquet(?)", [str(self.path)])
            yield from self._batches_from_cursor(cursor, batch_size)
        except InputError:
            raise
        except Exception as exc:
            raise InputError(f"无法读取 Parquet 文件: {exc}", path=str(self.path)) from exc
        finally:
            if conn is not None:
                conn.close()

    def _iter_duckdb_table(self, batch_size: int) -> Iterator[list[list[str]]]:
        if self.table is None:
            raise InputError(
                "读取 .duckdb / .ddb 文件需要指定表或视图名"
                "（配置 left.table / right.table 或 --left-table / --right-table）",
                path=str(self.path),
            )
        duckdb = load_duckdb()
        conn: Any | None = None
        try:
            config = dict(_SAFE_CONNECTION_CONFIG)
            config["enable_external_access"] = False
            conn = duckdb.connect(str(self.path), read_only=True, config=config)
            schema, table_name = _resolve_table(conn, self.table, self.path)
            query = f"SELECT * FROM {_quote_identifier(schema)}.{_quote_identifier(table_name)}"
            cursor = conn.execute(query)
            yield from self._batches_from_cursor(cursor, batch_size)
        except InputError:
            raise
        except Exception as exc:
            raise InputError(f"无法读取 DuckDB 数据: {exc}", path=str(self.path)) from exc
        finally:
            if conn is not None:
                conn.close()

    def _batches_from_cursor(self, cursor: Any, batch_size: int) -> Iterator[list[list[str]]]:
        try:
            while True:
                rows = cursor.fetchmany(batch_size)
                if not rows:
                    break
                yield [[duckdb_value_to_string(value) for value in row] for row in rows]
        except InputError:
            raise
        except Exception as exc:
            raise InputError(f"读取数据失败: {exc}", path=str(self.path)) from exc
        finally:
            cursor.close()


def open_duckdb_source(path: Path, *, table: str | None = None) -> DuckDBSource:
    """打开 Parquet 或 DuckDB 数据源并读取列元信息（不加载全部数据）。"""
    suffix = path.suffix.lower()
    if suffix in PARQUET_SUFFIXES:
        if table is not None:
            raise InputError("table 仅适用于 .duckdb / .ddb 文件", path=str(path))
        source = DuckDBSource(path=path, columns=[], format="parquet")
    elif suffix in DUCKDB_SUFFIXES:
        if table is None:
            raise InputError(
                "读取 .duckdb / .ddb 文件需要指定表或视图名"
                "（配置 left.table / right.table 或 --left-table / --right-table）",
                path=str(path),
            )
        cleaned_table = table.strip()
        if not cleaned_table:
            raise InputError("table 不能为空", path=str(path))
        source = DuckDBSource(path=path, columns=[], format="duckdb", table=cleaned_table)
    else:
        raise InputError(
            f"不支持的 DuckDB 数据源类型 '{suffix or '(无扩展名)'}'",
            path=str(path),
        )
    source.columns = _probe_columns(source)
    return source


def _probe_columns(source: DuckDBSource) -> list[str]:
    duckdb = load_duckdb()
    conn: Any | None = None
    try:
        if source.format == "parquet":
            conn = duckdb.connect(config=dict(_SAFE_CONNECTION_CONFIG))
            cursor = conn.execute("SELECT * FROM read_parquet(?) LIMIT 0", [str(source.path)])
        else:
            if source.table is None:
                raise InputError(
                    "读取 .duckdb / .ddb 文件需要指定表或视图名", path=str(source.path)
                )
            config = dict(_SAFE_CONNECTION_CONFIG)
            config["enable_external_access"] = False
            conn = duckdb.connect(str(source.path), read_only=True, config=config)
            schema, table_name = _resolve_table(conn, source.table, source.path)
            source.table = f"{schema}.{table_name}"
            query = (
                f"SELECT * FROM {_quote_identifier(schema)}.{_quote_identifier(table_name)} LIMIT 0"
            )
            cursor = conn.execute(query)
        raw_columns = [str(description[0]) for description in (cursor.description or [])]
        cursor.close()
        if not raw_columns:
            raise InputError("数据源没有可读取的列", path=str(source.path))
        return clean_columns(raw_columns, source.path)
    except InputError:
        raise
    except Exception as exc:
        kind = "Parquet" if source.format == "parquet" else "DuckDB"
        raise InputError(f"无法读取 {kind} 数据: {exc}", path=str(source.path)) from exc
    finally:
        if conn is not None:
            conn.close()


_DELIMITER_CANDIDATES: tuple[str, ...] = (",", "\t", ";", "|")


def _sniff_delimiter(text_sample: str, default: str) -> str:
    """只统计引号外的分隔符，双引号转义产生的空片段不影响计数。"""
    unquoted = "".join(text_sample.split('"')[::2])
    lines = [line for line in unquoted.splitlines() if line.strip()][:50]
    counts = {
        candidate: max((line.count(candidate) for line in lines), default=0)
        for candidate in _DELIMITER_CANDIDATES
    }
    best = max(_DELIMITER_CANDIDATES, key=lambda candidate: counts[candidate])
    return best if counts[best] > counts[default] else default


def _file_decodes(path: Path, encoding: str) -> bool:
    try:
        decoder = codecs.getincrementaldecoder(encoding)()
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    except OSError as exc:
        raise InputError(f"无法读取文件: {exc}", path=str(path)) from exc
    return True


def _detect_stream_encoding(path: Path, explicit: str | None) -> tuple[str, bool]:
    try:
        with path.open("rb") as handle:
            head = handle.read(4)
    except OSError as exc:
        raise InputError(f"无法读取文件: {exc}", path=str(path)) from exc
    if explicit is not None:
        bom = explicit.lower().replace("_", "-") == "utf-8-sig" or head.startswith(codecs.BOM_UTF8)
        return explicit, bom
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", True
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16", True
    if _file_decodes(path, "utf-8"):
        return "utf-8", False
    if _file_decodes(path, "gb18030"):
        return "gb18030", False
    raise InputError(
        "无法识别文件编码（支持 UTF-8 / UTF-8-SIG / UTF-16 / GBK/GB18030），"
        "请在配置中显式指定 encoding",
        path=str(path),
    )


@dataclass
class CSVStreamSource:
    """可逐块读取的 CSV / TSV 数据源。"""

    path: Path
    columns: list[str]
    format: str
    encoding: str
    delimiter: str
    bom: bool = False
    table: str | None = None
    row_count: int | None = None
    header_row: int = 1
    raw_width: int | None = None
    column_offset: int = 0
    detect_block: bool = True
    end_row: int | None = None

    def meta(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "encoding": self.encoding,
            "delimiter": self.delimiter,
            "sheet": None,
            "sheets": [],
            "bom": self.bom,
            "table": None,
            "rows": self.row_count,
            "columns": list(self.columns),
        }

    def iter_row_batches(self, batch_size: int = 50_000) -> Iterator[list[list[str]]]:
        if batch_size <= 0:
            raise ValueError("batch_size 必须大于 0")
        width = self.raw_width or len(self.columns)
        stop = self.column_offset + len(self.columns)
        edges = (*range(self.column_offset), *range(stop, width))
        batch: list[list[str]] = []
        end_row = self.header_row
        row_count = 0
        for record, line, row in _csv_records(self.path, self.encoding, self.delimiter):
            if record <= self.header_row:
                continue
            _check_csv_width(row, width, line, self.path)
            for index in edges:
                if row[index].strip():
                    raise InputError(
                        f"第 {index + 1} 列的列名为空（第 {line} 行含数据）", path=str(self.path)
                    )
            batch.append(row[self.column_offset : stop] if edges else row)
            end_row = record
            row_count += 1
            if len(batch) == batch_size:
                yield batch
                batch = []
        if batch:
            yield batch
        self.end_row = end_row
        self.row_count = row_count


def _csv_records(path: Path, encoding: str, delimiter: str) -> Iterator[tuple[int, int, list[str]]]:
    """数据块按逻辑记录计行，字段数错误按原文件物理行定位。"""
    try:
        codec = "utf-8-sig" if codecs.lookup(encoding).name == "utf-8" else encoding
        with path.open(encoding=codec, newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            for record, row in enumerate(reader, start=1):
                if not row or (len(row) == 1 and not row[0].strip()):
                    continue
                yield record, reader.line_num, row
    except (UnicodeError, LookupError) as exc:
        raise InputError(f"按编码 {encoding} 解码失败: {exc}", path=str(path)) from exc
    except csv.Error as exc:
        raise InputError(f"CSV 解析失败: {exc}", path=str(path)) from exc
    except OSError as exc:
        raise InputError(f"无法读取文件: {exc}", path=str(path)) from exc


def _check_csv_width(row: list[str], width: int, line: int, path: Path) -> None:
    if len(row) != width:
        raise InputError(
            f"第 {line} 行有 {len(row)} 个字段，与表头 {width} 列不一致", path=str(path)
        )


def _csv_header(
    path: Path, encoding: str, delimiter: str, *, detect_block: bool
) -> tuple[int, list[str]]:
    records = _csv_records(path, encoding, delimiter)
    first = next(records, None)
    if first is None:
        raise InputError("文件为空（没有表头）", path=str(path))
    header_row, _, header = first
    if not detect_block:
        for _, line, row in records:
            _check_csv_width(row, len(header), line, path)
        return header_row, header

    occupied = sum(bool(cell.strip()) for cell in header)
    if occupied >= 2:
        return header_row, header
    for record, _, row in records:
        filled = sum(bool(cell.strip()) for cell in row)
        if filled >= 2:
            return record, row
        if not occupied and filled:
            header_row, header, occupied = record, row, filled
    return header_row, header


def open_csv_source(
    path: Path, *, encoding: str | None, delimiter: str | None, detect_block: bool
) -> CSVStreamSource:
    enc, bom = _detect_stream_encoding(path, encoding)
    default = "\t" if path.suffix.lower() == ".tsv" else ","
    if delimiter is None:
        try:
            with path.open(encoding=enc, newline="") as handle:
                delimiter = _sniff_delimiter(handle.read(65536), default)
        except (UnicodeError, LookupError) as exc:
            raise InputError(f"按编码 {enc} 解码失败: {exc}", path=str(path)) from exc
        except OSError as exc:
            raise InputError(f"无法读取文件: {exc}", path=str(path)) from exc
    if len(delimiter) != 1:
        raise InputError(f"delimiter 必须是单个字符，收到: {delimiter!r}", path=str(path))
    header_row, header = _csv_header(path, enc, delimiter, detect_block=detect_block)
    occupied = [index for index, cell in enumerate(header) if cell.strip()]
    start, stop = (occupied[0], occupied[-1] + 1) if detect_block and occupied else (0, len(header))
    try:
        columns = clean_columns(header[start:stop], path)
    except InputError as exc:
        anchor = f"{get_column_letter(start + 1)}{header_row}"
        raise InputError(f"表头 {anchor}：{exc.message}", path=str(path)) from exc
    return CSVStreamSource(
        path=path,
        columns=columns,
        format="tsv" if path.suffix.lower() == ".tsv" else "csv",
        encoding=enc,
        delimiter=delimiter,
        bom=bom,
        header_row=header_row,
        raw_width=len(header),
        column_offset=start,
        detect_block=detect_block,
    )


def open_stream_source(
    path: str | Path,
    *,
    table: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    block: str = "auto",
) -> DuckDBSource | CSVStreamSource:
    """打开流式数据源并读取列元信息（不把全表加载到内存）。"""
    file_path = Path(path)
    if not file_path.exists():
        raise InputError("文件不存在", path=str(file_path))
    if file_path.is_dir():
        raise InputError("路径是目录，不是文件", path=str(file_path))
    suffix = file_path.suffix.lower()
    if table is not None and suffix not in DUCKDB_SUFFIXES:
        raise InputError("table 仅适用于 .duckdb / .ddb 文件", path=str(file_path))
    if block not in ("auto", "none"):
        raise InputError("流式读取仅支持 block=auto 或 none", path=str(file_path))
    if suffix in (".csv", ".tsv"):
        return open_csv_source(
            file_path, encoding=encoding, delimiter=delimiter, detect_block=block == "auto"
        )
    if suffix in PARQUET_SUFFIXES or suffix in DUCKDB_SUFFIXES:
        return open_duckdb_source(file_path, table=table)
    raise InputError(
        f"流式读取不支持文件类型 '{suffix or '(无扩展名)'}'"
        "（支持 .csv / .tsv / .parquet / .duckdb / .ddb；.xlsx 请使用内存引擎）",
        path=str(file_path),
    )


__all__ = [
    "CSVStreamSource",
    "DUCKDB_EXTRA_HINT",
    "DUCKDB_SUFFIXES",
    "PARQUET_SUFFIXES",
    "DuckDBSource",
    "clean_columns",
    "duckdb_available",
    "duckdb_value_to_string",
    "load_duckdb",
    "open_csv_source",
    "open_duckdb_source",
    "open_stream_source",
]
