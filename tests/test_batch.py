from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from openpyxl import Workbook
from rich.console import Console
from typer.testing import CliRunner
from typer.testing import Result as CliResult

from recon_diff.batch import (
    BatchResult,
    BatchTaskResult,
    load_batch_config,
    run_batch,
)
from recon_diff.cli import app
from recon_diff.errors import ConfigError
from recon_diff.io.writers import (
    BATCH_REPORT_FILENAMES,
    build_batch_payload,
    write_batch_reports,
)
from recon_diff.report.batch import (
    batch_overview_rows,
    batch_summary,
    render_batch_console,
    render_batch_html,
    render_batch_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"}


def _invoke(args: list[str]) -> CliResult:
    result = runner.invoke(app, args, env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _d30_invalid_xlsx(path: Path, *, amount: int) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "日报"
    cells = {
        (4, 2): "id",
        (4, 3): "amount",
        (5, 2): "K1",
        (5, 3): 100,
        (4, 6): "id",
        (4, 7): "id",
        (5, 6): "K2",
        (5, 7): amount,
    }
    for (row, column), value in cells.items():
        sheet.cell(row=row, column=column, value=value)
    workbook.save(path)
    return path


def _make_batch(tmp_path: Path) -> Path:
    _write_text(tmp_path / "left_clean.csv", "id,amount\nK1,100\nK2,200\n")
    _write_text(tmp_path / "right_clean.csv", "id,amount\nK1,100\nK2,200\n")
    _write_text(tmp_path / "left_diff.csv", "id,amount\nK1,100\nK2,200\n")
    _write_text(tmp_path / "right_diff.csv", "id,amount\nK1,100\nK2,200.20\n")
    _write_text(tmp_path / "multi_a.csv", "id,amount\nK1,100\nK2,200\n")
    _write_text(tmp_path / "multi_b.csv", "id,amount\nK1,100\nK2,200.20\n")
    return _write_text(
        tmp_path / "batch.yaml",
        "\n".join(
            [
                "version: 1",
                "name: 回归批次",
                "tasks:",
                "  - name: clean",
                "    command: compare",
                "    left: left_clean.csv",
                "    right: right_clean.csv",
                "    key: id",
                "    out: clean",
                "  - name: diff",
                "    command: compare",
                "    left: left_diff.csv",
                "    right: right_diff.csv",
                "    key: id",
                "    value: amount",
                "    out: diff",
                "  - name: multi",
                "    command: multi",
                "    inputs:",
                '      - "A=multi_a.csv"',
                '      - "B=multi_b.csv"',
                "    key: id",
                "    out: multi",
                "",
            ]
        ),
    )


def test_load_batch_config_normalizes_fields(tmp_path: Path) -> None:
    path = _write_text(
        tmp_path / "batch.yaml",
        "\n".join(
            [
                "version: 1",
                "name:  归一化批次  ",
                "tasks:",
                "  - name: cmp",
                "    command: compare",
                "    left: left.csv",
                "    right: right.csv",
                "    key: id, code",
                "    value: [amount, tax]",
                "    left_block: c3",
                "    right_block: 2",
                "    normalize: [trim, width]",
                "    out: reports/cmp",
                "  - name: mul",
                "    command: multi",
                "    inputs: [A=a.csv, B=b.csv]",
                "    key: id",
                "    by_block: true",
                "    block_keys:",
                "      f4: sku",
                "      H4: [sku_code, region]",
                "    block_values:",
                "      F4: qty",
                "    abs_tolerance: 0.5",
                "    normalize: [trim]",
                "    out: reports/mul/",
                "",
            ]
        ),
    )
    config = load_batch_config(path)
    assert config.name == "归一化批次"
    compare_task, multi_task = config.tasks
    assert compare_task.command == "compare"
    assert compare_task.key == ["id", "code"]
    assert compare_task.value == ["amount", "tax"]
    assert (compare_task.left_block, compare_task.right_block) == ("C3", "2")
    assert compare_task.normalize == ["trim", "width"]
    assert compare_task.out == "reports/cmp"
    assert multi_task.command == "multi"
    assert multi_task.block_keys == {"F4": ["sku"], "H4": ["sku_code", "region"]}
    assert multi_task.block_values == {"F4": ["qty"]}
    assert multi_task.out == "reports/mul"
    assert multi_task.abs_tolerance == 0.5


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ("", "为空"),
        ("- item", "顶层必须是映射"),
        ("version: 2\ntasks: []", "配置校验失败"),
        ("version: 1\ntasks: []", "配置校验失败"),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n"
            "  - name: a\n    left: l.csv\n    right: r.csv",
            "任务名称存在重复",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n    out: x\n"
            "  - name: b\n    left: l.csv\n    right: r.csv\n    out: x",
            "输出子目录存在重复",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv",
            "必须提供 left 与 right",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n"
            "    inputs: [A=a.csv, B=b.csv]",
            "不能使用 multi 专用字段",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv, B=b.csv]\n"
            "    key: id\n    left: l.csv",
            "不能使用 compare 专用字段",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv]\n"
            "    key: id",
            "至少 2 个参与方",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv, B=b.csv]",
            "必须提供 key",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv, B=b.csv]\n"
            "    key: id\n    by_block: true\n    blocks: ['A=1']",
            "by_block 不能与 blocks 同时使用",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv, B=b.csv]\n"
            "    key: id\n    block_keys: {F4: sku}",
            "仅可与 by_block 同时使用",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n"
            "    left_block: bad",
            "无法识别的 block 选择器",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n    out: ../x",
            "out 不能包含",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n    out: C:/x",
            "不能是绝对路径",
        ),
        (
            "version: 1\ntasks:\n  - name: a/b\n    left: l.csv\n    right: r.csv",
            "任务名称不能包含路径分隔符",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv, B=b.csv]\n"
            "    key: id\n    by_block: true\n    block_keys: {F4: [a, a]}",
            "列名列表存在重复项",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    command: multi\n    inputs: [A=a.csv, B=b.csv]\n"
            "    key: id\n    by_block: true\n    block_keys: {auto: id}",
            "必须是 A1 形式",
        ),
        (
            "version: 1\ntasks:\n  - name: a\n    left: l.csv\n    right: r.csv\n    key: [id, id]",
            "列名列表存在重复项",
        ),
    ],
)
def test_load_batch_config_rejects_invalid_payloads(
    tmp_path: Path, payload: str, message: str
) -> None:
    path = _write_text(tmp_path / "bad.yaml", payload)
    with pytest.raises(ConfigError, match=message):
        load_batch_config(path)


