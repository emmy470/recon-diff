"""recon-diff 命令行入口：compare / explain / init / multi / baseline / weekly / batch / gui。"""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console
from rich.text import Text

from recon_diff import __version__
from recon_diff.baseline import BaselineResult, compare_baseline_files
from recon_diff.batch import BatchResult, load_batch_config, run_batch
from recon_diff.compare import run_compare
from recon_diff.config import apply_config_to_context, load_config, resolve_compare_options
from recon_diff.errors import ConfigError, ReconError
from recon_diff.explain import explain_diff, explain_run
from recon_diff.io.blocks import parse_block_selector
from recon_diff.io.writers import (
    build_baseline_payload,
    build_batch_payload,
    build_multi_payload,
    build_result_payload,
    build_weekly_payload,
    load_diff_result_json,
    write_baseline_reports,
    write_batch_reports,
    write_multi_reports,
    write_reports,
    write_weekly_reports,
)
from recon_diff.multi import (
    MultiBlockResult,
    MultiResult,
    parse_multi_inputs,
    run_multi,
    run_multi_blocks,
)
from recon_diff.report import (
    ReportView,
    build_report,
    render_batch_console,
    render_batch_markdown,
    render_console,
    render_markdown,
)
from recon_diff.report.baseline import render_baseline_console, render_baseline_markdown
from recon_diff.report.multi import (
    render_multi_blocks_console,
    render_multi_blocks_markdown,
    render_multi_console,
    render_multi_markdown,
)
from recon_diff.report.weekly import render_weekly_console, render_weekly_markdown
from recon_diff.weekly import WeeklyResult, parse_weekly_inputs, run_weekly

app = typer.Typer(
    name="recon-diff",
    help="报表对账与差异归因：按主键对齐两份报表，定位差异行，并按口径规则解释差异。",
    no_args_is_help=True,
    add_completion=False,
)

FORMATS: tuple[str, ...] = ("text", "md", "json")
TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "recon-diff.yaml.tpl"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"recon-diff {__version__}")
        raise typer.Exit()


@app.callback()
def _callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="显示版本号并退出。",
        ),
    ] = False,
) -> None:
    """报表对账与差异归因命令行。"""


def _err_console() -> Console:
    # 非终端（管道 / 测试捕获）下禁用 rich 的 legacy Windows 控制台写入路径，避免 cp1252 等窄编码报错
    stream = sys.stderr
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    if is_tty:
        return Console(stderr=True)
    return Console(stderr=True, legacy_windows=False, force_terminal=False, color_system=None)


def _out_console() -> Console:
    stream = sys.stdout
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    if is_tty:
        return Console()
    return Console(legacy_windows=False, force_terminal=False, color_system=None)


def _fail(error: ReconError) -> NoReturn:
    _err_console().print(Text(f"错误：{error}", style="red"), soft_wrap=True)
    raise typer.Exit(code=error.exit_code)


def _normalize_format(fmt: str) -> str:
    value = fmt.strip().lower()
    if value not in FORMATS:
        raise ConfigError(f"--format 只能是 {' / '.join(FORMATS)}，收到: {fmt}")
    return value


def _split_columns(raw: str, *, option: str) -> list[str]:
    columns = [item.strip() for item in raw.split(",") if item.strip()]
    if not columns:
        raise ConfigError(f"{option} 不能为空（多个列用逗号分隔）")
    return columns


def _parse_block_column_overrides(specs: Sequence[str], *, option: str) -> dict[str, list[str]]:
    overrides: dict[str, list[str]] = {}
    for spec in specs:
        if "=" not in spec:
            raise ConfigError(f"{option} 需要 ANCHOR=COL1,COL2 格式，收到: {spec}")
        anchor_raw, columns_raw = (part.strip() for part in spec.split("=", 1))
        if not anchor_raw or not columns_raw:
            raise ConfigError(f"{option} 的 ANCHOR 与列名都不能为空，收到: {spec}")
        try:
            selector = parse_block_selector(anchor_raw)
        except ValueError as exc:
            raise ConfigError(f"{option} 的 ANCHOR 无效: {exc}") from exc
        if selector.mode != "cell":
            raise ConfigError(f"{option} 的 ANCHOR 必须是数据块坐标（如 F2），收到: {anchor_raw}")
        if selector.canonical in overrides:
            raise ConfigError(f"{option} 重复指定数据块: {selector.canonical}")
        overrides[selector.canonical] = _split_columns(columns_raw, option=option)
    return overrides


