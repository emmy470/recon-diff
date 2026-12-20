from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console

from recon_diff import __version__

app = typer.Typer(
    name="recon-diff",
    help="报表对账与差异归因：按主键对齐两份报表，定位差异行，并按口径规则解释差异。",
    no_args_is_help=True,
    add_completion=False,
)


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


def _pending(command: str) -> NoReturn:
    _err_console().print(
        f"[red]错误[/red]：`{command}` 将在后续开发步骤接入（当前为 D1 仓库骨架）。"
    )
    raise typer.Exit(code=2)


def _err_console() -> Console:
    # 非终端（管道 / 测试捕获）下禁用 rich 的 legacy Windows 控制台写入路径，避免 cp1252 等窄编码报错
    stream = sys.stderr
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    if is_tty:
        return Console(stderr=True)
    return Console(stderr=True, legacy_windows=False, force_terminal=False, color_system=None)


@app.command()
def compare(
    left: Annotated[Path, typer.Option("--left", help="左侧报表文件（CSV / TSV / XLSX）。")],
    right: Annotated[Path, typer.Option("--right", help="右侧报表文件（CSV / TSV / XLSX）。")],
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
        bool, typer.Option("--null-equal", help="两侧均为空值时视为相等。")
    ] = False,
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
    _pending("compare")


@app.command()
def explain(
    diff_result: Annotated[
        Path, typer.Option("--diff-result", help="compare 输出的 diff-result.json。")
    ],
    config: Annotated[
        Path | None, typer.Option("--config", help="对账配置 YAML（覆盖归因参数）。")
    ] = None,
    fmt: Annotated[str, typer.Option("--format", help="标准输出格式：text / md / json。")] = "text",
    out: Annotated[Path | None, typer.Option("--out", help="输出目录：写出归因报告文件。")] = None,
) -> None:
    """对已有差异结果重新归因。"""
    _pending("explain")


@app.command()
def init(
    output: Annotated[Path, typer.Option("--output", "-o", help="配置模板输出路径。")] = Path(
        "recon-diff.yaml"
    ),
    force: Annotated[bool, typer.Option("--force", help="目标文件已存在时覆盖。")] = False,
) -> None:
    """生成 recon-diff.yaml 配置模板。"""
    _pending("init")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    app()
