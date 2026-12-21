from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from typer.testing import CliRunner

from recon_diff.cli import app
from recon_diff.config import ReconConfig, resolve_compare_options
from recon_diff.errors import ConfigError, InputError
from recon_diff.io.readers import read_table
from recon_diff.io.sources import duckdb_value_to_string

runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}


def _invoke(args: list[str]) -> Any:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _write_parquet(path: Path, query: str) -> Path:
    conn = duckdb.connect()
    try:
        conn.execute(f"COPY ({query}) TO ? (FORMAT PARQUET)", [str(path)])
    finally:
        conn.close()
    return path


def _write_duckdb(path: Path, statements: list[str]) -> Path:
    conn = duckdb.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()
    return path


def test_read_parquet_converts_all_values_to_strings(tmp_path: Path) -> None:
    path = _write_parquet(
        tmp_path / "orders.parquet",
        """
        SELECT 1 AS id, 'A001' AS order_id, 12.50::DECIMAL(10, 2) AS amount,
               7.125::DOUBLE AS ratio, true AS active, DATE '2026-11-01' AS day,
               TIMESTAMP '2026-11-01 10:00:00' AS created_at, 'x' AS note
        UNION ALL
        SELECT 2, 'A002', NULL::DECIMAL(10, 2), -0.5::DOUBLE, false, NULL::DATE,
               NULL::TIMESTAMP, NULL::VARCHAR
        """,
    )

    table = read_table(path)

    assert table.format == "parquet"
    assert table.encoding is None
    assert table.delimiter is None
    assert table.table is None
    assert table.columns == [
        "id",
        "order_id",
        "amount",
        "ratio",
        "active",
        "day",
        "created_at",
        "note",
    ]
    assert table.row_count == 2
    assert table.frame.to_dict("records") == [
        {
            "id": "1",
            "order_id": "A001",
            "amount": "12.50",
            "ratio": "7.125",
            "active": "true",
            "day": "2026-11-01",
            "created_at": "2026-11-01 10:00:00",
            "note": "x",
        },
        {
            "id": "2",
            "order_id": "A002",
            "amount": "",
            "ratio": "-0.5",
            "active": "false",
            "day": "",
            "created_at": "",
            "note": "",
        },
    ]
    assert all(isinstance(value, str) for value in table.frame.iloc[0].tolist())
    meta = table.meta()
    assert meta["format"] == "parquet"
    assert meta["table"] is None
    assert meta["rows"] == 2
    assert meta["encoding"] is None


def test_duckdb_value_to_string_covers_scalar_and_nested_types() -> None:
    assert duckdb_value_to_string(None) == ""
    assert duckdb_value_to_string(True) == "true"
    assert duckdb_value_to_string(False) == "false"
    assert duckdb_value_to_string(Decimal("12.50")) == "12.50"
    assert duckdb_value_to_string(Decimal("1E+2")) == "100"
    assert duckdb_value_to_string(dt.datetime(2026, 11, 1, 10, 0, 0)) == "2026-11-01 10:00:00"
    assert duckdb_value_to_string(dt.date(2026, 11, 1)) == "2026-11-01"
    assert duckdb_value_to_string(dt.time(10, 20, 30)) == "10:20:30"
    assert duckdb_value_to_string(12.5) == "12.5"
    assert duckdb_value_to_string(math.nan) == "nan"
    assert duckdb_value_to_string(42) == "42"
    assert duckdb_value_to_string(b"\x01\xab") == "01ab"
    assert duckdb_value_to_string(["a", 1]) == '["a",1]'
    assert duckdb_value_to_string({"a": 1}) == '{"a":1}'


def test_read_parquet_empty_and_column_cleaning_errors(tmp_path: Path) -> None:
    empty = _write_parquet(
        tmp_path / "empty.parquet",
        "SELECT 1::INTEGER AS id, 'x'::VARCHAR AS amount WHERE false",
    )
    table = read_table(empty)
    assert table.columns == ["id", "amount"]
    assert table.row_count == 0
    assert table.frame.empty

    duplicate = _write_parquet(
        tmp_path / "duplicate.parquet",
        'SELECT 1 AS "a", 2 AS " a "',
    )
    with pytest.raises(InputError, match="列名重复: a"):
        read_table(duplicate)

    blank = _write_parquet(
        tmp_path / "blank.parquet",
        'SELECT 1 AS "Unnamed: 0", 2 AS "x"',
    )
    with pytest.raises(InputError, match="第 1 列的列名为空"):
        read_table(blank)

    corrupt = tmp_path / "broken.parquet"
    corrupt.write_bytes(b"not a parquet file")
    with pytest.raises(InputError, match="无法读取 Parquet"):
        read_table(corrupt)