def _emit_report(view: ReportView, fmt: str) -> None:
    """按 --format 把报告视图输出到标准输出（text / md / json）。"""
    if fmt == "text":
        render_console(view, console=_out_console())
    elif fmt == "md":
        typer.echo(render_markdown(view), nl=False)
    else:
        payload = build_result_payload(view.result, view.context, view.attribution)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _announce_outputs(out_dir: Path) -> None:
    typer.echo(
        f"已写出报告：{out_dir}（report.md / report.html / diff.xlsx / diff-result.json）",
        err=True,
    )


def _emit_multi(result: MultiResult | MultiBlockResult, fmt: str) -> None:
    """按 --format 把多方对账结果输出到标准输出（text / md / json）。"""
    is_blocks = isinstance(result, MultiBlockResult)
    if fmt == "text":
        if is_blocks:
            assert isinstance(result, MultiBlockResult)
            render_multi_blocks_console(result, console=_out_console())
        else:
            assert isinstance(result, MultiResult)
            render_multi_console(result, console=_out_console())
    elif fmt == "md":
        if is_blocks:
            assert isinstance(result, MultiBlockResult)
            typer.echo(render_multi_blocks_markdown(result), nl=False)
        else:
            assert isinstance(result, MultiResult)
            typer.echo(render_multi_markdown(result), nl=False)
    else:
        payload = build_multi_payload(result)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _emit_baseline(result: BaselineResult, fmt: str) -> None:
    """按 --format 把基线对比结果输出到标准输出（text / md / json）。"""
    if fmt == "text":
        render_baseline_console(result, console=_out_console())
    elif fmt == "md":
        typer.echo(render_baseline_markdown(result), nl=False)
    else:
        payload = build_baseline_payload(result)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _emit_weekly(result: WeeklyResult, fmt: str) -> None:
    """按 --format 把周报结果输出到标准输出（text / md / json）。"""
    if fmt == "text":
        render_weekly_console(result, console=_out_console())
    elif fmt == "md":
        typer.echo(render_weekly_markdown(result), nl=False)
    else:
        payload = build_weekly_payload(result)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _emit_batch(result: BatchResult, fmt: str) -> None:
    """按 --format 把批量对账结果输出到标准输出（text / md / json）。"""
    if fmt == "text":
        render_batch_console(result, console=_out_console())
    elif fmt == "md":
        typer.echo(render_batch_markdown(result), nl=False)
    else:
        payload = build_batch_payload(result)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _read_template() -> str:
    try:
        return TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"无法读取内置配置模板: {exc}", path=str(TEMPLATE_PATH)) from exc


