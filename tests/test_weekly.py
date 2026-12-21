from __future__ import annotations

import io
import json
import re
import shutil
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from recon_diff.cli import app
from recon_diff.errors import ConfigError, DiffResultError
from recon_diff.io.writers import (
    WEEKLY_REPORT_FILENAMES,
    build_weekly_payload,
    load_diff_result_json,
    write_weekly_reports,
)
from recon_diff.report import (
    render_weekly_console,
    render_weekly_html,
    render_weekly_markdown,
    weekly_new_rows,
    weekly_overview_rows,
    weekly_recurring_rows,
    weekly_rule_rows,
    weekly_scope_rows,
    weekly_snapshot_rows,
    weekly_summary,
    weekly_transition_rows,
)
from recon_diff.weekly import (
    WeeklyInput,
    build_weekly,
    parse_weekly_inputs,
    run_weekly,
)

ROOT = Path(__file__).resolve().parents[1]
GMV_DIR = ROOT / "examples" / "gmv-recon"
runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "180"}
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


def _three_snapshots(tmp_path: Path) -> tuple[Path, Path, Path]:
    day1 = _compare(
        tmp_path,
        "day1",
        ["K1,100", "K2,200", "K3,300", "K4,400"],
        ["K1,100", "K2,210", "K4,400"],
        "--no-explain",
    )
    day2 = _compare(
        tmp_path,
        "day2",
        ["K1,100", "K2,200", "K3,300", "K4,400", "K5,500"],
        ["K1,100", "K2,220", "K3,300", "K5,500"],
        "--no-explain",
    )
    day3 = _compare(
        tmp_path,
        "day3",
        ["K1,100", "K2,200", "K3,300", "K4,400", "K5,500"],
        ["K1,100", "K2,230", "K3,300", "K4,400", "K5,500"],
        "--no-explain",
    )
    return day1, day2, day3


def _gmv_paths(tmp_path: Path) -> tuple[Path, Path]:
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
    return clean_out / "diff-result.json", gmv_out / "diff-result.json"


def test_parse_weekly_inputs_labels_dir_scan_and_mix(tmp_path: Path) -> None:
    root = tmp_path / "snapshots"
    for name in ("day1", "day2"):
        (root / name).mkdir(parents=True)
        (root / name / "diff-result.json").write_text("{}", encoding="utf-8")
    (root / "notes.txt").write_text("x", encoding="utf-8")
    parsed = parse_weekly_inputs([], directory=root)
    assert [item.label for item in parsed] == ["day1", "day2"]
    assert all(item.path.name == "diff-result.json" for item in parsed)

    explicit_file = tmp_path / "named" / "baseline.json"
    mixed = parse_weekly_inputs(
        [f"基线={explicit_file}", str(tmp_path / "named" / "snap.json")],
        directory=root,
    )
    assert [item.label for item in mixed] == ["基线", "snap", "day1", "day2"]
    assert mixed[0].path == explicit_file

    flat = tmp_path / "flat-week"
    (flat / "day2").mkdir(parents=True)
    (flat / "diff-result.json").write_text("{}", encoding="utf-8")
    (flat / "day2" / "diff-result.json").write_text("{}", encoding="utf-8")
    flat_inputs = parse_weekly_inputs([], directory=flat)
    assert [item.label for item in flat_inputs] == ["day2", "flat-week"]

    bare = parse_weekly_inputs([str(root / "day1" / "diff-result.json"), str(explicit_file)])
    assert [item.label for item in bare] == ["day1", "baseline"]


