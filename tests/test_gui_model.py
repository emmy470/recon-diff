from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook

from recon_diff.errors import ConfigError, InputError
from recon_diff.gui_dashboard import (
    SEGMENT_ORDER,
    build_dashboard,
    delta_color,
    health_text,
)
from recon_diff.gui_model import (
    MAX_VISIBLE_ITEMS,
    BaselineRequest,
    CompareRequest,
    GuiController,
    MultiRequest,
    WeeklyRequest,
    baseline_markdown,
    build_baseline_files,
    build_compare_options,
    build_explanation_rows,
    build_multi_options,
    build_weekly_inputs,
    explanation_detail,
    filter_items,
    item_detail,
    multi_markdown,
    summarize_baseline,
    summarize_multi,
    summarize_weekly,
    weekly_markdown,
    write_template,
)

ROOT = Path(__file__).resolve().parents[1]
GMV = ROOT / "examples" / "gmv-recon"


def _gmv_request(**overrides: object) -> CompareRequest:
    values: dict[str, object] = {
        "left": str(GMV / "left.csv"),
        "right": str(GMV / "right.csv"),
        "config": str(GMV / "config.yaml"),
    }
    values.update(overrides)
    return CompareRequest(**values)  # type: ignore[arg-type]


def _run_gmv(**overrides: object) -> tuple[GuiController, object]:
    controller = GuiController()
    view = controller.run(_gmv_request(**overrides))
    return controller, view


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


class TestCompareOptions:
    def test_config_supplies_key_and_tolerances(self) -> None:
        options = build_compare_options(_gmv_request())
        assert options.key_columns == ["order_id"]
        assert options.abs_tolerance == 0.01
        assert options.rel_tolerance == 0.0
        assert options.key_mode == "exact"
        assert options.explain_enabled is True
        assert options.engine == "auto"
        assert options.left_value_columns == ["amount"]
        assert options.right_value_columns == ["pay_amount"]

    def test_form_values_override_config(self) -> None:
        options = build_compare_options(
            _gmv_request(
                key="order_id, status",
                value="amount",
                abs_tolerance="0.5",
                rel_tolerance="0.01",
                key_mode="fuzzy",
                engine="memory",
                normalize=("trim", "case"),
                no_explain=True,
            )
        )
        assert options.key_columns == ["order_id", "status"]
        assert options.left_value_columns == ["amount"]
        assert options.right_value_columns == ["amount"]
        assert options.abs_tolerance == 0.5
        assert options.rel_tolerance == 0.01
        assert options.key_mode == "fuzzy"
        assert options.engine == "memory"
        assert options.normalize == ["trim", "case"]
        assert options.explain_enabled is False

    def test_without_config_requires_explicit_key(self) -> None:
        with pytest.raises(ConfigError, match="缺少主键列"):
            build_compare_options(
                CompareRequest(left=str(GMV / "left.csv"), right=str(GMV / "right.csv"))
            )
        options = build_compare_options(
            CompareRequest(
                left=str(GMV / "left.csv"),
                right=str(GMV / "right.csv"),
                key="order_id",
                value="amount",
            )
        )
        assert options.key_columns == ["order_id"]
        assert options.left_value_columns == ["amount"]

    def test_chinese_comma_and_spaces_are_accepted(self) -> None:
        options = build_compare_options(
            CompareRequest(
                left=str(GMV / "left.csv"),
                right=str(GMV / "right.csv"),
                key=" order_id ",
                value="amount， amount",
            )
        )
        assert options.key_columns == ["order_id"]
        assert options.left_value_columns == ["amount", "amount"]

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("left", "", "请选择左表文件"),
            ("right", "", "请选择右表文件"),
            ("left", "does-not-exist.csv", "左表文件不存在"),
            ("config", "missing.yaml", "配置文件不存在"),
            ("abs_tolerance", "abc", "绝对容差必须是数值"),
            ("abs_tolerance", "-0.1", "绝对容差必须是 ≥ 0 的有限数值"),
            ("rel_tolerance", "nan", "相对容差必须是 ≥ 0 的有限数值"),
            ("key_mode", "fuzzy-ish", "主键模式只能是"),
            ("engine", "turbo", "引擎只能是"),
        ],
    )
    def test_invalid_form_values(self, field: str, value: str, message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            build_compare_options(_gmv_request(**{field: value}))

    def test_directory_as_left_file_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="左表文件不是文件"):
            build_compare_options(_gmv_request(left=str(tmp_path)))

    def test_engine_blank_inherits_config(self, tmp_path: Path) -> None:
        config = tmp_path / "config.yaml"
        config.write_text(
            "version: 1\nkey:\n  columns: [order_id]\nengine: memory\n", encoding="utf-8"
        )
        options = build_compare_options(
            CompareRequest(
                left=str(GMV / "left.csv"),
                right=str(GMV / "right.csv"),
                config=str(config),
            )
        )
        assert options.engine == "memory"