@app.command()
def compare(
    left: Annotated[
        Path,
        typer.Option(
            "--left",
            help="左侧报表文件（CSV / TSV / XLSX / Parquet / DuckDB）。",
        ),
    ],
    right: Annotated[
        Path,
        typer.Option(
            "--right",
            help="右侧报表文件（CSV / TSV / XLSX / Parquet / DuckDB）。",
        ),
    ],
    left_table: Annotated[
        str | None,
        typer.Option(
            "--left-table",
            help="左侧 .duckdb / .ddb 文件中的表或视图名（可写 schema.table）。",
        ),
    ] = None,
    right_table: Annotated[
        str | None,
        typer.Option(
            "--right-table",
            help="右侧 .duckdb / .ddb 文件中的表或视图名（可写 schema.table）。",
        ),
    ] = None,
    left_block: Annotated[
        str | None,
        typer.Option(
            "--left-block",
            help="左侧 XLSX/CSV/TSV 数据块，支持 auto（默认）、none、序号或 A1 坐标（如 C3）。",
        ),
    ] = None,
    right_block: Annotated[
        str | None,
        typer.Option(
            "--right-block",
            help="右侧 XLSX/CSV/TSV 数据块，支持 auto（默认）、none、序号或 A1 坐标（如 C3）。",
        ),
    ] = None,
    stream: Annotated[
        bool | None,
        typer.Option(
            "--stream/--no-stream",
            help=(
                "强制使用 / 禁用流式引擎（仅 exact 主键；支持 CSV / TSV / Parquet / DuckDB；"
                "流式需要 recon-diff[duckdb]）。不传则沿用配置或自动判断。"
            ),
        ),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option("--config", help="对账配置 YAML（可用 recon-diff init 生成模板）。"),
    ] = None,
    key: Annotated[
        str | None, typer.Option("--key", help="主键列，多个用逗号分隔（覆盖配置）。")
    ] = None,
    value: Annotated[
        str | None, typer.Option("--value", help="比对的值列，多个用逗号分隔（覆盖配置）。")
    ] = None,
    abs_tolerance: Annotated[
        float | None, typer.Option("--abs-tolerance", help="绝对容差，例如 0.01。")
    ] = None,
    rel_tolerance: Annotated[
        float | None, typer.Option("--rel-tolerance", help="相对容差，例如 0.001。")
    ] = None,
    null_equal: Annotated[
        bool | None,
        typer.Option(
            "--null-equal/--no-null-equal",
            help="两侧均为空值时视为相等（--no-null-equal 强制视为不同）；不传则沿用配置。",
        ),
    ] = None,
    key_mode: Annotated[
        str | None, typer.Option("--key-mode", help="主键匹配模式：exact 或 fuzzy。")
    ] = None,
    trim: Annotated[bool, typer.Option("--trim", help="主键归一化：去除首尾空白。")] = False,
    ignore_case: Annotated[
        bool, typer.Option("--ignore-case", help="主键归一化：忽略大小写。")
    ] = False,
    normalize_width: Annotated[
        bool, typer.Option("--normalize-width", help="主键归一化：全角转半角。")
    ] = False,
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
    out: Annotated[
        Path | None,
        typer.Option(
            "--out", help="输出目录：写出 report.md / report.html / diff.xlsx / diff-result.json。"
        ),
    ] = None,
    no_explain: Annotated[
        bool, typer.Option("--no-explain", help="只做差异比对，不执行归因。")
    ] = False,
) -> None:
    """对账两份报表：按主键对齐、比较差异并给出归因。"""
    exit_code = 0
    try:
        fmt_value = _normalize_format(fmt)
        config_model = load_config(config) if config is not None else None
        key_columns = _split_columns(key, option="--key") if key is not None else None
        value_columns = _split_columns(value, option="--value") if value is not None else None
        normalize_add = [
            name
            for name, enabled in (
                ("trim", trim),
                ("case", ignore_case),
                ("width", normalize_width),
            )
            if enabled
        ]
        engine = "stream" if stream is True else "memory" if stream is False else None
        options = resolve_compare_options(
            config_model,
            left=left,
            right=right,
            left_table=left_table,
            right_table=right_table,
            left_block=left_block,
            right_block=right_block,
            engine=engine,
            key=key_columns,
            value=value_columns,
            abs_tolerance=abs_tolerance,
            rel_tolerance=rel_tolerance,
            null_equal=null_equal,
            key_mode=key_mode,
            normalize_add=normalize_add,
            no_explain=no_explain,
        )
        run = run_compare(options)
        attribution = explain_run(run) if options.explain_enabled else None
        view = build_report(run.result, attribution, run.context)
        if out is not None:
            write_reports(out, view)
            _announce_outputs(out)
        _emit_report(view, fmt_value)
        exit_code = 1 if run.result.has_differences else 0
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))
    raise typer.Exit(code=exit_code)


