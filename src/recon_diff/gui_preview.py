"""Local desktop previews built from the reconciliation readers."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path

from openpyxl.utils import get_column_letter

from recon_diff.errors import InputError
from recon_diff.io.blocks import parse_block_selector
from recon_diff.io.readers import excel_sheet_names, read_table, read_table_blocks_with_errors
from recon_diff.io.sources import CSVStreamSource, open_stream_source

SAMPLE_ROWS = 8
SAMPLE_COLUMNS = 48


@dataclass(frozen=True)
class BlockPreview:
    name: str
    path: Path
    sheet: str = ""
    sheets: tuple[str, ...] = ()
    start_row: int = 0
    start_col: int = 0
    end_row: int = 0
    columns: tuple[str, ...] = ()
    row_count: int | None = None
    sample: tuple[tuple[str, ...], ...] = ()
    error: str = ""
    selected: bool = False

    @property
    def anchor(self) -> str:
        if not self.start_col:
            return ""
        return f"{get_column_letter(self.start_col)}{self.start_row}"

    @property
    def area(self) -> str:
        if not self.anchor:
            return "—" if self.error else "整表"
        end_col = get_column_letter(self.start_col + len(self.columns) - 1)
        return f"{self.anchor}:{end_col}{self.end_row}"


def _sample_row(row: Sequence[str]) -> tuple[str, ...]:
    return tuple(
        value if len(value) <= 160 else value[:159] + "…" for value in row[:SAMPLE_COLUMNS]
    )


def _excel_blocks(
    source: BlockPreview, sheet: str | int | None, table: str | None, detect: bool
) -> list[BlockPreview]:
    entries: list[BlockPreview] = []
    if detect:
        result = read_table_blocks_with_errors(source.path, sheet=sheet, table=table)
        source = replace(source, sheet=result.sheet or "", sheets=tuple(result.sheets))
        tables = result.tables
        for invalid in result.blocking_invalid_blocks:
            entries.append(
                replace(
                    source,
                    start_row=invalid.header_row,
                    start_col=invalid.start_col,
                    end_row=invalid.end_row,
                    columns=invalid.columns,
                    row_count=invalid.row_count,
                    error=invalid.reason,
                )
            )
    else:
        tables = [read_table(source.path, sheet=sheet, table=table, block="none")]
    for loaded in tables:
        rows = loaded.frame.iloc[:SAMPLE_ROWS, :SAMPLE_COLUMNS].itertuples(index=False, name=None)
        entries.append(
            replace(
                source,
                sheet=loaded.sheet or "",
                sheets=tuple(loaded.sheets),
                start_row=loaded.block_start_row or 1,
                start_col=loaded.block_start_col or 1,
                end_row=loaded.block_end_row or loaded.row_count + 1,
                columns=tuple(loaded.columns),
                row_count=loaded.row_count,
                sample=tuple(_sample_row(row) for row in rows),
            )
        )
    return sorted(entries, key=lambda item: (item.start_row, item.start_col))


def _stream_block(
    source: BlockPreview,
    table: str | None,
    encoding: str | None,
    delimiter: str | None,
    detect: bool,
) -> BlockPreview:
    stream = open_stream_source(
        source.path,
        table=table,
        encoding=encoding,
        delimiter=delimiter,
        block="auto" if detect else "none",
    )
    count = 0
    sample: list[tuple[str, ...]] = []
    for batch in stream.iter_row_batches(batch_size=2048):
        count += len(batch)
        if len(sample) < SAMPLE_ROWS:
            sample.extend(_sample_row(row) for row in batch[: SAMPLE_ROWS - len(sample)])
    if isinstance(stream, CSVStreamSource):
        source = replace(
            source,
            start_row=stream.header_row,
            start_col=stream.column_offset + 1,
            end_row=stream.end_row or stream.header_row,
        )
    return replace(source, columns=tuple(stream.columns), row_count=count, sample=tuple(sample))


def preview_table(
    name: str,
    path: Path,
    *,
    sheet: str | int | None = None,
    table: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    block: str | None = None,
    by_block: bool = False,
) -> list[BlockPreview]:
    """Read all regions, keeping a bounded sample and any errors local to this input."""
    source = BlockPreview(name, path)
    excel = path.suffix.lower() == ".xlsx"
    try:
        selector = parse_block_selector(block)
        detect = selector.mode != "none"
        if excel:
            entries = _excel_blocks(source, sheet, table, detect)
        else:
            entries = [_stream_block(source, table, encoding, delimiter, detect)]
    except (InputError, OSError, ValueError) as exc:
        if excel and path.is_file():
            with suppress(InputError, OSError, ValueError):
                names = excel_sheet_names(path)
                current = sheet if isinstance(sheet, str) else ""
                if not isinstance(sheet, str) and 0 <= (sheet or 0) < len(names):
                    current = names[sheet or 0]
                source = replace(source, sheet=current, sheets=names)
        return [replace(source, error=exc.message if isinstance(exc, InputError) else str(exc))]

    valid = [item for item in entries if not item.error]
    if by_block or not valid:
        return entries
    if selector.mode == "cell":
        target = next((item for item in entries if item.anchor == selector.canonical), None)
    else:
        index = selector.index or 1
        target = valid[index - 1] if index <= len(valid) else None
    if target is None or (not target.anchor and selector.mode not in ("auto", "none")):
        error = f"未找到指定数据块 {selector.canonical}，请核对工作表及数据块设置"
        return [
            replace(source, sheet=valid[0].sheet, sheets=valid[0].sheets, error=error),
            *entries,
        ]
    return [replace(item, selected=item is target) for item in entries]