def test_parse_weekly_inputs_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="至少需要 2 份"):
        parse_weekly_inputs([])
    with pytest.raises(ConfigError, match="至少需要 2 份"):
        parse_weekly_inputs(["only-one.json"])
    with pytest.raises(ConfigError, match="标签必须唯一"):
        parse_weekly_inputs(["a=x.json", "a=y.json"])
    with pytest.raises(ConfigError, match="--input 格式"):
        parse_weekly_inputs(["=x.json"])
    with pytest.raises(ConfigError, match="--input 不能为空"):
        parse_weekly_inputs(["   ", "a=x.json"])
    with pytest.raises(ConfigError, match="快照目录不存在"):
        parse_weekly_inputs([], directory=tmp_path / "missing")
    file_dir = tmp_path / "file.txt"
    file_dir.write_text("x", encoding="utf-8")
    with pytest.raises(ConfigError, match="不是文件夹"):
        parse_weekly_inputs([], directory=file_dir)
    empty = tmp_path / "empty-dir"
    empty.mkdir()
    with pytest.raises(ConfigError, match="没有 diff-result.json"):
        parse_weekly_inputs([], directory=empty)

    root = tmp_path / "dup"
    (root / "day1").mkdir(parents=True)
    (root / "day1" / "diff-result.json").write_text("{}", encoding="utf-8")
    (root / "day2").mkdir(parents=True)
    (root / "day2" / "diff-result.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ConfigError, match="标签必须唯一"):
        parse_weekly_inputs(
            [f"day1={root / 'day1' / 'diff-result.json'}", "extra=x.json"], directory=root
        )


def test_weekly_three_snapshots_transitions_and_recurring(tmp_path: Path) -> None:
    day1, day2, day3 = _three_snapshots(tmp_path)
    inputs = [
        WeeklyInput("周一", day1),
        WeeklyInput("周二", day2),
        WeeklyInput("周三", day3),
    ]
    result = run_weekly(inputs)

    assert [snapshot.label for snapshot in result.snapshots] == ["周一", "周二", "周三"]
    assert [snapshot.diff_count for snapshot in result.snapshots] == [2, 2, 1]
    assert [snapshot.path for snapshot in result.snapshots] == [
        str(day1),
        str(day2),
        str(day3),
    ]
    assert result.snapshots[0].has_attribution is False
    assert result.snapshots[0].explained_ratio is None
    assert result.attribution_snapshot_count == 0
    assert result.attribution_complete is False
    assert result.rule_summaries == []
    assert result.left_name == "day1-left"
    assert result.right_name == "day1-right"
    assert result.key_columns == ["id"]
    assert result.key_mode == "exact"

    assert len(result.transitions) == 2
    first, second = result.transitions
    assert (first.previous_label, first.current_label) == ("周一", "周二")
    assert first.previous_diff_count == 2
    assert first.current_diff_count == 2
    assert (first.new_count, first.resolved_count, first.persistent_count) == (1, 1, 1)
    assert first.persistent_changed_count == 1
    assert first.has_new_differences is True
    assert [entry.key for entry in first.new_entries] == ["K4"]
    assert first.new_entries[0].current_delta == pytest.approx(-400.0)
    assert first.persistent_identities == ["changed:K2#1"]
    assert first.abs_delta_change == pytest.approx(110.0)
    assert first.amount_delta_change == pytest.approx(-90.0)
    assert (second.previous_label, second.current_label) == ("周二", "周三")
    assert (second.new_count, second.resolved_count, second.persistent_count) == (0, 1, 1)
    assert second.persistent_changed_count == 1
    assert second.has_new_differences is False
    assert second.new_entries == []
    assert second.persistent_identities == ["changed:K2#1"]

    assert result.new_total == 1
    assert result.resolved_total == 2
    assert result.persistent_total == 2
    assert result.persistent_changed_total == 2
    assert result.has_new_differences is True
    assert result.latest_new_count == 0
    assert result.first_snapshot.label == "周一"
    assert result.latest_snapshot.label == "周三"

    assert len(result.recurring_items) == 1
    recurring = result.recurring_items[0]
    assert recurring.identity == "changed:K2#1"
    assert recurring.kind == "changed"
    assert recurring.key == "K2"
    assert recurring.snapshot_count == 3
    assert recurring.persistent_count == 2
    assert recurring.latest_delta == pytest.approx(30.0)
    assert recurring.total_abs_delta == pytest.approx(60.0)
    assert recurring.max_abs_delta == pytest.approx(30.0)

    payload = result.to_dict()
    assert payload["snapshot_count"] == 3
    assert payload["new_total"] == 1
    assert payload["resolved_total"] == 2
    assert payload["persistent_total"] == 2
    assert payload["persistent_changed_total"] == 2
    assert payload["latest_new_count"] == 0
    assert payload["has_new_differences"] is True
    assert payload["attribution_complete"] is False
    assert len(payload["snapshots"]) == 3
    assert len(payload["transitions"]) == 2
    assert len(payload["recurring_items"]) == 1
    assert payload["transitions"][1]["new_entries"] == []
    json.dumps(payload, ensure_ascii=False)

    assert "全部快照均未执行归因" in weekly_summary(result)
    assert "期间存在新增差异" in weekly_summary(result)
    overview = dict(weekly_overview_rows(result))
    assert overview["最新差异数"] == "1"
    assert overview["相邻期新增合计"] == "1"
    assert overview["相邻期已解决合计"] == "2"
    assert overview["相邻期持续合计"] == "2"
    assert overview["持续差异中发生变化合计"] == "2"
    assert overview["跨期重复出现差异"] == "1"
    assert overview["已归因快照"] == "0/3"
    assert overview["最新归因解释率"] == "—"
    scope = dict(weekly_scope_rows(result))
    assert scope["主键列"] == "id"
    assert scope["快照 1：周一"] == str(day1)
    assert len(weekly_snapshot_rows(result)) == 3
    assert weekly_transition_rows(result)[0][0] == "周一 → 周二"
    assert weekly_new_rows(result.transitions[-1]) == []
    assert weekly_recurring_rows(result)[0][0] == "changed:K2#1"

    buffer = io.StringIO()
    render_weekly_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=200),
    )
    text = buffer.getvalue()
    assert "周报：" in text
    assert "快照 3 份：周一 → 周三" in text
    assert "最新一期新增差异：周三 无新增差异。" in text
    assert "高频差异主键（共 1 项）" in text
    assert "归因规则累计：全部快照均未执行归因。" in text