def test_load_batch_config_file_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="不存在"):
        load_batch_config(tmp_path / "missing.yaml")
    with pytest.raises(ConfigError, match="是目录"):
        load_batch_config(tmp_path)
    bad_yaml = _write_text(tmp_path / "bad-yaml.yaml", "tasks: [unclosed")
    with pytest.raises(ConfigError, match="YAML 解析失败"):
        load_batch_config(bad_yaml)


def test_run_batch_compare_and_multi_outputs(tmp_path: Path) -> None:
    batch_path = _make_batch(tmp_path)
    config = load_batch_config(batch_path)
    out_root = tmp_path / "out"
    result = run_batch(
        config,
        base_dir=tmp_path,
        source=str(batch_path),
        out_root=out_root,
    )
    assert result.total == 3
    assert (result.succeeded, result.differences, result.errors, result.skipped) == (1, 2, 0, 0)
    assert result.has_failures is True
    assert result.exit_code == 1
    clean_task, diff_task, multi_task = result.tasks
    assert (clean_task.status, clean_task.exit_code) == ("ok", 0)
    assert clean_task.summary.startswith("无差异")
    assert clean_task.metrics["diff_count"] == 0
    assert (diff_task.status, diff_task.exit_code) == ("differences", 1)
    assert diff_task.metrics["diff_count"] == 1
    assert diff_task.metrics["total_amount_delta"] == pytest.approx(0.2)
    assert diff_task.metrics["explained_ratio"] == pytest.approx(1.0)
    assert "净差额 +0.20" in diff_task.summary
    assert (multi_task.status, multi_task.exit_code) == ("differences", 1)
    assert multi_task.metrics == {
        "total_keys": 2,
        "agree_keys": 1,
        "missing_keys": 0,
        "conflict_keys": 1,
    }
    assert "值冲突 1" in multi_task.summary

    assert {p.name for p in (out_root / "clean").iterdir()} == {
        "report.md",
        "report.html",
        "diff.xlsx",
        "diff-result.json",
    }
    assert {p.name for p in (out_root / "multi").iterdir()} == {
        "multi-report.md",
        "multi-report.html",
        "multi-result.json",
    }
    payload = result.to_dict()
    assert payload["summary"] == {
        "total": 3,
        "succeeded": 1,
        "differences": 2,
        "errors": 0,
        "skipped": 0,
        "has_failures": True,
        "stopped_early": False,
        "exit_code": 1,
    }
    assert payload["tasks"][1]["files"] == [
        "report.md",
        "report.html",
        "diff.xlsx",
        "diff-result.json",
    ]
    json.dumps(payload, ensure_ascii=False)


