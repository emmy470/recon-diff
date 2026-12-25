from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from openpyxl import Workbook
from rich.console import Console
from typer.testing import CliRunner
from typer.testing import Result as CliResult

from recon_diff.cli import app
from recon_diff.config import ReconConfig, resolve_compare_options
from recon_diff.errors import ConfigError, InputError
from recon_diff.io.blocks import (
    BlockSelector,
    blocks_with_metadata,
    cell_text,
    detect_block_regions,
    effective_table_blocks,
    extract_table_blocks,
    normalize_grid,
    parse_block_selector,
)
from recon_diff.io.readers import (
    LoadedTable,
    read_table,
    read_table_blocks,
    read_table_blocks_with_errors,
)
from recon_diff.io.writers import (
    MULTI_REPORT_FILENAMES,
    build_multi_payload,
    write_multi_reports,
)
from recon_diff.multi import (
    MultiBlockResult,
    MultiInput,
    parse_multi_inputs,
    run_multi_blocks,
)
from recon_diff.report.multi import (
    multi_block_overview_rows,
    multi_block_scope_rows,
    multi_block_summary,
    render_multi_blocks_console,
    render_multi_blocks_html,
    render_multi_blocks_markdown,
)

runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "160"}


def _invoke(args: list[str]) -> CliResult:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _write_cells(path: Path, cells: dict[tuple[int, int], Any], *, sheet: str = "数据") -> Path:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet
    for (row, column), value in cells.items():
        worksheet.cell(row=row, column=column, value=value)
    workbook.save(path)
    return path


def _non_a1_workbook(path: Path) -> Path:
    return _write_cells(
        path,
        {
            (2, 3): "2026年销售报表",
            (3, 3): "id",
            (3, 4): "amount",
            (3, 5): "note",
            (4, 3): "K1",
            (4, 4): 100,
            (4, 5): "正常",
            (5, 3): "K2",
            (5, 4): 200,
        },
    )


def _multi_block_workbook(
    path: Path,
    *,
    amount_k2: int = 200,
    qty_s2: int = 20,
    include_right: bool = True,
    drop_s1: bool = False,
) -> Path:
    cells: dict[tuple[int, int], Any] = {
        (2, 2): "id",
        (2, 3): "amount",
        (3, 2): "K1",
        (3, 3): 100,
        (4, 2): "K2",
        (4, 3): amount_k2,
    }
    if include_right:
        cells.update(
            {
                (2, 5): "sku",
                (2, 6): "qty",
            }
        )
        if drop_s1:
            cells.update({(3, 5): "S2", (3, 6): qty_s2})
        else:
            cells.update(
                {
                    (3, 5): "S1",
                    (3, 6): 10,
                    (4, 5): "S2",
                    (4, 6): qty_s2,
                }
            )
    return _write_cells(path, cells)


def _d30_workbook(
    path: Path,
    *,
    second_amount: int = 10,
    second_header: tuple[str, ...] = ("id", "amount"),
    second_row: tuple[Any, ...] | None = None,
    include_second: bool = True,
    sheet: str = "日报",
) -> Path:
    cells: dict[tuple[int, int], Any] = {
        (4, 2): "id",
        (4, 3): "amount",
        (5, 2): "K1",
        (5, 3): 100,
    }
    if include_second:
        for offset, value in enumerate(second_header):
            cells[(4, 6 + offset)] = value
        row = second_row if second_row is not None else ("K2", second_amount)
        for offset, value in enumerate(row):
            cells[(5, 6 + offset)] = value
    return _write_cells(path, cells, sheet=sheet)


def _multi_by_block_cli(left: Path, right: Path) -> CliResult:
    return _invoke(
        [
            "multi",
            "--input",
            f"A={left}",
            "--input",
            f"B={right}",
            "--key",
            "id",
            "--value",
            "amount",
            "--by-block",
            "--format",
            "json",
        ]
    )


# ---------------------------------------------------------------------------
# 数据块基础算法
# ---------------------------------------------------------------------------


def test_parse_block_selector_variants_and_errors() -> None:
    assert parse_block_selector(None).canonical == "auto"
    assert parse_block_selector(" AUTO ").canonical == "auto"
    assert parse_block_selector("none").canonical == "none"
    assert parse_block_selector(2).canonical == "2"
    assert parse_block_selector("$c$3").canonical == "C3"
    assert parse_block_selector("AA10").row == 10
    assert parse_block_selector("AA10").column == 27
    for bad in ("", "0", "-1", "A0", "bad", "XFE1", True):
        with pytest.raises(ValueError):
            parse_block_selector(bad)


def test_cell_text_and_normalize_grid() -> None:
    assert cell_text(None) == ""
    assert cell_text(float("nan")) == ""
    assert cell_text(12.5) == "12.5"
    assert cell_text("  x  ") == "  x  "
    grid = normalize_grid([["a"], ["b", None, 3]])
    assert grid == [["a", "", ""], ["b", "", "3"]]
    assert normalize_grid([]) == []
    assert normalize_grid([[]]) == []


