from __future__ import annotations

import io
import json
import re
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from recon_diff.baseline import build_baseline, compare_baseline_files
from recon_diff.cli import app
from recon_diff.errors import ConfigError, DiffResultError
from recon_diff.io.writers import (
    BASELINE_REPORT_FILENAMES,
    build_baseline_payload,
    load_diff_result_json,
    write_baseline_reports,
)
from recon_diff.models import AttributionResult
from recon_diff.report import (
    baseline_overview_rows,
    baseline_scope_rows,
    baseline_summary,
    render_baseline_console,
    render_baseline_html,
    render_baseline_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
GMV_DIR = ROOT / "examples" / "gmv-recon"
runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "160"}
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _invoke(args: list[str]) -> Result:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _plain(text: str) -> str:
    return _ANSI.sub("", text)


def _write_csv(path: Path, header: str, rows: list[str]) -> Path:
    path.write_text(header + "\n" + "".join(f"{row}\n" for row in rows), encoding="utf-8")
    return path


def _compare(
    tmp_path: Path,
    name: str,
    left_rows: list[str],
    right_rows: list[str],
    *extra: str,
    header: str = "id,amount",
    key: str = "id",
) -> Path:
    left = _write_csv(tmp_path / f"{name}-left.csv", header, left_rows)
    right = _write_csv(tmp_path / f"{name}-right.csv", header, right_rows)
    out_dir = tmp_path / f"{name}-out"
    result = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--key",
            key,
            "--out",
            str(out_dir),
            "--format",
            "json",
            *extra,
        ]
    )
    assert result.exit_code in (0, 1), result.output
    return out_dir / "diff-result.json"


def _change_fixtures(tmp_path: Path) -> tuple[Path, Path]:
    previous = _compare(
        tmp_path,
        "previous",
        ["K1,100", "K2,200", "K3,300", "K4,400"],
        ["K1,100", "K2,210", "K4,400"],
        "--no-explain",
    )
    current = _compare(
        tmp_path,
        "current",
        ["K1,100", "K2,200", "K3,300", "K4,400", "K5,500"],
        ["K1,100", "K2,220", "K3,300", "K5,500"],
        "--no-explain",
    )
    return previous, current


def test_baseline_entries_new_resolved_persistent_and_totals(tmp_path: Path) -> None:
    previous, current = _change_fixtures(tmp_path)
    result = compare_baseline_files(previous, current)

    assert result.previous_file == str(previous)
    assert result.current_file == str(current)
    assert result.key_columns == ["id"]
    assert result.key_mode == "exact"
    assert result.previous_diff_count == 2
    assert result.current_diff_count == 2
    assert [entry.status for entry in result.entries] == ["new", "resolved", "persistent"]
    assert len(result.new_entries) == 1
    assert len(result.resolved_entries) == 1
    assert len(result.persistent_entries) == 1
    assert result.persistent_changed_count == 1
    assert result.has_new_differences is True

    new_entry, resolved_entry, persistent_entry = result.entries
    assert new_entry.identity == "removed:K4#1"
    assert new_entry.kind == "removed"
    assert new_entry.key == "K4"
    assert new_entry.previous_item_id is None
    assert new_entry.current_item_id == "removed-1"
    assert new_entry.previous_delta is None
    assert new_entry.current_delta == pytest.approx(-400.0)
    assert new_entry.delta_change is None
    assert new_entry.amount_changed is False
    assert new_entry.current_detail == "左表多出整行，金额 400.00"

    assert resolved_entry.identity == "removed:K3#1"
    assert resolved_entry.key == "K3"
    assert resolved_entry.previous_delta == pytest.approx(-300.0)
    assert resolved_entry.current_delta is None
    assert resolved_entry.previous_detail == "左表多出整行，金额 300.00"

    assert persistent_entry.identity == "changed:K2#1"
    assert persistent_entry.kind == "changed"
    assert persistent_entry.key == "K2"
    assert persistent_entry.previous_item_id == "changed-1"
    assert persistent_entry.current_item_id == "changed-1"
    assert persistent_entry.previous_delta == pytest.approx(10.0)
    assert persistent_entry.current_delta == pytest.approx(20.0)
    assert persistent_entry.delta_change == pytest.approx(10.0)
    assert persistent_entry.amount_changed is True
    assert persistent_entry.detail_changed is True
    assert "200 → 210" in persistent_entry.previous_detail
    assert "200 → 220" in persistent_entry.current_detail

    assert result.previous_total_abs_delta == pytest.approx(310.0)
    assert result.current_total_abs_delta == pytest.approx(420.0)
    assert result.abs_delta_change == pytest.approx(110.0)
    assert result.previous_total_amount_delta == pytest.approx(-290.0)
    assert result.current_total_amount_delta == pytest.approx(-380.0)
    assert result.amount_delta_change == pytest.approx(-90.0)
    assert result.rule_comparable is False
    assert result.rule_changes == []
    assert result.previous_explained_ratio is None
    assert result.current_explained_ratio is None

    payload = result.to_dict()
    assert payload["new_count"] == 1
    assert payload["resolved_count"] == 1
    assert payload["persistent_count"] == 1
    assert payload["persistent_changed_count"] == 1
    assert payload["has_new_differences"] is True
    assert payload["abs_delta_change"] == pytest.approx(110.0)
    assert len(payload["entries"]) == 3
    json.dumps(payload, ensure_ascii=False)