def test_weekly_cli_exit_one_and_writes_reports(tmp_path: Path) -> None:
    day1, day2, day3 = _three_snapshots(tmp_path)
    out_dir = tmp_path / "out" / "weekly"
    args = [
        "weekly",
        "--input",
        f"周一={day1}",
        "--input",
        f"周二={day2}",
        "--input",
        f"周三={day3}",
        "--out",
        str(out_dir),
        "--format",
        "json",
    ]
    result = _invoke(args)
    assert result.exit_code == 1
    assert "已写出周报" in result.output
    assert {path.name for path in out_dir.iterdir()} == set(WEEKLY_REPORT_FILENAMES)
    expected = run_weekly(
        [WeeklyInput("周一", day1), WeeklyInput("周二", day2), WeeklyInput("周三", day3)]
    )
    payload = json.loads((out_dir / "weekly-result.json").read_text(encoding="utf-8"))
    assert payload == build_weekly_payload(expected)
    weekly = payload["weekly_result"]
    assert weekly["snapshot_count"] == 3
    assert weekly["latest_new_count"] == 0
    assert weekly["has_new_differences"] is True
    assert weekly["new_total"] == 1

    markdown = (out_dir / "weekly-report.md").read_text(encoding="utf-8")
    assert markdown.startswith("# 周报：")
    for heading in (
        "## 摘要",
        "## 快照概览",
        "## 相邻期变化",
        "## 最新一期新增差异（周三）",
        "## 高频差异主键",
        "## 归因规则累计",
        "## 口径",
    ):
        assert heading in markdown
    assert "最新一期（周三）无新增差异。" in markdown
    assert "changed:K2#1" in markdown
    assert "全部快照均未执行归因" in markdown
    html = (out_dir / "weekly-report.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html
    assert "周报" in html
    assert "http://" not in html and "https://" not in html

    text_result = _invoke(
        [
            "weekly",
            "--input",
            f"周一={day1}",
            "--input",
            f"周二={day2}",
            "--input",
            f"周三={day3}",
        ]
    )
    assert text_result.exit_code == 1
    plain = _plain(text_result.stdout)
    assert "周报：" in plain
    assert "快照概览" in plain
    assert "相邻期变化" in plain

    md_result = _invoke(
        ["weekly", "--input", f"周一={day1}", "--input", f"周二={day2}", "--format", "md"]
    )
    assert md_result.exit_code == 1
    assert md_result.stdout.startswith("# 周报：")
    assert "## 相邻期变化" in md_result.stdout


def test_weekly_exit_zero_when_no_transition_has_new_differences(tmp_path: Path) -> None:
    day1 = _compare(
        tmp_path,
        "clean1",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,210"],
        "--no-explain",
    )
    day2 = _compare(
        tmp_path,
        "clean2",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,220"],
        "--no-explain",
    )
    day3 = _compare(
        tmp_path,
        "clean3",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,200"],
        "--no-explain",
    )
    result = _invoke(
        [
            "weekly",
            "--input",
            f"d1={day1}",
            "--input",
            f"d2={day2}",
            "--input",
            f"d3={day3}",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)["weekly_result"]
    assert payload["new_total"] == 0
    assert payload["resolved_total"] == 1
    assert payload["persistent_total"] == 1
    assert payload["persistent_changed_total"] == 1
    assert payload["has_new_differences"] is False
    assert payload["latest_new_count"] == 0
    assert len(payload["recurring_items"]) == 1
    recurring = payload["recurring_items"][0]
    assert recurring["identity"] == "changed:K2#1"
    assert recurring["snapshot_count"] == 2
    assert recurring["persistent_count"] == 1

    weekly = run_weekly([WeeklyInput("d1", day1), WeeklyInput("d2", day2), WeeklyInput("d3", day3)])
    assert "期间无新增差异" in weekly_summary(weekly)
    assert "changed:K2#1" in render_weekly_markdown(weekly)
    assert "changed:K2#1" in render_weekly_html(weekly)


def test_weekly_rule_summaries_complete_and_partial_attribution(tmp_path: Path) -> None:
    clean_path, gmv_path = _gmv_paths(tmp_path)
    result = run_weekly(
        [
            WeeklyInput("d1", clean_path),
            WeeklyInput("d2", gmv_path),
            WeeklyInput("d3", gmv_path),
        ]
    )
    assert result.attribution_snapshot_count == 3
    assert result.attribution_complete is True
    assert [snapshot.explained_ratio for snapshot in result.snapshots] == [
        pytest.approx(0.0),
        pytest.approx(1.0),
        pytest.approx(1.0),
    ]
    assert [snapshot.explained_amount for snapshot in result.snapshots] == [
        pytest.approx(0.0),
        pytest.approx(4830.0),
        pytest.approx(4830.0),
    ]
    assert [snapshot.residual_amount for snapshot in result.snapshots] == [
        pytest.approx(0.0),
        pytest.approx(0.0),
        pytest.approx(0.0),
    ]
    first, second = result.transitions
    assert first.rule_comparable is True
    assert first.has_new_differences is True
    assert (first.new_count, first.resolved_count, first.persistent_count) == (6, 0, 0)
    assert second.rule_comparable is True
    assert second.has_new_differences is False
    assert (second.new_count, second.resolved_count, second.persistent_count) == (0, 0, 6)
    assert second.persistent_changed_count == 0
    assert len(first.rule_changes) == 2

    rows = weekly_rule_rows(result)
    assert rows == [
        ["filter_membership", "2", "6000.00", "3000.00"],
        ["currency", "2", "3660.00", "1830.00"],
    ]
    assert len(result.recurring_items) == 6
    assert all(item.snapshot_count == 2 for item in result.recurring_items)
    assert all(item.persistent_count == 1 for item in result.recurring_items)
    assert all(item.latest_delta is not None for item in result.recurring_items)
    assert weekly_overview_rows and dict(weekly_overview_rows(result))["已归因快照"] == "3/3"
    assert dict(weekly_scope_rows(result))["主键列"] == "order_id"
    assert "归因解释率 0.00% → 100.00%" in weekly_summary(result)
    assert "期间存在新增差异" in weekly_summary(result)

    complete_md = render_weekly_markdown(result)
    assert "filter_membership" in complete_md
    assert "货币" in complete_md or "currency" in complete_md
    assert "部分快照未执行归因" not in complete_md
    complete_html = render_weekly_html(result)
    assert "归因规则累计" in complete_html
    assert "filter_membership" in complete_html
    buffer = io.StringIO()
    render_weekly_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=200),
    )
    text = buffer.getvalue()
    assert "归因规则累计" in text
    assert "filter_membership" in text

    clean = run_weekly([WeeklyInput("a", clean_path), WeeklyInput("b", clean_path)])
    assert clean.attribution_complete is True
    assert clean.rule_summaries == []
    assert "已归因快照均无规则归因记录。" in render_weekly_markdown(clean)
    assert "已归因快照均无规则归因记录。" in render_weekly_html(clean)
    buffer = io.StringIO()
    render_weekly_console(
        clean,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=200),
    )
    assert "归因规则累计：已归因快照均无规则归因记录。" in buffer.getvalue()

    stored_clean = load_diff_result_json(clean_path)
    stored_gmv = load_diff_result_json(gmv_path)
    partial = build_weekly(
        [
            (WeeklyInput("d1", clean_path), stored_clean),
            (WeeklyInput("d2", gmv_path), replace(stored_gmv, attribution=None)),
            (WeeklyInput("d3", gmv_path), stored_gmv),
        ]
    )
    assert partial.attribution_snapshot_count == 2
    assert partial.attribution_complete is False
    assert [item.rule for item in partial.rule_summaries] == ["filter_membership", "currency"]
    assert partial.rule_summaries[0].snapshot_count == 1
    assert partial.rule_summaries[0].total_explained_amount == pytest.approx(3000.0)
    assert partial.rule_summaries[0].latest_explained_amount == pytest.approx(3000.0)
    assert partial.rule_summaries[1].total_explained_amount == pytest.approx(1830.0)
    assert partial.transitions[0].rule_comparable is False
    assert partial.transitions[1].rule_comparable is False
    assert "已归因快照 2/3" in weekly_summary(partial)
    partial_md = render_weekly_markdown(partial)
    assert "部分快照未执行归因，以上仅汇总 2/3 份已归因快照。" in partial_md
    assert "部分快照未执行归因，以上仅汇总 2/3 份已归因快照。" in render_weekly_html(partial)
    buffer = io.StringIO()
    render_weekly_console(
        partial,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=200),
    )
    assert "部分快照未执行归因，以上仅汇总 2/3 份已归因快照。" in buffer.getvalue()

    out_dir = tmp_path / "partial-out"
    files = write_weekly_reports(out_dir, partial)
    assert files.markdown.name == "weekly-report.md"
    assert files.html.name == "weekly-report.html"
    assert files.json.name == "weekly-result.json"
    assert json.loads(files.json.read_text(encoding="utf-8")) == build_weekly_payload(partial)


