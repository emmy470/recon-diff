from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from recon_diff.cli import app

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
ARTICLES = DOCS / "articles"

runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}
_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_RULES = (
    "filter_membership",
    "time_window",
    "currency",
    "dedup_key",
    "grain",
    "rounding",
    "late_arrival",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _outside_fences(text: str) -> list[str]:
    lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return lines


def _h1(text: str) -> list[str]:
    return [line[2:].strip() for line in _outside_fences(text) if line.startswith("# ")]


def _h2(text: str) -> list[str]:
    return [line[3:].strip() for line in _outside_fences(text) if line.startswith("## ")]


def _markdown_files() -> list[Path]:
    files = [
        ROOT / "README.md",
        ROOT / "README.en.md",
        ROOT / "CONTRIBUTING.md",
        ROOT / "CHANGELOG.md",
        ROOT / ".github" / "SECURITY.md",
        DOCS / "config.md",
        DOCS / "desktop.md",
        DOCS / "workflows.md",
        DOCS / "workflows.en.md",
        DOCS / "plugins.md",
        DOCS / "plugins.en.md",
        DOCS / "github-action.md",
        DOCS / "faq.md",
        DOCS / "faq.en.md",
        DOCS / "feedback.md",
        DOCS / "operations.md",
        ROOT / "examples" / "gmv-recon" / "README.md",
        ROOT / "examples" / "orders-recon" / "README.md",
        ROOT / "examples" / "blocks-recon" / "README.md",
        ROOT / "examples" / "batch-recon" / "README.md",
        ROOT / "examples" / "plugin-rule" / "README.md",
        ROOT / "examples" / "benchmarks" / "README.md",
        *sorted(ARTICLES.glob("*.md")),
    ]
    return [path for path in files if path.exists()]


def _local_links(text: str) -> list[str]:
    links: list[str] = []
    for match in _LINK_RE.finditer(text):
        target = match.group(1).strip()
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1]
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path_part = target.split("#", 1)[0]
        if path_part:
            links.append(path_part)
    return links


def _run_compare(left: str, right: str, config: str, out_dir: Path) -> Any:
    result = runner.invoke(
        app,
        [
            "compare",
            "--left",
            str(ROOT / left),
            "--right",
            str(ROOT / right),
            "--config",
            str(ROOT / config),
            "--out",
            str(out_dir),
        ],
        env=_ENV,
    )
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