class TestControllerAndDashboard:
    def test_gmv_report_dashboard(self) -> None:
        controller = GuiController()
        view = controller.run(_gmv_request())
        data = build_dashboard(view)
        assert data.total_rows_left == 11
        assert data.total_rows_right == 7
        assert data.matched == 7
        assert data.unchanged == 5
        assert (data.added, data.removed, data.changed) == (0, 4, 2)
        assert data.diff_count == 6
        assert data.total_delta_text == "-4830.00"
        assert data.abs_delta_text == "4830.00"
        assert data.has_differences is True
        assert data.has_attribution is True
        assert data.explanation_count == 2
        assert data.explained_amount_text == "4830.00"
        assert data.explained_ratio == pytest.approx(1.0)
        assert data.explained_ratio_text == "100.00%"
        assert data.residual_amount_text == "0.00"
        assert data.residual_ratio_text == "0.00%"
        assert [name for name, _ in data.segments] == list(SEGMENT_ORDER)
        assert dict(data.segments) == {"unchanged": 5, "changed": 2, "removed": 4, "added": 0}
        assert data.segment_total == 11
        text = health_text(data)
        assert "已解释 4830.00（100.00%）" in text
        assert "残差 0.00（0.00%）" in text
        assert "采纳归因 2 条" in text

    def test_no_explain_dashboard_marks_attribution_skipped(self) -> None:
        _, view = _run_gmv(no_explain=True)
        data = build_dashboard(view)
        assert data.has_attribution is False
        assert data.explained_ratio is None
        assert data.explained_ratio_text == "—"
        assert data.residual_amount_text == "—"
        assert "未执行归因" in health_text(data)
        assert build_explanation_rows(view) == ()

    def test_identical_tables_have_no_differences(self, tmp_path: Path) -> None:
        left = tmp_path / "left.csv"
        right = tmp_path / "right.csv"
        content = "order_id,amount\nA1,10.00\nA2,20.00\n"
        left.write_text(content, encoding="utf-8")
        right.write_text(content, encoding="utf-8")
        controller = GuiController()
        view = controller.run(
            CompareRequest(left=str(left), right=str(right), key="order_id", value="amount")
        )
        data = build_dashboard(view)
        assert data.has_differences is False
        assert data.diff_count == 0
        assert data.total_delta_text == "0.00"
        assert "两表一致" in health_text(data)
        assert build_explanation_rows(view) == ()
        assert filter_items(view).rows == ()

    def test_controller_export_writes_four_files(self, tmp_path: Path) -> None:
        controller, _ = _run_gmv()
        files = controller.export(tmp_path / "out")
        assert files.markdown.is_file()
        assert files.html.is_file()
        assert files.excel.is_file()
        assert files.json.is_file()
        assert controller.last_export == files
        assert "-4830.00" in files.html.read_text(encoding="utf-8")

    def test_export_without_result_is_rejected(self, tmp_path: Path) -> None:
        controller = GuiController()
        with pytest.raises(Exception, match="尚无可导出的对账结果"):
            controller.export(tmp_path)

    def test_diff_item_lookup(self) -> None:
        controller, view = _run_gmv()
        item = controller.diff_item("removed-1")
        assert item is not None
        assert item.key == "ORD-7006"
        assert controller.diff_item("missing-id") is None


