from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from openpyxl import Workbook
from typer.testing import CliRunner

import recon_diff.compare.differ as differ_module
from recon_diff.cli import app
from recon_diff.compare import CompareRun, run_compare
from recon_diff.config import ReconConfig, load_config, resolve_compare_options
from recon_diff.errors import ConfigError, InputError
from recon_diff.explain import explain_run
from recon_diff.io.readers import read_table
from recon_diff.io.sources import CSVStreamSource, open_stream_source

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "examples" / "benchmarks"
runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}


def _invoke(args: list[str]) -> Any:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _write_csv(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding)
    return path


def _base_config(key: list[str] | str = "id", **extra: Any) -> ReconConfig:
    key_columns = [key] if isinstance(key, str) else key
    payload: dict[str, Any] = {"version": 1, "key": {"columns": key_columns}}
    payload.update(extra)
    return ReconConfig.model_validate(payload)


def _run_pair(
    left: Path,
    right: Path,
    config: ReconConfig,
    *,
    engine: str,
    **overrides: Any,
) -> CompareRun:
    options = resolve_compare_options(
        config,
        left=left,
        right=right,
        engine=engine,
        **overrides,
    )
    return run_compare(options)


def _assert_equivalent(memory: CompareRun, streamed: CompareRun) -> None:
    assert memory.result.to_dict() == streamed.result.to_dict()
    assert memory.context.to_dict() == streamed.context.to_dict()
    assert explain_run(memory).to_dict() == explain_run(streamed).to_dict()
    assert streamed.left_table.frame.empty
    assert streamed.right_table.frame.empty
    assert streamed.left_table.total_rows == memory.left_table.row_count
    assert streamed.right_table.total_rows == memory.right_table.row_count


def _exact_benchmark_case_ids() -> list[str]:
    case_ids: list[str] = []
    for case_dir in sorted(BENCH_DIR.iterdir()):
        if not case_dir.is_dir() or not (case_dir / "case.yaml").is_file():
            continue
        payload = yaml.safe_load((case_dir / "config.yaml").read_text(encoding="utf-8"))
        if payload.get("key", {}).get("mode", "exact") != "fuzzy":
            case_ids.append(case_dir.name)
    return case_ids


@pytest.mark.parametrize("case_id", _exact_benchmark_case_ids())
def test_streaming_matches_memory_on_exact_benchmarks(case_id: str) -> None:
    case_dir = BENCH_DIR / case_id
    config = load_config(case_dir / "config.yaml")
    memory = _run_pair(
        case_dir / "left.csv",
        case_dir / "right.csv",
        config,
        engine="memory",
    )
    streamed = _run_pair(
        case_dir / "left.csv",
        case_dir / "right.csv",
        config,
        engine="stream",
    )
    _assert_equivalent(memory, streamed)


def test_streaming_duplicate_key_pairing_and_profiles(tmp_path: Path) -> None:
    left = _write_csv(
        tmp_path / "left.csv",
        "id,status,amount,created_at\n"
        "A,PAID,10.00,2026-11-01 10:00:00\n"
        "A,PAID,20.00,2026-11-01 10:00:00\n"
        "B,PAID,5.00,2026-11-01 10:00:00\n"
        "B,PAID,6.00,2026-11-01 10:00:00\n"
        "C,PAID,1.00,2026-11-01 10:00:00\n"
        "C,PAID,2.00,2026-11-01 10:00:00\n",
    )
    right = _write_csv(
        tmp_path / "right.csv",
        "id,status,amount,created_at\n"
        "A,PAID,20.00,2026-11-01 10:00:00\n"
        "A,PAID,11.00,2026-11-01 10:00:00\n"
        "B,PAID,5.00,2026-11-01 10:00:00\n"
        "C,PAID,2.00,2026-11-01 10:00:00\n"
        "C,PAID,1.00,2026-11-01 10:00:00\n",
    )
    config = _base_config(
        left={
            "value_columns": ["amount"],
            "time_column": "created_at",
            "timezone": "Asia/Shanghai",
        },
        right={
            "value_columns": ["amount"],
            "time_column": "created_at",
            "timezone": "Asia/Shanghai",
        },
        comparison={"abs_tolerance": 0, "decimal_places": None},
    )

    memory = _run_pair(left, right, config, engine="memory")
    streamed = _run_pair(left, right, config, engine="stream")

    _assert_equivalent(memory, streamed)
    result = streamed.result
    assert result.total_rows_left == 6
    assert result.total_rows_right == 5
    assert result.matched_rows == 4
    assert result.unchanged_rows == 3
    assert [item.item_id for item in result.removed] == ["removed-1", "removed-2"]
    assert [item.key for item in result.removed] == ["B", "B"]
    assert [item.item_id for item in result.added] == ["added-1"]
    assert result.added[0].key == "B"
    assert len(result.changed) == 1
    assert result.changed[0].key == "A"
    assert result.changed[0].left_index == 0
    assert result.changed[0].right_index == 1
    assert result.changed[0].amount_delta == pytest.approx(1.0)
    assert result.total_amount_left == pytest.approx(44.0)
    assert result.total_amount_right == pytest.approx(39.0)
    assert result.total_amount_delta == pytest.approx(-5.0)
    assert result.left_profile.value_counts["status"] == {"PAID": 6}
    assert result.right_profile.value_counts["status"] == {"PAID": 5}
    assert result.left_profile.hour_counts == {"10": 6}
    assert result.right_profile.hour_counts == {"10": 5}