def test_read_duckdb_table_view_schema_and_read_only(tmp_path: Path) -> None:
    path = _write_duckdb(
        tmp_path / "analytics.duckdb",
        [
            "CREATE SCHEMA sales",
            "CREATE TABLE main.orders AS SELECT 1 AS id, 10.0 AS amount",
            "CREATE TABLE sales.orders AS SELECT 2 AS id, 20.0 AS amount",
            "CREATE VIEW main.order_view AS SELECT * FROM main.orders",
        ],
    )
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    main_table = read_table(path, table="orders")
    assert main_table.format == "duckdb"
    assert main_table.table == "main.orders"
    assert main_table.columns == ["id", "amount"]
    assert main_table.frame.to_dict("records") == [{"id": "1", "amount": "10.0"}]

    schema_table = read_table(path, table="sales.orders")
    assert schema_table.table == "sales.orders"
    assert schema_table.frame.to_dict("records") == [{"id": "2", "amount": "20.0"}]

    view = read_table(path, table="order_view")
    assert view.table == "main.order_view"
    assert view.frame.to_dict("records") == [{"id": "1", "amount": "10.0"}]

    assert hashlib.sha256(path.read_bytes()).hexdigest() == before

    ddb = tmp_path / "copy.ddb"
    ddb.write_bytes(path.read_bytes())
    assert read_table(ddb, table="orders").format == "duckdb"


def test_duckdb_table_resolution_and_validation_errors(tmp_path: Path) -> None:
    path = _write_duckdb(
        tmp_path / "data.duckdb",
        ["CREATE TABLE orders AS SELECT 1 AS id", "CREATE VIEW order_view AS SELECT * FROM orders"],
    )

    with pytest.raises(InputError, match="需要指定表或视图名"):
        read_table(path)
    with pytest.raises(InputError, match="表或视图 'missing' 不存在"):
        read_table(path, table="missing")
    with pytest.raises(InputError, match="可用: main.order_view, main.orders"):
        read_table(path, table="missing")
    with pytest.raises(InputError, match="格式无效"):
        read_table(path, table="a.b.c")
    with pytest.raises(InputError, match="table 不能为空"):
        read_table(path, table="   ")

    corrupt = tmp_path / "broken.duckdb"
    corrupt.write_bytes(b"not a duckdb database")
    with pytest.raises(InputError, match="无法读取 DuckDB"):
        read_table(corrupt, table="orders")


def test_duckdb_view_cannot_access_external_files_and_identifier_is_quoted(
    tmp_path: Path,
) -> None:
    external = tmp_path / "external.csv"
    external.write_text("id,amount\n1,2\n", encoding="utf-8")
    db_path = _write_duckdb(
        tmp_path / "guarded.duckdb",
        [
            "CREATE TABLE safe AS SELECT 1 AS id",
            f"CREATE VIEW external_view AS SELECT * FROM read_csv('{external.as_posix()}')",
        ],
    )

    with pytest.raises(InputError, match="无法读取 DuckDB 数据"):
        read_table(db_path, table="external_view")

    injected = 'safe"; DROP TABLE safe; --'
    with pytest.raises(InputError, match="不存在"):
        read_table(db_path, table=injected)
    assert read_table(db_path, table="safe").frame.to_dict("records") == [{"id": "1"}]


def test_table_option_is_only_for_duckdb_databases(tmp_path: Path) -> None:
    csv_path = tmp_path / "data.csv"
    csv_path.write_text("id\n1\n", encoding="utf-8")
    with pytest.raises(InputError, match="table 仅适用于 .duckdb / .ddb 文件"):
        read_table(csv_path, table="orders")

    parquet_path = _write_parquet(tmp_path / "data.parquet", "SELECT 1 AS id")
    with pytest.raises(InputError, match="table 仅适用于 .duckdb / .ddb 文件"):
        read_table(parquet_path, table="orders")


def test_missing_duckdb_dependency_gives_install_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parquet_path = _write_parquet(tmp_path / "data.parquet", "SELECT 1 AS id")
    monkeypatch.setitem(sys.modules, "duckdb", None)

    with pytest.raises(InputError) as exc_info:
        read_table(parquet_path)

    message = str(exc_info.value)
    assert "可选依赖 duckdb" in message
    assert 'pip install "recon-diff[duckdb]"' in message


