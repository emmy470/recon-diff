from __future__ import annotations

import importlib
import json
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from explain_support import make_context, make_item
from recon_diff import rules as rules_api
from recon_diff.cli import app
from recon_diff.config import ExplainConfig, load_config
from recon_diff.errors import ConfigError, RulePluginError
from recon_diff.explain import explain_diff
from recon_diff.models import (
    DiffResult,
    ExplainSettings,
    RowChange,
    RowRef,
    ValuePair,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "plugin-rule"
runner = CliRunner()
_ENV = {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}


def _result_from_items(items: list[Any]) -> DiffResult:
    added = [
        RowRef(
            item_id=item.item_id,
            key=item.key,
            row_index=index,
            data=dict(item.right or {}),
            amount=abs(item.delta),
            delta=item.delta,
            time=item.time_right,
        )
        for index, item in enumerate(items)
        if item.kind == "added"
    ]
    removed = [
        RowRef(
            item_id=item.item_id,
            key=item.key,
            row_index=index,
            data=dict(item.left or {}),
            amount=abs(item.delta),
            delta=item.delta,
            time=item.time_left,
        )
        for index, item in enumerate(items)
        if item.kind == "removed"
    ]
    changed = [
        RowChange(
            item_id=item.item_id,
            key=item.key,
            left_index=index,
            right_index=index,
            left=dict(item.left or {}),
            right=dict(item.right or {}),
            changes=list(item.changes),
            amount_delta=item.delta,
            time_left=item.time_left,
            time_right=item.time_right,
        )
        for index, item in enumerate(items)
        if item.kind == "changed"
    ]
    total_abs = sum(abs(item.delta) for item in items)
    total_delta = sum(item.delta for item in items)
    return DiffResult(
        left_name="左表",
        right_name="右表",
        left_file="left.csv",
        right_file="right.csv",
        key_columns=["order_id"],
        value_pairs=[ValuePair("amount", "amount")],
        total_rows_left=len(items) + 1,
        total_rows_right=len(items) + 1,
        matched_rows=len(items) + 1,
        unchanged_rows=1,
        added=added,
        removed=removed,
        changed=changed,
        total_amount_left=total_delta,
        total_amount_right=0.0,
        total_amount_delta=total_delta,
        total_abs_delta=total_abs,
        unmatched_key_rate=0.0,
    )


def _install_plugin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    distribution: str,
    entry_points: dict[str, str],
    source: str | None = None,
    module_name: str | None = None,
    extra_sys_path: Path | None = None,
) -> None:
    """写入临时插件模块与 dist-info，让 importlib.metadata 真正发现 entry point。"""
    if source is not None:
        assert module_name is not None
        (tmp_path / f"{module_name}.py").write_text(source, encoding="utf-8")
        monkeypatch.delitem(sys.modules, module_name, raising=False)
    dist_info = tmp_path / f"{distribution.replace('-', '_')}-0.1.0.dist-info"
    dist_info.mkdir(parents=True, exist_ok=True)
    (dist_info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {distribution}\nVersion: 0.1.0\n", encoding="utf-8"
    )
    lines = ["[recon_diff.rules]"]
    lines.extend(f"{name} = {value}" for name, value in entry_points.items())
    (dist_info / "entry_points.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    if extra_sys_path is not None:
        monkeypatch.syspath_prepend(str(extra_sys_path))
    importlib.invalidate_caches()


def _changed_item(
    item_id: str,
    *,
    left_amount: str,
    right_amount: str,
    delta: float,
) -> Any:
    return make_item(
        item_id,
        "changed",
        delta=delta,
        key=f"K-{item_id}",
        left={"order_id": f"K-{item_id}", "amount": left_amount},
        right={"order_id": f"K-{item_id}", "amount": right_amount},
    )


def test_public_rule_api_exports_protocol_and_helpers() -> None:
    assert rules_api.RULE_ENTRY_POINT_GROUP == "recon_diff.rules"
    for name in (
        "RuleFn",
        "load_rule_plugins",
        "discover_rule_entry_points",
        "make_explanation",
        "amounts_close",
        "item_row",
        "row_signature",
        "sum_abs",
        "sum_signed",
        "to_float",
        "parse_optional_time",
        "EVIDENCE_LIMIT",
        "MIN_CLUSTER_ITEMS",
    ):
        assert hasattr(rules_api, name)

    def sample_rule(items: list[Any], context: Any) -> list[Any]:
        return []

    assert isinstance(sample_rule, rules_api.RuleFn)


def test_explain_settings_and_config_round_trip_plugins() -> None:
    assert ExplainSettings().plugins == []
    assert ExplainSettings.from_dict({}).plugins == []
    assert ExplainSettings.from_dict({"rules": ["grain"], "top_k": 3}).plugins == []

    settings = ExplainSettings(rules=["sign_flip", "grain"], plugins=["sign_flip"], top_k=3)
    payload = settings.to_dict()
    assert payload["plugins"] == ["sign_flip"]
    assert ExplainSettings.from_dict(json.loads(json.dumps(payload))) == settings

    config = ExplainConfig(plugins=["sign_flip"], rules=["sign_flip", "grain"])
    assert config.to_settings().plugins == ["sign_flip"]
    assert config.to_settings().rules == ["sign_flip", "grain"]


def test_load_config_reads_explicit_plugins(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "version: 1\nexplain:\n  plugins: [sign_flip]\n  rules: [sign_flip]\n",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.explain.plugins == ["sign_flip"]
    assert config.explain.rules == ["sign_flip"]
    assert config.explain.to_settings().plugins == ["sign_flip"]


@pytest.mark.parametrize(
    ("payload", "field", "fragment"),
    [
        ("version: 1\nexplain:\n  plugins: ['  ']\n", "explain.plugins", "插件名不能为空"),
        ("version: 1\nexplain:\n  plugins: ['a b']\n", "explain.plugins", "空白字符"),
        (
            "version: 1\nexplain:\n  plugins: [sign_flip, sign_flip]\n",
            "explain.plugins",
            "重复",
        ),
        (
            "version: 1\nexplain:\n  plugins: [grain]\n  rules: [grain]\n",
            "explain.plugins",
            "内置规则冲突",
        ),
        (
            "version: 1\nexplain:\n  rules: [sign_flip]\n",
            "explain.rules",
            "未知归因规则: sign_flip",
        ),
        (
            "version: 1\nexplain:\n  plugins: [sign_flip]\n  rules: [other]\n",
            "explain.rules",
            "已启用插件: sign_flip",
        ),
    ],
)
def test_explain_config_rejects_invalid_plugin_settings(
    tmp_path: Path, payload: str, field: str, fragment: str
) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(ConfigError) as excinfo:
        load_config(path)
    message = str(excinfo.value)
    assert field in message
    assert fragment in message


def test_load_rule_plugins_discovers_entry_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-demo-plugin",
        module_name="rd_demo_plugin",
        source="def demo_rule(items, context):\n    return []\n",
        entry_points={"demo_rule": "rd_demo_plugin:demo_rule"},
    )
    discovered = rules_api.discover_rule_entry_points()
    assert "demo_rule" in discovered
    assert discovered["demo_rule"].value == "rd_demo_plugin:demo_rule"

    loaded = rules_api.load_rule_plugins(["demo_rule"])
    assert list(loaded) == ["demo_rule"]
    assert loaded["demo_rule"]([], None) == []  # type: ignore[arg-type]
    assert rules_api.load_rule_plugins([]) == {}


def test_load_rule_plugins_reports_missing_broken_and_conflicting_plugins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-broken-plugin",
        module_name="rd_broken_plugin",
        source="NOT_CALLABLE = 1\n\ndef good_rule(items, context):\n    return []\n",
        entry_points={
            "not_callable": "rd_broken_plugin:NOT_CALLABLE",
            "import_fail": "no_such_rd_plugin_module:rule",
            "rounding": "rd_broken_plugin:good_rule",
        },
    )
    with pytest.raises(RulePluginError, match="未找到归因规则插件: missing_rule"):
        rules_api.load_rule_plugins(["missing_rule"])
    with pytest.raises(RulePluginError, match="不是可调用对象"):
        rules_api.load_rule_plugins(["not_callable"])
    with pytest.raises(RulePluginError, match="加载归因规则插件 import_fail 失败"):
        rules_api.load_rule_plugins(["import_fail"])
    with pytest.raises(RulePluginError, match="与内置规则冲突: rounding"):
        rules_api.load_rule_plugins(["rounding"])


