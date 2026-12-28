from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from explain_support import BENCH_DIR
from recon_diff import __version__
from recon_diff.cli import TEMPLATE_PATH, app
from recon_diff.config import load_config
from recon_diff.io.writers import REPORT_FILENAMES, load_diff_result_json

runner = CliRunner()
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}


def _invoke(args: list[str]) -> Result:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _plain(text: str) -> str:
    return _ANSI.sub("", text)


def _flat(text: str) -> str:
    return re.sub(r"\s+", "", _plain(text))


def _bench_args(case_id: str, *extra: str) -> list[str]:
    case_dir = BENCH_DIR / case_id
    return [
        "compare",
        "--left",
        str(case_dir / "left.csv"),
        "--right",
        str(case_dir / "right.csv"),
        "--config",
        str(case_dir / "config.yaml"),
        *extra,
    ]


def _write_csv(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_version_flag() -> None:
    result = _invoke(["--version"])
    assert result.exit_code == 0
    assert _plain(result.stdout).strip() == f"recon-diff {__version__}"


def test_help_lists_commands() -> None:
    result = _invoke(["--help"])
    assert result.exit_code == 0
    for command in ("compare", "explain", "init", "multi", "baseline", "weekly", "batch", "gui"):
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
        "--no-null-equal",
        "--key-mode",
        "--format",
        "--out",
        "--no-explain",
    ):
        assert option in output


def test_compare_identical_reports_exit_zero() -> None:
    result = _invoke(_bench_args("case-14-identical-clean", "--format", "json"))
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert payload["diff_result"]["total_rows_left"] == 30
    assert payload["diff_result"]["total_amount_delta"] == 0.0
    assert payload["attribution"] is not None
    assert payload["attribution"]["explanations"] == []
    assert payload["attribution"]["residual_amount"] == 0.0

    text_result = _invoke(_bench_args("case-14-identical-clean"))
    assert text_result.exit_code == 0
    assert "两表无差异，未产生归因。" in _flat(text_result.stdout)

    md_result = _invoke(_bench_args("case-14-identical-clean", "--format", "md"))
    assert md_result.exit_code == 0
    assert md_result.stdout.startswith("# 对账报告：左表（BI 导出） ↔ 右表（数仓 ADS）")
    assert "两表无差异。" in md_result.stdout