def test_run_batch_continues_after_error_and_fail_fast(tmp_path: Path) -> None:
    _write_text(tmp_path / "left.csv", "id,amount\nK1,1\n")
    _write_text(tmp_path / "right_same.csv", "id,amount\nK1,1\n")
    _write_text(tmp_path / "right_diff.csv", "id,amount\nK1,2\n")
    path = _write_text(
        tmp_path / "batch.yaml",
        "\n".join(
            [
                "version: 1",
                "tasks:",
                "  - name: broken",
                "    command: compare",
                "    left: missing.csv",
                "    right: right_same.csv",
                "    key: id",
                "  - name: same",
                "    command: compare",
                "    left: left.csv",
                "    right: right_same.csv",
                "    key: id",
                "  - name: diff",
                "    command: compare",
                "    left: left.csv",
                "    right: right_diff.csv",
                "    key: id",
                "",
            ]
        ),
    )
    config = load_batch_config(path)
    default = run_batch(config, base_dir=tmp_path, out_root=tmp_path / "out-default")
    assert [task.status for task in default.tasks] == ["error", "ok", "differences"]
    assert default.errors == 1
    assert default.exit_code == 2
    broken = default.tasks[0]
    assert broken.exit_code == 2
    assert broken.error is not None and "文件不存在" in broken.error
    assert broken.summary.startswith("错误：")
    assert broken.out_dir is None
    assert (tmp_path / "out-default" / "same" / "report.md").exists()

    fail_fast = run_batch(
        config,
        base_dir=tmp_path,
        fail_fast=True,
        out_root=tmp_path / "out-fast",
    )
    assert [task.status for task in fail_fast.tasks] == ["error", "skipped", "skipped"]
    assert [task.exit_code for task in fail_fast.tasks] == [2, None, None]
    assert fail_fast.skipped == 2
    assert fail_fast.exit_code == 2
    assert fail_fast.tasks[1].summary == "因 --fail-fast 跳过"
    assert fail_fast.to_dict()["summary"]["stopped_early"] is True
    assert not (tmp_path / "out-fast" / "same").exists()
    assert not (tmp_path / "out-fast" / "diff").exists()


def test_run_batch_fail_fast_on_differences(tmp_path: Path) -> None:
    _write_text(tmp_path / "left.csv", "id,amount\nK1,1\n")
    _write_text(tmp_path / "right_diff.csv", "id,amount\nK1,2\n")
    _write_text(tmp_path / "right_same.csv", "id,amount\nK1,1\n")
    path = _write_text(
        tmp_path / "batch.yaml",
        "\n".join(
            [
                "version: 1",
                "tasks:",
                "  - name: diff",
                "    command: compare",
                "    left: left.csv",
                "    right: right_diff.csv",
                "    key: id",
                "  - name: same",
                "    command: compare",
                "    left: left.csv",
                "    right: right_same.csv",
                "    key: id",
                "",
            ]
        ),
    )
    result = run_batch(load_batch_config(path), base_dir=tmp_path, fail_fast=True)
    assert [task.status for task in result.tasks] == ["differences", "skipped"]
    assert result.exit_code == 1
    assert result.skipped == 1


