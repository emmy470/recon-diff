from __future__ import annotations

from typer.testing import CliRunner

from recon_diff import __version__
from recon_diff.cli import app

runner = CliRunner()


def test_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == f"recon-diff {__version__}"


def test_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("compare", "explain", "init"):
        assert command in result.stdout


def test_compare_help_lists_core_options() -> None:
    result = runner.invoke(app, ["compare", "--help"])
    assert result.exit_code == 0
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
        assert option in result.stdout


def test_commands_are_pending_in_skeleton() -> None:
    result = runner.invoke(app, ["compare", "--left", "a.csv", "--right", "b.csv"])
    assert result.exit_code == 2
    assert "D1" in result.output

    result = runner.invoke(app, ["explain", "--diff-result", "diff.json"])
    assert result.exit_code == 2

    result = runner.invoke(app, ["init"])
    assert result.exit_code == 2
