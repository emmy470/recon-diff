from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pandas as pd
import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from recon_diff.cli import app
from recon_diff.errors import ConfigError
from recon_diff.io.writers import (
    MULTI_REPORT_FILENAMES,
    build_multi_payload,
    write_multi_reports,
)
from recon_diff.multi import MultiInput, MultiResult, parse_multi_inputs, run_multi
from recon_diff.report import (
    multi_overview_rows,
    multi_scope_rows,
    multi_summary,
    render_multi_console,
    render_multi_html,
    render_multi_markdown,
)

runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "140"}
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


def _three_party_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    left = _write_csv(
        tmp_path / "a.csv",
        "id,amount",
        ["K1,100", "K2,200", "K3,300", "K4,400", "K5,500"],
    )
    middle = _write_csv(
        tmp_path / "b.csv",
        "id,amount",
        ["K1,100", "K2,200", "K3,350", "K4,400", "K5,500"],
    )
    right = _write_csv(
        tmp_path / "c.csv",
        "id,amount",
        ["K1,100", "K2,250", "K3,300", "K5,500"],
    )
    return left, middle, right


def _three_party_result(tmp_path: Path) -> MultiResult:
    left, middle, right = _three_party_files(tmp_path)
    return run_multi(
        [
            MultiInput("A", left),
            MultiInput("B", middle),
            MultiInput("C", right),
        ],
        key_columns=["id"],
    )