def test_run_batch_multi_by_block_with_overrides(tmp_path: Path) -> None:
    blocks = ROOT / "examples" / "blocks-recon"
    path = _write_text(
        tmp_path / "batch.yaml",
        "\n".join(
            [
                "version: 1",
                "tasks:",
                "  - name: blocks",
                "    command: multi",
                "    inputs:",
                f'      - "BI={(blocks / "left.xlsx").as_posix()}"',
                f'      - "DW={(blocks / "right.xlsx").as_posix()}"',
                "    key: id",
                "    by_block: true",
                "    block_keys:",
                "      F4: sku",
                "    block_values:",
                "      F4: qty",
                "    out: blocks",
                "",
            ]
        ),
    )
    out_root = tmp_path / "out"
    result = run_batch(load_batch_config(path), base_dir=tmp_path, out_root=out_root)
    task = result.tasks[0]
    assert (task.status, task.exit_code) == ("differences", 1)
    assert task.metrics == {
        "total_keys": 6,
        "agree_keys": 2,
        "missing_keys": 2,
        "conflict_keys": 2,
        "matched_blocks": 2,
        "unmatched_blocks": 0,
    }
    assert "可比较 2 / 未对齐 0" in task.summary
    payload = json.loads((out_root / "blocks" / "multi-result.json").read_text(encoding="utf-8"))
    assert payload["multi_result"]["mode"] == "by_block"


def test_run_batch_multi_by_block_rejects_invalid_header_blocks(tmp_path: Path) -> None:
    left = _d30_invalid_xlsx(tmp_path / "left.xlsx", amount=10)
    right = _d30_invalid_xlsx(tmp_path / "right.xlsx", amount=20)
    path = _write_text(
        tmp_path / "batch.yaml",
        "\n".join(
            [
                "version: 1",
                "tasks:",
                "  - name: invalid-blocks",
                "    command: multi",
                "    inputs:",
                f'      - "A={left.name}"',
                f'      - "B={right.name}"',
                "    key: id",
                "    value: amount",
                "    by_block: true",
                "    out: invalid-blocks",
                "",
            ]
        ),
    )
    out_root = tmp_path / "out"
    result = run_batch(load_batch_config(path), base_dir=tmp_path, out_root=out_root)
    assert result.exit_code == 2
    task = result.tasks[0]
    assert (task.status, task.exit_code) == ("error", 2)
    assert task.summary.startswith("错误：")
    assert task.error is not None
    for fragment in ("参与方 A", "参与方 B", "工作表 '日报'", "数据块 F4", "列名重复: id"):
        assert fragment in task.error
    write_batch_reports(out_root, result)
    report = (out_root / "batch-report.md").read_text(encoding="utf-8")
    assert "参与方 A" in report
    assert "列名重复: id" in report


def _sample_result() -> BatchResult:
    return BatchResult(
        name="示例批次",
        source="batch.yaml",
        fail_fast=False,
        tasks=[
            BatchTaskResult(
                index=1,
                name="clean",
                command="compare",
                status="ok",
                exit_code=0,
                summary="无差异",
                out_dir="out/clean",
                files=["report.md"],
            ),
            BatchTaskResult(
                index=2,
                name="diff",
                command="compare",
                status="differences",
                exit_code=1,
                summary="差异 1 项",
                metrics={"diff_count": 1},
            ),
            BatchTaskResult(
                index=3,
                name="broken",
                command="multi",
                status="error",
                exit_code=2,
                summary="错误：缺少文件",
                error="缺少文件",
            ),
            BatchTaskResult(
                index=4,
                name="skipped",
                command="compare",
                status="skipped",
                exit_code=None,
                summary="因 --fail-fast 跳过",
            ),
        ],
    )


