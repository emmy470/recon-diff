from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from openpyxl import Workbook

from recon_diff.errors import ConfigError
from recon_diff.gui_model import (
    CompareRequest,
    GuiController,
    MultiRequest,
    build_compare_options,
    build_multi_options,
    preview_tables,
)
from recon_diff.gui_preview import SAMPLE_COLUMNS, SAMPLE_ROWS, preview_table
from recon_diff.io.readers import read_table

BLOCKS = Path(__file__).resolve().parents[1] / "examples" / "blocks-recon"


def test_preview_examples_without_keys() -> None:
    entries = preview_tables(
        CompareRequest(left=str(BLOCKS / "left.xlsx"), right=str(BLOCKS / "right.xlsx"))
    )
    assert [
        (item.name, item.sheet, item.area, item.row_count, item.selected) for item in entries
    ] == [
        ("左表", "日报", "B4:D7", 3, True),
        ("左表", "日报", "F4:G7", 3, False),
        ("右表", "日报", "B4:D6", 2, True),
        ("右表", "日报", "F4:G6", 2, False),
    ]
    for entry in entries:
        loaded = read_table(entry.path, sheet=entry.sheet, block=entry.anchor)
        assert entry.sheets == tuple(loaded.sheets)
        assert entry.columns == tuple(loaded.columns)
        assert entry.row_count == loaded.row_count
        assert entry.sample == tuple(loaded.frame.itertuples(index=False, name=None))
    assert entries[0].columns == ("id", "amount", "note")
    assert entries[1].columns == ("sku", "qty")


@pytest.mark.parametrize("block", ["2", "$f$4"])
def test_preview_selector_matches_the_configured_reader(block: str) -> None:
    request = CompareRequest(
        left=str(BLOCKS / "left.xlsx"),
        right=str(BLOCKS / "right.xlsx"),
        config=str(BLOCKS / "config.yaml"),
        left_block=block,
        right_block="F5",
    )
    entries = preview_tables(request)
    assert [item.anchor for item in entries if item.selected] == ["F4"]
    assert "F5" in entries[2].error
    assert [(item.sheet, item.anchor) for item in entries[3:]] == [("日报", "B4"), ("日报", "F4")]
    assert entries[2].sheets == entries[3].sheets
    assert "无法识别" in preview_table("左表", BLOCKS / "left.xlsx", block="abc")[0].error


def test_preview_yaml_and_manual_sheet_override_for_both_modes(tmp_path: Path) -> None:
    book = Workbook()
    book.active.title = "空表"
    daily = book.create_sheet("日报")
    daily.append([None, "id", "amount", None, "id", "amount"])
    daily.append([None, "K1", 100, None, "K1", 300])
    monthly = book.create_sheet("月报")
    monthly.append(["id", "amount"])
    monthly.append(["K1", 300])
    path = tmp_path / "data.xlsx"
    book.save(path)
    config = tmp_path / "config.yaml"
    config.write_text(
        "left: {sheet: 1, block: E1}\nright: {sheet: 日报, block: E1}\nkey: {columns: [id]}\n",
        encoding="utf-8",
    )
    configured = CompareRequest(left=str(path), right=str(path), config=str(config))
    assert [item.anchor for item in preview_tables(configured) if item.selected] == ["E1", "E1"]
    changed = replace(configured, left_sheet="月报")
    selected = [item for item in preview_tables(changed) if item.selected]
    assert [(item.sheet, item.area) for item in selected] == [("月报", "A1:B2"), ("日报", "E1:F2")]
    assert build_compare_options(changed).left_block == "auto"
    assert GuiController().run(changed).result.unchanged_rows == 1
    assert build_compare_options(configured).left_block == "E1"
    multi = MultiRequest(
        inputs=f"BI={path};DW={path}",
        sheets=(("BI", "月报"), ("DW", "日报")),
        blocks="DW=2",
        key="id",
    )
    assert [
        (item.name, item.sheet, item.anchor) for item in preview_tables(multi) if item.selected
    ] == [("BI", "月报", "A1"), ("DW", "日报", "E1")]
    assert GuiController().run_multi(multi).agree_keys == 1
    for sheet in (None, "缺失", 14):
        failed = preview_table("BI", path, sheet=sheet)[0]
        assert failed.error and failed.sheets == ("空表", "日报", "月报")
    assert preview_table("BI", path, sheet="月报", block="none")[0].area == "A1:B2"