def test_detect_block_regions_splits_rows_and_columns() -> None:
    grid = [
        ["A", "B", "", "C", ""],
        ["1", "2", "", "3", ""],
        ["", "", "", "", ""],
        ["D", "E", "", "", ""],
        ["4", "5", "", "", ""],
    ]
    regions = detect_block_regions(grid)
    assert [(r.min_row, r.min_col, r.max_row, r.max_col) for r in regions] == [
        (0, 0, 1, 1),
        (0, 3, 1, 3),
        (3, 0, 4, 1),
    ]
    joined = detect_block_regions(grid, split_columns=False)
    assert [(r.min_row, r.min_col, r.max_row, r.max_col) for r in joined] == [
        (0, 0, 1, 3),
        (3, 0, 4, 1),
    ]
    assert detect_block_regions([]) == []
    assert detect_block_regions([["", ""]]) == []


def test_extract_table_blocks_header_inference_and_errors(tmp_path: Path) -> None:
    path = tmp_path / "grid.xlsx"
    grid = [
        ["", "", "", ""],
        ["", "说明文字", "", ""],
        ["", "id", "amount", ""],
        ["", "K1", "100", ""],
    ]
    blocks, errors = extract_table_blocks(grid, path=str(path))
    assert errors == []
    assert len(blocks) == 1
    block = blocks[0]
    assert (block.anchor, block.header_row, block.start_col, block.end_row, block.end_col) == (
        "B3",
        3,
        2,
        4,
        3,
    )
    assert block.has_data is True
    assert list(block.columns) == ["id", "amount"]
    entries = blocks_with_metadata(blocks)
    assert [(index, total, item.anchor) for index, total, item in entries] == [(1, 1, "B3")]

    invalid_grid = [["id", "", "x"], ["1", "2", "3"]]
    invalid_blocks, invalid_errors = extract_table_blocks(invalid_grid, path=str(path))
    assert invalid_blocks == []
    assert invalid_errors and "第 2 列的列名为空" in str(invalid_errors[0])
    header_only = [["a", "b"]]
    only_blocks, _ = extract_table_blocks(header_only, path=str(path))
    assert len(only_blocks) == 1
    assert only_blocks[0].has_data is False
    assert effective_table_blocks(only_blocks) == only_blocks


# ---------------------------------------------------------------------------
# XLSX / CSV 读取
# ---------------------------------------------------------------------------


def test_read_xlsx_non_a1_with_title_and_metadata(tmp_path: Path) -> None:
    path = _non_a1_workbook(tmp_path / "non_a1.xlsx")

    table = read_table(path)

    assert table.columns == ["id", "amount", "note"]
    assert table.frame.to_dict("records") == [
        {"id": "K1", "amount": "100", "note": "正常"},
        {"id": "K2", "amount": "200", "note": ""},
    ]
    assert table.block_anchor == "C3"
    assert table.block_index == 1
    assert table.block_count == 1
    assert table.block_start_row == 3
    assert table.block_start_col == 3
    assert table.block_end_row == 5
    assert table.block_end_col == 5
    block_meta = table.meta()["block"]
    assert block_meta["anchor"] == "C3"
    assert block_meta["start_row"] == 3 and block_meta["start_column"] == 3


def test_read_xlsx_multiple_blocks_selectors_and_metadata(tmp_path: Path) -> None:
    path = _write_cells(
        tmp_path / "blocks.xlsx",
        {
            (2, 2): "id",
            (2, 3): "amount",
            (3, 2): "K1",
            (3, 3): 100,
            (2, 5): "sku",
            (2, 6): "qty",
            (3, 5): "S1",
            (3, 6): 10,
            (6, 2): "id",
            (6, 3): "amount",
            (7, 2): "K1",
            (7, 3): 150,
        },
    )

    first = read_table(path)
    assert first.block_anchor == "B2"
    assert first.columns == ["id", "amount"]
    assert (first.block_index, first.block_count) == (1, 3)

    second = read_table(path, block=2)
    assert second.block_anchor == "E2"
    assert second.columns == ["sku", "qty"]
    assert second.block_index == 2
    assert second.frame.to_dict("records") == [{"sku": "S1", "qty": "10"}]

    third = read_table(path, block="B6")
    assert third.block_anchor == "B6"
    assert third.frame.to_dict("records") == [{"id": "K1", "amount": "150"}]

    all_blocks = read_table_blocks(path)
    assert [table.block_anchor for table in all_blocks] == ["B2", "E2", "B6"]
    assert [table.meta()["block"]["count"] for table in all_blocks] == [3, 3, 3]


def test_read_xlsx_prefers_data_block_over_header_only_note(tmp_path: Path) -> None:
    path = _write_cells(
        tmp_path / "note.xlsx",
        {
            (1, 1): "说明",
            (1, 2): "仅标题",
            (3, 1): "id",
            (3, 2): "amount",
            (4, 1): "K1",
            (4, 2): 100,
        },
    )
    table = read_table(path)
    assert table.block_anchor == "A3"
    assert table.columns == ["id", "amount"]
    blocks = read_table_blocks(path)
    assert [block.block_anchor for block in blocks] == ["A3"]