@app.command()
def explain(
    diff_result: Annotated[
        Path, typer.Option("--diff-result", help="compare 输出的 diff-result.json。")
    ],
    config: Annotated[
        Path | None, typer.Option("--config", help="对账配置 YAML（覆盖归因参数）。")
    ] = None,
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="输出目录：写出 report.md / report.html / diff.xlsx / diff-result.json（含新归因结果）。",
        ),
    ] = None,
) -> None:
    """对已有差异结果重新归因。"""
    exit_code = 0
    try:
        fmt_value = _normalize_format(fmt)
        stored = load_diff_result_json(diff_result)
        context = stored.context
        if config is not None:
            context = apply_config_to_context(context, load_config(config))
        attribution = explain_diff(stored.result, context)
        view = build_report(stored.result, attribution, context)
        if out is not None:
            write_reports(out, view)
            _announce_outputs(out)
        _emit_report(view, fmt_value)
        exit_code = 1 if stored.result.has_differences else 0
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))
    raise typer.Exit(code=exit_code)


@app.command()
def init(
    output: Annotated[Path, typer.Option("--output", "-o", help="配置模板输出路径。")] = Path(
        "recon-diff.yaml"
    ),
    force: Annotated[bool, typer.Option("--force", help="目标文件已存在时覆盖。")] = False,
) -> None:
    """生成 recon-diff.yaml 配置模板。"""
    try:
        target = Path(output)
        if target.is_dir():
            raise ConfigError(f"目标路径是目录: {target}")
        if target.exists() and not force:
            raise ConfigError(f"目标文件已存在: {target}（如需覆盖请加 --force）")
        template = _read_template()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(template, encoding="utf-8", newline="\n")
        except OSError as exc:
            raise ConfigError(f"无法写入配置模板: {exc}", path=str(target)) from exc
        typer.echo(f"已生成配置模板：{target}")
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))