def test_baseline_identity_is_stable_when_row_order_shifts(tmp_path: Path) -> None:
    previous = _compare(
        tmp_path,
        "prev-order",
        ["K1,100", "K2,200", "K3,300"],
        ["K1,100", "K2,210", "K3,330"],
        "--no-explain",
    )
    current = _compare(
        tmp_path,
        "curr-order",
        ["K3,300", "K2,200", "K1,100"],
        ["K3,340", "K1,100", "K2,220"],
        "--no-explain",
    )
    previous_stored = load_diff_result_json(previous)
    current_stored = load_diff_result_json(current)
    assert [item.item_id for item in previous_stored.result.changed] == ["changed-1", "changed-2"]
    assert [item.key for item in previous_stored.result.changed] == ["K2", "K3"]
    assert [item.key for item in current_stored.result.changed] == ["K3", "K2"]

    result = build_baseline(previous_stored, current_stored)
    assert len(result.new_entries) == 0
    assert len(result.resolved_entries) == 0
    assert len(result.persistent_entries) == 2
    by_identity = {entry.identity: entry for entry in result.entries}
    assert set(by_identity) == {"changed:K2#1", "changed:K3#1"}
    k3 = by_identity["changed:K3#1"]
    assert k3.previous_item_id == "changed-2"
    assert k3.current_item_id == "changed-1"
    assert k3.previous_delta == pytest.approx(30.0)
    assert k3.current_delta == pytest.approx(40.0)
    assert k3.delta_change == pytest.approx(10.0)
    k2 = by_identity["changed:K2#1"]
    assert k2.previous_item_id == "changed-1"
    assert k2.current_item_id == "changed-2"
    assert k2.delta_change == pytest.approx(10.0)