def test_read_xlsx_header_only_and_block_errors(tmp_path: Path) -> None:
    header_only = _write_cells(tmp_path / "header_only.xlsx", {(1, 1): "a", (1, 2): "b"})
    table = read_table(header_only)
    assert table.columns == ["a", "b"]
    assert table.row_count == 0
    assert table.block_anchor == "A1"
    assert len(read_table_blocks(header_only)) == 1

    only_title = _write_cells(tmp_path / "title_only.xlsx", {(2, 2): "只有标题"})
    with pytest.raises(InputError, match="未识别到表格数据块"):
        read_table(only_title)

    path = tmp_path / "multi.xlsx"
    _write_cells(
        path,
        {
            (1, 1): "id",
            (1, 2): "amount",
            (2, 1): "K1",
            (2, 2): 100,
            (1, 4): "sku",
            (1, 5): "qty",
            (2, 4): "S1",
            (2, 5): 10,
        },
    )
    with pytest.raises(InputError, match="序号 9 超出范围"):
        read_table(path, block=9)
    with pytest.raises(InputError, match="未找到坐标 Z9"):
        read_table(path, block="Z9")
    with pytest.raises(InputError, match="无法识别的 block 选择器"):
        read_table(path, block="bad")


def test_read_xlsx_block_none_uses_legacy_header(tmp_path: Path) -> None:
    path = _write_cells(tmp_path / "title.xlsx", {(1, 1): "标题", (2, 1): "id", (2, 2): "amount"})
    with pytest.raises(InputError, match="列名为空"):
        read_table(path, block="none")

    normal = _write_cells(
        tmp_path / "normal.xlsx", {(1, 1): "id", (1, 2): "amount", (2, 1): "K1", (2, 2): 10}
    )
    table = read_table(normal, block="none")
    assert table.frame.to_dict("records") == [{"id": "K1", "amount": "10"}]
    assert table.meta()["block"] is None


def test_read_csv_non_a1_title_and_prefixed_columns(tmp_path: Path) -> None:
    path = tmp_path / "title.csv"
    path.write_text("\n\n销售报表\nid,amount\nK1,100\nK2,200\n", encoding="utf-8")
    table = read_table(path)
    assert table.columns == ["id", "amount"]
    assert table.frame.to_dict("records") == [
        {"id": "K1", "amount": "100"},
        {"id": "K2", "amount": "200"},
    ]
    assert table.block_anchor == "A4"
    assert (table.block_index, table.block_count) == (1, 1)

    prefixed = tmp_path / "prefixed.csv"
    prefixed.write_text(",,id,amount,,\n,,K1,100,,\n", encoding="utf-8")
    table = read_table(prefixed)
    assert table.columns == ["id", "amount"]
    assert table.block_start_col == 3
    assert table.block_end_col == 4
    assert table.frame.to_dict("records") == [{"id": "K1", "amount": "100"}]

    assert read_table(prefixed, block="C1").columns == ["id", "amount"]
    with pytest.raises(InputError, match="未找到坐标 D1"):
        read_table(prefixed, block="D1")
    with pytest.raises(InputError, match="仅识别到 1 个数据块"):
        read_table(prefixed, block=2)


def test_read_csv_title_and_semicolon_sniff(tmp_path: Path) -> None:
    path = tmp_path / "semi.csv"
    path.write_text("销售报表\na;b\n1;2\n", encoding="utf-8")
    table = read_table(path)
    assert table.delimiter == ";"
    assert table.columns == ["a", "b"]
    assert table.frame.to_dict("records") == [{"a": "1", "b": "2"}]


def test_read_csv_block_none_rejects_leading_title(tmp_path: Path) -> None:
    path = tmp_path / "title.csv"
    path.write_text("销售报表\nid,amount\nK1,100\n", encoding="utf-8")
    with pytest.raises(InputError, match="第 2 行有 2 个字段，与表头 1 列不一致"):
        read_table(path, block="none")


# ---------------------------------------------------------------------------
# compare / config 数据块选项
# ---------------------------------------------------------------------------


def test_config_block_validation_and_resolution() -> None:
    config = ReconConfig.model_validate(
        {
            "version": 1,
            "left": {"block": "c3"},
            "right": {"block": 2},
            "key": {"columns": ["id"]},
        }
    )
    assert config.left.block == "C3"
    assert config.right.block == "2"
    options = resolve_compare_options(
        config,
        left=Path("left.xlsx"),
        right=Path("right.xlsx"),
    )
    assert (options.left_block, options.right_block) == ("C3", "2")
    overridden = resolve_compare_options(
        config,
        left=Path("left.xlsx"),
        right=Path("right.xlsx"),
        left_block="F3",
        right_block="none",
    )
    assert (overridden.left_block, overridden.right_block) == ("F3", "none")
    with pytest.raises(ConfigError, match="--left-block 不能为空"):
        resolve_compare_options(
            config, left=Path("left.xlsx"), right=Path("right.xlsx"), left_block=" "
        )
    with pytest.raises(ConfigError, match="无法识别"):
        resolve_compare_options(
            config, left=Path("left.xlsx"), right=Path("right.xlsx"), right_block="bad"
        )
    with pytest.raises(Exception, match="无法识别"):
        ReconConfig.model_validate({"version": 1, "left": {"block": "bad"}})