@app.command()
def multi(
    inputs: Annotated[
        list[str],
        typer.Option("--input", help="参与方输入，格式 NAME=PATH（可重复，至少 2 个）。"),
    ],
    key: Annotated[str, typer.Option("--key", help="主键列，多个用逗号分隔。")],
    value: Annotated[
        str | None,
        typer.Option(
            "--value",
            help="比对的值列，多个用逗号分隔；不传则自动取所有参与方同名公共列（排除主键列）。",
        ),
    ] = None,
    tables: Annotated[
        list[str] | None,
        typer.Option("--table", help="DuckDB 表或视图名，格式 NAME=TABLE（可重复）。"),
    ] = None,
    sheets: Annotated[
        list[str] | None,
        typer.Option("--sheet", help="XLSX 工作表名或索引，格式 NAME=SHEET（可重复）。"),
    ] = None,
    blocks: Annotated[
        list[str] | None,
        typer.Option(
            "--block",
            help="XLSX/CSV 数据块：auto / none / 序号 / A1 坐标，格式 NAME=VALUE（可重复）。",
        ),
    ] = None,
    by_block: Annotated[
        bool,
        typer.Option(
            "--by-block",
            help="识别各参与方全部数据块，按相同坐标的多块逐一交叉核对（不能与 --block 同用）。",
        ),
    ] = False,
    block_keys: Annotated[
        list[str] | None,
        typer.Option(
            "--block-key",
            help="按数据块位置覆盖主键列，格式 ANCHOR=COL1,COL2（如 F2=sku，可重复）。",
        ),
    ] = None,
    block_values: Annotated[
        list[str] | None,
        typer.Option(
            "--block-value",
            help="按数据块位置覆盖值列，格式 ANCHOR=COL1,COL2（如 F2=qty，可重复）。",
        ),
    ] = None,
    abs_tolerance: Annotated[
        float, typer.Option("--abs-tolerance", help="绝对容差，例如 0.01。")
    ] = 0.01,
    rel_tolerance: Annotated[
        float, typer.Option("--rel-tolerance", help="相对容差，例如 0.001。")
    ] = 0.0,
    null_equal: Annotated[
        bool,
        typer.Option(
            "--null-equal/--no-null-equal",
            help="各方均为空值时视为相等。",
        ),
    ] = False,
    trim: Annotated[bool, typer.Option("--trim", help="主键归一化：去除首尾空白。")] = False,
    ignore_case: Annotated[
        bool, typer.Option("--ignore-case", help="主键归一化：忽略大小写。")
    ] = False,
    normalize_width: Annotated[
        bool, typer.Option("--normalize-width", help="主键归一化：全角转半角。")
    ] = False,
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="输出目录：写出 multi-report.md / multi-report.html / multi-result.json。",
        ),
    ] = None,
) -> None:
    """多方对账：2 方及以上报表按主键交叉核对，输出两两差异与逐主键一致性问题。"""
    exit_code = 0
    try:
        fmt_value = _normalize_format(fmt)
        parsed_inputs = parse_multi_inputs(
            inputs,
            tables=tables or [],
            sheets=sheets or [],
            blocks=blocks or [],
        )
        if by_block and blocks:
            raise ConfigError("--by-block 不能与 --block 同时使用")
        key_columns = _split_columns(key, option="--key")
        value_columns = _split_columns(value, option="--value") if value is not None else None
        if (block_keys or block_values) and not by_block:
            raise ConfigError("--block-key / --block-value 仅可与 --by-block 同时使用")
        key_overrides = _parse_block_column_overrides(block_keys or [], option="--block-key")
        value_overrides = _parse_block_column_overrides(block_values or [], option="--block-value")
        normalize_add = [
            name
            for name, enabled in (
                ("trim", trim),
                ("case", ignore_case),
                ("width", normalize_width),
            )
            if enabled
        ]
        if by_block:
            result: MultiResult | MultiBlockResult = run_multi_blocks(
                parsed_inputs,
                key_columns=key_columns,
                value_columns=value_columns,
                block_key_columns=key_overrides,
                block_value_columns=value_overrides,
                abs_tolerance=abs_tolerance,
                rel_tolerance=rel_tolerance,
                null_equal=null_equal,
                normalize=normalize_add,
            )
        else:
            result = run_multi(
                parsed_inputs,
                key_columns=key_columns,
                value_columns=value_columns,
                abs_tolerance=abs_tolerance,
                rel_tolerance=rel_tolerance,
                null_equal=null_equal,
                normalize=normalize_add,
            )
        if out is not None:
            write_multi_reports(out, result)
            typer.echo(
                f"已写出多方对账报告：{out}（multi-report.md / multi-report.html / "
                "multi-result.json）",
                err=True,
            )
        _emit_multi(result, fmt_value)
        exit_code = 1 if result.has_differences else 0
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))
    raise typer.Exit(code=exit_code)


@app.command()
def baseline(
    previous: Annotated[Path, typer.Option("--previous", help="旧快照 diff-result.json 路径。")],
    current: Annotated[Path, typer.Option("--current", help="新快照 diff-result.json 路径。")],
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="输出目录：写出 baseline-report.md / baseline-report.html / baseline-result.json。",
        ),
    ] = None,
) -> None:
    """基线对比：比较两份 diff-result.json，输出新增 / 已解决 / 持续差异。"""
    exit_code = 0
    try:
        fmt_value = _normalize_format(fmt)
        result = compare_baseline_files(previous, current)
        if out is not None:
            write_baseline_reports(out, result)
            typer.echo(
                f"已写出基线对比报告：{out}（baseline-report.md / baseline-report.html / "
                "baseline-result.json）",
                err=True,
            )
        _emit_baseline(result, fmt_value)
        exit_code = 1 if result.has_new_differences else 0
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))
    raise typer.Exit(code=exit_code)