def test_weekly_compatibility_and_input_errors(tmp_path: Path) -> None:
    day1 = _compare(tmp_path, "compat-a", ["K1,100"], ["K1,110"], "--no-explain")
    other = _compare(
        tmp_path,
        "compat-b",
        ["K1,100"],
        ["K1,110"],
        "--no-explain",
        header="order_id,amount",
        key="order_id",
    )
    incompatible = _invoke(["weekly", "--input", f"a={day1}", "--input", f"b={other}"])
    assert incompatible.exit_code == 2
    assert "口径一致" in incompatible.output
    assert "主键列一致" in incompatible.output
    with pytest.raises(ConfigError, match="口径一致"):
        run_weekly([WeeklyInput("a", day1), WeeklyInput("b", other)])
    with pytest.raises(ConfigError, match="至少需要 2 份"):
        run_weekly([WeeklyInput("a", day1)])

    missing = _invoke(
        ["weekly", "--input", f"a={day1}", "--input", f"b={tmp_path / 'missing.json'}"]
    )
    assert missing.exit_code == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    invalid = _invoke(["weekly", "--input", f"a={day1}", "--input", f"b={bad}"])
    assert invalid.exit_code == 2
    with pytest.raises(DiffResultError):
        run_weekly([WeeklyInput("a", day1), WeeklyInput("b", bad)])
    bad_format = _invoke(
        ["weekly", "--input", f"a={day1}", "--input", f"b={day1}", "--format", "xml"]
    )
    assert bad_format.exit_code == 2
    assert "--format" in bad_format.output
    single = _invoke(["weekly", "--input", f"a={day1}"])
    assert single.exit_code == 2
    assert "至少需要 2 份" in single.output
    duplicate = _invoke(["weekly", "--input", f"a={day1}", "--input", f"a={day1}"])
    assert duplicate.exit_code == 2
    assert "标签必须唯一" in duplicate.output
    no_args = _invoke(["weekly"])
    assert no_args.exit_code == 2
    assert "至少需要 2 份" in no_args.output
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    no_dir = _invoke(["weekly", "--dir", str(empty_dir)])
    assert no_dir.exit_code == 2
    assert "没有 diff-result.json" in no_dir.output
    missing_dir = _invoke(["weekly", "--dir", str(tmp_path / "nope")])
    assert missing_dir.exit_code == 2
    assert "快照目录不存在" in missing_dir.output
    as_file = tmp_path / "not-a-dir.txt"
    as_file.write_text("x", encoding="utf-8")
    file_dir = _invoke(["weekly", "--dir", str(as_file)])
    assert file_dir.exit_code == 2
    assert "不是文件夹" in file_dir.output


