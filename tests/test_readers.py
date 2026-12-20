from __future__ import annotations

import codecs
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook

from recon_diff.errors import InputError
from recon_diff.io.readers import LoadedTable, detect_encoding, read_table


def _write_xlsx(path: Path, sheets: dict[str, list[list[Any]]]) -> Path:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title=title)
        for row in rows:
            sheet.append(row)
    workbook.save(path)
    return path


# ---------------------------------------------------------------------------
# detect_encoding
# ---------------------------------------------------------------------------


def test_detect_encoding_variants() -> None:
    assert detect_encoding("订单号,金额\n".encode()) == ("utf-8", False)
    assert detect_encoding(codecs.BOM_UTF8 + "订单号".encode()) == ("utf-8-sig", True)
    assert detect_encoding("订单号,金额\n".encode("utf-16")) == ("utf-16", True)
    assert detect_encoding(codecs.BOM_UTF16_BE + "订单号".encode("utf-16-be")) == ("utf-16", True)
    assert detect_encoding(b"\xcd\xcb\xbf\xee\n") == ("gb18030", False)


def test_detect_encoding_rejects_unknown_bytes() -> None:
    with pytest.raises(ValueError, match="无法识别文件编码"):
        detect_encoding(b"\x80")


# ---------------------------------------------------------------------------
# CSV / TSV 正常路径
# ---------------------------------------------------------------------------


def test_read_utf8_csv_keeps_all_cells_as_strings(tmp_path: Path) -> None:
    path = tmp_path / "left.csv"
    path.write_text(
        "order_id,amount,created_at\nA001,12.50,2026-11-01 10:00:00\nA002,007,2026-11-02\n",
        encoding="utf-8",
    )

    table = read_table(path)

    assert isinstance(table, LoadedTable)
    assert table.columns == ["order_id", "amount", "created_at"]
    assert table.row_count == 2
    assert table.format == "csv"
    assert table.encoding == "utf-8"
    assert table.delimiter == ","
    assert table.bom is False
    assert table.sheet is None
    assert table.sheets == []
    assert table.path == str(path)
    assert table.frame.to_dict("records") == [
        {"order_id": "A001", "amount": "12.50", "created_at": "2026-11-01 10:00:00"},
        {"order_id": "A002", "amount": "007", "created_at": "2026-11-02"},
    ]
    assert all(isinstance(value, str) for value in table.frame.iloc[0].tolist())
    meta = table.meta()
    assert meta["format"] == "csv"
    assert meta["rows"] == 2
    assert meta["columns"] == ["order_id", "amount", "created_at"]
    assert meta["encoding"] == "utf-8"
    assert meta["delimiter"] == ","
    assert meta["bom"] is False


def test_read_utf8_bom_csv(tmp_path: Path) -> None:
    path = tmp_path / "bom.csv"
    path.write_bytes(codecs.BOM_UTF8 + "订单号,金额\nA001,12.50\n".encode())

    table = read_table(path)

    assert table.columns == ["订单号", "金额"]
    assert table.encoding == "utf-8-sig"
    assert table.bom is True
    assert table.frame.to_dict("records") == [{"订单号": "A001", "金额": "12.50"}]


def test_read_gbk_csv_detected_as_gb18030(tmp_path: Path) -> None:
    path = tmp_path / "gbk.csv"
    path.write_bytes("订单号,金额\nA001,12.50\n".encode("gbk"))

    table = read_table(path)

    assert table.columns == ["订单号", "金额"]
    assert table.encoding == "gb18030"
    assert table.bom is False
    assert table.frame.to_dict("records") == [{"订单号": "A001", "金额": "12.50"}]


def test_read_utf16_csv(tmp_path: Path) -> None:
    path = tmp_path / "utf16.csv"
    path.write_bytes("订单号,金额\nA001,12.50\n".encode("utf-16"))

    table = read_table(path)

    assert table.columns == ["订单号", "金额"]
    assert table.encoding == "utf-16"
    assert table.bom is True
    assert table.frame.to_dict("records") == [{"订单号": "A001", "金额": "12.50"}]