def test_compare_config_table_precedence_and_empty_cli_table() -> None:
    config = ReconConfig.model_validate(
        {
            "version": 1,
            "left": {"table": " main.orders "},
            "right": {"table": "sales.orders"},
        }
    )
    options = resolve_compare_options(
        config,
        left=Path("left.duckdb"),
        right=Path("right.duckdb"),
        key=["id"],
    )
    assert options.left_source_table == "main.orders"
    assert options.right_source_table == "sales.orders"

    overridden = resolve_compare_options(
        config,
        left=Path("left.duckdb"),
        right=Path("right.duckdb"),
        left_table="archive.orders",
        right_table="main.orders",
        key=["id"],
    )
    assert overridden.left_source_table == "archive.orders"
    assert overridden.right_source_table == "main.orders"

    with pytest.raises(ConfigError, match="--left-table 不能为空"):
        resolve_compare_options(
            config,
            left=Path("left.duckdb"),
            right=Path("right.duckdb"),
            left_table="  ",
            key=["id"],
        )


def test_cli_compare_parquet_and_csv(tmp_path: Path) -> None:
    left = tmp_path / "left.csv"
    left.write_text("order_id,amount\nA001,12.50\nA002,30.00\nA003,5.00\n", encoding="utf-8")
    right = _write_parquet(
        tmp_path / "right.parquet",
        """
        SELECT 'A001' AS order_id, 12.50::DECIMAL(10, 2) AS amount
        UNION ALL SELECT 'A002', 31.00::DECIMAL(10, 2)
        UNION ALL SELECT 'A004', 7.00::DECIMAL(10, 2)
        """,
    )

    result = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--key",
            "order_id",
            "--value",
            "amount",
            "--abs-tolerance",
            "0",
            "--format",
            "json",
        ]
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    diff = payload["diff_result"]
    assert [item["key"] for item in diff["removed"]] == ["A003"]
    assert [item["key"] for item in diff["added"]] == ["A004"]
    assert [item["key"] for item in diff["changed"]] == ["A002"]
    assert diff["changed"][0]["amount_delta"] == pytest.approx(1.0)
    assert diff["total_amount_delta"] == pytest.approx(3.0)
    assert diff["total_abs_delta"] == pytest.approx(13.0)

    identical_left = tmp_path / "identical.csv"
    identical_left.write_text("order_id,amount\nA001,12.50\n", encoding="utf-8")
    identical_right = _write_parquet(
        tmp_path / "identical.parquet",
        "SELECT 'A001' AS order_id, 12.50::DECIMAL(10, 2) AS amount",
    )
    same = _invoke(
        [
            "compare",
            "--left",
            str(identical_left),
            "--right",
            str(identical_right),
            "--key",
            "order_id",
            "--value",
            "amount",
            "--format",
            "json",
        ]
    )
    assert same.exit_code == 0


def test_cli_duckdb_table_options_and_config(tmp_path: Path) -> None:
    left_db = _write_duckdb(
        tmp_path / "left.duckdb",
        [
            "CREATE TABLE orders AS SELECT 'A001' AS id, 10.00 AS amount",
            "CREATE TABLE archive_orders AS SELECT 'A001' AS id, 10.00 AS amount",
        ],
    )
    right_db = _write_duckdb(
        tmp_path / "right.duckdb",
        [
            "CREATE TABLE orders AS SELECT 'A001' AS id, 11.00 AS amount",
            "CREATE TABLE archive_orders AS SELECT 'A001' AS id, 10.00 AS amount",
        ],
    )

    cli_result = _invoke(
        [
            "compare",
            "--left",
            str(left_db),
            "--right",
            str(right_db),
            "--left-table",
            "orders",
            "--right-table",
            "main.orders",
            "--key",
            "id",
            "--value",
            "amount",
            "--abs-tolerance",
            "0",
            "--format",
            "json",
        ]
    )
    assert cli_result.exit_code == 1
    assert json.loads(cli_result.stdout)["diff_result"]["changed"][0]["amount_delta"] == (
        pytest.approx(1.0)
    )

    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "left": {"table": "archive_orders"},
                "right": {"table": "orders"},
                "key": {"columns": ["id"]},
                "comparison": {"abs_tolerance": 0},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    config_result = _invoke(
        [
            "compare",
            "--left",
            str(left_db),
            "--right",
            str(right_db),
            "--config",
            str(config_path),
            "--right-table",
            "archive_orders",
            "--format",
            "json",
        ]
    )
    assert config_result.exit_code == 0
    payload = json.loads(config_result.stdout)["diff_result"]
    assert payload["added"] == []
    assert payload["removed"] == []
    assert payload["changed"] == []


def test_compare_help_lists_duckdb_options() -> None:
    result = _invoke(["compare", "--help"])
    assert result.exit_code == 0
    assert "--left-table" in result.stdout
    assert "--right-table" in result.stdout
    assert "Parquet" in result.stdout