@pytest.mark.parametrize(
    "path",
    _markdown_files(),
    ids=lambda path: path.relative_to(ROOT).as_posix(),
)
def test_local_markdown_links_resolve(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    missing: list[str] = []
    for target in _local_links(text):
        resolved = (path.parent / target).resolve()
        if not resolved.exists():
            missing.append(target)
    assert missing == []


def test_bilingual_readmes_have_matching_heading_structure() -> None:
    zh = _read("README.md")
    en = _read("README.en.md")

    assert len(_h1(zh)) == 1
    assert len(_h1(en)) == 1
    zh_h2 = _h2(zh)
    en_h2 = _h2(en)
    assert len(zh_h2) == len(en_h2) == 15
    assert all(zh_h2)
    assert all(en_h2)


def test_bilingual_faqs_have_matching_question_count_and_rules() -> None:
    zh = _read("docs/faq.md")
    en = _read("docs/faq.en.md")
    zh_questions = _h2(zh)
    en_questions = _h2(en)

    assert len(zh_questions) == len(en_questions) == 14
    for rule in _RULES:
        assert rule in zh
        assert rule in en
    for term in (
        "recon-diff[fuzzy]",
        "abs_tolerance",
        "fail_on: never",
        "has_differences",
        "metriccontract",
        "0.5.0",
    ):
        assert term in zh
        assert term in en


def test_articles_link_each_other_and_share_example_facts() -> None:
    zh = _read("docs/articles/why-reports-disagree.zh.md")
    en = _read("docs/articles/why-reports-disagree.md")

    assert "why-reports-disagree.md" in zh
    assert "why-reports-disagree.zh.md" in en
    assert "不是外部" in zh
    assert "not an external" in en.lower()
    for text in (zh, en):
        for rule in _RULES:
            assert rule in text
        for fact in (
            "-4830.00",
            "4830.00",
            "-3000.00",
            "-1830.00",
            "3200.00",
            "20/20",
            "case-15-random-unexplained",
        ):
            assert fact in text


def test_readmes_and_contributing_link_to_new_docs() -> None:
    zh = _read("README.md")
    en = _read("README.en.md")
    for target in (
        "docs/faq.md",
        "docs/faq.en.md",
        "docs/feedback.md",
        "docs/articles/why-reports-disagree.md",
    ):
        assert target in zh
        assert target in en
    contributing = _read("CONTRIBUTING.md")
    assert "docs/feedback.md" in contributing
    assert "docs/operations.md" in contributing


def test_reconciliation_examples_match_documented_numbers(tmp_path: Path) -> None:
    gmv_result = _run_compare(
        "examples/gmv-recon/left.csv",
        "examples/gmv-recon/right.csv",
        "examples/gmv-recon/config.yaml",
        tmp_path / "gmv",
    )
    assert gmv_result.exit_code == 1
    gmv = json.loads((tmp_path / "gmv" / "diff-result.json").read_text(encoding="utf-8"))
    diff = gmv["diff_result"]
    attribution = gmv["attribution"]
    assert diff["total_rows_left"] == 11
    assert diff["total_rows_right"] == 7
    assert diff["matched_rows"] == 7
    assert diff["unchanged_rows"] == 5
    assert len(diff["added"]) == 0
    assert len(diff["removed"]) == 4
    assert len(diff["changed"]) == 2
    assert diff["total_amount_delta"] == pytest.approx(-4830.0)
    assert diff["total_abs_delta"] == pytest.approx(4830.0)
    assert attribution["explained_amount"] == pytest.approx(4830.0)
    assert attribution["explained_ratio"] == pytest.approx(1.0)
    assert attribution["residual_amount"] == pytest.approx(0.0)
    assert [entry["rule"] for entry in attribution["explanations"]] == [
        "filter_membership",
        "currency",
    ]
    assert [entry["explained_amount"] for entry in attribution["explanations"]] == [
        pytest.approx(3000.0),
        pytest.approx(1830.0),
    ]

    orders_result = _run_compare(
        "examples/orders-recon/left.csv",
        "examples/orders-recon/right.csv",
        "examples/orders-recon/config.yaml",
        tmp_path / "orders",
    )
    assert orders_result.exit_code == 1
    orders = json.loads((tmp_path / "orders" / "diff-result.json").read_text(encoding="utf-8"))
    orders_diff = orders["diff_result"]
    orders_attr = orders["attribution"]
    assert len(orders_diff["removed"]) == 2
    assert len(orders_diff["added"]) == 6
    assert len(orders_diff["changed"]) == 0
    assert orders_diff["total_amount_delta"] == pytest.approx(0.0)
    assert orders_diff["total_abs_delta"] == pytest.approx(3200.0)
    assert [entry["rule"] for entry in orders_attr["explanations"]] == ["grain"]
    assert orders_attr["explained_amount"] == pytest.approx(3200.0)
    assert orders_attr["residual_amount"] == pytest.approx(0.0)

    for path in (
        "docs/faq.md",
        "docs/faq.en.md",
        "docs/articles/why-reports-disagree.zh.md",
        "docs/articles/why-reports-disagree.md",
    ):
        text = _read(path)
        for fact in ("-4830.00", "4830.00", "3000.00", "1830.00", "3200.00"):
            assert fact in text


@pytest.mark.parametrize(
    "name",
    ["bug_report.yml", "feature_request.yml", "reconciliation_case.yml"],
)
def test_issue_forms_are_valid_yaml(name: str) -> None:
    data = yaml.safe_load((ROOT / ".github" / "ISSUE_TEMPLATE" / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data["name"]
    assert data["description"]
    assert isinstance(data["labels"], list)
    assert isinstance(data["body"], list)
    body_ids = [item["id"] for item in data["body"] if item["type"] != "markdown"]
    assert len(body_ids) == len(set(body_ids))
    allowed_types = {"markdown", "input", "textarea", "dropdown", "checkboxes"}
    assert {item["type"] for item in data["body"]} <= allowed_types
    assert any(item.get("validations", {}).get("required") for item in data["body"])


def test_issue_template_config_and_security_policy() -> None:
    config = yaml.safe_load(
        (ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8")
    )
    assert config["blank_issues_enabled"] is False
    urls = [link["url"] for link in config["contact_links"]]
    assert any("security/advisories/new" in url for url in urls)
    assert any("docs/faq.md" in url for url in urls)

    security = _read(".github/SECURITY.md")
    assert "security/advisories/new" in security
    assert "0.5.x" in security


def test_feedback_and_operations_docs_stay_honest_about_external_cases() -> None:
    feedback = _read("docs/feedback.md")
    operations = _read("docs/operations.md")
    assert "尚未收到外部公开对账案例" in feedback
    assert "不计为外部采用" in feedback
    assert "尚无首批外部用户反馈" in operations
    assert "不计为外部案例" in operations
    assert "不是既有成绩" in operations


def test_changelog_020_documents_d13_d14() -> None:
    changelog = _read("CHANGELOG.md")
    unreleased = changelog.split("## [0.2.0]", 1)[1].split("## [0.1.0]", 1)[0]
    assert "D13–D14" in unreleased
    assert "docs/faq.md" in unreleased
    assert "docs/faq.en.md" in unreleased
    assert "docs/articles/why-reports-disagree.md" in unreleased
    assert "tests/test_docs.py" in unreleased


def test_changelog_020_documents_d15_d16() -> None:
    changelog = _read("CHANGELOG.md")
    unreleased = changelog.split("## [0.2.0]", 1)[1].split("## [0.1.0]", 1)[0]
    assert "D15" in unreleased
    assert "D16" in unreleased
    assert "tests/test_duckdb_io.py" in unreleased
    assert "tests/test_streaming.py" in unreleased
    assert "--stream" in unreleased
    assert "recon-diff[duckdb]" in unreleased
    assert "[fuzzy,duckdb]" in unreleased


def test_changelog_030_documents_d17_to_d19() -> None:
    changelog = _read("CHANGELOG.md")
    released = changelog.split("## [0.3.0]", 1)[1].split("## [0.2.0]", 1)[0]
    for term in (
        "D17",
        "D18",
        "D19",
        "src/recon_diff/gui.py",
        "src/recon_diff/desktop.py",
        "docs/desktop.md",
        "tests/test_desktop_packaging.py",
        "SHA256SUMS.txt",
    ):
        assert term in released


def test_changelog_040_documents_d21_to_d23() -> None:
    changelog = _read("CHANGELOG.md")
    released = changelog.split("## [0.4.0]", 1)[1].split("## [0.3.0]", 1)[0]
    for term in (
        "D21",
        "D22",
        "D23",
        "src/recon_diff/multi.py",
        "src/recon_diff/baseline.py",
        "src/recon_diff/weekly.py",
        "docs/workflows.md",
        "tests/test_multi.py",
        "tests/test_baseline.py",
        "tests/test_weekly.py",
        "SHA256SUMS.txt",
    ):
        assert term in released


def test_changelog_050_documents_d25_to_d28() -> None:
    changelog = _read("CHANGELOG.md")
    released = changelog.split("## [0.5.0]", 1)[1].split("## [0.4.0]", 1)[0]
    for term in (
        "D25",
        "D26",
        "D27",
        "D28",
        "src/recon_diff/io/blocks.py",
        "src/recon_diff/batch.py",
        "src/recon_diff/rules.py",
        "docs/plugins.md",
        "docs/workflows.md",
        "tests/test_blocks.py",
        "tests/test_batch.py",
        "tests/test_rule_plugins.py",
        "tests/test_github_action.py",
        "SHA256SUMS.txt",
    ):
        assert term in released


def test_v02_docs_describe_engine_and_duckdb_boundaries() -> None:
    for path in (
        "README.md",
        "README.en.md",
        "docs/config.md",
        "docs/faq.md",
        "docs/faq.en.md",
    ):
        text = _read(path)
        assert "recon-diff[duckdb]" in text
        assert "Parquet" in text
        assert "engine" in text

    config = _read("docs/config.md")
    for term in (
        "--stream",
        "--no-stream",
        "--left-table",
        "--right-table",
        "32 MiB",
        "仅支持 exact 主键",
    ):
        assert term in config

    zh = _read("README.md")
    en = _read("README.en.md")
    assert "v0.5.0 已发布" in zh
    assert "v0.5.0 is published" in en
    for text in (zh, en):
        assert "docs/workflows.md" in text
        assert "docs/workflows.en.md" in text


def test_v05_plugin_docs_changelog_and_example_stay_in_sync() -> None:
    zh = _read("docs/plugins.md")
    en = _read("docs/plugins.en.md")
    for term in (
        "recon_diff.rules",
        "explain.plugins",
        "RulePluginError",
        "RuleFn",
        "make_explanation",
        "0.5.0",
    ):
        assert term in zh
        assert term in en
    assert len(_h1(zh)) == len(_h1(en)) == 1
    assert len(_h2(zh)) == len(_h2(en)) == 7

    changelog = _read("CHANGELOG.md")
    released = changelog.split("## [0.5.0]", 1)[1].split("## [0.4.0]", 1)[0]
    for term in (
        "D27",
        "src/recon_diff/rules.py",
        "RulePluginError",
        "docs/plugins.md",
        "docs/plugins.en.md",
        "examples/plugin-rule",
        "tests/test_rule_plugins.py",
    ):
        assert term in released

    for path in ("README.md", "README.en.md"):
        text = _read(path)
        assert "docs/plugins.md" in text
        assert "docs/plugins.en.md" in text
        assert "examples/plugin-rule/README.md" in text

    example = _read("examples/plugin-rule/README.md")
    assert "sign_flip" in example
    assert "100.00%" in example
    assert "200.00" in example


def test_v05_multimode_action_and_desktop_docs_stay_in_sync() -> None:
    action_doc = _read("docs/github-action.md")
    for term in (
        "multi-mode-commands",
        "by_block",
        "block_key",
        "block_value",
        "batch_file",
        "left_block",
        "right_block",
        "multi-report.md",
        "baseline-report.md",
        "weekly-report.md",
        "batch-report.md",
    ):
        assert term in action_doc

    desktop_doc = _read("docs/desktop.md")
    for term in (
        "按数据块对账",
        "报告正文",
        "基线对比",
        "周报汇总",
        "导出三件套",
        "左表数据块",
        "右表数据块",
    ):
        assert term in desktop_doc

    workflow = _read(".github/workflows/action-self-test.yml")
    for term in (
        "multi-mode-commands",
        "command: multi",
        "command: baseline",
        "command: weekly",
        "command: batch",
        "by_block",
    ):
        assert term in workflow

    changelog = _read("CHANGELOG.md")
    released = changelog.split("## [0.5.0]", 1)[1].split("## [0.4.0]", 1)[0]
    for term in (
        "D28",
        "src/recon_diff/gui.py",
        "src/recon_diff/gui_model.py",
        "src/recon_diff/desktop_selftest.py",
        "scripts/github_action.py",
        "action.yml",
        "tests/test_github_action.py",
    ):
        assert term in released

    for path in ("README.md", "README.en.md"):
        text = _read(path)
        assert "D28" in text
        assert "docs/github-action.md" in text
        assert "docs/desktop.md" in text