def test_read_tsv_default_delimiter(tmp_path: Path) -> None:
    path = tmp_path / "left.tsv"
    path.write_text("order_id\tamount\nA001\t12.50\n", encoding="utf-8")

    table = read_table(path)

    assert table.format == "tsv"
    assert table.delimiter == "\t"
    assert table.columns == ["order_id", "amount"]
    assert table.frame.to_dict("records") == [{"order_id": "A001", "amount": "12.50"}]


@pytest.mark.parametrize("delimiter", [";", "|"])
def test_sniff_semicolon_and_pipe_delimiters(tmp_path: Path, delimiter: str) -> None:
    path = tmp_path / "sniff.csv"
    path.write_text(f"a{delimiter}b{delimiter}c\n1{delimiter}2{delimiter}3\n", encoding="utf-8")

    table = read_table(path)

    assert table.delimiter == delimiter
    assert table.columns == ["a", "b", "c"]
    assert table.frame.to_dict("records") == [{"a": "1", "b": "2", "c": "3"}]


def test_explicit_encoding_and_delimiter_override_detection(tmp_path: Path) -> None:
    path = tmp_path / "explicit.csv"
    path.write_bytes("编号|金额\nA001|12.50\n".encode("gbk"))

    table = read_table(path, encoding="gbk", delimiter="|")

    assert table.encoding == "gbk"
    assert table.delimiter == "|"
    assert table.columns == ["编号", "金额"]
    assert table.frame.to_dict("records") == [{"编号": "A001", "金额": "12.50"}]


def test_explicit_utf8_on_bom_file_strips_bom_from_header(tmp_path: Path) -> None:
    path = tmp_path / "bom_explicit.csv"
    path.write_bytes(codecs.BOM_UTF8 + b" order_id , amount \nA001,12.50\n")

    table = read_table(path, encoding="utf-8")

    assert table.columns == ["order_id", "amount"]
    assert table.encoding == "utf-8"
    assert table.bom is True
    assert table.frame.to_dict("records") == [{"order_id": "A001", "amount": "12.50"}]


def test_header_only_csv(tmp_path: Path) -> None:
    path = tmp_path / "header_only.csv"
    path.write_text("a,b\n", encoding="utf-8")

    table = read_table(path)

    assert table.columns == ["a", "b"]
    assert table.row_count == 0
    assert table.frame.empty
    assert table.meta()["rows"] == 0


def test_empty_values_are_preserved_as_empty_strings(tmp_path: Path) -> None:
    path = tmp_path / "empty_values.csv"
    path.write_text("a,b,c\n1,,\n,2,\nNA,null,nil\n", encoding="utf-8")

    table = read_table(path)

    assert table.frame.to_dict("records") == [
        {"a": "1", "b": "", "c": ""},
        {"a": "", "b": "2", "c": ""},
        {"a": "NA", "b": "null", "c": "nil"},
    ]
    assert table.frame.loc[0, "b"] == ""
    assert table.frame.loc[0, "c"] == ""


def test_header_whitespace_and_bom_are_stripped(tmp_path: Path) -> None:
    path = tmp_path / "spaces.csv"
    path.write_bytes(codecs.BOM_UTF8 + b" order_id , amount \nA001,12.50\n")

    table = read_table(path)

    assert table.columns == ["order_id", "amount"]
    assert table.frame.to_dict("records") == [{"order_id": "A001", "amount": "12.50"}]


def test_quoted_fields_with_commas_and_newlines(tmp_path: Path) -> None:
    path = tmp_path / "quoted.csv"
    path.write_text(
        'order_id,note,amount\nA001,"x,y",12.50\nA002,"line1\nline2",3.00\n',
        encoding="utf-8",
    )

    table = read_table(path)
    records = table.frame.to_dict("records")

    assert table.row_count == 2
    assert records[0] == {"order_id": "A001", "note": "x,y", "amount": "12.50"}
    assert records[1]["order_id"] == "A002"
    assert records[1]["note"].splitlines() == ["line1", "line2"]
    assert records[1]["amount"] == "3.00"


