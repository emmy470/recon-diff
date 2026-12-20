from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner, Result

from recon_diff.cli import app
from recon_diff.config import load_config
from recon_diff.io.writers import REPORT_FILENAMES

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "examples" / "benchmarks"

runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}


def _invoke(args: list[str | Path]) -> Result:
    result = runner.invoke(app, [str(arg) for arg in args], env=_ENV)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _payload(result: Result) -> dict[str, Any]:
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    return payload


def _rules(payload: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(entry["rule"] for entry in payload["attribution"]["explanations"]))


def _write_csv(path: Path, header: str, rows: list[str], encoding: str = "utf-8") -> Path:
    path.write_text(header + "\n" + "".join(f"{row}\n" for row in rows), encoding=encoding)
    return path


def _write_config(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_e2e_identical_reports_exit_zero(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount", ["A,100.00", "B,20.00"])
    right = _write_csv(tmp_path / "right.csv", "id,amount", ["A,100.00", "B,20.00"])

    result = _invoke(
        ["compare", "--left", left, "--right", right, "--key", "id", "--format", "json"]
    )

    assert result.exit_code == 0
    payload = _payload(result)
    assert payload["diff_result"]["total_rows_left"] == 2
    assert payload["diff_result"]["added"] == []
    assert payload["diff_result"]["removed"] == []
    assert payload["diff_result"]["changed"] == []
    assert payload["diff_result"]["total_amount_delta"] == 0.0
    assert _rules(payload) == []


def test_e2e_changed_values(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount,fee", ["A,100.00,5.00", "B,20.00,2.00"])
    right = _write_csv(tmp_path / "right.csv", "id,amount,fee", ["A,100.00,5.00", "B,25.00,2.00"])

    result = _invoke(
        [
            "compare",
            "--left",
            left,
            "--right",
            right,
            "--key",
            "id",
            "--value",
            "amount",
            "--format",
            "json",
        ]
    )

    assert result.exit_code == 1
    payload = _payload(result)
    changed = payload["diff_result"]["changed"]
    assert len(changed) == 1
    assert changed[0]["key"] == "B"
    assert changed[0]["amount_delta"] == pytest.approx(5.0)
    assert payload["diff_result"]["total_amount_delta"] == pytest.approx(5.0)


def test_e2e_row_count_difference_and_filter_attribution(tmp_path: Path) -> None:
    left = _write_csv(
        tmp_path / "left.csv",
        "order_id,status,amount",
        [
            "A,PAID,100.00",
            "B,PAID,80.00",
            "C,REFUNDED,30.00",
            "D,REFUNDED,20.00",
        ],
    )
    right = _write_csv(
        tmp_path / "right.csv",
        "order_id,status,amount",
        ["A,PAID,100.00", "B,PAID,80.00"],
    )
    config = _write_config(
        tmp_path / "config.yaml",
        "version: 1\n"
        "left:\n"
        "  filters: [\"status in ('PAID','REFUNDED')\"]\n"
        "  value_columns: [amount]\n"
        "right:\n"
        "  filters: [\"status in ('PAID')\"]\n"
        "  value_columns: [amount]\n"
        "key:\n"
        "  columns: [order_id]\n",
    )

    result = _invoke(
        [
            "compare",
            "--left",
            left,
            "--right",
            right,
            "--config",
            config,
            "--format",
            "json",
        ]
    )

    assert result.exit_code == 1
    payload = _payload(result)
    assert len(payload["diff_result"]["removed"]) == 2
    assert payload["diff_result"]["total_amount_delta"] == pytest.approx(-50.0)
    assert _rules(payload) == ["filter_membership"]
    assert payload["attribution"]["explanations"][0]["details"]["value"] == "REFUNDED"


def test_e2e_duplicate_keys_dedup_attribution(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount", ["A,100.00", "B,50.00"])
    right = _write_csv(tmp_path / "right.csv", "id,amount", ["A,100.00", "A,100.00", "B,50.00"])

    result = _invoke(
        ["compare", "--left", left, "--right", right, "--key", "id", "--format", "json"]
    )

    assert result.exit_code == 1
    payload = _payload(result)
    assert len(payload["diff_result"]["removed"]) == 1
    assert len(payload["diff_result"]["added"]) == 2
    assert _rules(payload) == ["dedup_key"]


def test_e2e_one_to_many_grain_attribution(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount", ["A,100.00"])
    right = _write_csv(tmp_path / "right.csv", "id,amount", ["A,40.00", "A,60.00"])

    result = _invoke(
        ["compare", "--left", left, "--right", right, "--key", "id", "--format", "json"]
    )

    assert result.exit_code == 1
    payload = _payload(result)
    assert payload["diff_result"]["total_amount_delta"] == 0.0
    assert payload["diff_result"]["total_abs_delta"] == pytest.approx(200.0)
    assert _rules(payload) == ["grain"]
    assert payload["attribution"]["residual_amount"] == 0.0


def test_e2e_different_value_column_names(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,total", ["A,100.00", "B,30.00"])
    right = _write_csv(tmp_path / "right.csv", "id,amount", ["A,100.00", "B,25.00"])
    config = _write_config(
        tmp_path / "renamed.yaml",
        "version: 1\n"
        "left:\n"
        "  value_columns: [total]\n"
        "right:\n"
        "  value_columns: [amount]\n"
        "key:\n"
        "  columns: [id]\n",
    )

    result = _invoke(
        [
            "compare",
            "--left",
            left,
            "--right",
            right,
            "--config",
            config,
            "--format",
            "json",
        ]
    )

    assert result.exit_code == 1
    payload = _payload(result)
    assert payload["explain_context"]["value_pairs"] == [{"left": "total", "right": "amount"}]
    changed = payload["diff_result"]["changed"]
    assert len(changed) == 1
    assert changed[0]["key"] == "B"
    assert changed[0]["changes"][0]["left_column"] == "total"
    assert changed[0]["changes"][0]["right_column"] == "amount"


def test_e2e_gbk_and_utf8_encoding_auto_detection(tmp_path: Path) -> None:
    left = _write_csv(
        tmp_path / "left-gbk.csv", "订单号,金额", ["A,100.00", "B,20.00"], encoding="gb18030"
    )
    right = _write_csv(
        tmp_path / "right-utf8.csv", "订单号,金额", ["A,100.00", "B,25.00"], encoding="utf-8-sig"
    )

    result = _invoke(
        [
            "compare",
            "--left",
            left,
            "--right",
            right,
            "--key",
            "订单号",
            "--value",
            "金额",
            "--format",
            "json",
        ]
    )

    assert result.exit_code == 1
    payload = _payload(result)
    assert len(payload["diff_result"]["changed"]) == 1
    assert payload["diff_result"]["changed"][0]["key"] == "B"


def test_e2e_empty_tables(tmp_path: Path) -> None:
    empty_left = _write_csv(tmp_path / "empty-left.csv", "id,amount", [])
    empty_right = _write_csv(tmp_path / "empty-right.csv", "id,amount", [])
    result = _invoke(
        [
            "compare",
            "--left",
            empty_left,
            "--right",
            empty_right,
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0
    payload = _payload(result)
    assert payload["diff_result"]["total_rows_left"] == 0
    assert payload["diff_result"]["total_rows_right"] == 0
    assert payload["diff_result"]["added"] == []
    assert payload["diff_result"]["removed"] == []
    assert payload["diff_result"]["changed"] == []

    populated = _write_csv(tmp_path / "left.csv", "id,amount", ["A,10.00", "B,20.00"])
    one_sided = _invoke(
        [
            "compare",
            "--left",
            populated,
            "--right",
            empty_right,
            "--key",
            "id",
            "--format",
            "json",
        ]
    )
    assert one_sided.exit_code == 1
    one_sided_payload = _payload(one_sided)
    assert len(one_sided_payload["diff_result"]["removed"]) == 2
    assert one_sided_payload["diff_result"]["total_amount_delta"] == pytest.approx(-30.0)


def test_e2e_four_report_artifacts_and_output_formats(tmp_path: Path) -> None:
    gmv_dir = ROOT / "examples" / "gmv-recon"
    out_dir = tmp_path / "out"
    args: list[str | Path] = [
        "compare",
        "--left",
        gmv_dir / "left.csv",
        "--right",
        gmv_dir / "right.csv",
        "--config",
        gmv_dir / "config.yaml",
        "--out",
        out_dir,
    ]

    json_result = _invoke([*args, "--format", "json"])
    assert json_result.exit_code == 1
    assert {path.name for path in out_dir.iterdir()} == set(REPORT_FILENAMES)
    assert _rules(_payload(json_result)) == ["filter_membership", "currency"]
    assert (out_dir / "report.md").read_text(encoding="utf-8").startswith("# 对账报告")
    html = (out_dir / "report.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html
    assert "filter_membership" in html
    assert (out_dir / "diff.xlsx").stat().st_size > 0

    text_result = _invoke([*args, "--format", "text"])
    assert text_result.exit_code == 1
    assert "filter_membership" in text_result.stdout
    md_result = _invoke([*args, "--format", "md"])
    assert md_result.exit_code == 1
    assert md_result.stdout.startswith("# 对账报告")


def test_e2e_exit_codes_zero_one_two(tmp_path: Path) -> None:
    left = _write_csv(tmp_path / "left.csv", "id,amount", ["A,100.00", "B,20.00"])
    same = _write_csv(tmp_path / "same.csv", "id,amount", ["A,100.00", "B,20.00"])
    different = _write_csv(tmp_path / "different.csv", "id,amount", ["A,100.00", "B,25.00"])
    base = ["compare", "--left", left, "--key", "id"]

    assert _invoke([*base, "--right", same, "--format", "json"]).exit_code == 0
    assert _invoke([*base, "--right", different, "--format", "json"]).exit_code == 1

    invalid = _invoke([*base, "--right", different, "--format", "xml"])
    assert invalid.exit_code == 2
    assert "错误：" in invalid.output
    missing = _invoke(
        [
            "compare",
            "--left",
            tmp_path / "missing.csv",
            "--right",
            different,
            "--key",
            "id",
        ]
    )
    assert missing.exit_code == 2
    assert "错误：" in missing.output


def test_e2e_explain_reattribution_from_stored_result(tmp_path: Path) -> None:
    gmv_dir = ROOT / "examples" / "gmv-recon"
    out_dir = tmp_path / "first"
    compare_result = _invoke(
        [
            "compare",
            "--left",
            gmv_dir / "left.csv",
            "--right",
            gmv_dir / "right.csv",
            "--config",
            gmv_dir / "config.yaml",
            "--out",
            out_dir,
            "--format",
            "json",
        ]
    )
    assert compare_result.exit_code == 1
    stored_result = out_dir / "diff-result.json"
    assert stored_result.is_file()

    override = _write_config(
        tmp_path / "rounding-only.yaml",
        "version: 1\nkey:\n  columns: [order_id]\nexplain:\n  rules: [rounding]\n",
    )
    reattributed = _invoke(
        [
            "explain",
            "--diff-result",
            stored_result,
            "--config",
            override,
            "--format",
            "json",
        ]
    )

    assert reattributed.exit_code == 1
    payload = _payload(reattributed)
    assert _rules(payload) == []
    assert payload["attribution"]["residual_ratio"] == pytest.approx(1.0)
    assert len(payload["diff_result"]["removed"]) == 4


def test_e2e_init_template_is_loadable_and_usable(tmp_path: Path) -> None:
    template = tmp_path / "recon-diff.yaml"
    init_result = _invoke(["init", "--output", template])
    assert init_result.exit_code == 0
    assert template.is_file()
    assert load_config(template).key is not None

    gmv_dir = ROOT / "examples" / "gmv-recon"
    compare_result = _invoke(
        [
            "compare",
            "--left",
            gmv_dir / "left.csv",
            "--right",
            gmv_dir / "right.csv",
            "--config",
            template,
            "--format",
            "json",
        ]
    )
    assert compare_result.exit_code == 1
    template_payload = _payload(compare_result)
    assert _rules(template_payload) == ["filter_membership"]
    assert template_payload["attribution"]["residual_amount"] == pytest.approx(1830.0)


def test_e2e_examples_gmv_and_orders(tmp_path: Path) -> None:
    gmv_dir = ROOT / "examples" / "gmv-recon"
    gmv_out = tmp_path / "gmv-out"
    gmv_result = _invoke(
        [
            "compare",
            "--left",
            gmv_dir / "left.csv",
            "--right",
            gmv_dir / "right.csv",
            "--config",
            gmv_dir / "config.yaml",
            "--out",
            gmv_out,
            "--format",
            "json",
        ]
    )
    assert gmv_result.exit_code == 1
    gmv_payload = _payload(gmv_result)
    assert len(gmv_payload["diff_result"]["removed"]) == 4
    assert len(gmv_payload["diff_result"]["changed"]) == 2
    assert gmv_payload["diff_result"]["total_amount_delta"] == pytest.approx(-4830.0)
    assert gmv_payload["diff_result"]["total_abs_delta"] == pytest.approx(4830.0)
    assert _rules(gmv_payload) == ["filter_membership", "currency"]
    assert gmv_payload["attribution"]["residual_amount"] == 0.0
    assert {path.name for path in gmv_out.iterdir()} == set(REPORT_FILENAMES)

    orders_dir = ROOT / "examples" / "orders-recon"
    orders_out = tmp_path / "orders-out"
    orders_result = _invoke(
        [
            "compare",
            "--left",
            orders_dir / "left.csv",
            "--right",
            orders_dir / "right.csv",
            "--config",
            orders_dir / "config.yaml",
            "--out",
            orders_out,
            "--format",
            "json",
        ]
    )
    assert orders_result.exit_code == 1
    orders_payload = _payload(orders_result)
    assert len(orders_payload["diff_result"]["removed"]) == 2
    assert len(orders_payload["diff_result"]["added"]) == 6
    assert orders_payload["diff_result"]["total_amount_delta"] == 0.0
    assert orders_payload["diff_result"]["total_abs_delta"] == pytest.approx(3200.0)
    assert _rules(orders_payload) == ["grain"]
    assert orders_payload["attribution"]["residual_amount"] == 0.0
    assert {path.name for path in orders_out.iterdir()} == set(REPORT_FILENAMES)


def test_e2e_all_twenty_benchmarks_via_cli(tmp_path: Path) -> None:
    case_dirs = sorted(
        path for path in BENCH_DIR.iterdir() if path.is_dir() and (path / "case.yaml").is_file()
    )
    assert len(case_dirs) == 20
    for case_dir in case_dirs:
        meta = yaml.safe_load((case_dir / "case.yaml").read_text(encoding="utf-8"))
        out_dir = tmp_path / case_dir.name
        result = _invoke(
            [
                "compare",
                "--left",
                case_dir / "left.csv",
                "--right",
                case_dir / "right.csv",
                "--config",
                case_dir / "config.yaml",
                "--out",
                out_dir,
                "--format",
                "json",
            ]
        )
        assert result.exit_code == meta["expected_exit_code"], case_dir.name
        payload = _payload(result)
        diff_result = payload["diff_result"]
        assert diff_result["total_amount_delta"] == pytest.approx(meta["expected_total_delta"]), (
            case_dir.name
        )
        assert diff_result["total_abs_delta"] == pytest.approx(meta["expected_abs_delta"]), (
            case_dir.name
        )
        assert len(diff_result["added"]) == meta["expected_diff"]["added"], case_dir.name
        assert len(diff_result["removed"]) == meta["expected_diff"]["removed"], case_dir.name
        assert len(diff_result["changed"]) == meta["expected_diff"]["changed"], case_dir.name
        assert _rules(payload) == meta["expected_rules"], case_dir.name
        if meta["expected_rules"]:
            assert payload["attribution"]["explained_ratio"] == pytest.approx(1.0), case_dir.name
            assert payload["attribution"]["residual_amount"] == 0.0, case_dir.name
        elif meta["expected_exit_code"] == 1:
            assert payload["attribution"]["residual_ratio"] == pytest.approx(1.0), case_dir.name
        assert {path.name for path in out_dir.iterdir()} == set(REPORT_FILENAMES), case_dir.name


@pytest.mark.slow
def test_e2e_large_file_cli(tmp_path: Path) -> None:
    row_count = 200_000
    header = "order_id,status,amount"
    body = "".join(f"ORD-{index:08d},PAID,{index % 1000}.00\n" for index in range(row_count))
    left = tmp_path / "left.csv"
    left.write_text(header + "\n" + body, encoding="utf-8")
    right = tmp_path / "right.csv"
    right.write_text(header + "\n" + body + "ORD-EXTRA,PAID,1.00\n", encoding="utf-8")

    started = time.perf_counter()
    result = _invoke(
        [
            "compare",
            "--left",
            left,
            "--right",
            right,
            "--key",
            "order_id",
            "--format",
            "json",
        ]
    )
    elapsed = time.perf_counter() - started

    assert result.exit_code == 1
    payload = _payload(result)
    assert payload["diff_result"]["total_rows_left"] == row_count
    assert payload["diff_result"]["total_rows_right"] == row_count + 1
    assert len(payload["diff_result"]["added"]) == 1
    assert elapsed < 120.0