def test_streaming_normalization_composite_keys_and_tolerance(tmp_path: Path) -> None:
    left = _write_csv(
        tmp_path / "left.csv",
        "region,order_id,status,amount,ratio,created_at\n"
        " 华东 , 0012.50 ,PAID,100.005,0.50,2026-11-01T10:00:00\n"
        "华东,0012.5,PAID,100.004,0.50,2026/11/01 23:30\n"
        "华南,A-1,PAID,,0.10,2026-11-01T00:10:00\n",
    )
    right = _write_csv(
        tmp_path / "right.csv",
        "region,order_id,status,amount,ratio,created_at\n"
        "华东,12.5,PAID,100.00,0.50,2026-11-01T10:00:00\n"
        "华东,１２．５,PAID,100.02,0.50,2026/11/01 23:30\n"
        "华南,a-1,PAID,NA,0.10,2026-11-01T00:10:00\n",
    )
    config = ReconConfig.model_validate(
        {
            "version": 1,
            "key": {
                "columns": ["region", "order_id"],
                "normalize": ["trim", "width", "case", "number"],
            },
            "left": {
                "value_columns": ["amount", "ratio"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
            "right": {
                "value_columns": ["amount", "ratio"],
                "time_column": "created_at",
                "timezone": "Asia/Shanghai",
            },
            "comparison": {
                "abs_tolerance": 0.01,
                "rel_tolerance": 0.0,
                "null_equal": True,
                "decimal_places": 2,
            },
        }
    )

    memory = _run_pair(left, right, config, engine="memory")
    streamed = _run_pair(left, right, config, engine="stream")

    _assert_equivalent(memory, streamed)
    assert streamed.result.total_rows_left == 3
    assert streamed.result.total_rows_right == 3
    assert streamed.result.matched_rows == 3
    # 第一组主键重复：100.005→100.01 与右 100.00 差 0.01 视为相等；
    # 剩余 100.004→100.00 与右 100.02 差 0.02 记为 changed。
    assert len(streamed.result.changed) == 1
    assert streamed.result.changed[0].key == "华东|0012.5"
    assert streamed.result.changed[0].changes[0].left == "100.004"
    assert streamed.result.changed[0].changes[0].right == "100.02"
    assert streamed.result.left_profile.hour_counts == {"10": 1, "23": 1, "0": 1}
    assert streamed.result.right_profile.hour_counts == {"10": 1, "23": 1, "0": 1}


def test_streaming_auto_value_pairs_and_profile_cardinality(tmp_path: Path) -> None:
    header = "id,note,amount,status,tag,created_at\n"
    left_rows: list[str] = []
    right_rows: list[str] = []
    statuses = ["PAID", " PAID ", "ＰＡＩＤ"]
    for index in range(51):
        created_at = (
            f"2026-11-01 10:{index:02d}:00" if index < 25 else f"2026-11-01 23:{index - 25:02d}:00"
        )
        status = statuses[index % len(statuses)]
        tag = f"TAG-{index:03d}"
        left_rows.append(f"ID-{index:03d},note,{index}.00,{status},{tag},{created_at}\n")
        amount = index + (1 if index == 7 else 0)
        right_rows.append(f"ID-{index:03d},note,{amount}.00,{status},{tag},{created_at}\n")
    left = _write_csv(tmp_path / "left.csv", header + "".join(left_rows))
    right = _write_csv(tmp_path / "right.csv", header + "".join(right_rows))
    config = _base_config(
        left={"time_column": "created_at", "timezone": "Asia/Shanghai"},
        right={"time_column": "created_at", "timezone": "Asia/Shanghai"},
        comparison={"abs_tolerance": 0, "decimal_places": None},
    )

    memory = _run_pair(left, right, config, engine="memory")
    streamed = _run_pair(left, right, config, engine="stream")

    _assert_equivalent(memory, streamed)
    assert [pair.left for pair in streamed.result.value_pairs] == [
        "amount",
        "note",
        "status",
        "tag",
        "created_at",
    ]
    assert "tag" not in streamed.result.left_profile.value_counts
    assert streamed.result.left_profile.value_counts["status"] == {"PAID": 51}
    assert streamed.result.left_profile.hour_counts == {"10": 25, "23": 26}
    assert len(streamed.result.changed) == 1
    assert streamed.result.changed[0].key == "ID-007"
    assert streamed.result.changed[0].changes[0].delta == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("encoding", "suffix", "explicit", "expected_encoding", "expected_delimiter"),
    [
        ("utf-8-sig", ".csv", False, "utf-8-sig", ","),
        ("gb18030", ".csv", False, "gb18030", ","),
        ("gb18030", ".csv", True, "gb18030", ","),
        ("utf-16", ".tsv", False, "utf-16", "\t"),
    ],
)
def test_streaming_csv_encodings_delimiters_and_multiline(
    tmp_path: Path,
    encoding: str,
    suffix: str,
    explicit: bool,
    expected_encoding: str,
    expected_delimiter: str,
) -> None:
    separator = "\t" if suffix == ".tsv" else ","
    quoted_note = '"第一行\n第二行"'
    left_text = (
        f"编号{separator}金额{separator}备注\n"
        f"A001{separator}10.00{separator}{quoted_note}\n"
        f"A002{separator}20.00{separator}正常\n"
        "\n"
        "   \n"
    )
    right_text = (
        f"编号{separator}金额{separator}备注\n"
        f"A001{separator}10.00{separator}{quoted_note}\n"
        f"A002{separator}21.00{separator}正常\n"
    )
    left = tmp_path / f"left{suffix}"
    right = tmp_path / f"right{suffix}"
    left.write_bytes(left_text.encode(encoding))
    right.write_bytes(right_text.encode(encoding))
    side: dict[str, Any] = {}
    if explicit:
        side["encoding"] = "gb18030"
    config_payload: dict[str, Any] = {
        "version": 1,
        "left": {**side, "value_columns": ["金额"]},
        "right": {**side, "value_columns": ["金额"]},
        "key": {"columns": ["编号"]},
        "comparison": {"abs_tolerance": 0, "decimal_places": None},
    }
    config = ReconConfig.model_validate(config_payload)

    memory = _run_pair(left, right, config, engine="memory")
    streamed = _run_pair(left, right, config, engine="stream")

    _assert_equivalent(memory, streamed)
    assert streamed.left_table.encoding == expected_encoding
    assert streamed.left_table.delimiter == expected_delimiter
    assert streamed.left_table.bom is (encoding in {"utf-8-sig", "utf-16"})
    assert len(streamed.result.changed) == 1
    assert streamed.result.changed[0].key == "A002"
    assert streamed.result.changed[0].left["备注"] == "正常"
    assert streamed.left_table.frame.empty


def test_streaming_csv_errors_and_source_metadata(tmp_path: Path) -> None:
    empty = _write_csv(tmp_path / "empty.csv", "")
    with pytest.raises(InputError, match="文件为空"):
        open_stream_source(empty)

    ragged = _write_csv(tmp_path / "ragged.csv", "id,amount\nA001,10.00,extra\n")
    ragged_source = open_stream_source(ragged)
    with pytest.raises(InputError, match="第 2 行有 3 个字段，与表头 2 列不一致"):
        list(ragged_source.iter_row_batches())

    invalid = tmp_path / "invalid.csv"
    invalid.write_bytes(b"\x80,abc\n")
    with pytest.raises(InputError, match="无法识别文件编码"):
        open_stream_source(invalid)

    good = _write_csv(tmp_path / "good.csv", "编号,金额\nA001,10.00\n")
    with pytest.raises(InputError, match="delimiter 必须是单个字符"):
        open_stream_source(good, delimiter="::")
    with pytest.raises(InputError, match="按编码 ascii 解码失败"):
        open_stream_source(good, encoding="ascii")

    source = open_stream_source(good)
    assert isinstance(source, CSVStreamSource)
    meta = source.meta()
    assert meta["format"] == "csv"
    assert meta["columns"] == ["编号", "金额"]
    assert meta["rows"] is None
    assert list(source.iter_row_batches(batch_size=1)) == [[["A001", "10.00"]]]


@pytest.mark.parametrize(
    ("suffix", "sep"), [("csv", ","), ("tsv", "\t"), ("csv", ";"), ("csv", "|")]
)
@pytest.mark.parametrize("padded", [False, True])
def test_delimited_b4_matches_in_all_engines(
    tmp_path: Path, suffix: str, sep: str, padded: bool
) -> None:
    title = sep.join(["", "销售报表", "", "", ""]) if padded else "销售报表"
    header = sep.join(["", "id", "amount", "note", ""])
    first = sep.join(["", "001", "10.00", '"一行,;;;;\n第二行"', ""])
    prefix = f"\n\n{title}\n{header}\n{first}\n\n"
    left = _write_csv(tmp_path / f"left.{suffix}", prefix + sep.join(["", "002", "20", "", ""]))
    right = _write_csv(tmp_path / f"right.{suffix}", prefix + sep.join(["", "002", "23", "", ""]))
    source = open_stream_source(left)
    batches = list(source.iter_row_batches(batch_size=1))
    assert [len(batch) for batch in batches] == [1, 1]
    assert source.meta()["rows"] == 2
    assert batches[0][0][2].splitlines() == ["一行,;;;;", "第二行"]
    assert batches[1] == [["002", "20", ""]]
    config = _base_config()
    memory = _run_pair(left, right, config, engine="memory", value=["amount"])
    streamed = _run_pair(left, right, config, engine="stream", value=["amount"])
    _assert_equivalent(memory, streamed)
    assert streamed.left_table.meta() == memory.left_table.meta()
    assert streamed.right_table.meta() == memory.right_table.meta()
    assert memory.left_table.columns == ["id", "amount", "note"]
    assert memory.left_table.block_anchor == "B4"
    assert memory.left_table.block_end_row == 7
    assert memory.left_table.block_end_col == 4
    assert memory.result.total_rows_left == memory.result.total_rows_right == 2
    assert memory.result.total_amount_delta == 3
    assert [item.key for item in memory.result.changed] == ["002"]
    args = [
        "compare",
        "--left",
        str(left),
        "--right",
        str(right),
        "--key",
        "id",
        "--value",
        "amount",
        "--format",
        "json",
    ]
    for flags in ([], ["--stream"], ["--no-stream"]):
        result = _invoke([*args, *flags])
        assert result.exit_code == 1
        assert json.loads(result.stdout)["diff_result"] == memory.result.to_dict()


@pytest.mark.parametrize("padding", ["", ","])
def test_delimited_single_column_keeps_first_record(tmp_path: Path, padding: str) -> None:
    path = tmp_path / "single.csv"
    rows = ["id", "001", '"A,B\nC"', "003"]
    _write_csv(path, "\n".join(f"{padding}{cell}{padding}" for cell in rows))
    source = open_stream_source(path)
    assert source.columns == ["id"]
    batches = list(source.iter_row_batches(batch_size=2))
    assert [len(batch) for batch in batches] == [2, 1]
    assert batches[0][0] == ["001"]
    assert batches[0][1][0].splitlines() == ["A,B", "C"]
    assert batches[1] == [["003"]]
    table = read_table(path)
    assert table.frame.values.tolist() == batches[0] + batches[1]
    assert table.block_anchor == ("B1" if padding else "A1")


def test_delimited_validates_late_edges_in_their_batch(tmp_path: Path) -> None:
    path = _write_csv(tmp_path / "edges.csv", ",,id,amount,,\n,,A,1,,\n,,B,2,,x\n", "utf-8-sig")
    source = open_stream_source(path, encoding="utf-8")
    batches = source.iter_row_batches(batch_size=1)
    assert next(batches) == [["A", "1"]]
    with pytest.raises(InputError, match="第 6 列的列名为空（第 3 行含数据）"):
        next(batches)
    with pytest.raises(InputError, match="第 6 列的列名为空（第 3 行含数据）"):
        read_table(path)


@pytest.mark.parametrize("flags", [[], ["--stream"], ["--no-stream"]])
def test_delimited_cli_equal_and_bad_width(tmp_path: Path, flags: list[str]) -> None:
    prefix = '\n\n标题,,,\n,id,amount,\n,"A\nB",10,\n'
    path = _write_csv(tmp_path / "same.csv", prefix)
    args = ["compare", "--left", str(path), "--right", str(path), "--key", "id", *flags]
    assert _invoke(args).exit_code == 0
    _write_csv(path, prefix + ",C,20")
    error = _invoke(args)
    assert error.exit_code == 2
    assert "第 7 行有 3 个字段" in error.output


@pytest.mark.parametrize("engine", ["memory", "stream", "auto"])
def test_delimited_errors_preserve_lines_and_populated_edges(tmp_path: Path, engine: str) -> None:
    prefix = '\n\n标题,,,\n,id,amount,\n,"A\nB",10,\n'
    right = _write_csv(tmp_path / "right.csv", prefix)
    for row, message in [
        (",C,1", "第 7 行有 3 个字段，与表头 4 列不一致"),
        (",C,1,,", "第 7 行有 5 个字段，与表头 4 列不一致"),
        (",C,1,x", "列名为空"),
        ("x,C,1,", "列名为空"),
    ]:
        left = _write_csv(tmp_path / "left.csv", prefix + row)
        with pytest.raises(InputError, match=message):
            _run_pair(left, right, _base_config(), engine=engine)


@pytest.mark.parametrize("engine", ["memory", "stream", "auto"])
def test_delimited_block_none_is_per_side(tmp_path: Path, engine: str) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount\nA,1\n")
    right = _write_csv(tmp_path / "right.csv", "标题\n,id,amount\n,A,1\n")
    run = _run_pair(left, right, _base_config(), engine=engine, left_block="none")
    assert run.left_table.meta()["block"] is None
    assert run.right_table.block_anchor == "B2"
    assert run.result.matched_rows == 1
    with pytest.raises(InputError, match="第 2 行有 3 个字段，与表头 1 列不一致"):
        _run_pair(left, right, _base_config(), engine=engine, right_block="none")


@pytest.mark.slow
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_b4_auto_crosses_actual_stream_threshold(tmp_path: Path, offset: int) -> None:
    left = tmp_path / "left.csv"
    right = tmp_path / "right.csv"
    for path, title, extra in [(left, b"Report", 0), (right, b"Report,,,,", offset)]:
        header = b"\n\n" + title + b"\n,id,amount,note,\n"
        with path.open("wb") as handle:
            handle.write(header)
            for index in range(1024):
                amount = 13 if path == right and index == 1023 else 10
                prefix = f",{index:04d},{amount},".encode()
                size = 16384 + (extra - len(header) if index == 0 else 0)
                handle.write(prefix + b" " * (size - len(prefix) - 2) + b",\n")
    assert left.stat().st_size + right.stat().st_size == 32 * 1024 * 1024 + offset
    config = _base_config()
    memory = _run_pair(left, right, config, engine="memory", value=["amount"])
    streamed = _run_pair(left, right, config, engine="stream", value=["amount"])
    auto = _run_pair(left, right, config, engine="auto", value=["amount"])
    _assert_equivalent(memory, streamed)
    assert auto.left_table.frame.empty is (offset >= 0)
    assert auto.left_table.meta() == streamed.left_table.meta() == memory.left_table.meta()
    assert auto.left_table.block_anchor == auto.right_table.block_anchor == "B4"
    assert auto.result.to_dict() == memory.result.to_dict()
    assert auto.result.matched_rows == 1024
    assert auto.result.diff_count == 1
    assert auto.result.total_amount_delta == 3


def _write_parquet(path: Path, query: str) -> Path:
    conn = duckdb.connect()
    try:
        conn.execute(f"COPY ({query}) TO ? (FORMAT PARQUET)", [str(path)])
    finally:
        conn.close()
    return path


def test_streaming_parquet_and_duckdb_sources_match_memory(tmp_path: Path) -> None:
    left = _write_parquet(
        tmp_path / "left.parquet",
        """
        SELECT 'A001' AS id, 10.00::DECIMAL(10, 2) AS amount, 'PAID' AS status,
               TIMESTAMP '2026-11-01 10:00:00' AS created_at
        UNION ALL
        SELECT 'A002', 20.00::DECIMAL(10, 2), 'PAID', TIMESTAMP '2026-11-01 10:00:00'
        """,
    )
    db_path = tmp_path / "right.duckdb"
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE orders AS
            SELECT 'A001' AS id, 10.00::DECIMAL(10, 2) AS amount, 'PAID' AS status,
                   TIMESTAMP '2026-11-01 10:00:00' AS created_at
            UNION ALL
            SELECT 'A002', 21.00::DECIMAL(10, 2), 'PAID', TIMESTAMP '2026-11-01 10:00:00'
            UNION ALL
            SELECT 'A003', 5.00::DECIMAL(10, 2), 'PAID', TIMESTAMP '2026-11-01 10:00:00'
            """
        )
    finally:
        conn.close()
    config = _base_config(
        left={"time_column": "created_at", "timezone": "Asia/Shanghai"},
        right={"time_column": "created_at", "timezone": "Asia/Shanghai", "table": "orders"},
        comparison={"abs_tolerance": 0, "decimal_places": None},
    )

    memory = _run_pair(left, db_path, config, engine="memory")
    streamed = _run_pair(left, db_path, config, engine="stream")

    _assert_equivalent(memory, streamed)
    assert streamed.left_table.format == "parquet"
    assert streamed.right_table.format == "duckdb"
    assert streamed.right_table.table == "main.orders"
    assert len(streamed.result.added) == 1
    assert streamed.result.added[0].key == "A003"
    assert len(streamed.result.changed) == 1
    assert streamed.result.changed[0].key == "A002"
    assert streamed.result.changed[0].amount_delta == pytest.approx(1.0)


def test_streaming_rejects_fuzzy_and_xlsx_with_clear_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount\nA001,10.00\n")
    right = _write_csv(tmp_path / "right.csv", "id,amount\nA001,10.00\n")
    fuzzy_config = ReconConfig.model_validate(
        {
            "version": 1,
            "key": {"columns": ["id"], "mode": "fuzzy"},
            "left": {"value_columns": ["amount"]},
            "right": {"value_columns": ["amount"]},
        }
    )
    with pytest.raises(ConfigError, match="仅支持 exact"):
        _run_pair(left, right, fuzzy_config, engine="stream")

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "amount"])
    sheet.append(["A001", "10.00"])
    xlsx = tmp_path / "left.xlsx"
    workbook.save(xlsx)
    xlsx_config = _base_config(
        left={"value_columns": ["amount"]},
        right={"value_columns": ["amount"]},
    )
    with pytest.raises(InputError, match="流式读取不支持文件类型 '.xlsx'"):
        _run_pair(xlsx, left, xlsx_config, engine="stream")
    assert _run_pair(xlsx, left, xlsx_config, engine="memory").result.diff_count == 0

    monkeypatch.setitem(sys.modules, "duckdb", None)
    with pytest.raises(InputError, match=r"recon-diff\[duckdb\]"):
        _run_pair(left, right, xlsx_config, engine="stream")


def test_engine_config_cli_and_auto_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount\nA001,10.00\nA002,20.00\n")
    right = _write_csv(tmp_path / "right.csv", "id,amount\nA001,11.00\nA002,20.00\n")
    config = _base_config(
        left={"value_columns": ["amount"]},
        right={"value_columns": ["amount"]},
        comparison={"abs_tolerance": 0, "decimal_places": None},
    )
    assert config.engine == "auto"
    assert (
        resolve_compare_options(config, left=left, right=right, key=["id"], engine="stream").engine
        == "stream"
    )
    with pytest.raises(ConfigError, match="engine 只能是"):
        resolve_compare_options(config, left=left, right=right, key=["id"], engine="bogus")
    bad_config = tmp_path / "bad-engine.yaml"
    bad_config.write_text("version: 1\nengine: turbo\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="engine"):
        load_config(bad_config)

    monkeypatch.setattr(differ_module, "AUTO_STREAM_THRESHOLD_BYTES", 1)
    auto_run = _run_pair(left, right, config, engine="auto")
    assert auto_run.left_table.frame.empty
    assert auto_run.left_table.total_rows == 2
    memory_run = _run_pair(left, right, config, engine="memory")
    assert memory_run.left_table.total_rows is None
    assert memory_run.result.to_dict() == auto_run.result.to_dict()

    monkeypatch.setitem(sys.modules, "duckdb", None)
    fallback = _run_pair(left, right, config, engine="auto")
    assert fallback.left_table.total_rows is None
    assert fallback.result.to_dict() == memory_run.result.to_dict()


def test_cli_stream_matches_memory_and_honors_override(tmp_path: Path) -> None:
    help_result = _invoke(["compare", "--help"])
    assert help_result.exit_code == 0
    assert "--stream" in help_result.stdout
    assert "--no-stream" in help_result.stdout

    case_dir = BENCH_DIR / "case-01-refund-filter"
    base = [
        "compare",
        "--left",
        str(case_dir / "left.csv"),
        "--right",
        str(case_dir / "right.csv"),
        "--config",
        str(case_dir / "config.yaml"),
        "--format",
        "json",
    ]
    memory_result = _invoke([*base, "--no-stream"])
    stream_result = _invoke([*base, "--stream"])
    assert memory_result.exit_code == stream_result.exit_code == 1
    memory_payload = json.loads(memory_result.stdout)
    stream_payload = json.loads(stream_result.stdout)
    assert memory_payload["diff_result"] == stream_payload["diff_result"]
    assert memory_payload["explain_context"] == stream_payload["explain_context"]
    assert memory_payload["attribution"] == stream_payload["attribution"]

    fuzzy_dir = BENCH_DIR / "case-19-fuzzy-key-typos"
    fuzzy_payload = yaml.safe_load((fuzzy_dir / "config.yaml").read_text(encoding="utf-8"))
    fuzzy_payload["engine"] = "stream"
    forced_config = tmp_path / "forced-stream.yaml"
    forced_config.write_text(
        yaml.safe_dump(fuzzy_payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    fuzzy_base = [
        "compare",
        "--left",
        str(fuzzy_dir / "left.csv"),
        "--right",
        str(fuzzy_dir / "right.csv"),
        "--config",
        str(forced_config),
    ]
    assert _invoke(fuzzy_base).exit_code == 2
    overridden = _invoke([*fuzzy_base, "--no-stream"])
    assert overridden.exit_code == 0


@pytest.mark.slow
def test_streaming_large_csv_200k(tmp_path: Path) -> None:
    row_count = 200_000
    header = "order_id,status,amount\n"
    body = "".join(f"ORD-{index:08d},PAID,{index % 1000}.00\n" for index in range(row_count))
    left = _write_csv(tmp_path / "left.csv", header + body)
    right = _write_csv(tmp_path / "right.csv", header + body + "ORD-EXTRA,PAID,1.00\n")
    config = _base_config(
        key="order_id",
        comparison={"abs_tolerance": 0, "decimal_places": None},
    )

    started = time.perf_counter()
    run = _run_pair(left, right, config, engine="stream")
    elapsed = time.perf_counter() - started

    assert run.left_table.frame.empty
    assert run.result.total_rows_left == row_count
    assert run.result.total_rows_right == row_count + 1
    assert run.result.matched_rows == row_count
    assert len(run.result.added) == 1
    assert run.result.added[0].key == "ORD-EXTRA"
    assert run.result.total_amount_delta == pytest.approx(1.0)
    assert elapsed < 120.0