def test_baseline_no_new_differences_exit_zero(tmp_path: Path) -> None:
    previous = _compare(
        tmp_path,
        "persist-prev",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,210"],
        "--no-explain",
    )
    current = _compare(
        tmp_path,
        "persist-curr",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,220"],
        "--no-explain",
    )
    result = _invoke(
        [
            "baseline",
            "--previous",
            str(previous),
            "--current",
            str(current),
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["baseline_result"]["new_count"] == 0
    assert payload["baseline_result"]["persistent_count"] == 1
    assert payload["baseline_result"]["has_new_differences"] is False

    clean = _compare(
        tmp_path,
        "clean",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,200"],
        "--no-explain",
    )
    resolved = compare_baseline_files(previous, clean)
    assert resolved.new_entries == []
    assert len(resolved.resolved_entries) == 1
    assert resolved.has_new_differences is False
    exit_result = _invoke(
        ["baseline", "--previous", str(previous), "--current", str(clean), "--format", "json"]
    )
    assert exit_result.exit_code == 0


def test_baseline_cli_new_differences_exit_one_and_writes_reports(tmp_path: Path) -> None:
    previous, current = _change_fixtures(tmp_path)
    out_dir = tmp_path / "out" / "baseline"
    result = _invoke(
        [
            "baseline",
            "--previous",
            str(previous),
            "--current",
            str(current),
            "--out",
            str(out_dir),
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 1
    assert "已写出基线对比报告" in result.output
    assert {path.name for path in out_dir.iterdir()} == set(BASELINE_REPORT_FILENAMES)
    expected = compare_baseline_files(previous, current)
    payload = json.loads((out_dir / "baseline-result.json").read_text(encoding="utf-8"))
    assert payload == build_baseline_payload(expected)
    markdown = (out_dir / "baseline-report.md").read_text(encoding="utf-8")
    assert markdown.startswith("# 基线对比报告：")
    assert "## 差异项变化" in markdown
    assert "新增差异" in markdown
    assert "已解决" in markdown
    assert "持续差异" in markdown
    assert "至少一份快照未执行归因" in markdown
    html = (out_dir / "baseline-report.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html
    assert "基线对比报告" in html
    assert "http://" not in html and "https://" not in html


def test_baseline_cli_text_and_markdown(tmp_path: Path) -> None:
    previous, current = _change_fixtures(tmp_path)
    base = ["baseline", "--previous", str(previous), "--current", str(current)]
    text_result = _invoke(base)
    assert text_result.exit_code == 1
    text = _plain(text_result.stdout)
    assert "基线对比报告：" in text
    assert "差异项变化（共 3 项）" in text
    assert "新增差异" in text
    md_result = _invoke([*base, "--format", "md"])
    assert md_result.exit_code == 1
    assert md_result.stdout.startswith("# 基线对比报告：")
    assert "removed:K4#1" not in md_result.stdout
    assert "K4" in md_result.stdout


def test_baseline_rule_changes_new_and_resolved(tmp_path: Path) -> None:
    config = GMV_DIR / "config.yaml"
    left = GMV_DIR / "left.csv"
    right = GMV_DIR / "right.csv"
    clean_right = tmp_path / "right_clean.csv"
    frame = pd.read_csv(left, dtype=str, keep_default_na=False)
    frame = frame.rename(columns={"created_at": "pay_time", "amount": "pay_amount"})
    frame.to_csv(clean_right, index=False)

    clean_out = tmp_path / "clean"
    clean_run = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(clean_right),
            "--config",
            str(config),
            "--out",
            str(clean_out),
            "--format",
            "json",
        ]
    )
    assert clean_run.exit_code == 0
    gmv_out = tmp_path / "gmv"
    gmv_run = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--config",
            str(config),
            "--out",
            str(gmv_out),
            "--format",
            "json",
        ]
    )
    assert gmv_run.exit_code == 1

    clean_path = clean_out / "diff-result.json"
    gmv_path = gmv_out / "diff-result.json"
    new_result = compare_baseline_files(clean_path, gmv_path)
    assert new_result.rule_comparable is True
    assert new_result.previous_explained_ratio == pytest.approx(0.0)
    assert new_result.current_explained_ratio == pytest.approx(1.0)
    assert [(item.rule, item.status) for item in new_result.rule_changes] == [
        ("filter_membership", "new"),
        ("currency", "new"),
    ]
    assert new_result.rule_changes[0].previous_amount == pytest.approx(0.0)
    assert new_result.rule_changes[0].current_amount == pytest.approx(3000.0)
    assert new_result.rule_changes[0].change == pytest.approx(3000.0)
    assert new_result.rule_changes[1].current_amount == pytest.approx(1830.0)
    assert len(new_result.new_entries) == 6
    assert new_result.has_new_differences is True

    resolved_result = compare_baseline_files(gmv_path, clean_path)
    assert resolved_result.rule_comparable is True
    assert [(item.rule, item.status) for item in resolved_result.rule_changes] == [
        ("filter_membership", "resolved"),
        ("currency", "resolved"),
    ]
    assert resolved_result.rule_changes[0].previous_amount == pytest.approx(3000.0)
    assert resolved_result.rule_changes[0].current_amount == pytest.approx(0.0)
    assert resolved_result.new_entries == []
    assert len(resolved_result.resolved_entries) == 6
    assert resolved_result.has_new_differences is False

    same_result = compare_baseline_files(gmv_path, gmv_path)
    assert [(item.rule, item.status) for item in same_result.rule_changes] == [
        ("currency", "persistent"),
        ("filter_membership", "persistent"),
    ]
    assert all(item.change == 0.0 for item in same_result.rule_changes)
    assert same_result.persistent_changed_count == 0


def test_baseline_rule_comparable_false_when_one_snapshot_lacks_attribution(tmp_path: Path) -> None:
    previous, current = _change_fixtures(tmp_path)
    previous_stored = load_diff_result_json(previous)
    current_stored = load_diff_result_json(current)
    attribution = AttributionResult(
        explanations=[],
        total_abs_delta=420.0,
        total_amount_delta=-380.0,
        explained_amount=0.0,
        explained_net_amount=0.0,
        explained_ratio=0.0,
        residual_amount=420.0,
        residual_net_amount=-380.0,
        residual_ratio=1.0,
        residual_item_ids=[],
    )
    with_attribution = replace(current_stored, attribution=attribution)
    result = build_baseline(previous_stored, with_attribution)
    assert result.rule_comparable is False
    assert result.rule_changes == []
    assert result.previous_explained_ratio is None
    assert result.current_explained_ratio is not None
    assert "至少一份快照未执行归因" in baseline_summary(result)


def test_baseline_compatibility_and_errors(tmp_path: Path) -> None:
    previous, current = _change_fixtures(tmp_path)
    previous_stored = load_diff_result_json(previous)
    current_stored = load_diff_result_json(current)
    with pytest.raises(ConfigError, match="主键列一致"):
        build_baseline(
            replace(previous_stored, result=replace(previous_stored.result, key_columns=["other"])),
            current_stored,
        )
    with pytest.raises(ConfigError, match="主键匹配模式一致"):
        build_baseline(
            replace(previous_stored, result=replace(previous_stored.result, key_mode="fuzzy")),
            current_stored,
        )
    with pytest.raises(ConfigError, match="值列对一致"):
        changed_pairs = [replace(pair, left="other") for pair in previous_stored.result.value_pairs]
        build_baseline(
            replace(
                previous_stored, result=replace(previous_stored.result, value_pairs=changed_pairs)
            ),
            current_stored,
        )

    other_key = _compare(
        tmp_path,
        "otherkey",
        ["K1,100"],
        ["K1,100"],
        header="order_id,amount",
        key="order_id",
    )
    incompatible = _invoke(["baseline", "--previous", str(previous), "--current", str(other_key)])
    assert incompatible.exit_code == 2
    assert "主键列一致" in incompatible.output

    missing = _invoke(
        ["baseline", "--previous", str(tmp_path / "missing.json"), "--current", str(current)]
    )
    assert missing.exit_code == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    invalid = _invoke(["baseline", "--previous", str(bad), "--current", str(current)])
    assert invalid.exit_code == 2
    with pytest.raises(DiffResultError):
        compare_baseline_files(bad, current)
    bad_format = _invoke(
        [
            "baseline",
            "--previous",
            str(previous),
            "--current",
            str(current),
            "--format",
            "xml",
        ]
    )
    assert bad_format.exit_code == 2
    assert "--format" in bad_format.output


def test_baseline_renderers_console_and_edge_cases(tmp_path: Path) -> None:
    previous, current = _change_fixtures(tmp_path)
    result = compare_baseline_files(previous, current)
    assert baseline_summary(result).startswith("基线对比：")
    assert dict(baseline_overview_rows(result))["新增差异"] == "1"
    assert dict(baseline_scope_rows(result))["主键列"] == "id"

    renderers = [
        render_baseline_markdown(result),
        render_baseline_html(result),
    ]
    assert "新增差异" in renderers[0]
    assert "至少一份快照未执行归因" in renderers[0]
    assert "<style>" in renderers[1]

    out_dir = tmp_path / "reports"
    files = write_baseline_reports(out_dir, result)
    assert files.markdown.name == "baseline-report.md"
    assert files.html.name == "baseline-report.html"
    assert files.json.name == "baseline-result.json"
    assert json.loads(files.json.read_text(encoding="utf-8")) == build_baseline_payload(result)

    buffer = io.StringIO()
    render_baseline_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=180),
        max_entries=1,
    )
    text = buffer.getvalue()
    assert "差异项变化（共 3 项）" in text
    assert "仅显示前 1 项差异，其余 2 项" in text
    assert "归因规则变化：至少一份快照未执行归因。" in text

    many_previous = _compare(
        tmp_path,
        "many-prev",
        ["K1,100"],
        ["K1,100"],
        "--no-explain",
    )
    many_current = _compare(
        tmp_path,
        "many-curr",
        [f"K{index},{index * 100}" for index in range(1, 13)],
        ["K12,1200"],
        "--no-explain",
    )
    many_result = compare_baseline_files(many_previous, many_current)
    assert len(many_result.entries) == 11
    buffer = io.StringIO()
    render_baseline_console(
        many_result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=180),
        max_entries=2,
    )
    assert "其余 9 项见 baseline-report.md" in buffer.getvalue()

    clean_previous = _compare(
        tmp_path,
        "clean-prev",
        ["K1,100"],
        ["K1,100"],
    )
    same = compare_baseline_files(clean_previous, clean_previous)
    assert same.rule_comparable is True
    assert "无新增、已解决或持续差异。" in render_baseline_markdown(same)
    assert "两份快照均无规则归因记录。" in render_baseline_markdown(same)
    buffer = io.StringIO()
    render_baseline_console(
        same,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=180),
    )
    assert "差异项变化：无新增、已解决或持续差异。" in buffer.getvalue()
    assert "归因规则变化：两份快照均无规则归因记录。" in buffer.getvalue()


def test_baseline_renderers_with_rule_table(tmp_path: Path) -> None:
    config = GMV_DIR / "config.yaml"
    left = GMV_DIR / "left.csv"
    right = GMV_DIR / "right.csv"
    out_dir = tmp_path / "gmv"
    run = _invoke(
        [
            "compare",
            "--left",
            str(left),
            "--right",
            str(right),
            "--config",
            str(config),
            "--out",
            str(out_dir),
            "--format",
            "json",
        ]
    )
    assert run.exit_code == 1
    stored = load_diff_result_json(out_dir / "diff-result.json")
    result = build_baseline(stored, stored)
    markdown = render_baseline_markdown(result)
    assert "filter_membership" in markdown
    assert "货币" in markdown or "currency" in markdown
    html = render_baseline_html(result)
    assert "归因规则变化" in html
    buffer = io.StringIO()
    render_baseline_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=180),
    )
    text = buffer.getvalue()
    assert "归因规则变化" in text
    assert "filter_membership" in text


def test_baseline_cli_help() -> None:
    result = _invoke(["baseline", "--help"])
    assert result.exit_code == 0
    output = _plain(result.stdout)
    for option in ("--previous", "--current", "--format", "--out"):
        assert option in output