def test_batch_report_renderers_and_writer(tmp_path: Path) -> None:
    result = _sample_result()
    summary = batch_summary(result)
    assert "共 4 个任务" in summary
    assert "一致 1、存在差异 1、错误 1、已跳过 1" in summary
    assert "整体退出码 2" in summary
    overview = dict(batch_overview_rows(result))
    assert overview["任务总数"] == "4"
    assert overview["整体退出码"] == "2"
    assert overview["fail-fast"] == "关闭"

    markdown = render_batch_markdown(result)
    assert markdown.startswith("# 批量对账「示例批次」报告")
    assert "## 任务清单" in markdown
    assert "## 错误明细" in markdown
    assert "缺少文件" in markdown
    assert "| 4 | skipped | compare | 已跳过 | — |" in markdown

    html = render_batch_html(result)
    assert "<!DOCTYPE html>" in html
    assert "任务清单" in html and "错误明细" in html
    assert "http://" not in html and "https://" not in html

    buffer = io.StringIO()
    render_batch_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=200),
    )
    text = buffer.getvalue()
    assert "任务清单" in text
    assert "错误明细" in text
    assert "缺少文件" in text

    out_dir = tmp_path / "report"
    files = write_batch_reports(out_dir, result)
    assert {path.name for path in out_dir.iterdir()} == set(BATCH_REPORT_FILENAMES)
    assert files.markdown.read_text(encoding="utf-8") == markdown
    assert files.html.read_text(encoding="utf-8") == html
    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload == build_batch_payload(result)
    assert payload["schema_version"] == 1
    assert payload["batch_result"]["summary"]["errors"] == 1
    assert payload["batch_result"]["tasks"][3]["exit_code"] is None


def test_batch_report_renderers_without_errors() -> None:
    result = BatchResult(
        name=None,
        source="batch.yaml",
        fail_fast=True,
        tasks=[
            BatchTaskResult(
                index=1,
                name="clean",
                command="compare",
                status="ok",
                exit_code=0,
                summary="无差异",
            )
        ],
    )
    markdown = render_batch_markdown(result)
    assert markdown.startswith("# 批量对账报告")
    assert "无错误任务。" in markdown
    html = render_batch_html(result)
    assert "无错误任务。" in html
    assert "fail-fast</dt><dd>开启" in html
    buffer = io.StringIO()
    render_batch_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=160),
    )
    assert "任务清单" not in buffer.getvalue() or "clean" in buffer.getvalue()
    assert "错误明细" not in buffer.getvalue()


def test_batch_cli_formats_outputs_and_exit_codes(tmp_path: Path) -> None:
    batch_path = _make_batch(tmp_path)
    out_dir = tmp_path / "cli-out"
    json_result = _invoke(
        [
            "batch",
            "--file",
            str(batch_path),
            "--out",
            str(out_dir),
            "--format",
            "json",
        ]
    )
    assert json_result.exit_code == 1
    payload = json.loads(json_result.stdout)
    assert payload["batch_result"]["summary"]["total"] == 3
    assert payload["batch_result"]["summary"]["differences"] == 2
    assert {path.name for path in out_dir.iterdir()} == {
        "clean",
        "diff",
        "multi",
        "batch-report.md",
        "batch-report.html",
        "batch-result.json",
    }
    assert "已写出批量对账报告" in json_result.output

    md_result = _invoke(["batch", "--file", str(batch_path), "--format", "md"])
    assert md_result.exit_code == 1
    assert md_result.stdout.startswith("# 批量对账「回归批次」报告")
    assert "## 错误明细" in md_result.stdout

    text_result = _invoke(["batch", "--file", str(batch_path)])
    assert text_result.exit_code == 1
    assert "任务清单" in text_result.stdout
    assert "clean" in text_result.stdout

    fast_dir = tmp_path / "fast-out"
    fast = _invoke(
        [
            "batch",
            "--file",
            str(batch_path),
            "--out",
            str(fast_dir),
            "--fail-fast",
            "--format",
            "json",
        ]
    )
    assert fast.exit_code == 1
    fast_payload = json.loads(fast.stdout)["batch_result"]
    assert fast_payload["summary"]["skipped"] == 1
    assert [task["status"] for task in fast_payload["tasks"]] == ["ok", "differences", "skipped"]
    assert not (fast_dir / "multi").exists()