def test_weekly_dir_scan_and_bare_path_labels(tmp_path: Path) -> None:
    day1 = _compare(
        tmp_path,
        "scan-day1",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,210"],
        "--no-explain",
    )
    day2 = _compare(
        tmp_path,
        "scan-day2",
        ["K1,100", "K2,200"],
        ["K1,100", "K2,220"],
        "--no-explain",
    )
    root = tmp_path / "exports"
    (root / "2026-12-20").mkdir(parents=True)
    (root / "2026-12-21").mkdir(parents=True)
    shutil.copy2(day1, root / "2026-12-20" / "diff-result.json")
    shutil.copy2(day2, root / "2026-12-21" / "diff-result.json")
    result = _invoke(["weekly", "--dir", str(root), "--format", "json"])
    assert result.exit_code == 0
    weekly = json.loads(result.stdout)["weekly_result"]
    assert [snapshot["label"] for snapshot in weekly["snapshots"]] == [
        "2026-12-20",
        "2026-12-21",
    ]
    assert "2026-12-20" in weekly["snapshots"][0]["path"]
    assert weekly["new_total"] == 0
    assert weekly["persistent_total"] == 1
    assert weekly["persistent_changed_total"] == 1

    bare = _invoke(["weekly", "--input", str(day1), "--input", str(day2), "--format", "json"])
    assert bare.exit_code == 0
    labels = [
        snapshot["label"] for snapshot in json.loads(bare.stdout)["weekly_result"]["snapshots"]
    ]
    assert labels == ["scan-day1-out", "scan-day2-out"]