class TestExplanationRows:
    def test_rows_include_residual_bucket(self) -> None:
        _, view = _run_gmv()
        rows = build_explanation_rows(view)
        assert [row.rule for row in rows] == ["filter_membership", "currency", "residual"]
        assert [row.is_residual for row in rows] == [False, False, True]
        assert rows[0].explained_amount_text == "3000.00"
        assert rows[0].ratio_text == "62.11%"
        assert rows[0].item_count == 4
        residual = rows[-1]
        assert residual.explained_amount_text == "0.00"
        assert residual.ratio_text == "0.00%"
        assert residual.item_count == 0
        assert residual.title == "未解释残差"

    def test_explanation_detail_contains_evidence_and_suggestion(self) -> None:
        _, view = _run_gmv()
        rows = build_explanation_rows(view)
        detail = explanation_detail(view, rows[0])
        assert "过滤口径差异" in detail.title
        assert detail.subtitle == "归因规则 filter_membership"
        metrics = dict(detail.metrics)
        assert metrics["解释金额"] == "3000.00"
        assert metrics["净额"] == "-3000.00"
        assert metrics["解释率"] == "62.11%"
        assert metrics["覆盖条目"] == "4 项"
        assert "status in ('PAID','SHIPPED')" in detail.message
        assert "removed-1" in detail.footnote
        assert "REFUNDED" in detail.body
        assert detail.body_title == "证据"

    def test_residual_detail_lists_items(self) -> None:
        _, view = _run_gmv()
        rows = build_explanation_rows(view)
        detail = explanation_detail(view, rows[-1])
        assert detail.title == "未解释残差"
        metrics = dict(detail.metrics)
        assert metrics["残差金额"] == "0.00"
        assert metrics["残差条目"] == "0 项"
        assert "无未解释残差" in detail.message
        assert detail.footnote == "残差条目：无"
        assert detail.body == "无"

    def test_residual_detail_when_items_remain(self, tmp_path: Path) -> None:
        left = tmp_path / "left.csv"
        right = tmp_path / "right.csv"
        left.write_text("order_id,amount\nA1,10.00\nA2,20.00\n", encoding="utf-8")
        right.write_text("order_id,amount\nA1,10.00\n", encoding="utf-8")
        controller = GuiController()
        view = controller.run(
            CompareRequest(left=str(left), right=str(right), key="order_id", value="amount")
        )
        rows = build_explanation_rows(view)
        assert rows[-1].is_residual is True
        assert rows[-1].item_count == 1
        detail = explanation_detail(view, rows[-1])
        assert "A2" in detail.body
        assert detail.footnote == "残差条目：removed-1"
        assert "重新对账" in detail.message