def test_compare_cli_non_a1_and_block_selection(tmp_path: Path) -> None:
    left = _write_cells(
        tmp_path / "left.xlsx",
        {
            (2, 2): "订单报表",
            (3, 2): "id",
            (3, 3): "amount",
            (4, 2): "K1",
            (4, 3): 100,
            (4, 5): "id",
            (4, 6): "amount",
            (5, 5): "K1",
            (5, 6): 100,
            (6, 5): "K2",
            (6, 6): 200,
        },
    )
    right = _write_cells(
        tmp_path / "right.xlsx",
        {
            (2, 2): "订单报表",
            (3, 2): "id",
            (3, 3): "amount",
            (4, 2): "K1",
            (4, 3): 100,
            (4, 5): "id",
            (4, 6): "amount",
            (5, 5): "K1",
            (5, 6): 100,
            (6, 5): "K2",
            (6, 6): 250,
        },
    )
    auto = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert auto.exit_code == 0
    assert json.loads(auto.stdout)["diff_result"]["total_rows_left"] == 1

    selected = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--left-block",
            "E4",
            "--right-block",
            "E4",
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert selected.exit_code == 1
    diff = json.loads(selected.stdout)["diff_result"]
    assert diff["changed"][0]["key"] == "K2"
    assert diff["total_amount_delta"] == pytest.approx(50.0)

    bad = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--left-block",
            "bad",
            "--key",
            "id",
        ]
    )
    assert bad.exit_code == 2
    assert "无法识别" in bad.output


def test_compare_cli_config_block_and_stream_rejection(tmp_path: Path) -> None:
    left = _write_cells(
        tmp_path / "left.xlsx",
        {
            (1, 1): "id",
            (1, 2): "amount",
            (2, 1): "K1",
            (2, 2): 1,
            (1, 5): "id",
            (1, 6): "amount",
            (2, 5): "K1",
            (2, 6): 2,
        },
    )
    right = _write_cells(
        tmp_path / "right.xlsx",
        {
            (1, 1): "id",
            (1, 2): "amount",
            (2, 1): "K1",
            (2, 2): 1,
            (1, 5): "id",
            (1, 6): "amount",
            (2, 5): "K1",
            (2, 6): 3,
        },
    )
    config = tmp_path / "block.yaml"
    config.write_text(
        "version: 1\nleft:\n  block: E1\nright:\n  block: E1\nkey:\n  columns: [id]\n",
        encoding="utf-8",
    )
    result = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--config",
            str(config),
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout)["diff_result"]["total_amount_delta"] == pytest.approx(1.0)

    csv_left = tmp_path / "left.csv"
    csv_right = tmp_path / "right.csv"
    csv_left.write_text("id,amount\nK1,1\n", encoding="utf-8")
    csv_right.write_text("id,amount\nK1,2\n", encoding="utf-8")
    stream = _invoke(
        [
            "compare",
            "--left",
            str(csv_left),
            "--right",
            str(csv_right),
            "--left-block",
            "A1",
            "--key",
            "id",
            "--stream",
        ]
    )
    assert stream.exit_code == 2
    assert "流式引擎不支持" in stream.output


# ---------------------------------------------------------------------------
# multi 同位置数据块
# ---------------------------------------------------------------------------


def _three_block_parties(tmp_path: Path, **kwargs: Any) -> tuple[Path, Path, Path]:
    first = _multi_block_workbook(tmp_path / "a.xlsx", **kwargs)
    second = _multi_block_workbook(tmp_path / "b.xlsx", amount_k2=200, qty_s2=20)
    third = _multi_block_workbook(tmp_path / "c.xlsx", amount_k2=250, qty_s2=25, drop_s1=True)
    return first, second, third


def test_parse_multi_inputs_block_override_and_errors() -> None:
    parsed = parse_multi_inputs(["A=a.xlsx", "B=b.xlsx"], blocks=["A=c3", "B=2"])
    assert [(item.name, item.block) for item in parsed] == [("A", "C3"), ("B", "2")]
    with pytest.raises(ConfigError, match="VALUE 无法识别"):
        parse_multi_inputs(["A=a.xlsx", "B=b.xlsx"], blocks=["A=bad"])
    with pytest.raises(ConfigError, match="未知的参与方"):
        parse_multi_inputs(["A=a.xlsx", "B=b.xlsx"], blocks=["C=C3"])
    with pytest.raises(ConfigError, match="重复指定"):
        parse_multi_inputs(["A=a.xlsx", "B=b.xlsx"], blocks=["A=C3", "A=D3"])


def test_run_multi_blocks_same_position_with_per_block_keys(tmp_path: Path) -> None:
    first, second, third = _three_block_parties(tmp_path)
    result = run_multi_blocks(
        [MultiInput("A", first), MultiInput("B", second), MultiInput("C", third)],
        key_columns=["id"],
        block_key_columns={"E2": ["sku"]},
        block_value_columns={"E2": ["qty"]},
    )
    assert isinstance(result, MultiBlockResult)
    assert [block.anchor for block in result.blocks] == ["B2", "E2"]
    assert result.unmatched_blocks == []
    assert result.key_columns == ["id", "sku"]
    assert result.value_columns == ["amount", "qty"]
    assert result.has_differences is True
    left_block, right_block = result.blocks
    assert (left_block.result.total_keys, left_block.result.agree_keys) == (2, 1)
    assert (left_block.result.missing_keys, left_block.result.conflict_keys) == (0, 1)
    assert (right_block.result.total_keys, right_block.result.agree_keys) == (2, 0)
    assert (right_block.result.missing_keys, right_block.result.conflict_keys) == (1, 1)
    assert right_block.result.issues[0].key == "S2"
    assert right_block.result.issues[0].detail == "C：qty: 20 → 25（差额 +5.00）"

    payload = result.to_dict()
    assert payload["mode"] == "by_block"
    assert payload["summary"] == {
        "matched_blocks": 2,
        "unmatched_blocks": 0,
        "has_differences": True,
        "total_keys": 4,
        "agree_keys": 1,
        "missing_keys": 1,
        "conflict_keys": 2,
    }
    assert payload["blocks"][0]["anchor"] == "B2"
    json.dumps(payload, ensure_ascii=False)
    assert result.total_keys == 4
    assert result.agree_keys == 1
    assert result.missing_keys == 1
    assert result.conflict_keys == 2