def test_blank_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "blank_lines.csv"
    path.write_text("a,b\n1,2\n\n   \n3,4\n", encoding="utf-8")

    table = read_table(path)

    assert table.frame.to_dict("records") == [{"a": "1", "b": "2"}, {"a": "3", "b": "4"}]


# ---------------------------------------------------------------------------
# CSV / TSV 错误路径
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("content", ["", "\n\n", "   \n\t\n"])
def test_empty_csv_file(tmp_path: Path, content: str) -> None:
    path = tmp_path / "empty.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_table(path)

    assert "文件为空" in str(exc_info.value)
    assert exc_info.value.path == str(path)


def test_csv_header_of_only_commas_reports_empty_column_name(tmp_path: Path) -> None:
    path = tmp_path / "only_sep.csv"
    path.write_text(",,\n", encoding="utf-8")

    with pytest.raises(InputError, match="第 1 列的列名为空"):
        read_table(path)


def test_undecodable_bytes_raise_input_error(tmp_path: Path) -> None:
    path = tmp_path / "unknown_encoding.csv"
    path.write_bytes(b"\x80\x81,abc\n")

    with pytest.raises(InputError) as exc_info:
        read_table(path)

    assert "无法识别文件编码" in str(exc_info.value)


@pytest.mark.parametrize("encoding", ["ascii", "no-such-codec"])
def test_explicit_encoding_failure(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "chinese.csv"
    path.write_text("订单号,金额\nA001,12.50\n", encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_table(path, encoding=encoding)

    message = str(exc_info.value)
    assert f"按编码 {encoding} 解码失败" in message


def test_explicit_multichar_delimiter_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("a::b\n1::2\n", encoding="utf-8")

    with pytest.raises(InputError, match="delimiter 必须是单个字符"):
        read_table(path, delimiter="::")


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("a,b\n1,2,3\n", "第 2 行有 3 个字段，与表头 2 列不一致"),
        ("a,b,c\n1,2\n", "第 2 行有 2 个字段，与表头 3 列不一致"),
        ('a,b\n"x\ny",2\n1\n', "第 4 行有 1 个字段，与表头 2 列不一致"),
    ],
)
def test_inconsistent_field_counts_are_rejected(
    tmp_path: Path, content: str, fragment: str
) -> None:
    path = tmp_path / "ragged.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_table(path)

    assert fragment in str(exc_info.value)
    assert exc_info.value.path == str(path)


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("a,,b\n1,2,3\n", "第 2 列的列名为空"),
        ("a,b,\n1,2,3\n", "第 3 列的列名为空"),
        ("Unnamed: 0,b\n1,2\n", "第 1 列的列名为空"),
    ],
)
def test_empty_header_name_is_rejected(tmp_path: Path, content: str, fragment: str) -> None:
    path = tmp_path / "empty_header.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_table(path)

    assert fragment in str(exc_info.value)