class TestItemFilterAndDetail:
    def test_filter_by_kind_query_and_limit(self) -> None:
        _, view = _run_gmv()
        everything = filter_items(view)
        assert everything.total == 6
        assert everything.truncated is False
        removed = filter_items(view, kind="removed")
        assert removed.total == 4
        assert {row.kind for row in removed.rows} == {"removed"}
        changed = filter_items(view, kind="changed")
        assert [row.key for row in changed.rows] == ["ORD-7010", "ORD-7011"]
        by_key = filter_items(view, query="ord-7006")
        assert [row.item_id for row in by_key.rows] == ["removed-1"]
        by_detail = filter_items(view, query="pay_amount")
        assert by_detail.total == 2
        combined = filter_items(view, kind="changed", query="7011")
        assert [row.item_id for row in combined.rows] == ["changed-2"]
        no_match = filter_items(view, query="nothing-like-this")
        assert no_match.total == 0
        assert no_match.rows == ()
        capped = filter_items(view, limit=2)
        assert capped.total == 6
        assert len(capped.rows) == 2
        assert capped.truncated is True
        assert MAX_VISIBLE_ITEMS >= 1000

    def test_removed_item_detail_has_raw_row(self) -> None:
        controller, view = _run_gmv()
        row = next(item for item in view.items if item.item_id == "removed-1")
        detail = item_detail(row, controller.diff_item(row.item_id))
        assert detail.title == "缺失 · ORD-7006"
        assert detail.subtitle == "removed-1 · removed"
        metrics = dict(detail.metrics)
        assert metrics["差额"] == "-600.00"
        assert metrics["金额"] == "600.00"
        assert metrics["左表行号"] != "—"
        assert metrics["右表行号"] == "—"
        assert detail.body_title == "左表整行"
        assert "ORD-7006" in detail.body
        assert detail.footnote.startswith("左表时间 ")

    def test_changed_item_detail_lists_field_changes(self) -> None:
        controller, view = _run_gmv()
        row = next(item for item in view.items if item.item_id == "changed-1")
        detail = item_detail(row, controller.diff_item(row.item_id))
        assert detail.title == "变更 · ORD-7010"
        assert detail.body_title == "变更字段"
        assert "amount" in detail.body
        assert "pay_amount" in detail.body
        assert "1420" in detail.body
        assert "200" in detail.body
        assert "-1220.00" in detail.body
        assert "左表整行" in detail.body
        assert "右表整行" in detail.body

    def test_added_item_detail_uses_right_row(self, tmp_path: Path) -> None:
        left = tmp_path / "left.csv"
        right = tmp_path / "right.csv"
        left.write_text("order_id,amount\nA1,10.00\n", encoding="utf-8")
        right.write_text("order_id,amount\nA1,10.00\nA2,25.00\n", encoding="utf-8")
        controller = GuiController()
        view = controller.run(
            CompareRequest(left=str(left), right=str(right), key="order_id", value="amount")
        )
        row = next(item for item in view.items if item.kind == "added")
        detail = item_detail(row, controller.diff_item(row.item_id))
        assert detail.title == "新增 · A2"
        assert detail.body_title == "右表整行"
        assert "A2" in detail.body
        assert "25" in detail.body

    def test_item_detail_without_raw_row(self) -> None:
        controller, view = _run_gmv()
        row = view.items[0]
        detail = item_detail(row, None)
        assert detail.body_title == "说明"
        assert detail.body == row.detail


class TestTemplate:
    def test_write_template(self, tmp_path: Path) -> None:
        target = tmp_path / "nested" / "recon-diff.yaml"
        written = write_template(target)
        assert written == target
        assert target.is_file()
        assert "version: 1" in target.read_text(encoding="utf-8")
        with pytest.raises(ConfigError, match="目标文件已存在"):
            write_template(target)
        write_template(target, overwrite=True)
        with pytest.raises(ConfigError, match="目标路径是目录"):
            write_template(tmp_path)