def test_run_multi_blocks_unmatched_and_no_common_position(tmp_path: Path) -> None:
    first = _multi_block_workbook(tmp_path / "a.xlsx")
    second = _multi_block_workbook(tmp_path / "b.xlsx")
    third = _multi_block_workbook(tmp_path / "c.xlsx", include_right=False)
    result = run_multi_blocks(
        [MultiInput("A", first), MultiInput("B", second), MultiInput("C", third)],
        key_columns=["id"],
    )
    assert [block.anchor for block in result.blocks] == ["B2"]
    assert len(result.unmatched_blocks) == 1
    unmatched = result.unmatched_blocks[0]
    assert unmatched.anchor == "E2"
    assert unmatched.present_parties == ["A", "B"]
    assert unmatched.missing_parties == ["C"]
    assert result.has_differences is True
    assert "未对齐" in multi_block_summary(result)

    other = _write_cells(
        tmp_path / "other.xlsx",
        {(2, 8): "id", (2, 9): "amount", (3, 8): "K1", (3, 9): 100},
    )
    with pytest.raises(ConfigError, match="未找到所有参与方同位置的数据块"):
        run_multi_blocks(
            [MultiInput("A", first), MultiInput("B", other)],
            key_columns=["id"],
        )


def test_run_multi_blocks_errors(tmp_path: Path) -> None:
    first, second, _third = _three_block_parties(tmp_path)
    with pytest.raises(ConfigError, match="数据块 E2：.*缺少主键列: id"):
        run_multi_blocks(
            [MultiInput("A", first), MultiInput("B", second), MultiInput("C", _third)],
            key_columns=["id"],
        )
    with pytest.raises(ConfigError, match="不能与 --block 同时使用"):
        run_multi_blocks(
            [MultiInput("A", first, block="E2"), MultiInput("B", second)],
            key_columns=["id"],
        )
    with pytest.raises(ConfigError, match="不存在的数据块位置"):
        run_multi_blocks(
            [MultiInput("A", first), MultiInput("B", second)],
            key_columns=["id"],
            block_key_columns={"Z9": ["id"]},
        )


def test_d30_valid_same_position_blocks_detect_conflict(tmp_path: Path) -> None:
    left = _d30_workbook(tmp_path / "left.xlsx", second_amount=10)
    right = _d30_workbook(tmp_path / "right.xlsx", second_amount=20)
    result = _multi_by_block_cli(left, right)
    assert result.exit_code == 1
    payload = json.loads(result.stdout)["multi_result"]
    assert payload["summary"]["matched_blocks"] == 2
    assert payload["summary"]["unmatched_blocks"] == 0
    assert [block["anchor"] for block in payload["blocks"]] == ["B4", "F4"]
    assert payload["summary"]["conflict_keys"] == 1


def test_d30_invalid_header_on_either_side_returns_two_with_location(tmp_path: Path) -> None:
    valid = _d30_workbook(tmp_path / "valid.xlsx", second_amount=20)
    duplicate = _d30_workbook(tmp_path / "duplicate.xlsx", second_header=("id", "id"))

    left_result = _multi_by_block_cli(duplicate, valid)
    assert left_result.exit_code == 2
    assert "参与方 A" in left_result.output
    assert "工作表 '日报'" in left_result.output
    assert "F4" in left_result.output
    assert "列名重复: id" in left_result.output
    assert "参与方 B" not in left_result.output

    right_result = _multi_by_block_cli(valid, duplicate)
    assert right_result.exit_code == 2
    assert "参与方 B" in right_result.output
    assert "工作表 '日报'" in right_result.output
    assert "F4" in right_result.output
    assert "列名重复: id" in right_result.output
    assert "参与方 A" not in right_result.output


def test_d30_both_sides_invalid_report_all_locations(tmp_path: Path) -> None:
    left = _d30_workbook(tmp_path / "left.xlsx", second_header=("id", "id"))
    right = _d30_workbook(
        tmp_path / "right.xlsx",
        second_header=("id", "", "amount"),
        second_row=("K2", "x", 20),
    )
    result = _multi_by_block_cli(left, right)
    assert result.exit_code == 2
    output = result.output
    assert "参与方 A" in output and "参与方 B" in output
    assert output.count("工作表 '日报'") == 2
    assert output.count("数据块 F4") == 2
    assert "列名重复: id" in output
    assert "第 2 列的列名为空" in output