def test_duplicate_headers_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "dup_header.csv"
    path.write_text("a,b,a\n1,2,3\n", encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_table(path)

    assert "列名重复: a" in str(exc_info.value)
    assert exc_info.value.path == str(path)


def test_missing_file_directory_and_unsupported_suffix(tmp_path: Path) -> None:
    with pytest.raises(InputError) as exc_info:
        read_table(tmp_path / "missing.csv")
    assert "文件不存在" in str(exc_info.value)

    with pytest.raises(InputError) as exc_info:
        read_table(tmp_path)
    assert "路径是目录，不是文件" in str(exc_info.value)

    txt = tmp_path / "data.txt"
    txt.write_text("a,b\n", encoding="utf-8")
    with pytest.raises(InputError) as exc_info:
        read_table(txt)
    assert "不支持的文件类型 '.txt'" in str(exc_info.value)
    assert exc_info.value.path == str(txt)

    no_suffix = tmp_path / "data"
    no_suffix.write_text("a,b\n", encoding="utf-8")
    with pytest.raises(InputError) as exc_info:
        read_table(no_suffix)
    assert "(无扩展名)" in str(exc_info.value)
    assert exc_info.value.exit_code == 2


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------


def test_read_xlsx_default_first_sheet_and_string_values(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "right.xlsx",
        {
            "汇总": [
                ["order_id", "amount", "created_at"],
                ["A001", 12.5, "2026-11-01 10:00:00"],
                ["A002", 100, None],
            ],
            "其他": [["x"], [1]],
        },
    )

    table = read_table(path)

    assert table.format == "xlsx"
    assert table.sheet == "汇总"
    assert table.sheets == ["汇总", "其他"]
    assert table.encoding is None
    assert table.delimiter is None
    assert table.bom is False
    assert table.columns == ["order_id", "amount", "created_at"]
    assert table.row_count == 2
    assert table.frame.to_dict("records") == [
        {"order_id": "A001", "amount": "12.5", "created_at": "2026-11-01 10:00:00"},
        {"order_id": "A002", "amount": "100", "created_at": ""},
    ]
    assert all(isinstance(value, str) for value in table.frame.iloc[0].tolist())
    meta = table.meta()
    assert meta["sheet"] == "汇总"
    assert meta["sheets"] == ["汇总", "其他"]
    assert meta["rows"] == 2


def test_read_xlsx_by_sheet_name_and_index(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "multi.xlsx",
        {
            "汇总": [["a"], ["1"]],
            "明细": [["x", "y"], ["2", "3"]],
        },
    )

    by_name = read_table(path, sheet="明细")
    assert by_name.sheet == "明细"
    assert by_name.columns == ["x", "y"]
    assert by_name.frame.to_dict("records") == [{"x": "2", "y": "3"}]

    by_index = read_table(path, sheet=1)
    assert by_index.sheet == "明细"
    assert by_index.frame.to_dict("records") == [{"x": "2", "y": "3"}]

    first = read_table(path, sheet=0)
    assert first.sheet == "汇总"
    assert first.frame.to_dict("records") == [{"a": "1"}]


def test_read_xlsx_missing_sheet_and_out_of_range(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "multi.xlsx",
        {"汇总": [["a"], ["1"]], "明细": [["x"], ["2"]]},
    )

    with pytest.raises(InputError) as exc_info:
        read_table(path, sheet="不存在")
    message = str(exc_info.value)
    assert "工作表 '不存在' 不存在" in message
    assert "汇总" in message
    assert "明细" in message

    with pytest.raises(InputError, match="工作表索引 5 超出范围"):
        read_table(path, sheet=5)

    with pytest.raises(InputError, match="超出范围"):
        read_table(path, sheet=-1)


def test_read_xlsx_empty_sheet(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "empty_sheet.xlsx",
        {"Sheet": [], "数据": [["a"], ["1"]]},
    )

    with pytest.raises(InputError) as exc_info:
        read_table(path)
    assert "工作表 'Sheet' 为空" in str(exc_info.value)

    table = read_table(path, sheet="数据")
    assert table.sheet == "数据"
    assert table.frame.to_dict("records") == [{"a": "1"}]


def test_read_xlsx_header_only(tmp_path: Path) -> None:
    path = _write_xlsx(tmp_path / "header_only.xlsx", {"S": [["a", "b"]]})

    table = read_table(path)

    assert table.columns == ["a", "b"]
    assert table.row_count == 0


def test_read_xlsx_duplicate_header(tmp_path: Path) -> None:
    path = _write_xlsx(tmp_path / "dup.xlsx", {"S": [["a", "a"], [1, 2]]})

    with pytest.raises(InputError, match="列名重复: a"):
        read_table(path)


def test_read_xlsx_empty_header_cell(tmp_path: Path) -> None:
    path = _write_xlsx(tmp_path / "empty_header.xlsx", {"S": [["a", None, "c"], [1, 2, 3]]})

    with pytest.raises(InputError, match="第 2 列的列名为空"):
        read_table(path)


def test_read_xlsx_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"this is not a zip file")

    with pytest.raises(InputError) as exc_info:
        read_table(path)

    assert "无法读取 Excel 文件" in str(exc_info.value)
    assert exc_info.value.path == str(path)
