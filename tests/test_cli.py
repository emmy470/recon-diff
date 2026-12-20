from __future__ import annotations

import re

from typer.testing import CliRunner, Result

from recon_diff import __version__
from recon_diff.cli import app

runner = CliRunner()
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}


def _invoke(args: list[str]) -> Result:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _plain(text: str) -> str:
    return _ANSI.sub("", text)


def test_version_flag() -> None:
    result = _invoke(["--version"])
    assert result.exit_code == 0
    assert _plain(result.stdout).strip() == f"recon-diff {__version__}"


def test_help_lists_commands() -> None:
    result = _invoke(["--help"])
    assert result.exit_code == 0
    for command in ("compare", "explain", "init"):
        assert command in _plain(result.stdout)


def test_compare_help_lists_core_options() -> None:
    result = _invoke(["compare", "--help"])
    assert result.exit_code == 0
    output = _plain(result.stdout)
    for option in (
        "--left",
        "--right",
        "--config",
        "--key",
        "--value",
        "--abs-tolerance",
        "--rel-tolerance",
        "--null-equal",
        "--key-mode",
        "--format",
        "--out",
        "--no-explain",
    ):
        assert option in output


def test_commands_are_pending_in_skeleton() -> None:
    result = _invoke(["compare", "--left", "a.csv", "--right", "b.csv"])
    assert result.exit_code == 2
    assert "D1" in result.output

    result = _invoke(["explain", "--diff-result", "diff.json"])
    assert result.exit_code == 2

    result = _invoke(["init"])
    assert result.exit_code == 2