def test_d30_blank_header_name_returns_two_with_location(tmp_path: Path) -> None:
    valid = _d30_workbook(tmp_path / "valid.xlsx", second_amount=10)
    missing = _d30_workbook(
        tmp_path / "missing.xlsx",
        second_header=("id", "", "amount"),
        second_row=("K2", "x", 20),
    )
    result = _multi_by_block_cli(valid, missing)
    assert result.exit_code == 2
    assert "参与方 B" in result.output
    assert "工作表 '日报'" in result.output
    assert "F4" in result.output
    assert "第 2 列的列名为空" in result.output


def test_d30_all_valid_blocks_agree_returns_zero(tmp_path: Path) -> None:
    left = _d30_workbook(tmp_path / "left.xlsx", second_amount=10)
    right = _d30_workbook(tmp_path / "right.xlsx", second_amount=10)
    result = _multi_by_block_cli(left, right)
    assert result.exit_code == 0
    payload = json.loads(result.stdout)["multi_result"]
    assert payload["summary"]["matched_blocks"] == 2
    assert payload["summary"]["unmatched_blocks"] == 0
    assert payload["summary"]["has_differences"] is False


def test_d30_missing_block_with_common_block_returns_one(tmp_path: Path) -> None:
    left = _d30_workbook(tmp_path / "left.xlsx", second_amount=10)
    right = _d30_workbook(tmp_path / "right.xlsx", include_second=False)
    result = _multi_by_block_cli(left, right)
    assert result.exit_code == 1
    payload = json.loads(result.stdout)["multi_result"]
    assert payload["summary"]["matched_blocks"] == 1
    assert payload["summary"]["unmatched_blocks"] == 1
    assert [block["anchor"] for block in payload["blocks"]] == ["B4"]
    unmatched = payload["unmatched_blocks"][0]
    assert unmatched["anchor"] == "F4"
    assert unmatched["present_parties"] == ["A"]
    assert unmatched["missing_parties"] == ["B"]


def test_d30_no_common_block_returns_two(tmp_path: Path) -> None:
    left = _write_cells(
        tmp_path / "left.xlsx",
        {(4, 2): "id", (4, 3): "amount", (5, 2): "K1", (5, 3): 100},
        sheet="日报",
    )
    right = _write_cells(
        tmp_path / "right.xlsx",
        {(4, 6): "id", (4, 7): "amount", (5, 6): "K2", (5, 7): 20},
        sheet="日报",
    )
    result = _multi_by_block_cli(left, right)
    assert result.exit_code == 2
    assert "未找到所有参与方同位置的数据块" in result.output


def test_d30_explicit_valid_block_still_reconciles(tmp_path: Path) -> None:
    left = _d30_workbook(tmp_path / "left.xlsx", second_header=("id", "id"))
    right = _d30_workbook(tmp_path / "right.xlsx", second_header=("id", "id"))
    assert _multi_by_block_cli(left, right).exit_code == 2

    result = _invoke(
        [
            "multi",
            "--input",
            f"A={left}",
            "--input",
            f"B={right}",
            "--block",
            "A=B4",
            "--block",
            "B=B4",
            "--key",
            "id",
            "--value",
            "amount",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)["multi_result"]
    assert payload["total_keys"] == 1
    assert payload["agree_keys"] == 1
    assert read_table(left, block="B4").block_anchor == "B4"


def test_d30_invalid_block_metadata_and_header_only_region(tmp_path: Path) -> None:
    grid = [["", "", ""], ["", "", ""], ["", "id", "id"], ["", "K1", "2"]]
    blocks, errors = extract_table_blocks(grid, path=str(tmp_path / "grid.xlsx"))
    assert blocks == []
    assert len(errors) == 1
    assert (errors[0].anchor, errors[0].has_data, errors[0].reason) == (
        "B3",
        True,
        "列名重复: id",
    )

    path = _d30_workbook(
        tmp_path / "dup.xlsx",
        second_header=("id", "id"),
    )
    detailed = read_table_blocks_with_errors(path)
    assert detailed.sheet == "日报"
    assert [table.block_anchor for table in detailed.tables] == ["B4"]
    assert [(item.anchor, item.has_data, item.reason) for item in detailed.invalid_blocks] == [
        ("F4", True, "列名重复: id")
    ]
    assert [table.block_anchor for table in read_table_blocks(path)] == ["B4"]

    title_only = _write_cells(
        tmp_path / "title_only.xlsx",
        {
            (1, 1): "说明",
            (1, 2): "说明",
            (4, 2): "id",
            (4, 3): "amount",
            (5, 2): "K1",
            (5, 3): 100,
            (4, 6): "id",
            (4, 7): "amount",
            (5, 6): "K2",
            (5, 7): 20,
        },
        sheet="日报",
    )
    detailed_title = read_table_blocks_with_errors(title_only)
    assert [table.block_anchor for table in detailed_title.tables] == ["B4", "F4"]
    assert [(item.anchor, item.has_data) for item in detailed_title.invalid_blocks] == [
        ("A1", False)
    ]
    right = _d30_workbook(tmp_path / "right.xlsx", second_amount=20)
    result = _multi_by_block_cli(title_only, right)
    assert result.exit_code == 0
    payload = json.loads(result.stdout)["multi_result"]
    assert payload["summary"]["matched_blocks"] == 2


def test_d30_only_invalid_block_reports_location_in_reader_and_cli(tmp_path: Path) -> None:
    left = _write_cells(
        tmp_path / "left.xlsx",
        {(4, 6): "id", (4, 7): "id", (5, 6): "K2", (5, 7): 10},
        sheet="日报",
    )
    right = _d30_workbook(tmp_path / "right.xlsx", second_amount=20)
    detailed = read_table_blocks_with_errors(left)
    assert detailed.tables == []
    assert [(item.anchor, item.has_data, item.reason) for item in detailed.invalid_blocks] == [
        ("F4", True, "列名重复: id")
    ]
    with pytest.raises(InputError, match="列名重复: id"):
        read_table_blocks(left)

    result = _multi_by_block_cli(left, right)
    assert result.exit_code == 2
    assert "参与方 A" in result.output
    assert "工作表 '日报'" in result.output
    assert "F4" in result.output
    assert "列名重复: id" in result.output


def test_multi_blocks_renderers_writers_and_payload(tmp_path: Path) -> None:
    first, second, third = _three_block_parties(tmp_path)
    result = run_multi_blocks(
        [MultiInput("A", first), MultiInput("B", second), MultiInput("C", third)],
        key_columns=["id"],
        block_key_columns={"E2": ["sku"]},
        block_value_columns={"E2": ["qty"]},
    )
    summary = multi_block_summary(result)
    assert "可比较 2 个位置" in summary
    overview = dict(multi_block_overview_rows(result))
    assert overview["可比较数据块"] == "2"
    assert overview["主键总数（各块合计）"] == "4"
    scope = dict(multi_block_scope_rows(result))
    assert scope["主键列（各块并集）"] == "id、sku"
    assert scope["值列（各块并集）"] == "amount、qty"

    markdown = render_multi_blocks_markdown(result)
    assert markdown.startswith("# 多方对账报告（按同位置数据块）：A ↔ B ↔ C")
    assert "## 同位置数据块矩阵" in markdown
    assert "### 数据块 B2" in markdown
    assert "### 数据块 E2" in markdown
    assert "S2" in markdown
    html = render_multi_blocks_html(result)
    assert "<!DOCTYPE html>" in html
    assert "同位置数据块矩阵" in html
    assert "数据块 E2" in html
    assert "http://" not in html and "https://" not in html

    out_dir = tmp_path / "out"
    files = write_multi_reports(out_dir, result)
    assert {path.name for path in out_dir.iterdir()} == set(MULTI_REPORT_FILENAMES)
    assert files.markdown.read_text(encoding="utf-8") == markdown
    assert files.html.read_text(encoding="utf-8") == html
    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload == build_multi_payload(result)
    assert payload["multi_result"]["mode"] == "by_block"

    buffer = io.StringIO()
    render_multi_blocks_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=200),
        max_issues=1,
    )
    text = buffer.getvalue()
    assert "多方对账报告（按同位置数据块）：A ↔ B ↔ C" in text
    assert "数据块 B2" in text
    assert "部分问题未显示" in text