def test_compare_differences_exit_one_and_out_writes_reports(tmp_path: Path) -> None:
    out_dir = tmp_path / "nested" / "out"
    result = _invoke(
        _bench_args("case-01-refund-filter", "--out", str(out_dir), "--format", "json")
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["diff_result"]["total_amount_delta"] == pytest.approx(-12880.0)
    assert payload["attribution"]["explanations"][0]["rule"] == "filter_membership"
    assert "已写出报告" in result.output
    assert {path.name for path in out_dir.iterdir()} == set(REPORT_FILENAMES)

    stored = load_diff_result_json(out_dir / "diff-result.json")
    assert stored.result.to_dict() == payload["diff_result"]
    assert stored.attribution is not None
    assert stored.attribution.to_dict() == payload["attribution"]
    assert (out_dir / "report.md").read_text(encoding="utf-8").startswith("# 对账报告")
    assert "filter_membership" in (out_dir / "report.html").read_text(encoding="utf-8")
    assert (out_dir / "diff.xlsx").stat().st_size > 0

    text = _invoke(_bench_args("case-01-refund-filter"))
    assert text.exit_code == 1
    assert "filter_membership" in text.stdout
    assert "-12880.00" in _flat(text.stdout)
    assert "差异清单（共37项）" in _flat(text.stdout)


def test_compare_cli_tolerance_override() -> None:
    base = _invoke(_bench_args("case-03-rounding", "--format", "json"))
    assert base.exit_code == 1
    assert json.loads(base.stdout)["diff_result"]["changed"]
    relaxed = _invoke(_bench_args("case-03-rounding", "--abs-tolerance", "10", "--format", "json"))
    assert relaxed.exit_code == 0
    payload = json.loads(relaxed.stdout)
    assert payload["diff_result"]["changed"] == []
    assert payload["diff_result"]["total_abs_delta"] == 0.0


def test_compare_cli_key_override_and_missing_key(tmp_path: Path) -> None:
    config = tmp_path / "badkey.yaml"
    config.write_text("version: 1\nkey:\n  columns: [wrong_column]\n", encoding="utf-8")
    case_dir = BENCH_DIR / "case-14-identical-clean"
    args = [
        "compare",
        "--left",
        str(case_dir / "left.csv"),
        "--right",
        str(case_dir / "right.csv"),
        "--config",
        str(config),
    ]
    failed = _invoke(args)
    assert failed.exit_code == 2
    assert "wrong_column" in failed.output
    overridden = _invoke([*args, "--key", "order_id"])
    assert overridden.exit_code == 0


def test_compare_cli_value_override(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount,fee\nA,100.00,5.00\nB,20.00,2.00\n")
    right = _write_csv(tmp_path / "right.csv", "id,amount,fee\nA,100.00,6.00\nB,25.00,2.00\n")
    base = ["compare", "--left", str(left), "--right", str(right), "--key", "id"]
    all_values = _invoke([*base, "--format", "json"])
    assert all_values.exit_code == 1
    assert len(json.loads(all_values.stdout)["diff_result"]["changed"]) == 2
    amount_only = _invoke([*base, "--value", "amount", "--format", "json"])
    assert amount_only.exit_code == 1
    payload = json.loads(amount_only.stdout)
    assert payload["explain_context"]["value_pairs"] == [{"left": "amount", "right": "amount"}]
    changed = payload["diff_result"]["changed"]
    assert len(changed) == 1
    assert changed[0]["key"] == "B"
    assert changed[0]["amount_delta"] == pytest.approx(5.0)


def test_compare_config_with_different_column_names(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,total\nA,100.00\nB,20.00\n")
    right = _write_csv(tmp_path / "right.csv", "id,amount\nA,100.00\nB,25.00\n")
    config = tmp_path / "renamed.yaml"
    config.write_text(
        "version: 1\n"
        "left:\n  value_columns: [total]\n"
        "right:\n  value_columns: [amount]\n"
        "key:\n  columns: [id]\n",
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
    payload = json.loads(result.stdout)
    assert payload["explain_context"]["value_pairs"] == [{"left": "total", "right": "amount"}]
    changed = payload["diff_result"]["changed"]
    assert len(changed) == 1
    assert changed[0]["key"] == "B"
    assert changed[0]["amount_delta"] == pytest.approx(5.0)


def test_compare_empty_key_or_value_option_is_error() -> None:
    for option in ("--key", "--value"):
        result = _invoke(_bench_args("case-14-identical-clean", option, " , "))
        assert result.exit_code == 2
        assert option in result.output


def test_compare_null_equal_flag_and_config_precedence(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "order_id,amount\nA,\nB,10.00\n")
    right = _write_csv(tmp_path / "right.csv", "order_id,amount\nA,\nB,10.00\n")
    base = ["compare", "--left", str(left), "--right", str(right), "--key", "order_id"]
    assert _invoke([*base, "--format", "json"]).exit_code == 1
    flag = _invoke([*base, "--null-equal", "--format", "json"])
    assert flag.exit_code == 0
    assert json.loads(flag.stdout)["diff_result"]["changed"] == []
    assert _invoke([*base, "--no-null-equal", "--format", "json"]).exit_code == 1

    cfg = tmp_path / "null-equal.yaml"
    cfg.write_text("version: 1\ncomparison:\n  null_equal: true\n", encoding="utf-8")
    with_cfg = _invoke([*base, "--config", str(cfg), "--format", "json"])
    assert with_cfg.exit_code == 0
    assert json.loads(with_cfg.stdout)["diff_result"]["changed"] == []
    overridden = _invoke([*base, "--config", str(cfg), "--no-null-equal", "--format", "json"])
    assert overridden.exit_code == 1


def test_compare_normalize_flags(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", 'order_id,amount\n" ＡＢＣ ",100.00\n')
    right = _write_csv(tmp_path / "right.csv", "order_id,amount\nabc,100.00\n")
    base = [
        "compare",
        "--left",
        str(left),
        "--right",
        str(right),
        "--key",
        "order_id",
        "--format",
        "json",
    ]
    assert _invoke(base).exit_code == 1
    normalized = _invoke([*base, "--trim", "--ignore-case", "--normalize-width"])
    assert normalized.exit_code == 0
    assert json.loads(normalized.stdout)["diff_result"]["matched_rows"] == 1


def test_compare_no_explain_skips_attribution(tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = _invoke(
        _bench_args("case-01-refund-filter", "--no-explain", "--out", str(out), "--format", "json")
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["attribution"] is None
    assert payload["diff_result"]["total_amount_delta"] == pytest.approx(-12880.0)
    assert payload["explain_context"] is not None
    stored = load_diff_result_json(out / "diff-result.json")
    assert stored.attribution is None
    markdown = (out / "report.md").read_text(encoding="utf-8")
    assert "本次未执行归因（`--no-explain`）。" in markdown
    assert "未执行归因，无残差数据。" in markdown
    html_text = (out / "report.html").read_text(encoding="utf-8")
    assert "本次未执行归因（--no-explain）。" in html_text


def test_compare_errors_return_exit_two(tmp_path: Path) -> None:
    bad_format = _invoke(
        _bench_args("case-01-refund-filter", "--format", "xml", "--out", str(tmp_path / "nope"))
    )
    assert bad_format.exit_code == 2
    assert "错误：" in bad_format.output
    assert "--format" in bad_format.output
    assert not (tmp_path / "nope").exists()

    missing = _invoke(
        [
            "compare",
            "--left",
            str(tmp_path / "a.csv"),
            "--right",
            str(tmp_path / "b.csv"),
            "--key",
            "id",
        ]
    )
    assert missing.exit_code == 2
    assert "不存在" in missing.output

    case_dir = BENCH_DIR / "case-14-identical-clean"
    no_key = _invoke(
        [
            "compare",
            "--left",
            str(case_dir / "left.csv"),
            "--right",
            str(case_dir / "right.csv"),
        ]
    )
    assert no_key.exit_code == 2
    assert "缺少主键列" in no_key.output

    bad_mode = _invoke(_bench_args("case-14-identical-clean", "--key-mode", "bogus"))
    assert bad_mode.exit_code == 2
    assert "--key-mode" in bad_mode.output

    bad_config = tmp_path / "bad.yaml"
    bad_config.write_text("version: 1\nunknown_field: 1\n", encoding="utf-8")
    cfg_error = _invoke(_bench_args("case-14-identical-clean", "--config", str(bad_config)))
    assert cfg_error.exit_code == 2
    assert "unknown_field" in cfg_error.output

    ragged = _write_csv(tmp_path / "ragged.csv", "id,amount\nA\n")
    bad_csv = _invoke(
        [
            "compare",
            "--left",
            str(ragged),
            "--right",
            str(case_dir / "right.csv"),
            "--key",
            "id",
        ]
    )
    assert bad_csv.exit_code == 2
    assert "错误：" in bad_csv.output


def test_init_creates_template_and_handles_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "recon-diff.yaml"
    first = _invoke(["init", "-o", str(target)])
    assert first.exit_code == 0
    assert "已生成配置模板" in first.stdout
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    assert target.read_text(encoding="utf-8") == template
    config = load_config(target)
    assert config.version == 1
    assert config.key is not None and config.key.columns == ["order_id"]

    target.write_text("# custom\n", encoding="utf-8")
    again = _invoke(["init", "-o", str(target)])
    assert again.exit_code == 2
    assert "已存在" in again.output
    assert target.read_text(encoding="utf-8") == "# custom\n"

    forced = _invoke(["init", "-o", str(target), "--force"])
    assert forced.exit_code == 0
    assert target.read_text(encoding="utf-8") == template

    as_dir = _invoke(["init", "-o", str(tmp_path)])
    assert as_dir.exit_code == 2
    assert "目录" in as_dir.output


def test_init_default_output_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = _invoke(["init"])
    assert result.exit_code == 0
    assert (tmp_path / "recon-diff.yaml").is_file()


def test_explain_reruns_attribution_and_writes_reports(tmp_path: Path) -> None:
    out = tmp_path / "case01"
    compare_result = _invoke(
        _bench_args("case-01-refund-filter", "--out", str(out), "--format", "json")
    )
    assert compare_result.exit_code == 1
    diff_json = out / "diff-result.json"

    rerun = _invoke(["explain", "--diff-result", str(diff_json), "--format", "json"])
    assert rerun.exit_code == 1
    payload = json.loads(rerun.stdout)
    assert payload["schema_version"] == 1
    assert payload["attribution"]["explanations"][0]["rule"] == "filter_membership"
    assert payload["attribution"]["explained_amount"] == pytest.approx(12880.0)
    assert payload["diff_result"]["total_amount_delta"] == pytest.approx(-12880.0)

    md = _invoke(["explain", "--diff-result", str(diff_json), "--format", "md"])
    assert md.exit_code == 1
    assert md.stdout.startswith("# 对账报告：")
    assert "### 1. `filter_membership`" in md.stdout

    text = _invoke(["explain", "--diff-result", str(diff_json)])
    assert text.exit_code == 1
    assert "[filter_membership]" in text.stdout

    explain_out = tmp_path / "explain-out"
    written = _invoke(
        ["explain", "--diff-result", str(diff_json), "--out", str(explain_out), "--format", "md"]
    )
    assert written.exit_code == 1
    assert "已写出报告" in written.output
    assert {path.name for path in explain_out.iterdir()} == set(REPORT_FILENAMES)
    assert "### 1. `filter_membership`" in (explain_out / "report.md").read_text(encoding="utf-8")
    reloaded = load_diff_result_json(explain_out / "diff-result.json")
    assert reloaded.attribution is not None
    assert reloaded.attribution.explanations[0].rule == "filter_membership"


def test_explain_with_config_overrides_rules(tmp_path: Path) -> None:
    out = tmp_path / "case01"
    no_explain = _invoke(
        _bench_args("case-01-refund-filter", "--out", str(out), "--no-explain", "--format", "json")
    )
    assert no_explain.exit_code == 1
    diff_json = out / "diff-result.json"

    rerun = _invoke(["explain", "--diff-result", str(diff_json), "--format", "json"])
    assert rerun.exit_code == 1
    assert json.loads(rerun.stdout)["attribution"]["explanations"][0]["rule"] == "filter_membership"

    cfg = tmp_path / "rounding-only.yaml"
    cfg.write_text("version: 1\nexplain:\n  rules: [rounding]\n", encoding="utf-8")
    overridden = _invoke(
        ["explain", "--diff-result", str(diff_json), "--config", str(cfg), "--format", "json"]
    )
    assert overridden.exit_code == 1
    payload = json.loads(overridden.stdout)
    assert payload["attribution"]["explanations"] == []
    assert payload["attribution"]["residual_amount"] == pytest.approx(12880.0)
    assert payload["attribution"]["residual_ratio"] == pytest.approx(1.0)
    assert payload["explain_context"]["settings"]["rules"] == ["rounding"]


def test_explain_clean_case_exit_zero(tmp_path: Path) -> None:
    out = tmp_path / "clean"
    compared = _invoke(
        _bench_args("case-14-identical-clean", "--out", str(out), "--format", "json")
    )
    assert compared.exit_code == 0
    result = _invoke(
        ["explain", "--diff-result", str(out / "diff-result.json"), "--format", "json"]
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["attribution"]["explanations"] == []
    assert payload["attribution"]["residual_amount"] == 0.0


def test_explain_errors_return_exit_two(tmp_path: Path) -> None:
    missing = _invoke(["explain", "--diff-result", str(tmp_path / "missing.json")])
    assert missing.exit_code == 2
    assert "不存在" in missing.output

    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    invalid = _invoke(["explain", "--diff-result", str(bad)])
    assert invalid.exit_code == 2
    assert "不是合法 JSON" in invalid.output

    out = tmp_path / "case01"
    assert (
        _invoke(
            _bench_args("case-01-refund-filter", "--out", str(out), "--format", "json")
        ).exit_code
        == 1
    )
    diff_json = out / "diff-result.json"
    bad_format = _invoke(["explain", "--diff-result", str(diff_json), "--format", "yaml"])
    assert bad_format.exit_code == 2
    assert "--format" in bad_format.output

    missing_cfg = _invoke(
        ["explain", "--diff-result", str(diff_json), "--config", str(tmp_path / "no.yaml")]
    )
    assert missing_cfg.exit_code == 2
    assert "配置文件不存在" in missing_cfg.output

    payload = json.loads(diff_json.read_text(encoding="utf-8"))
    payload["schema_version"] = 99
    future = tmp_path / "future.json"
    future.write_text(json.dumps(payload), encoding="utf-8")
    unsupported = _invoke(["explain", "--diff-result", str(future)])
    assert unsupported.exit_code == 2
    assert "schema_version" in unsupported.output


class _FakeStream:
    def __init__(self, *, tty: bool, fail_reconfigure: bool = False) -> None:
        self._tty = tty
        self._fail = fail_reconfigure
        self.encoding = "utf-8"
        self.reconfigured: dict[str, object] | None = None

    def isatty(self) -> bool:
        return self._tty

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None

    def reconfigure(self, **kwargs: object) -> None:
        self.reconfigured = kwargs
        if self._fail:
            raise OSError("reconfigure not supported")


def test_err_console_handles_tty_and_non_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import cli

    monkeypatch.setattr(cli.sys, "stderr", _FakeStream(tty=True))
    tty_console = cli._err_console()
    assert tty_console.stderr is True

    monkeypatch.setattr(cli.sys, "stderr", _FakeStream(tty=False))
    pipe_console = cli._err_console()
    assert pipe_console.stderr is True


def test_out_console_handles_tty_and_non_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import cli

    monkeypatch.setattr(cli.sys, "stdout", _FakeStream(tty=True))
    assert cli._out_console().stderr is False
    monkeypatch.setattr(cli.sys, "stdout", _FakeStream(tty=False))
    assert cli._out_console().stderr is False


def test_main_reconfigures_stdio_and_invokes_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import cli

    out = _FakeStream(tty=False)
    err = _FakeStream(tty=False, fail_reconfigure=True)
    monkeypatch.setattr(cli.sys, "stdout", out)
    monkeypatch.setattr(cli.sys, "stderr", err)
    invoked: list[bool] = []
    monkeypatch.setattr(cli, "app", lambda: invoked.append(True))
    cli.main()
    assert out.reconfigured == {"encoding": "utf-8", "errors": "replace"}
    assert err.reconfigured == {"encoding": "utf-8", "errors": "replace"}
    assert invoked == [True]


def test_gui_help_lists_both_checks() -> None:
    result = _invoke(["gui", "--help"])
    assert result.exit_code == 0
    assert "--self-test" in _plain(result.stdout)
    assert "--check-runtime" in _plain(result.stdout)


def test_gui_self_test_runs_desktop_workflow_and_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import desktop_selftest

    calls: list[str] = []
    monkeypatch.setattr(desktop_selftest, "run_gui_self_test", lambda: calls.append("self-test"))
    result = _invoke(["gui", "--self-test"])
    assert result.exit_code == 0
    assert calls == ["self-test"]
    assert "桌面流程自检通过" in result.stdout


def test_gui_self_test_reports_startup_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import desktop_selftest

    def fail_startup() -> None:
        raise RuntimeError("无法连接图形显示")

    monkeypatch.setattr(desktop_selftest, "run_gui_self_test", fail_startup)
    result = _invoke(["gui", "--self-test"])
    assert result.exit_code == 2
    assert "无法连接图形显示" in result.output
    assert "桌面流程自检通过" not in result.output
    assert "Traceback" not in result.output


def test_gui_command_check_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import gui as gui_module

    monkeypatch.setattr(gui_module, "gui_runtime_check", lambda: "8.6.test")
    result = _invoke(["gui", "--check-runtime"])
    assert result.exit_code == 0
    assert "Tkinter 8.6.test 可用" in _plain(result.stdout)


def test_gui_command_passes_paths_and_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import gui as gui_module

    calls: list[tuple[str, str, str]] = []

    def fake_run_gui(*, left: str = "", right: str = "", config: str = "") -> int:
        calls.append((left, right, config))
        return 3

    monkeypatch.setattr(gui_module, "run_gui", fake_run_gui)
    result = _invoke(["gui", "--left", "L", "--right", "R", "--config", "C"])
    assert result.exit_code == 3
    assert calls == [("L", "R", "C")]


def test_gui_command_defaults_to_empty_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import gui as gui_module

    calls: list[tuple[str, str, str]] = []

    def fake_run_gui(*, left: str = "", right: str = "", config: str = "") -> int:
        calls.append((left, right, config))
        return 0

    monkeypatch.setattr(gui_module, "run_gui", fake_run_gui)
    result = _invoke(["gui"])
    assert result.exit_code == 0
    assert calls == [("", "", "")]


def test_gui_command_reports_missing_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(
        name: str,
        globals_: object = None,
        locals_: object = None,
        fromlist: object = (),
        level: int = 0,
    ) -> object:
        if name == "recon_diff" and fromlist and "gui" in fromlist:
            raise ImportError("No module named 'tkinter'")
        return real_import(name, globals_, locals_, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    result = _invoke(["gui"])
    assert result.exit_code == 2
    assert "Tkinter" in result.output


def test_gui_command_reports_launch_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from recon_diff import gui as gui_module

    def boom(**_kwargs: object) -> int:
        raise RuntimeError("Tk 初始化失败")

    monkeypatch.setattr(gui_module, "run_gui", boom)
    result = _invoke(["gui"])
    assert result.exit_code == 2
    assert "无法启动图形界面" in result.output