def test_weekly_render_caps_and_console_truncation(tmp_path: Path) -> None:
    clean = _compare(tmp_path, "cap-clean", ["K1,100"], ["K1,100"], "--no-explain")
    keys = [f"K{index}" for index in range(1, 27)]
    left_rows = [f"{key},{index * 100}" for index, key in enumerate(keys, start=1)]
    many = _compare(tmp_path, "cap-many", left_rows, ["K1,100"], "--no-explain")

    two = run_weekly([WeeklyInput("day1", clean), WeeklyInput("day2", many)])
    assert two.latest_new_count == 25
    assert two.recurring_items == []
    assert len(two.transitions[0].new_entries) == 25
    markdown = render_weekly_markdown(two)
    assert "仅显示前 20 项，共 25 项" in markdown
    assert "没有跨期重复出现的差异项。" in markdown
    html = render_weekly_html(two)
    assert "仅显示前 20 项，共 25 项" in html
    assert "没有跨期重复出现的差异项。" in html
    buffer = io.StringIO()
    render_weekly_console(
        two,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=220),
        max_items=2,
    )
    text = buffer.getvalue()
    assert "最新一期新增差异（day2，共 25 项）" in text
    assert "仅显示前 2 项新增差异，其余 23 项" in text
    assert "高频差异主键：没有跨期重复出现的差异项。" in text
    assert "归因规则累计：全部快照均未执行归因。" in text

    three = run_weekly(
        [
            WeeklyInput("day1", clean),
            WeeklyInput("day2", many),
            WeeklyInput("day3", many),
        ]
    )
    assert len(three.recurring_items) == 25
    assert all(item.snapshot_count == 2 for item in three.recurring_items)
    assert all(item.persistent_count == 1 for item in three.recurring_items)
    assert len(weekly_recurring_rows(three, limit=20)) == 20
    assert len(weekly_recurring_rows(three)) == 25
    three_md = render_weekly_markdown(three)
    assert "仅显示前 20 项，共 25 项" in three_md
    assert "最新一期（day3）无新增差异。" in three_md
    buffer = io.StringIO()
    render_weekly_console(
        three,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=220),
        max_items=3,
    )
    three_text = buffer.getvalue()
    assert "最新一期新增差异：day3 无新增差异。" in three_text
    assert "高频差异主键（共 25 项）" in three_text
    assert "仅显示前 3 项高频差异，其余 22 项" in three_text


def test_weekly_cli_help() -> None:
    result = _invoke(["weekly", "--help"])
    assert result.exit_code == 0
    output = _plain(result.stdout)
    for option in ("--input", "--dir", "--format", "--out"):
        assert option in output