def test_duplicate_entry_point_names_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-dup-a",
        module_name="rd_dup_a",
        source="def rule_a(items, context):\n    return []\n",
        entry_points={"dup_rule": "rd_dup_a:rule_a"},
    )
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-dup-b",
        module_name="rd_dup_b",
        source="def rule_b(items, context):\n    return []\n",
        entry_points={"dup_rule": "rd_dup_b:rule_b"},
    )
    with pytest.raises(RulePluginError, match="名称重复: dup_rule"):
        rules_api.discover_rule_entry_points()


def test_default_settings_never_load_third_party_plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("默认配置不应发现或加载第三方插件")

    monkeypatch.setattr(rules_api, "discover_rule_entry_points", _forbidden)
    items = [_changed_item("changed-1", left_amount="100.00", right_amount="110.00", delta=10.0)]
    context = make_context(
        items,
        settings=ExplainSettings(rules=["rounding"], plugins=[]),
    )
    outcome = explain_diff(_result_from_items(items), context)
    assert outcome.explanations == []
    assert outcome.rule_notes == [{"rule": "rounding", "note": "未命中"}]


def test_plugin_rule_shares_ranking_claiming_ratio_and_residual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = """
from recon_diff.rules import make_explanation


def big_rule(items, context):
    covered = [item for item in items if item.item_id in ("changed-1", "changed-2")]
    if not covered:
        return []
    return [make_explanation(rule="big_rule", title="大额差异", covered=covered, all_items=items, evidence=[], suggestion="demo")]


def overlap_rule(items, context):
    covered = [item for item in items if item.item_id == "changed-1"]
    if not covered:
        return []
    return [make_explanation(rule="overlap_rule", title="重叠差异", covered=covered, all_items=items, evidence=[], suggestion="demo")]
"""
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-pipeline-plugin",
        module_name="rd_pipeline_plugin",
        source=source,
        entry_points={
            "big_rule": "rd_pipeline_plugin:big_rule",
            "overlap_rule": "rd_pipeline_plugin:overlap_rule",
        },
    )
    items = [
        _changed_item("changed-1", left_amount="100.00", right_amount="400.00", delta=300.0),
        _changed_item("changed-2", left_amount="200.00", right_amount="300.00", delta=100.0),
        _changed_item("changed-3", left_amount="50.00", right_amount="100.00", delta=50.0),
    ]
    result = _result_from_items(items)

    context = make_context(
        items,
        settings=ExplainSettings(
            rules=["big_rule", "overlap_rule"], plugins=["big_rule", "overlap_rule"]
        ),
    )
    outcome = explain_diff(result, context)
    assert [entry.rule for entry in outcome.explanations] == ["big_rule"]
    assert outcome.explanations[0].explained_amount == pytest.approx(400.0)
    assert outcome.explained_amount == pytest.approx(400.0)
    assert outcome.explained_ratio == pytest.approx(400.0 / 450.0)
    assert outcome.residual_amount == pytest.approx(50.0)
    assert outcome.residual_ratio == pytest.approx(50.0 / 450.0)
    assert len(outcome.residual_item_ids) == 1
    assert any("重叠" in note["note"] for note in outcome.rule_notes)

    reversed_context = make_context(
        items,
        settings=ExplainSettings(
            rules=["overlap_rule", "big_rule"],
            plugins=["big_rule", "overlap_rule"],
        ),
    )
    reversed_outcome = explain_diff(result, reversed_context)
    assert [entry.rule for entry in reversed_outcome.explanations] == ["big_rule"]
    assert reversed_outcome.explanations[0].explained_amount == pytest.approx(400.0)

    overlap_only = make_context(
        items,
        settings=ExplainSettings(rules=["overlap_rule"], plugins=["overlap_rule"]),
    )
    overlap_outcome = explain_diff(result, overlap_only)
    assert [entry.rule for entry in overlap_outcome.explanations] == ["overlap_rule"]
    assert overlap_outcome.explained_amount == pytest.approx(300.0)
    assert overlap_outcome.explained_ratio == pytest.approx(300.0 / 450.0)
    assert overlap_outcome.residual_amount == pytest.approx(150.0)