def test_multi_by_block_cli_json_markdown_and_errors(tmp_path: Path) -> None:
    first, second, third = _three_block_parties(tmp_path)
    base = [
        "multi",
        "--input",
        f"A={first}",
        "--input",
        f"B={second}",
        "--input",
        f"C={third}",
        "--key",
        "id",
        "--by-block",
        "--block-key",
        "E2=sku",
        "--block-value",
        "E2=qty",
    ]
    json_result = _invoke([*base, "--format", "json"])
    assert json_result.exit_code == 1
    payload = json.loads(json_result.stdout)["multi_result"]
    assert payload["mode"] == "by_block"
    assert [block["anchor"] for block in payload["blocks"]] == ["B2", "E2"]
    assert payload["summary"]["matched_blocks"] == 2

    out_dir = tmp_path / "reports"
    md_result = _invoke([*base, "--format", "md", "--out", str(out_dir)])
    assert md_result.exit_code == 1
    assert md_result.stdout.startswith("# 多方对账报告（按同位置数据块）")
    assert {path.name for path in out_dir.iterdir()} == set(MULTI_REPORT_FILENAMES)

    text_result = _invoke(base)
    assert text_result.exit_code == 1
    assert "同位置数据块矩阵" in text_result.stdout

    both = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--key",
            "id",
            "--by-block",
            "--block",
            "A=B2",
        ]
    )
    assert both.exit_code == 2
    assert "不能与 --block 同时使用" in both.output

    bad_override = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--key",
            "id",
            "--by-block",
            "--block-key",
            "Z9=id",
        ]
    )
    assert bad_override.exit_code == 2
    assert "不存在的数据块位置" in bad_override.output

    no_by_block = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--key",
            "id",
            "--block-key",
            "E2=sku",
        ]
    )
    assert no_by_block.exit_code == 2
    assert "仅可与 --by-block 同时使用" in no_by_block.output

    malformed = _invoke([*base, "--block-key", "bad"])
    assert malformed.exit_code == 2
    assert "ANCHOR=COL1,COL2" in malformed.output

    not_cell = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--key",
            "id",
            "--by-block",
            "--block-key",
            "auto=id",
        ]
    )
    assert not_cell.exit_code == 2
    assert "必须是数据块坐标" in not_cell.output

    duplicate = _invoke([*base, "--block-key", "E2=sku"])
    assert duplicate.exit_code == 2
    assert "重复指定数据块" in duplicate.output