@app.command()
def weekly(
    inputs: Annotated[
        list[str] | None,
        typer.Option(
            "--input",
            help="快照输入，格式 LABEL=PATH（可重复）；省略标签时取所在目录名。",
        ),
    ] = None,
    directory: Annotated[
        Path | None,
        typer.Option(
            "--dir",
            help="递归扫描该目录下的 diff-result.json（按相对路径排序，标签取相对父目录）。",
        ),
    ] = None,
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="输出目录：写出 weekly-report.md / weekly-report.html / weekly-result.json。",
        ),
    ] = None,
) -> None:
    """周报：汇总多份 diff-result.json，输出逐期概览、相邻期变化与规则累计。"""
    exit_code = 0
    try:
        fmt_value = _normalize_format(fmt)
        parsed = parse_weekly_inputs(inputs or [], directory=directory)
        result = run_weekly(parsed)
        if out is not None:
            write_weekly_reports(out, result)
            typer.echo(
                f"已写出周报：{out}（weekly-report.md / weekly-report.html / weekly-result.json）",
                err=True,
            )
        _emit_weekly(result, fmt_value)
        exit_code = 1 if result.has_new_differences else 0
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))
    raise typer.Exit(code=exit_code)


@app.command()
def batch(
    file: Annotated[
        Path,
        typer.Option("--file", "-f", help="批量对账 YAML 文件（定义 compare / multi 任务）。"),
    ],
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="输出目录：写出 batch-report.md / batch-report.html / batch-result.json 与各任务子目录产物。",
        ),
    ] = None,
    fail_fast: Annotated[
        bool,
        typer.Option("--fail-fast", help="首个非零退出码任务后停止，其余任务标记为已跳过。"),
    ] = False,
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
) -> None:
    """批量对账：按 YAML 逐个执行 compare / multi 任务并汇总结果与退出码。"""
    exit_code = 0
    try:
        fmt_value = _normalize_format(fmt)
        config = load_batch_config(file)
        result = run_batch(
            config,
            base_dir=file.parent,
            source=str(file),
            fail_fast=fail_fast,
            out_root=out,
        )
        if out is not None:
            write_batch_reports(out, result)
            typer.echo(
                f"已写出批量对账报告：{out}（batch-report.md / batch-report.html / "
                "batch-result.json）及各任务子目录产物",
                err=True,
            )
        _emit_batch(result, fmt_value)
        exit_code = result.exit_code
    except ReconError as exc:
        _fail(exc)
    except OSError as exc:
        _fail(ReconError(f"文件读写失败: {exc}"))
    raise typer.Exit(code=exit_code)


@app.command()
def gui(
    left: Annotated[str | None, typer.Option("--left", help="左表文件（可选）。")] = None,
    right: Annotated[str | None, typer.Option("--right", help="右表文件（可选）。")] = None,
    config: Annotated[str | None, typer.Option("--config", help="对账配置 YAML（可选）。")] = None,
    check_runtime: Annotated[
        bool, typer.Option("--check-runtime", help="检查 Tk 图形环境并显示版本后退出。")
    ] = False,
    self_test: Annotated[
        bool, typer.Option("--self-test", help="用内置样例自检桌面预览、对账与报告导出后退出。")
    ] = False,
) -> None:
    """打开桌面可视化界面或运行自检（需要 Tkinter 和图形显示）。预填左右表时，无配置先预览，有配置直接对账。"""
    if self_test:
        try:
            from recon_diff.desktop_selftest import run_gui_self_test

            run_gui_self_test()
        except Exception as exc:
            _fail(ReconError(f"桌面流程自检失败: {exc}"))
        typer.echo("桌面流程自检通过")
        return

    try:
        from recon_diff import gui as gui_module
    except Exception as exc:
        _fail(ReconError(f"当前 Python 缺少 Tkinter 图形运行时: {exc}"))
    try:
        if check_runtime:
            typer.echo(f"Tkinter {gui_module.gui_runtime_check()} 可用")
            return
        code = gui_module.run_gui(left=left or "", right=right or "", config=config or "")
    except Exception as exc:
        _fail(ReconError(f"无法启动图形界面: {exc}"))
    raise typer.Exit(code=code)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")
    app()