def test_plugin_rule_order_tie_break_and_top_k(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = """
from recon_diff.rules import make_explanation


def _cover(rule, title, item_ids, items):
    covered = [item for item in items if item.item_id in item_ids]
    if not covered:
        return []
    return [make_explanation(rule=rule, title=title, covered=covered, all_items=items, evidence=[], suggestion="demo")]


def tie_a(items, context):
    return _cover("tie_a", "并列规则 A", {"changed-1"}, items)


def tie_b(items, context):
    return _cover("tie_b", "并列规则 B", {"changed-1"}, items)


def split_rule(items, context):
    return _cover("split_rule", "候选一", {"changed-1"}, items) + _cover("split_rule", "候选二", {"changed-2", "changed-3"}, items)
"""
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-order-plugin",
        module_name="rd_order_plugin",
        source=source,
        entry_points={
            "tie_a": "rd_order_plugin:tie_a",
            "tie_b": "rd_order_plugin:tie_b",
            "split_rule": "rd_order_plugin:split_rule",
        },
    )
    items = [
        _changed_item("changed-1", left_amount="100.00", right_amount="400.00", delta=300.0),
        _changed_item("changed-2", left_amount="200.00", right_amount="300.00", delta=100.0),
        _changed_item("changed-3", left_amount="50.00", right_amount="100.00", delta=50.0),
    ]
    result = _result_from_items(items)

    tie_context = make_context(
        items,
        settings=ExplainSettings(rules=["tie_b", "tie_a"], plugins=["tie_a", "tie_b"]),
    )
    tie_outcome = explain_diff(result, tie_context)
    assert [entry.rule for entry in tie_outcome.explanations] == ["tie_b"]
    assert tie_outcome.explained_amount == pytest.approx(300.0)
    assert any("重叠" in note["note"] for note in tie_outcome.rule_notes)

    top_k_context = make_context(
        items,
        settings=ExplainSettings(rules=["split_rule"], plugins=["split_rule"], top_k=1),
    )
    top_k_outcome = explain_diff(result, top_k_context)
    assert [entry.title for entry in top_k_outcome.explanations] == ["候选一"]
    assert top_k_outcome.explained_amount == pytest.approx(300.0)
    assert top_k_outcome.residual_amount == pytest.approx(150.0)
    assert any(note["rule"] == "top_k" for note in top_k_outcome.rule_notes)