def test_multi_cli_block_override_selects_single_block(tmp_path: Path) -> None:
    first = _multi_block_workbook(tmp_path / "a.xlsx", qty_s2=20)
    second = _multi_block_workbook(tmp_path / "b.xlsx", qty_s2=25)
    result = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--block",
            "A=E2",
            "--block",
            "B=E2",
            "--key",
            "sku",
            "--value",
            "qty",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)["multi_result"]
    assert payload["total_keys"] == 2
    assert payload["conflict_keys"] == 1
    assert payload["issues"][0]["key"] == "S2"


def test_multi_cli_help_lists_block_options() -> None:
    result = _invoke(["multi", "--help"])
    assert result.exit_code == 0
    for option in ("--block", "--by-block", "--block-key", "--block-value"):
        assert option in result.stdout


def test_read_table_blocks_csv_and_loaded_meta(tmp_path: Path) -> None:
    csv_path = tmp_path / "one.csv"
    csv_path.write_text("id,amount\nK1,100\n", encoding="utf-8")
    csv_blocks = read_table_blocks(csv_path)
    assert len(csv_blocks) == 1
    assert csv_blocks[0].block_anchor == "A1"

    table = LoadedTable(
        frame=pd.DataFrame({"a": ["1"]}),
        columns=["a"],
        path="x.csv",
        format="csv",
        block_index=1,
        block_count=2,
        block_start_row=3,
        block_start_col=2,
        block_end_row=3,
        block_end_col=2,
    )
    assert table.block_anchor == "B3"
    assert table.meta()["block"]["index"] == 1


def test_duckdb_parquet_block_selectors_rejected(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    database = tmp_path / "data.duckdb"
    connection = duckdb.connect(str(database))
    connection.execute("CREATE TABLE t (id VARCHAR)")
    connection.execute("INSERT INTO t VALUES ('K1')")
    connection.close()
    table = read_table(database, table="t")
    assert table.columns == ["id"]
    assert len(read_table_blocks(database, table="t")) == 1
    with pytest.raises(InputError, match="仅适用于 .csv / .tsv / .xlsx"):
        read_table(database, table="t", block=1)
    csv_path = tmp_path / "x.csv"
    csv_path.write_text("id\nK1\n", encoding="utf-8")
    with pytest.raises(InputError, match="table 仅适用于"):
        read_table(csv_path, table="t")


def test_selector_none_mode_guard_in_select_table_block(tmp_path: Path) -> None:
    from recon_diff.io.blocks import select_table_block

    with pytest.raises(InputError, match="不执行数据块选择"):
        select_table_block(
            [],
            BlockSelector(mode="none", raw="none"),
            path=str(tmp_path / "x.xlsx"),
        )


def test_blocks_example_matches_documented_numbers(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1] / "examples" / "blocks-recon"
    out_dir = tmp_path / "compare"
    compared = _invoke(
        [
            "compare",
            "--left",
            str(root / "left.xlsx"),
            "--right",
            str(root / "right.xlsx"),
            "--config",
            str(root / "config.yaml"),
            "--out",
            str(out_dir),
        ]
    )
    assert compared.exit_code == 1
    payload = json.loads((out_dir / "diff-result.json").read_text(encoding="utf-8"))
    diff = payload["diff_result"]
    assert diff["total_rows_left"] == 3
    assert diff["total_rows_right"] == 2
    assert diff["matched_rows"] == 2
    assert diff["unchanged_rows"] == 1
    assert diff["total_amount_delta"] == pytest.approx(-250.0)
    assert diff["total_abs_delta"] == pytest.approx(350.0)
    assert [(item["key"], item["amount_delta"]) for item in diff["changed"]] == [
        ("K2", pytest.approx(50.0))
    ]
    assert [(item["key"], item["amount"]) for item in diff["removed"]] == [
        ("K3", pytest.approx(300.0))
    ]
    assert diff["added"] == []

    second = _invoke(
        [
            "compare",
            "--left",
            str(root / "left.xlsx"),
            "--right",
            str(root / "right.xlsx"),
            "--left-block",
            "F4",
            "--right-block",
            "F4",
            "--key",
            "sku",
            "--value",
            "qty",
            "--format",
            "json",
        ]
    )
    assert second.exit_code == 1
    second_diff = json.loads(second.stdout)["diff_result"]
    assert [(item["key"], item["amount_delta"]) for item in second_diff["changed"]] == [
        ("S2", pytest.approx(5.0))
    ]
    assert [(item["key"], item["amount"]) for item in second_diff["removed"]] == [
        ("S3", pytest.approx(30.0))
    ]

    multi = _invoke(
        [
            "multi",
            "--input",
            f"BI={root / 'left.xlsx'}",
            "--input",
            f"DW={root / 'right.xlsx'}",
            "--key",
            "id",
            "--by-block",
            "--block-key",
            "F4=sku",
            "--block-value",
            "F4=qty",
            "--format",
            "json",
        ]
    )
    assert multi.exit_code == 1
    summary = json.loads(multi.stdout)["multi_result"]["summary"]
    assert summary == {
        "matched_blocks": 2,
        "unmatched_blocks": 0,
        "has_differences": True,
        "total_keys": 6,
        "agree_keys": 2,
        "missing_keys": 2,
        "conflict_keys": 2,
    }