def test_batch_cli_errors_and_help(tmp_path: Path) -> None:
    missing = _invoke(["batch", "--file", str(tmp_path / "missing.yaml")])
    assert missing.exit_code == 2
    assert "不存在" in missing.output

    bad = _write_text(tmp_path / "bad.yaml", "version: 1\ntasks: []\n")
    invalid = _invoke(["batch", "--file", str(bad)])
    assert invalid.exit_code == 2
    assert "配置校验失败" in invalid.output

    _write_text(tmp_path / "left.csv", "id,amount\nK1,1\n")
    _write_text(tmp_path / "right.csv", "id,amount\nK1,1\n")
    error_batch = _write_text(
        tmp_path / "error.yaml",
        "version: 1\ntasks:\n  - name: broken\n    left: nope.csv\n    right: right.csv\n"
        "    key: id\n",
    )
    errored = _invoke(["batch", "--file", str(error_batch)])
    assert errored.exit_code == 2
    assert "错误明细" in errored.output
    assert "文件不存在" in errored.output

    bad_format = _invoke(["batch", "--file", str(error_batch), "--format", "xml"])
    assert bad_format.exit_code == 2
    assert "--format" in bad_format.output

    help_result = _invoke(["batch", "--help"])
    assert help_result.exit_code == 0
    for option in ("--file", "--out", "--fail-fast", "--format"):
        assert option in help_result.stdout


def test_batch_example_matches_documented_numbers(tmp_path: Path) -> None:
    batch_path = ROOT / "examples" / "batch-recon" / "batch.yaml"
    out_dir = tmp_path / "out"
    result = _invoke(
        [
            "batch",
            "--file",
            str(batch_path),
            "--out",
            str(out_dir),
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 1
    batch_payload = json.loads(result.stdout)["batch_result"]
    assert batch_payload["summary"] == {
        "total": 4,
        "succeeded": 1,
        "differences": 3,
        "errors": 0,
        "skipped": 0,
        "has_failures": True,
        "stopped_early": False,
        "exit_code": 1,
    }
    tasks = batch_payload["tasks"]
    assert [task["name"] for task in tasks] == [
        "完全一致基准",
        "GMV 归因对账",
        "订单粒度对账",
        "同位置数据块多方对账",
    ]
    assert [task["exit_code"] for task in tasks] == [0, 1, 1, 1]
    assert tasks[1]["metrics"]["diff_count"] == 6
    assert tasks[1]["metrics"]["total_amount_delta"] == pytest.approx(-4830.0)
    assert tasks[1]["metrics"]["explained_ratio"] == pytest.approx(1.0)
    assert tasks[2]["metrics"]["diff_count"] == 8
    assert tasks[2]["metrics"]["total_abs_delta"] == pytest.approx(3200.0)
    assert tasks[3]["metrics"]["matched_blocks"] == 2
    assert tasks[3]["metrics"]["unmatched_blocks"] == 0
    assert tasks[3]["metrics"]["total_keys"] == 6
    assert tasks[3]["metrics"]["agree_keys"] == 2
    assert tasks[3]["metrics"]["missing_keys"] == 2
    assert tasks[3]["metrics"]["conflict_keys"] == 2
    for name in ("identical", "gmv", "orders"):
        assert (out_dir / name / "report.html").exists()
    assert (out_dir / "blocks-multi" / "multi-result.json").exists()
    assert (out_dir / "batch-report.html").exists()
    assert (out_dir / "batch-report.md").exists()
    assert (out_dir / "batch-result.json").exists()