@pytest.mark.parametrize(
    ("source", "entry_value", "message"),
    [
        (
            "def bad_return(items, context):\n    return {'rule': 'x'}\n",
            "rd_bad_plugin:bad_return",
            "返回值必须是 Explanation 列表",
        ),
        (
            "def bad_items(items, context):\n    return [{'rule': 'x'}]\n",
            "rd_bad_plugin:bad_items",
            "返回值必须是 Explanation 列表",
        ),
        (
            "def boom(items, context):\n    raise RuntimeError('boom')\n",
            "rd_bad_plugin:boom",
            "执行失败: boom",
        ),
    ],
)
def test_plugin_runtime_errors_become_rule_plugin_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    entry_value: str,
    message: str,
) -> None:
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="rd-bad-plugin",
        module_name="rd_bad_plugin",
        source=source,
        entry_points={"bad_rule": entry_value},
    )
    items = [_changed_item("changed-1", left_amount="100.00", right_amount="110.00", delta=10.0)]
    context = make_context(
        items, settings=ExplainSettings(rules=["bad_rule"], plugins=["bad_rule"])
    )
    with pytest.raises(RulePluginError, match=message):
        explain_diff(_result_from_items(items), context)


def test_example_plugin_cli_end_to_end_and_explain_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pyproject = tomllib.loads((EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))
    entry_points = pyproject["project"]["entry-points"]["recon_diff.rules"]
    assert entry_points == {"sign_flip": "recon_diff_example_rule:sign_flip_rule"}
    _install_plugin(
        tmp_path,
        monkeypatch,
        distribution="recon-diff-example-rule",
        entry_points=entry_points,
        extra_sys_path=EXAMPLE / "src",
    )
    monkeypatch.delitem(sys.modules, "recon_diff_example_rule", raising=False)

    out = tmp_path / "out"
    result = runner.invoke(
        app,
        [
            "compare",
            "--config",
            str(EXAMPLE / "config.yaml"),
            "--left",
            str(EXAMPLE / "left.csv"),
            "--right",
            str(EXAMPLE / "right.csv"),
            "--out",
            str(out),
        ],
        env=_ENV,
    )
    assert result.exit_code == 1, result.output
    payload = json.loads((out / "diff-result.json").read_text(encoding="utf-8"))
    diff = payload["diff_result"]
    assert len(diff["changed"]) == 1
    assert diff["changed"][0]["key"] == "A100"
    assert diff["changed"][0]["amount_delta"] == pytest.approx(-200.0)
    assert diff["total_abs_delta"] == pytest.approx(200.0)
    attribution = payload["attribution"]
    assert [entry["rule"] for entry in attribution["explanations"]] == ["sign_flip"]
    assert attribution["explanations"][0]["title"] == "正负号录反"
    assert attribution["explained_amount"] == pytest.approx(200.0)
    assert attribution["explained_ratio"] == pytest.approx(1.0)
    assert attribution["residual_amount"] == pytest.approx(0.0)
    assert payload["explain_context"]["settings"]["plugins"] == ["sign_flip"]

    explain_out = tmp_path / "explain-out"
    rerun = runner.invoke(
        app,
        [
            "explain",
            "--diff-result",
            str(out / "diff-result.json"),
            "--config",
            str(EXAMPLE / "config.yaml"),
            "--out",
            str(explain_out),
        ],
        env=_ENV,
    )
    assert rerun.exit_code == 1, rerun.output
    rerun_payload = json.loads((explain_out / "diff-result.json").read_text(encoding="utf-8"))
    assert [entry["rule"] for entry in rerun_payload["attribution"]["explanations"]] == [
        "sign_flip"
    ]
    assert rerun_payload["attribution"]["explained_ratio"] == pytest.approx(1.0)


def test_cli_missing_plugin_reports_clean_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        "version: 1\nexplain:\n  plugins: [missing_plugin]\n  rules: [missing_plugin]\n",
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        [
            "compare",
            "--config",
            str(config),
            "--key",
            "order_id",
            "--value",
            "amount",
            "--left",
            str(EXAMPLE / "left.csv"),
            "--right",
            str(EXAMPLE / "right.csv"),
        ],
        env=_ENV,
    )
    assert result.exit_code == 2
    assert "未找到归因规则插件: missing_plugin" in result.output
    assert "Traceback" not in result.output