def test_parse_multi_inputs_forms_and_overrides(tmp_path: Path) -> None:
    first = tmp_path / "first.csv"
    second = tmp_path / "second.xlsx"
    parsed = parse_multi_inputs(
        [str(first), f"B={second}"],
        tables=["B=orders"],
        sheets=["B=Sheet1"],
    )
    assert [(item.name, item.path, item.table, item.sheet) for item in parsed] == [
        ("first", first, None, None),
        ("B", second, "orders", "Sheet1"),
    ]
    named = parse_multi_inputs(["A=left.csv", "C=right.csv"])
    assert [item.name for item in named] == ["A", "C"]


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        (["only.csv"], "至少需要 2 个"),
        (["A=a.csv", "A=b.csv"], "名称重复"),
        (["A=", "B=b.csv"], "不能为空"),
        (["", "B=b.csv"], "不能为空"),
        (["=a.csv", "B=b.csv"], "NAME"),
    ],
)
def test_parse_multi_inputs_errors(inputs: list[str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_multi_inputs(inputs)


def test_parse_multi_inputs_override_errors() -> None:
    with pytest.raises(ConfigError, match="NAME=VALUE"):
        parse_multi_inputs(["A=a.csv", "B=b.csv"], tables=["orders"])
    with pytest.raises(ConfigError, match="未知的参与方"):
        parse_multi_inputs(["A=a.csv", "B=b.csv"], tables=["C=orders"])
    with pytest.raises(ConfigError, match="重复指定"):
        parse_multi_inputs(["A=a.csv", "B=b.csv"], sheets=["A=s1", "A=s2"])


def test_run_multi_three_parties_counts_pairs_and_issues(tmp_path: Path) -> None:
    result = _three_party_result(tmp_path)
    assert result.total_keys == 5
    assert result.agree_keys == 2
    assert result.missing_keys == 1
    assert result.conflict_keys == 2
    assert result.has_differences is True
    assert result.pair_diff_count == 3
    assert result.value_columns == ["amount"]
    assert [(party.name, party.row_count) for party in result.parties] == [
        ("A", 5),
        ("B", 5),
        ("C", 4),
    ]

    pairs = {(pair.left, pair.right): pair for pair in result.pairs}
    assert set(pairs) == {("A", "B"), ("A", "C"), ("B", "C")}
    ab = pairs[("A", "B")]
    assert (ab.diff_count, ab.added, ab.removed, ab.changed) == (1, 0, 0, 1)
    assert ab.total_amount_delta == pytest.approx(50.0)
    assert ab.total_abs_delta == pytest.approx(50.0)
    assert ab.has_differences is True
    ac = pairs[("A", "C")]
    assert (ac.diff_count, ac.added, ac.removed, ac.changed) == (2, 0, 1, 1)
    assert ac.matched_rows == 4
    assert ac.unchanged_rows == 3
    assert ac.total_amount_delta == pytest.approx(-350.0)
    assert ac.total_abs_delta == pytest.approx(450.0)
    bc = pairs[("B", "C")]
    assert (bc.diff_count, bc.added, bc.removed, bc.changed) == (3, 0, 1, 2)
    assert bc.total_amount_delta == pytest.approx(-400.0)
    assert bc.total_abs_delta == pytest.approx(500.0)

    assert [issue.key for issue in result.issues] == ["K2", "K3", "K4"]
    first = result.issues[0]
    assert first.status == "conflict"
    assert first.detail == "C：amount: 200 → 250（差额 +50.00）"
    assert first.party_amounts == {"A": 200.0, "B": 200.0, "C": 250.0}
    assert first.max_amount_spread == pytest.approx(50.0)
    assert result.issues[1].detail == "B：amount: 300 → 350（差额 +50.00）"
    missing = result.issues[2]
    assert missing.status == "missing"
    assert missing.missing_parties == ["C"]
    assert missing.row_counts == {"A": 1, "B": 1, "C": 0}
    assert missing.party_amounts == {"A": 400.0, "B": 400.0, "C": None}
    assert missing.detail == "缺少方：C（行数 A=1 / B=1 / C=0）"

    payload = result.to_dict()
    assert payload["total_keys"] == 5
    assert payload["value_columns"] == ["amount"]
    assert len(payload["pairs"]) == 3
    assert len(payload["issues"]) == 3
    assert payload["key_mode"] == "exact"
    json.dumps(payload, ensure_ascii=False)


def test_run_multi_all_agree_and_console_returns_clean(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K1,100", "K2,200"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100", "K2,200"])
    third = _write_csv(tmp_path / "c.csv", "id,amount", ["K1,100", "K2,200"])
    result = run_multi(
        [MultiInput("A", first), MultiInput("B", second), MultiInput("C", third)],
        key_columns=["id"],
    )
    assert result.total_keys == 2
    assert result.agree_keys == 2
    assert result.missing_keys == 0
    assert result.conflict_keys == 0
    assert result.has_differences is False
    assert result.pair_diff_count == 0
    assert result.issues == []
    assert "所有参与方在所有主键上一致。" in multi_summary(result)

    buffer = io.StringIO()
    render_multi_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=160),
    )
    text = buffer.getvalue()
    assert "多方对账报告：A ↔ B ↔ C" in text
    assert "按主键一致性：所有参与方在所有主键上一致。" in text


def test_run_multi_multiset_duplicate_rows_and_grain_conflict(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K,10", "K,20"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K,20", "K,10"])
    third = _write_csv(tmp_path / "c.csv", "id,amount", ["K,10", "K,25"])
    result = run_multi(
        [MultiInput("A", first), MultiInput("B", second), MultiInput("C", third)],
        key_columns=["id"],
    )
    assert result.conflict_keys == 1
    issue = result.issues[0]
    assert issue.key == "K"
    assert issue.row_counts == {"A": 2, "B": 2, "C": 2}
    assert issue.party_amounts == {"A": 30.0, "B": 30.0, "C": 35.0}
    assert issue.detail == "C：2 行内容不同"


def test_run_multi_row_count_conflict_detail(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K,10", "K,20"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K,10"])
    result = run_multi([MultiInput("A", first), MultiInput("B", second)], key_columns=["id"])
    issue = result.issues[0]
    assert issue.status == "conflict"
    assert issue.detail == "B：行数 2 → 1"