class TestBlockAndMultiModes:
    def test_compare_block_selectors_are_passed_to_options(self) -> None:
        options = build_compare_options(_gmv_request(left_block=" C3 ", right_block="none"))
        assert (options.left_block, options.right_block) == ("C3", "none")
        defaults = build_compare_options(_gmv_request(left_block=" ", right_block=""))
        assert (defaults.left_block, defaults.right_block) == ("auto", "auto")

    def test_multi_plain_run_summary_and_export(self, tmp_path: Path) -> None:
        left = tmp_path / "left.csv"
        right = tmp_path / "right.csv"
        left.write_text("id,amount\nA1,10\nA2,20\n", encoding="utf-8")
        right.write_text("id,amount\nA1,10\nA2,25\n", encoding="utf-8")
        controller = GuiController()
        result = controller.run_multi(
            MultiRequest(
                inputs=f"BI={left};DW={right}",
                key="id",
                value="amount",
                abs_tolerance="0.01",
            )
        )
        assert controller.mode == "multi"
        assert controller.has_result is True
        assert controller.view is None
        assert (
            result.total_keys,
            result.agree_keys,
            result.missing_keys,
            result.conflict_keys,
        ) == (
            2,
            1,
            0,
            1,
        )
        summary = summarize_multi(result)
        assert summary.mode == "multi"
        assert summary.card_titles[0] == "问题主键"
        assert summary.card_values[:5] == ("1", "1", "0", "1", "2")
        assert "冲突 1" in summary.health
        assert "1 项问题" in summary.status
        assert "# 多方对账报告" in multi_markdown(result)
        files = controller.export_current(tmp_path / "out")
        assert files.markdown.is_file()
        assert files.html.is_file()
        assert files.json.is_file()
        assert controller.last_export == files
        assert files.markdown.name == "multi-report.md"

    def test_multi_by_block_uses_same_position_blocks(self, tmp_path: Path) -> None:
        blocks = ROOT / "examples" / "blocks-recon"
        controller = GuiController()
        result = controller.run_multi(
            MultiRequest(
                inputs=f"BI={blocks / 'left.xlsx'};DW={blocks / 'right.xlsx'}",
                key="id",
                by_block=True,
                block_key="F4=sku",
                block_value="F4=qty",
            )
        )
        assert type(result).__name__ == "MultiBlockResult"
        assert (
            result.total_keys,
            result.agree_keys,
            result.missing_keys,
            result.conflict_keys,
        ) == (
            6,
            2,
            2,
            2,
        )
        assert len(result.blocks) == 2
        assert len(result.unmatched_blocks) == 0
        summary = summarize_multi(result)
        assert summary.title == "同位置数据块多方对账完成"
        assert summary.card_titles[4] == "同位置数据块"
        assert summary.card_values == ("4", "0", "2", "2", "2", "2/6")
        assert "对齐 2 个位置" in summary.health
        markdown = multi_markdown(result)
        assert "按同位置数据块" in markdown
        assert "F4" in markdown
        files = controller.export_current(tmp_path / "out-blocks")
        assert files.markdown.is_file()
        assert controller.last_export == files

    @pytest.mark.parametrize(
        ("request_kwargs", "message"),
        [
            ({"inputs": "", "key": "id"}, "multi 至少需要 2 个 --input"),
            ({"inputs": "A=a.csv\nB=b.csv", "key": ""}, "多方对账需要主键列"),
            (
                {
                    "inputs": "A=a.csv\nB=b.csv",
                    "key": "id",
                    "by_block": True,
                    "blocks": "A=F4",
                },
                "不能与指定数据块同时使用",
            ),
            (
                {"inputs": "A=a.csv\nB=b.csv", "key": "id", "block_key": "F4=sku"},
                "仅可与「按数据块对账」同时使用",
            ),
            (
                {"inputs": "A=a.csv\nB=b.csv", "key": "id", "abs_tolerance": "abc"},
                "绝对容差必须是数值",
            ),
        ],
    )
    def test_multi_validation_errors(self, request_kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            build_multi_options(MultiRequest(**request_kwargs))  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("block_key", "message"),
        [
            ("F4", "需要 ANCHOR=COL1,COL2 格式"),
            ("auto=id", "ANCHOR 必须是数据块坐标"),
            ("F4=sku;F4=qty", "重复指定数据块"),
        ],
    )
    def test_multi_block_override_validation(self, block_key: str, message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            build_multi_options(
                MultiRequest(
                    inputs="A=a.csv\nB=b.csv",
                    key="id",
                    by_block=True,
                    block_key=block_key,
                )
            )

    def test_multi_by_block_rejects_invalid_header_with_location(self, tmp_path: Path) -> None:
        left = _d30_invalid_xlsx(tmp_path / "left.xlsx", amount=10)
        right = _d30_invalid_xlsx(tmp_path / "right.xlsx", amount=20)
        controller = GuiController()
        with pytest.raises(InputError) as exc_info:
            controller.run_multi(
                MultiRequest(
                    inputs=f"A={left};B={right}",
                    key="id",
                    value="amount",
                    by_block=True,
                )
            )
        message = str(exc_info.value)
        for fragment in ("参与方 A", "参与方 B", "工作表 '日报'", "数据块 F4", "列名重复: id"):
            assert fragment in message
        assert controller.has_result is False


class TestBaselineAndWeeklyModes:
    def _snapshot(self, tmp_path: Path, name: str = "snap") -> Path:
        controller, _ = _run_gmv()
        files = controller.export(tmp_path / name)
        return files.json

    def test_baseline_run_summary_and_export(self, tmp_path: Path) -> None:
        snapshot = self._snapshot(tmp_path)
        controller = GuiController()
        result = controller.run_baseline(
            BaselineRequest(previous=str(snapshot), current=str(snapshot))
        )
        assert controller.mode == "baseline"
        assert controller.has_result is True
        assert len(result.new_entries) == 0
        assert len(result.persistent_entries) == 6
        assert result.has_new_differences is False
        summary = summarize_baseline(result)
        assert summary.card_titles[0] == "当前差异数"
        assert summary.card_values[:4] == ("6", "0", "0", "0")
        assert "无新增差异" in summary.status
        assert "# 基线对比报告" in baseline_markdown(result)
        files = controller.export_current(tmp_path / "out-baseline")
        assert files.markdown.name == "baseline-report.md"
        assert files.html.is_file() and files.json.is_file()
        assert controller.last_export == files

    def test_baseline_validation(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="请选择旧快照文件"):
            build_baseline_files(BaselineRequest(current="c.json"))
        previous = tmp_path / "p.json"
        previous.write_text("{}", encoding="utf-8")
        with pytest.raises(ConfigError, match="新快照文件不存在"):
            build_baseline_files(
                BaselineRequest(previous=str(previous), current=str(tmp_path / "c.json"))
            )

    def test_weekly_run_from_inputs_and_summary(self, tmp_path: Path) -> None:
        snapshot = self._snapshot(tmp_path)
        controller = GuiController()
        result = controller.run_weekly(WeeklyRequest(inputs=f"W1={snapshot};W2={snapshot}"))
        assert controller.mode == "weekly"
        assert result.snapshot_count == 2
        assert result.new_total == 0
        summary = summarize_weekly(result)
        assert summary.card_titles[0] == "最新差异数"
        assert summary.card_values[0] == "6"
        assert "W1 → W2" in summary.meta
        assert "无新增差异" in summary.status
        assert "# 周报：" in weekly_markdown(result)
        files = controller.export_current(tmp_path / "out-weekly")
        assert files.markdown.name == "weekly-report.md"
        assert files.json.is_file()

    def test_weekly_directory_scan_and_validation(self, tmp_path: Path) -> None:
        snapshot = self._snapshot(tmp_path)
        snapshots = tmp_path / "snapshots"
        for label in ("week-1", "week-2"):
            folder = snapshots / label
            folder.mkdir(parents=True)
            (folder / "diff-result.json").write_bytes(snapshot.read_bytes())
        inputs = build_weekly_inputs(WeeklyRequest(directory=str(snapshots)))
        assert [item.label for item in inputs] == ["week-1", "week-2"]
        controller = GuiController()
        result = controller.run_weekly(WeeklyRequest(directory=str(snapshots)))
        assert result.snapshot_count == 2
        assert "week-1" in summarize_weekly(result).meta
        with pytest.raises(ConfigError, match="周报至少需要 2 份"):
            build_weekly_inputs(WeeklyRequest(inputs=f"W1={snapshot}"))
        with pytest.raises(ConfigError, match="快照目录不存在"):
            build_weekly_inputs(WeeklyRequest(directory=str(tmp_path / "missing")))


class TestDashboardHelpers:
    def test_delta_color(self) -> None:
        assert delta_color(-1.0) == "#cf222e"
        assert delta_color(0.0) == "#1a7f37"
        assert delta_color(2.0) == "#1a7f37"
