"""DuckDB 只读数据源：Parquet 文件与 .duckdb / .ddb 数据库中的表或视图。

安全边界：
- 打开数据库文件时使用 ``read_only=True``，并设置 ``enable_external_access=False``，
  阻断写文件、读取外部文件（含远程 URL）与扩展安装；
- 数据库输入只接受表名 / 视图名（table 或 schema.table），标识符按 DuckDB 规则转义，
  不执行用户提供的任意 SQL；
- Parquet 只接受本地文件路径，路径以参数形式传给 ``read_parquet(?)``，并关闭扩展自动安装。
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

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


def _load_duckdb() -> Any:
    try:
        import duckdb
    except ImportError as exc:
        raise InputError(
            f"读取 Parquet / DuckDB 需要可选依赖 duckdb，请安装：{DUCKDB_EXTRA_HINT}"
        ) from exc
    return duckdb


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
        duckdb = _load_duckdb()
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
        duckdb = _load_duckdb()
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
    duckdb = _load_duckdb()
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


__all__ = [
    "DUCKDB_EXTRA_HINT",
    "DUCKDB_SUFFIXES",
    "PARQUET_SUFFIXES",
    "DuckDBSource",
    "clean_columns",
    "duckdb_value_to_string",
    "open_duckdb_source",
]