def test_run_multi_auto_value_columns_numeric_first(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,note,amount", ["K1,hello,100.00", "K2,world,200.00"])
    second = _write_csv(
        tmp_path / "b.csv", "id,note,amount", ["K1,hello,100.00", "K2,world,200.00"]
    )
    third = _write_csv(tmp_path / "c.csv", "id,note,amount", ["K1,hello,100.00", "K2,world,200.00"])
    result = run_multi(
        [MultiInput("A", first), MultiInput("B", second), MultiInput("C", third)],
        key_columns=["id"],
    )
    assert result.value_columns == ["amount", "note"]
    assert multi_summary(result).startswith("3 方")
    assert [row[0] for row in multi_overview_rows(result)][:3] == [
        "参与方数量",
        "主键总数",
        "完全一致主键",
    ]
    scope = dict(multi_scope_rows(result))
    assert scope["值列"] == "amount、note"
    assert scope["空值相等"] == "否"


def test_run_multi_explicit_value_column_and_tolerance(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K1,100.00", "K2,200.00"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100.02", "K2,200.00"])
    strict = run_multi(
        [MultiInput("A", first), MultiInput("B", second)],
        key_columns=["id"],
        abs_tolerance=0.01,
    )
    assert strict.conflict_keys == 1
    assert strict.issues[0].key == "K1"
    assert strict.issues[0].detail == "B：amount: 100.00 → 100.02（差额 +0.02）"
    relaxed = run_multi(
        [MultiInput("A", first), MultiInput("B", second)],
        key_columns=["id"],
        abs_tolerance=0.02,
    )
    assert relaxed.conflict_keys == 0
    assert relaxed.has_differences is False


def test_run_multi_normalize_and_null_equal(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", [" k1 ,100.00", "K2,"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100.00", "k2,"])
    plain = run_multi([MultiInput("A", first), MultiInput("B", second)], key_columns=["id"])
    assert plain.total_keys == 4
    assert plain.missing_keys == 4
    normalized = run_multi(
        [MultiInput("A", first), MultiInput("B", second)],
        key_columns=["id"],
        normalize=["trim", "case"],
        null_equal=True,
    )
    assert normalized.total_keys == 2
    assert normalized.agree_keys == 2
    assert normalized.has_differences is False
    assert normalized.normalize == ["trim", "case"]
    assert normalized.null_equal is True


def test_run_multi_errors(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K1,100"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100"])
    with pytest.raises(ConfigError, match="至少需要 2 个参与方"):
        run_multi([MultiInput("A", first)], key_columns=["id"])
    with pytest.raises(ConfigError, match="名称不能为空"):
        run_multi([MultiInput(" ", first), MultiInput("B", second)], key_columns=["id"])
    with pytest.raises(ConfigError, match="名称不能重复"):
        run_multi([MultiInput("A", first), MultiInput("A", second)], key_columns=["id"])
    with pytest.raises(ConfigError, match="缺少主键列"):
        run_multi([MultiInput("A", first), MultiInput("B", second)], key_columns=[])
    with pytest.raises(ConfigError, match="主键列存在重复项"):
        run_multi([MultiInput("A", first), MultiInput("B", second)], key_columns=["id", "id"])
    with pytest.raises(ConfigError, match="缺少主键列: missing"):
        run_multi([MultiInput("A", first), MultiInput("B", second)], key_columns=["missing"])
    with pytest.raises(ConfigError, match="缺少值列: nope"):
        run_multi(
            [MultiInput("A", first), MultiInput("B", second)],
            key_columns=["id"],
            value_columns=["nope"],
        )
    with pytest.raises(ConfigError, match="值列不能为空"):
        run_multi(
            [MultiInput("A", first), MultiInput("B", second)],
            key_columns=["id"],
            value_columns=[" "],
        )
    with pytest.raises(ConfigError, match="值列存在重复项"):
        run_multi(
            [MultiInput("A", first), MultiInput("B", second)],
            key_columns=["id"],
            value_columns=["amount", "amount"],
        )