def test_preview_one_party_before_multi_reconciliation() -> None:
    assert not preview_tables(MultiRequest())
    request = MultiRequest(inputs=f"BI={BLOCKS / 'left.xlsx'}", by_block=True)
    entries = preview_tables(request)
    assert [item.anchor for item in entries] == ["B4", "F4"]
    assert not any(item.selected for item in entries)
    with pytest.raises(ConfigError, match="至少需要 2"):
        build_multi_options(replace(request, key="id"))


def test_error_only_sheet_keeps_headers_and_other_input(tmp_path: Path) -> None:
    book = Workbook()
    book.active.append([None, "id", "id"])
    book.active.append([None, "K1", 1])
    book.active.append([None, "K2", 2])
    path = tmp_path / "invalid.xlsx"
    book.save(path)
    bad, good = preview_tables(CompareRequest(left=str(path), right=str(BLOCKS / "right.tsv")))
    assert bad.area == "B1:C3" and bad.row_count == 2 and bad.columns == ("id", "id")
    assert "列名重复" in bad.error and bad.sheets == (book.active.title,)
    assert good.area == "B4:D6" and not good.error
    path.write_bytes(b"not an xlsx archive")
    assert "无法读取 Excel" in preview_table("BI", path)[0].error


@pytest.mark.parametrize("source", ["left.csv", "right.tsv"])
def test_delimited_preview_counts_logical_records(source: str) -> None:
    entry = preview_table("BI", BLOCKS / source)[0]
    assert entry.area == "B4:D6" and entry.row_count == 2
    assert entry.sample[0][:2] == ("K1", "100")
    assert entry.sample[0][2].splitlines() == ["一行", "两行"]
    assert preview_table("BI", BLOCKS / source, block="none")[0].error


def test_preview_uses_delimited_config_and_reports_bad_header(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("前言\n|编号|数额\n|甲|20\n", encoding="gbk")
    config = tmp_path / "config.yaml"
    config.write_text("left: {delimiter: '|', encoding: gbk}\n", encoding="utf-8")
    request = CompareRequest(left=str(path), config=str(config))
    entry = preview_tables(request)[0]
    assert entry.columns == ("编号", "数额") and entry.sample == (("甲", "20"),)
    assert entry.area == "B2:C3"
    path.write_text("前言\n|编号|编号\n|甲|20\n", encoding="gbk")
    error = preview_tables(request)[0].error
    assert "B2" in error and "列名重复" in error


def test_preview_bounds_samples_but_validates_past_first_batch(tmp_path: Path) -> None:
    path = tmp_path / "large.csv"
    columns = [f"col{index}" for index in range(SAMPLE_COLUMNS + 2)]
    row = ",".join(["长" * 200, *columns[1:]]) + "\n"
    path.write_text(",".join(columns) + "\n" + row * 2050, encoding="utf-8")
    entry = preview_table("BI", path)[0]
    assert entry.row_count == 2050 and entry.area == "A1:AX2051"
    assert len(entry.sample) == SAMPLE_ROWS and len(entry.sample[0]) == SAMPLE_COLUMNS
    assert entry.sample[0][0] == "长" * 159 + "…"
    assert entry.columns == tuple(columns)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("missing,fields\n")
    assert "第 2052 行" in preview_table("BI", path)[0].error


def test_preview_read_only_duckdb_and_parquet(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    database = tmp_path / "test.duckdb"
    parquet = tmp_path / "test.parquet"
    with duckdb.connect(str(database)) as conn:
        conn.execute("CREATE TABLE sales AS SELECT 'K1' AS id, 7 AS amount")
        conn.execute("COPY sales TO ? (FORMAT PARQUET)", [str(parquet)])
    request = CompareRequest(left=str(database), left_table="sales", right=str(parquet))
    entries = preview_tables(request)
    for item in entries:
        assert item.area == "整表" and item.row_count == 1 and item.selected
        assert item.sample == (("K1", "7"),)
    assert preview_table("BI", database)[0].error
    assert preview_table("BI", parquet, block="A1")[0].error