def test_run_multi_no_common_value_columns(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K1,100"])
    second = _write_csv(tmp_path / "b.csv", "id,total", ["K1,100"])
    with pytest.raises(ConfigError, match="未找到所有参与方共有的值列"):
        run_multi([MultiInput("A", first), MultiInput("B", second)], key_columns=["id"])


def test_multi_cli_json_all_agree(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K1,100", "K2,200"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100", "K2,200"])
    third = _write_csv(tmp_path / "c.csv", "id,amount", ["K1,100", "K2,200"])
    result = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--input",
            f"C={third}",
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert payload["tool"] == "recon-diff"
    assert payload["multi_result"]["agree_keys"] == 2
    assert payload["multi_result"]["issues"] == []


def test_multi_cli_conflict_exit_one_and_writes_reports(tmp_path: Path) -> None:
    left, middle, right = _three_party_files(tmp_path)
    out_dir = tmp_path / "out" / "multi"
    result = _invoke(
        [
            "multi",
            "--input",
            f"A={left}",
            "--input",
            f"B={middle}",
            "--input",
            f"C={right}",
            "--key",
            "id",
            "--out",
            str(out_dir),
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 1
    assert "已写出多方对账报告" in result.output
    assert {path.name for path in out_dir.iterdir()} == set(MULTI_REPORT_FILENAMES)
    payload = json.loads((out_dir / "multi-result.json").read_text(encoding="utf-8"))
    assert payload["multi_result"]["conflict_keys"] == 2
    assert payload["multi_result"]["pairs"][0]["right"] == "B"
    markdown = (out_dir / "multi-report.md").read_text(encoding="utf-8")
    assert markdown.startswith("# 多方对账报告：A ↔ B ↔ C")
    assert "## 两两对比矩阵" in markdown
    assert "值冲突" in markdown
    html = (out_dir / "multi-report.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html
    assert "C：amount: 200 → 250" in html
    assert "http://" not in html and "https://" not in html


def test_multi_cli_text_and_markdown(tmp_path: Path) -> None:
    left, middle, right = _three_party_files(tmp_path)
    base = [
        "multi",
        "--input",
        f"A={left}",
        "--input",
        f"B={middle}",
        "--input",
        f"C={right}",
        "--key",
        "id",
    ]
    text_result = _invoke(base)
    assert text_result.exit_code == 1
    text = _plain(text_result.stdout)
    assert "多方对账报告：A ↔ B ↔ C" in text
    assert "按主键一致性问题（共 3 项）" in text
    assert "K2" in text

    md_result = _invoke([*base, "--format", "md"])
    assert md_result.exit_code == 1
    assert md_result.stdout.startswith("# 多方对账报告：A ↔ B ↔ C")
    assert "缺少方：C" in md_result.stdout


def test_multi_cli_normalize_tolerance_and_null_equal(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ['" k1 ",100.00', "K2,"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100.02", "k2,"])
    base = [
        "multi",
        "--input",
        f"A={first}",
        "--input",
        f"B={second}",
        "--key",
        "id",
        "--format",
        "json",
    ]
    raw = _invoke(base)
    assert raw.exit_code == 1
    assert json.loads(raw.stdout)["multi_result"]["missing_keys"] == 4
    normalized = _invoke(
        [
            *base,
            "--trim",
            "--ignore-case",
            "--abs-tolerance",
            "0.02",
            "--null-equal",
        ]
    )
    assert normalized.exit_code == 0
    payload = json.loads(normalized.stdout)["multi_result"]
    assert payload["agree_keys"] == 2
    assert payload["normalize"] == ["trim", "case"]
    assert payload["null_equal"] is True


def test_multi_cli_errors_exit_two(tmp_path: Path) -> None:
    first = _write_csv(tmp_path / "a.csv", "id,amount", ["K1,100"])
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100"])
    single = _invoke(["multi", "--input", f"A={first}", "--key", "id"])
    assert single.exit_code == 2
    assert "至少需要 2 个" in single.output
    missing_file = _invoke(
        [
            "multi",
            "--input",
            f"A={tmp_path / 'missing.csv'}",
            "--input",
            f"B={second}",
            "--key",
            "id",
        ]
    )
    assert missing_file.exit_code == 2
    bad_table = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--table",
            "A=orders",
            "--key",
            "id",
        ]
    )
    assert bad_table.exit_code == 2
    assert "table 仅适用于" in bad_table.output
    bad_format = _invoke(
        [
            "multi",
            "--input",
            f"A={first}",
            "--input",
            f"B={second}",
            "--key",
            "id",
            "--format",
            "xml",
        ]
    )
    assert bad_format.exit_code == 2
    assert "--format" in bad_format.output


def test_multi_cli_xlsx_sheet_override(tmp_path: Path) -> None:
    workbook = tmp_path / "party.xlsx"
    with pd.ExcelWriter(workbook) as writer:
        pd.DataFrame({"id": ["z"], "amount": [0]}).to_excel(
            writer, sheet_name="ignored", index=False
        )
        pd.DataFrame({"id": ["K1"], "amount": [100]}).to_excel(
            writer, sheet_name="actual", index=False
        )
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100"])
    third = _write_csv(tmp_path / "c.csv", "id,amount", ["K1,100"])
    result = _invoke(
        [
            "multi",
            "--input",
            f"A={workbook}",
            "--input",
            f"B={second}",
            "--input",
            f"C={third}",
            "--sheet",
            "A=actual",
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    assert json.loads(result.stdout)["multi_result"]["agree_keys"] == 1


def test_multi_cli_duckdb_table_override(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    database = tmp_path / "party.duckdb"
    connection = duckdb.connect(str(database))
    connection.execute("CREATE TABLE orders (id VARCHAR, amount VARCHAR)")
    connection.execute("INSERT INTO orders VALUES ('K1', '100')")
    connection.close()
    second = _write_csv(tmp_path / "b.csv", "id,amount", ["K1,100"])
    result = _invoke(
        [
            "multi",
            "--input",
            f"A={database}",
            "--input",
            f"B={second}",
            "--table",
            "A=orders",
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    assert json.loads(result.stdout)["multi_result"]["agree_keys"] == 1


def test_multi_renderers_writers_and_console_truncation(tmp_path: Path) -> None:
    result = _three_party_result(tmp_path)
    markdown = render_multi_markdown(result)
    assert "# 多方对账报告：A ↔ B ↔ C" in markdown
    assert "## 概览" in markdown
    assert "## 按主键一致性" in markdown
    assert "缺少方：C" in markdown
    assert "multi-result.json" in markdown
    html = render_multi_html(result)
    assert "<style>" in html
    assert "recon-diff 多方对账报告" in html
    assert "按主键一致性" in html

    out_dir = tmp_path / "reports"
    files = write_multi_reports(out_dir, result)
    assert files.markdown.name == "multi-report.md"
    assert files.html.name == "multi-report.html"
    assert files.json.name == "multi-result.json"
    payload = json.loads(files.json.read_text(encoding="utf-8"))
    assert payload == build_multi_payload(result)
    assert payload["multi_result"]["issues"][0]["key"] == "K2"

    buffer = io.StringIO()
    render_multi_console(
        result,
        console=Console(file=buffer, force_terminal=False, color_system=None, width=160),
        max_issues=2,
    )
    text = buffer.getvalue()
    assert "按主键一致性问题（共 3 项）" in text
    assert "仅显示前 2 项问题，其余 1 项" in text


def test_multi_cli_help_option() -> None:
    result = _invoke(["multi", "--help"])
    assert result.exit_code == 0
    output = _plain(result.stdout)
    for option in (
        "--input",
        "--key",
        "--value",
        "--table",
        "--sheet",
        "--abs-tolerance",
        "--rel-tolerance",
        "--null-equal",
        "--trim",
        "--ignore-case",
        "--normalize-width",
        "--format",
        "--out",
    ):
        assert option in output
