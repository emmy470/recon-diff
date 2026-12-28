from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox
except ImportError:  # pragma: no cover - 无 Tk 的运行环境
    tk = None  # type: ignore[assignment]
    filedialog = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]

from recon_diff import gui
from recon_diff.errors import ReconError

pytestmark = pytest.mark.skipif(tk is None, reason="Tkinter 不可用")

ROOT = Path(__file__).resolve().parents[1]
GMV = ROOT / "examples" / "gmv-recon"
GMV_LEFT = str(GMV / "left.csv")
GMV_RIGHT = str(GMV / "right.csv")
GMV_CONFIG = str(GMV / "config.yaml")
BLOCKS = ROOT / "examples" / "blocks-recon"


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


@contextlib.contextmanager
def _window() -> Iterator[Any]:
    """Create and destroy the Tk root inside the test body.

    统一使用 pytest 的 sys 捕获（见 pyproject.toml），并在测试体内创建 Tk，
    避开 Windows 独立 CPython 构建上 fd 捕获切换导致的 Tcl 库读取偶发失败。
    """

    if tk is None:
        pytest.skip("Tkinter 不可用")
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"无可用图形显示：{exc}")
    window.withdraw()
    try:
        yield window
    finally:
        with contextlib.suppress(tk.TclError):
            window.destroy()


class _Dialogs:
    """Records message boxes and returns scripted file dialog answers."""

    def __init__(self) -> None:
        self.errors: list[tuple[str, ...]] = []
        self.infos: list[tuple[str, ...]] = []
        self.warnings: list[tuple[str, ...]] = []
        self.open_file = ""
        self.save_file = ""
        self.directory = ""
        self.opened: list[str] = []
        self.browser_result: bool | Exception = True


@pytest.fixture()
def dialogs(monkeypatch: pytest.MonkeyPatch) -> _Dialogs:
    fake = _Dialogs()

    def record(target: list[tuple[str, ...]]) -> Callable[..., str]:
        def _record(*args: Any, **_kwargs: Any) -> str:
            target.append(tuple(str(arg) for arg in args))
            return "ok"

        return _record

    monkeypatch.setattr(messagebox, "showerror", record(fake.errors))
    monkeypatch.setattr(messagebox, "showinfo", record(fake.infos))
    monkeypatch.setattr(messagebox, "showwarning", record(fake.warnings))
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **_kwargs: fake.open_file)
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_kwargs: fake.save_file)
    monkeypatch.setattr(filedialog, "askdirectory", lambda **_kwargs: fake.directory)

    def fake_open(url: str, *_args: Any, **_kwargs: Any) -> bool:
        fake.opened.append(url)
        if isinstance(fake.browser_result, Exception):
            raise fake.browser_result
        return fake.browser_result

    monkeypatch.setattr(gui.webbrowser, "open", fake_open)
    return fake


def _require_display() -> None:
    """Probe Tk availability with a throwaway root (kept alive roots block mainloop)."""

    if tk is None:
        pytest.skip("Tkinter 不可用")
    try:
        probe = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"无可用图形显示：{exc}")
    probe.destroy()


def _wait_until(root: Any, condition: Callable[[], bool], *, timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "等待后台对账超时"
        root.update()
        time.sleep(0.01)


def _gmv_app(root: Any) -> gui.ReconDiffApp:
    app = gui.ReconDiffApp(root, left=GMV_LEFT, right=GMV_RIGHT, config=GMV_CONFIG)
    _wait_until(root, lambda: app.view is not None and not app._busy)
    return app


@contextlib.contextmanager
def _gmv_session() -> Iterator[gui.ReconDiffApp]:
    with _window() as root:
        yield _gmv_app(root)


def _metric_values(app: gui.ReconDiffApp) -> list[tuple[str, str]]:
    return [(name.cget("text"), value.cget("text")) for _, name, value in app.metric_tiles]


def _card(app: gui.ReconDiffApp, key: str) -> str:
    return str(app.dashboard_cards[key][1].cget("text"))


class TestRuntimeHelpers:
    def test_runtime_check_returns_tk_version(self) -> None:
        with _window():
            version = gui.gui_runtime_check()
        assert version[0].isdigit()
        assert "." in version

    def test_pick_family_returns_non_empty_string(self) -> None:
        with _window() as root:
            family = gui._pick_family(root)
        assert isinstance(family, str)
        assert family

    def test_icon_is_none_without_asset_dir(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        with _window() as root:
            monkeypatch.setattr(gui, "__file__", str(tmp_path / "gui.py"))
            assert gui._set_window_icon(root) is None

    def test_move_focus_accepts_widget_and_none(self) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            assert app._move_focus(app.left_entry) == "break"
            assert app._move_focus(None) == "break"

    def test_run_gui_delegates_to_app_and_exits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict[str, object] = {}

        class _FakeApp:
            def __init__(
                self,
                window: Any,
                *,
                left: str = "",
                right: str = "",
                config: str = "",
            ) -> None:
                captured.update(left=left, right=right, config=config)
                window.after(20, window.destroy)

        _require_display()
        monkeypatch.setattr(gui, "ReconDiffApp", _FakeApp)
        assert gui.run_gui("L", "R", "C") == 0
        assert captured == {"left": "L", "right": "R", "config": "C"}


class TestGmvDashboard:
    def test_autorun_populates_cards_explanations_and_details(self, dialogs: _Dialogs) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root, left=GMV_LEFT, right=GMV_RIGHT, config=GMV_CONFIG)
            assert app._initial_run_id is not None
            _wait_until(root, lambda: app.view is not None and not app._busy)
            assert app._initial_run_id is None
            assert dialogs.errors == []

            assert _card(app, "diff") == "6"
            assert _card(app, "added") == "0"
            assert _card(app, "removed") == "4"
            assert _card(app, "changed") == "2"
            assert _card(app, "delta") == "-4830.00"
            assert _card(app, "explained") == "100.00%"
            assert app.dashboard_cards["diff"][1].cget("foreground") == gui.NEGATIVE_COLOR
            assert app.dashboard_cards["delta"][1].cget("foreground") == gui.NEGATIVE_COLOR
            assert app.dashboard_cards["explained"][1].cget("foreground") == gui.ACCENT
            assert app.result_meta_var.get() == "左表 11 行 · 右表 7 行 · 匹配 7 行 · 一致 5 行"
            assert "已解释 4830.00（100.00%）" in app.health_var.get()
            assert "采纳归因 2 条" in app.health_var.get()
            assert app.status_var.get().startswith("对账完成 · 发现 6 项差异 · 总差额 -4830.00")
            assert "用时" in app.status_var.get()
            assert str(app.export_button["state"]) == "normal"
            assert str(app.open_report_button["state"]) == "disabled"

            assert app.explanation_tree.get_children() == ("exp:0", "exp:1", "residual")
            first = app.explanation_tree.item("exp:0", "values")
            assert first[1] == "filter_membership"
            assert first[2] == "3000.00"
            assert first[3] == "62.11%"
            assert first[4] == "4"
            assert app.explanation_tree.item("exp:1", "values")[1] == "currency"
            residual = app.explanation_tree.item("residual", "values")
            assert residual[0] == "未解释残差"
            assert residual[2] == "0.00"
            assert residual[3] == "0.00%"
            assert residual[4] == "0"
            assert app.explanation_tree.selection() == ("exp:0",)

            assert "过滤口径差异" in app.detail_title_var.get()
            assert app.detail_subtitle_var.get() == "归因规则 filter_membership"
            metrics = _metric_values(app)
            assert metrics[0] == ("解释金额", "3000.00")
            assert metrics[1] == ("净额", "-3000.00")
            assert metrics[4] == ("覆盖条目", "4 项")
            assert "removed-1" in app.detail_footnote_var.get()
            assert "status in ('PAID','SHIPPED')" in app.detail_message_var.get()
            assert app.detail_body_title_var.get() == "证据"
            assert "REFUNDED" in app.detail_body.get("1.0", "end-1c")
            assert app.notebook.tab(app.notebook.select(), "text") == "归因结论"

    def test_selecting_residual_uses_four_metric_tiles(self, dialogs: _Dialogs) -> None:
        with _gmv_session() as app:
            app.explanation_tree.selection_set("residual")
            app._on_explanation_select()
            assert app.detail_title_var.get() == "未解释残差"
            assert app.detail_subtitle_var.get() == "未被任何归因规则解释的差异部分"
            metrics = _metric_values(app)
            assert metrics[0] == ("残差金额", "0.00")
            assert metrics[3] == ("残差条目", "0 项")
            assert app.metric_tiles[4][0].grid_info() == {}
            assert app.detail_footnote_var.get() == "残差条目：无"
            assert app.detail_body_title_var.get() == "残差差异项"
            assert app.detail_body.get("1.0", "end-1c") == "无"

            app.explanation_tree.selection_set(())
            app._on_explanation_select()
            assert app.detail_title_var.get() == "未解释残差"

    def test_dashboard_canvas_draws_non_empty_segments(
        self, dialogs: _Dialogs, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with _gmv_session() as app:
            monkeypatch.setattr(app.dashboard_canvas, "winfo_width", lambda: 400)
            app._draw_dashboard(app.dashboard_data)
            assert len(app.dashboard_canvas.find_all()) == 3
            app._draw_dashboard(None)
            assert app.dashboard_canvas.find_all() == ()


class TestItemListAndDetails:
    def test_item_rows_filters_and_details(self, dialogs: _Dialogs) -> None:
        with _gmv_session() as app:
            assert len(app.item_tree.get_children()) == 6
            assert app.visible_count_var.get() == "显示 6 / 6"
            removed = app.item_tree.item("removed-1", "values")
            assert removed[0] == "removed-1"
            assert removed[1] == "缺失"
            assert removed[2] == "ORD-7006"
            assert removed[3] == "-600.00"

            app.item_tree.selection_set("removed-1")
            app._on_item_select()
            assert app.detail_title_var.get() == "缺失 · ORD-7006"
            assert app.detail_subtitle_var.get() == "removed-1 · removed"
            assert app.detail_body_title_var.get() == "左表整行"
            assert "ORD-7006" in app.detail_body.get("1.0", "end-1c")
            metrics = _metric_values(app)
            assert metrics[0] == ("差额", "-600.00")
            assert metrics[3] == ("右表行号", "—")
            assert app.metric_tiles[4][0].grid_info() == {}
            assert "左表时间" in app.detail_footnote_var.get()

            app.item_tree.selection_set("changed-1")
            app._on_item_select()
            assert app.detail_title_var.get() == "变更 · ORD-7010"
            assert app.detail_body_title_var.get() == "变更字段"
            body = app.detail_body.get("1.0", "end-1c")
            assert "amount" in body and "pay_amount" in body and "-1220.00" in body
            assert "pay_amount" in app.detail_message_var.get()

            app.kind_filter_var.set("变更")
            assert len(app.item_tree.get_children()) == 2
            assert app.visible_count_var.get() == "显示 2 / 2"
            app.search_var.set("7011")
            assert list(app.item_tree.get_children()) == ["changed-2"]
            assert app.visible_count_var.get() == "显示 1 / 1"
            app.kind_filter_var.set("缺失")
            assert app.item_tree.get_children() == ()
            assert app.visible_count_var.get() == "显示 0 / 0"
            app.search_var.set("")
            assert app.visible_count_var.get() == "显示 4 / 4"
            app.kind_filter_var.set("全部类型")
            assert len(app.item_tree.get_children()) == 6
            assert app.visible_count_var.get() == "显示 6 / 6"

            app.search_var.set("nothing-like-this")
            assert app.item_tree.get_children() == ()
            app.search_var.set("pay_amount")
            assert app.visible_count_var.get() == "显示 2 / 2"
            app.search_var.set("")

            app.item_tree.selection_set(())
            app._on_item_select()
            app.item_tree.selection_set("removed-1")
            app._items_by_id.pop("removed-1")
            app._on_item_select()
            app._items_by_id["removed-1"] = next(
                item for item in app.view.items if item.item_id == "removed-1"
            )

    def test_copy_detail_before_and_after_selection(self, dialogs: _Dialogs) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app._copy_detail()
            assert app.status_var.get() == "当前没有可复制的详情"
            app._copy_detail()

            app.left_var.set(GMV_LEFT)
            app.right_var.set(GMV_RIGHT)
            app.config_var.set(GMV_CONFIG)
            app.run_compare()
            _wait_until(root, lambda: app.view is not None and not app._busy)
            app.item_tree.selection_set("changed-1")
            app._on_item_select()
            app._copy_detail()
            assert "已复制详情" in app.status_var.get()
            root.update()
            clipboard = root.clipboard_get()
            assert "变更 · ORD-7010" in clipboard
            assert "变更字段" in clipboard
            assert "差额：-1220.00" in clipboard

    def test_clear_detail_resets_panel(self, dialogs: _Dialogs) -> None:
        with _gmv_session() as app:
            app._clear_detail()
            assert app.detail_title_var.get() == "选择左侧条目查看详情"
            assert app.detail_subtitle_var.get() == ""
            assert app.detail_body_title_var.get() == "提示"
            assert "运行对账后" in app.detail_body.get("1.0", "end-1c")
            assert all(tile.grid_info() == {} for tile, _, _ in app.metric_tiles)
            assert app._current_detail is None


class TestCompareModes:
    def test_run_compare_ignores_reentry_while_busy(self, dialogs: _Dialogs) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root, left=GMV_LEFT, right=GMV_RIGHT, config=GMV_CONFIG)
            app.run_compare()
            assert app._busy is True
            assert app._initial_run_id is None
            first = app._future
            app.run_compare()
            assert app._future is first
            assert str(app.run_button["state"]) == "disabled"
            _wait_until(root, lambda: app.view is not None and not app._busy)
            assert str(app.run_button["state"]) == "normal"
            assert dialogs.errors == []

    def test_compare_without_attribution_switches_to_items_tab(self, dialogs: _Dialogs) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.left_var.set(GMV_LEFT)
            app.right_var.set(GMV_RIGHT)
            app.config_var.set(GMV_CONFIG)
            app.explain_var.set(False)
            app.run_compare()
            _wait_until(root, lambda: app.view is not None and not app._busy)
            assert _card(app, "explained") == "—"
            assert app.dashboard_cards["explained"][1].cget("foreground") == gui.MUTED
            assert "未执行归因" in app.health_var.get()
            assert app.explanation_tree.get_children() == ()
            assert len(app.item_tree.get_children()) == 6
            assert app.notebook.tab(app.notebook.select(), "text") == "差异清单"
            first_id = app.item_tree.get_children()[0]
            values = app.item_tree.item(first_id, "values")
            assert app.detail_title_var.get() == f"{values[1]} · {values[2]}"

    def test_identical_tables_show_clean_state(self, dialogs: _Dialogs, tmp_path: Path) -> None:
        left = tmp_path / "left.csv"
        right = tmp_path / "right.csv"
        content = "order_id,amount\nA1,10.00\nA2,20.00\n"
        left.write_text(content, encoding="utf-8")
        right.write_text(content, encoding="utf-8")
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.left_var.set(str(left))
            app.right_var.set(str(right))
            app.key_var.set("order_id")
            app.value_var.set("amount")
            app.run_compare()
            _wait_until(root, lambda: app.view is not None and not app._busy)
            assert _card(app, "diff") == "0"
            assert app.dashboard_cards["diff"][1].cget("foreground") == gui.POSITIVE_COLOR
            assert _card(app, "delta") == "0.00"
            assert app.health_var.get() == "两表一致 · 一致 2 行 · 无差异"
            assert app.explanation_tree.get_children() == ()
            assert app.item_tree.get_children() == ()
            assert app.visible_count_var.get() == "显示 0 / 0"
            assert app.detail_title_var.get() == "两表一致，无差异"
            assert "左表主金额合计 30.00" in app.detail_body.get("1.0", "end-1c")
            assert app.status_var.get().startswith("对账完成 · 两表一致")
            assert str(app.export_button["state"]) == "normal"

    def test_compare_failure_shows_error_and_recovers(
        self, dialogs: _Dialogs, tmp_path: Path
    ) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.left_var.set(str(tmp_path / "missing.csv"))
            app.right_var.set(GMV_RIGHT)
            app.run_compare()
            _wait_until(root, lambda: not app._busy)
            assert app.view is None
            assert app.status_var.get().startswith("对账失败：")
            assert dialogs.errors and dialogs.errors[-1][0] == "对账失败"
            assert str(app.export_button["state"]) == "disabled"
            assert str(app.run_button["state"]) == "normal"

            app.left_var.set(GMV_LEFT)
            app.config_var.set(GMV_CONFIG)
            app.run_compare()
            _wait_until(root, lambda: app.view is not None and not app._busy)
            assert _card(app, "diff") == "6"


class TestActions:
    def test_collect_request_maps_every_form_field(self) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            default = app._collect_request()
            assert default.key_mode == ""
            assert default.engine == ""
            assert default.normalize == ()
            assert default.no_explain is False
            assert default.left_table == ""
            assert default.right_table == ""

            app.left_var.set("L")
            app.right_var.set("R")
            app.config_var.set("C")
            app.key_var.set("order_id, status")
            app.value_var.set("amount")
            app.abs_var.set("0.5")
            app.rel_var.set("0.01")
            app.key_mode_var.set("fuzzy")
            app.engine_var.set("stream")
            app.trim_var.set(True)
            app.width_var.set(True)
            app.explain_var.set(False)
            app.left_table_var.set("t_left")
            app.right_table_var.set("t_right")
            request = app._collect_request()
            assert request.left == "L"
            assert request.right == "R"
            assert request.config == "C"
            assert request.key == "order_id, status"
            assert request.value == "amount"
            assert request.abs_tolerance == "0.5"
            assert request.rel_tolerance == "0.01"
            assert request.key_mode == "fuzzy"
            assert request.engine == "stream"
            assert request.normalize == ("trim", "width")
            assert request.no_explain is True
            assert request.left_table == "t_left"
            assert request.right_table == "t_right"

    def test_file_pickers_update_variables(self, dialogs: _Dialogs, tmp_path: Path) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            dialogs.open_file = str(tmp_path / "left.csv")
            app._choose_left()
            assert app.left_var.get() == str(tmp_path / "left.csv")
            dialogs.open_file = str(tmp_path / "right.csv")
            app._choose_right()
            assert app.right_var.get() == str(tmp_path / "right.csv")
            dialogs.open_file = str(tmp_path / "config.yaml")
            app._choose_config()
            assert app.config_var.get() == str(tmp_path / "config.yaml")
            dialogs.open_file = ""
            app._choose_left()
            assert app.left_var.get() == str(tmp_path / "left.csv")

    def test_export_and_open_report(self, dialogs: _Dialogs, tmp_path: Path) -> None:
        with _gmv_session() as app:
            app.open_report()
            assert "请先点击" in app.status_var.get()

            out = tmp_path / "out"
            dialogs.directory = str(out)
            app.export_reports()
            for name in ("report.md", "report.html", "diff.xlsx", "diff-result.json"):
                assert (out / name).is_file()
            assert "已导出四件套" in app.status_var.get()
            assert str(app.open_report_button["state"]) == "normal"
            assert dialogs.infos and dialogs.infos[-1][0] == "导出完成"
            html = (out / "report.html").read_text(encoding="utf-8")
            assert "-4830.00" in html and "filter_membership" in html

            app.open_report()
            assert dialogs.opened[-1].startswith("file://")
            assert dialogs.opened[-1].endswith("report.html")
            assert "已在默认浏览器打开" in app.status_var.get()

            dialogs.browser_result = False
            app.open_report()
            assert "未能自动打开浏览器" in app.status_var.get()

            dialogs.browser_result = OSError("no browser")
            app.open_report()
            assert dialogs.errors and dialogs.errors[-1][0] == "无法打开报告"

            dialogs.browser_result = True
            app.export_reports()
            assert len([info for info in dialogs.infos if info[0] == "导出完成"]) == 2

            dialogs.directory = ""
            app.export_reports()
            assert len([info for info in dialogs.infos if info[0] == "导出完成"]) == 2

    def test_export_failure_is_reported(
        self, dialogs: _Dialogs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with _gmv_session() as app:
            dialogs.directory = str(tmp_path / "out")

            def boom(_directory: str) -> None:
                raise ReconError("磁盘已满")

            monkeypatch.setattr(app.controller, "export", boom)
            app.export_reports()
            assert "导出失败：磁盘已满" in app.status_var.get()
            assert dialogs.errors and dialogs.errors[-1][0] == "导出失败"

    def test_create_template_success_existing_and_cancel(
        self, dialogs: _Dialogs, tmp_path: Path
    ) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            dialogs.save_file = ""
            app.create_template()
            assert dialogs.infos == [] and dialogs.errors == []

            target = tmp_path / "nested" / "recon-diff.yaml"
            dialogs.save_file = str(target)
            app.create_template()
            assert target.is_file()
            assert "version: 1" in target.read_text(encoding="utf-8")
            assert "已生成配置模板" in app.status_var.get()
            assert dialogs.infos[-1][0] == "已生成配置模板"

            app.create_template()
            assert "生成模板失败" in app.status_var.get()
            assert dialogs.errors and dialogs.errors[-1][0] == "生成模板失败"

    def test_close_cancels_poll_and_destroys_window(self) -> None:
        with _window() as window:
            app = gui.ReconDiffApp(window)
            app._poll_id = window.after(5000, lambda: None)
            app._close()
            assert app._poll_id is None

    def test_on_destroy_only_cancels_for_root(self) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app._poll_id = root.after(5000, lambda: None)
            app._on_destroy(SimpleNamespace(widget=app.left_entry))
            assert app._poll_id is not None
            app._on_destroy(SimpleNamespace(widget=root))
            assert app._poll_id is None


def _wait_for_preview(app: gui.ReconDiffApp) -> None:
    _wait_until(
        app.root,
        lambda: app._preview_open and not app._busy and app._preview_timer is None,
    )


class TestTablePreview:
    def test_prefilled_files_open_without_key_and_click_only_previews(
        self, dialogs: _Dialogs
    ) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root, left=BLOCKS / "left.xlsx", right=BLOCKS / "right.xlsx")
            _wait_for_preview(app)
            assert not app.controller.has_result and not app.dashboard_frame.grid_info()
            assert app.preview_count_var.get() == "4 个可用 · 0 个异常"
            tree = app.preview_tree
            assert [tree.item(key, "values") for key in tree.get_children()] == [
                ("左表", "日报", "B4:D7", "3", "当前"),
                ("左表", "日报", "F4:G7", "3", "可用"),
                ("右表", "日报", "B4:D6", "2", "当前"),
                ("右表", "日报", "F4:G6", "2", "可用"),
            ]
            assert app.preview_columns_var.get() == "id  /  amount  /  note"
            tree.selection_set("preview:3")
            root.update()
            assert app.preview_columns_var.get() == "sku  /  qty"
            assert app.preview_data.heading("field1", "text") == "qty"
            rows = app.preview_data.get_children()
            assert len(rows) == 2 and app.preview_data.item(rows[1], "values") == ("S2", "25")
            assert not app.right_block_var.get()
            app.left_block_var.set("F4")
            app.right_block_var.set("2")
            _wait_for_preview(app)
            assert tree.item("preview:3", "values")[-1] == "当前"
            app.key_var.set("sku")
            app.value_var.set("qty")
            app.run_current()
            _wait_until(root, lambda: not app._busy)
            assert not app._preview_open and app.dashboard_frame.grid_info()
            assert app.view and app.view.diff_count == 2
            assert not dialogs.errors

    def test_sheet_error_recovery_and_file_replacement(
        self, dialogs: _Dialogs, tmp_path: Path
    ) -> None:
        path = _d30_invalid_xlsx(tmp_path / "first.xlsx", amount=7)
        book = load_workbook(path)
        book.create_sheet("无数据")
        detail = book.create_sheet("门店 明细")
        detail.append([None, "#id", "note", "amount"])
        detail.append([None, "K1", "甲\n乙", 2])
        book.save(path)
        with _window() as root:
            app = gui.ReconDiffApp(root, left=path)
            app.left_block_var.set("F4")
            app.preview_button.invoke()
            _wait_for_preview(app)
            assert app.preview_count_var.get() == "1 个可用 · 1 个异常"
            assert "日报 · F4:G5" in app.preview_note_var.get()
            assert "列名重复" in app.preview_note_var.get()
            assert not app.preview_data.get_children()
            box = app.preview_sheet_box
            assert box["values"] == ("日报", "无数据", "门店 明细")
            box.current(1)
            box.event_generate("<<ComboboxSelected>>")
            _wait_for_preview(app)
            assert "为空" in app.preview_note_var.get() and not app.left_block_var.get()
            assert str(box["state"]) == "readonly"
            box.current(2)
            box.event_generate("<<ComboboxSelected>>")
            _wait_for_preview(app)
            assert app._collect_request().left_sheet == "门店 明细"
            assert "B1:D2" in app.preview_note_var.get()
            first = app.preview_data.get_children()[0]
            assert app.preview_data.item(first, "values") == ("K1", "甲 ↵ 乙", "2")
            app.left_block_var.set("B1")
            dialogs.open_file = str(path)
            app._choose_left()
            assert (
                app.left_block_var.get() == "B1"
                and app._collect_request().left_sheet == "门店 明细"
            )
            dialogs.open_file = str(BLOCKS / "left.csv")
            app._choose_left()
            assert not app.preview_tree.get_children() and not app.preview_data.get_children()
            assert not app.left_block_var.get() and app._collect_request().left_sheet is None
            _wait_for_preview(app)
            assert str(box["state"]) == "disabled" and "B4:D6" in app.preview_note_var.get()
            app.left_var.set("")
            _wait_for_preview(app)
            assert (
                not app.preview_tree.get_children() and "无需填写主键" in app.preview_note_var.get()
            )
            assert not dialogs.errors

    def test_multi_switch_only_resets_one_party(self, dialogs: _Dialogs, tmp_path: Path) -> None:
        path = tmp_path / "first.xlsx"
        book = Workbook()
        book.active.append(["sku", "qty"])
        book.active.append(["S1", 10])
        detail = book.create_sheet("日报")
        detail.append([None, "id", "amount"])
        detail.append([None, "K1", 100])
        book.save(path)
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.set_mode("multi")
            app.multi_inputs_var.set(f"BI={path};DW={BLOCKS / 'right.xlsx'}")
            app.multi_blocks_var.set("BI=A1;DW=B4")
            app.toggle_preview()
            _wait_for_preview(app)
            app.preview_sheet_box.set("日报")
            app._change_preview_sheet()
            _wait_for_preview(app)
            assert app.multi_blocks_var.get() == "DW=B4"
            assert app._collect_multi_request().sheets == (("BI", "日报"),)
            assert "B1:C2" in app.preview_note_var.get()
            app.multi_inputs_var.set(f"BI={BLOCKS / 'left.xlsx'};DW={BLOCKS / 'right.xlsx'}")
            _wait_for_preview(app)
            assert not app._collect_multi_request().sheets and app.multi_blocks_var.get() == "DW=B4"
            assert "B4:D7" in app.preview_note_var.get()
            app.multi_blocks_var.set("")
            app.multi_by_block_var.set(True)
            _wait_for_preview(app)
            assert len(app.preview_tree.get_children()) == 4
            assert not any(item.selected for item in app._preview_entries.values())
            for mode in ("baseline", "weekly"):
                app.set_mode(mode)
                assert not app._preview_open and not app.preview_button.grid_info()
            assert not dialogs.errors

    def test_stale_result_discarded_and_dashboard_preserved(
        self, dialogs: _Dialogs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        release = Event()
        original = gui.preview_tables
        paths = []

        def delayed(request: Any) -> Any:
            paths.append(request.left)
            assert release.wait(10)
            return original(request)

        with _gmv_session() as app:
            previous = app.view
            monkeypatch.setattr(gui, "preview_tables", delayed)
            app.config_var.set("")
            app.right_var.set("")
            app.toggle_preview()
            try:
                app.left_var.set(str(BLOCKS / "left.xlsx"))
                app.left_var.set(str(BLOCKS / "right.tsv"))
            finally:
                release.set()
            _wait_for_preview(app)
            assert paths == [GMV_LEFT, str(BLOCKS / "right.tsv")]
            assert "right.tsv" in app.preview_title_var.get()
            assert str(app.export_button["state"]) == "disabled"
            dialogs.directory = str(tmp_path / "out")
            app.export_reports()
            assert not Path(dialogs.directory).exists()
            app.config_var.set(str(tmp_path / "missing.yaml"))
            _wait_for_preview(app)
            assert "配置文件不存在" in app.preview_note_var.get() and not dialogs.errors
            app.refresh_preview()
            app.toggle_preview()
            _wait_until(app.root, lambda: not app._busy)
            assert app.view is previous and not app._preview_entries
            assert str(app.export_button["state"]) == "normal"

    def test_pending_callbacks_cancelled_on_mode_change_and_close(self) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root, left=GMV_LEFT, right=GMV_RIGHT)
            app.set_mode("multi")
            assert app._initial_run_id is None
            app.toggle_preview()
            _wait_for_preview(app)
            app.multi_inputs_var.set(f"BI={GMV_LEFT}")
            assert app._preview_timer is not None
            app._close()
            assert app._preview_timer is None


class TestMultiModeGui:
    def test_mode_switch_toggles_frames_and_buttons(self) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            assert app._mode == "compare"
            assert app.compare_frame.grid_info() != {}
            assert app.multi_frame.grid_info() == {}
            assert app.export_button.cget("text") == "导出四件套…"
            app.set_mode("multi")
            assert app._mode == "multi"
            assert app.multi_frame.grid_info() != {}
            assert app.compare_frame.grid_info() == {}
            assert app.export_button.cget("text") == "导出三件套…"
            assert "多方" in app.status_var.get()
            app.set_mode("baseline")
            assert app.baseline_frame.grid_info() != {}
            assert app.multi_frame.grid_info() == {}
            app.set_mode("weekly")
            assert app.weekly_frame.grid_info() != {}
            assert app.baseline_frame.grid_info() == {}
            app.set_mode("compare")
            assert app.compare_frame.grid_info() != {}
            with pytest.raises(ValueError, match="未知对账模式"):
                app.set_mode("bogus")

    def test_collect_request_includes_block_selectors(self) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.left_block_var.set("C3")
            app.right_block_var.set("F4")
            request = app._collect_request()
            assert request.left_block == "C3"
            assert request.right_block == "F4"
            app.set_mode("multi")
            app.multi_inputs_var.set("BI=a.xlsx;DW=b.xlsx")
            app.multi_key_var.set("id")
            app.multi_by_block_var.set(True)
            app.multi_block_key_var.set("F4=sku")
            multi_request = app._collect_multi_request()
            assert multi_request.by_block is True
            assert multi_request.block_key == "F4=sku"

    def test_multi_by_block_runs_and_exports_three_files(
        self, dialogs: _Dialogs, tmp_path: Path
    ) -> None:
        blocks = ROOT / "examples" / "blocks-recon"
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.set_mode("multi")
            app.multi_inputs_var.set(f"BI={blocks / 'left.xlsx'};DW={blocks / 'right.xlsx'}")
            app.multi_key_var.set("id")
            app.multi_by_block_var.set(True)
            app.multi_block_key_var.set("F4=sku")
            app.multi_block_value_var.set("F4=qty")
            app.run_multi()
            _wait_until(root, lambda: app.controller.has_result and not app._busy)
            assert app.view is None
            assert _card(app, "diff") == "4"
            assert app.dashboard_titles["diff"].cget("text") == "问题合计"
            assert app.dashboard_titles["explained"].cget("text") == "一致主键"
            assert "对齐 2 个位置" in app.health_var.get()
            assert app.notebook.tab(app.notebook.select(), "text") == "报告正文"
            assert "按同位置数据块" in app.report_text.get("1.0", "end-1c")
            assert app.detail_title_var.get() == "同位置数据块多方对账完成"
            assert "用时" in app.status_var.get()
            assert str(app.export_button["state"]) == "normal"

            out = tmp_path / "out-multi"
            dialogs.directory = str(out)
            app.export_reports()
            for name in ("multi-report.md", "multi-report.html", "multi-result.json"):
                assert (out / name).is_file()
            assert "已导出三件套" in app.status_var.get()
            assert dialogs.infos[-1][0] == "导出完成"
            assert str(app.open_report_button["state"]) == "normal"
            app.open_report()
            assert dialogs.opened[-1].endswith("multi-report.html")
            assert dialogs.errors == []

    def test_multi_by_block_invalid_header_shows_located_error(
        self, dialogs: _Dialogs, tmp_path: Path
    ) -> None:
        left = _d30_invalid_xlsx(tmp_path / "left.xlsx", amount=10)
        right = _d30_invalid_xlsx(tmp_path / "right.xlsx", amount=20)
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.set_mode("multi")
            app.multi_inputs_var.set(f"A={left};B={right}")
            app.multi_key_var.set("id")
            app.multi_value_var.set("amount")
            app.multi_by_block_var.set(True)
            app.run_multi()
            _wait_until(root, lambda: not app._busy and bool(dialogs.errors))
            assert app.controller.has_result is False
            assert app.status_var.get().startswith("多方对账失败：")
            assert dialogs.errors[-1][0] == "多方对账失败"
            message = dialogs.errors[-1][1]
            for fragment in (
                "参与方 A",
                "参与方 B",
                "工作表 '日报'",
                "数据块 F4",
                "列名重复: id",
            ):
                assert fragment in message
            assert str(app.export_button["state"]) == "disabled"

    def test_compare_block_options_and_title_restore(self, dialogs: _Dialogs) -> None:
        blocks = ROOT / "examples" / "blocks-recon"
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.set_mode("multi")
            app.multi_inputs_var.set(f"BI={blocks / 'left.xlsx'};DW={blocks / 'right.xlsx'}")
            app.multi_key_var.set("id")
            app.run_multi()
            _wait_until(root, lambda: app.controller.has_result and not app._busy)
            assert app.dashboard_titles["diff"].cget("text") == "问题主键"

            app.set_mode("compare")
            app.left_var.set(str(blocks / "left.xlsx"))
            app.right_var.set(str(blocks / "right.xlsx"))
            app.key_var.set("sku")
            app.value_var.set("qty")
            app.left_block_var.set("F4")
            app.right_block_var.set("F4")
            app.explain_var.set(False)
            app.run_compare()
            _wait_until(
                root,
                lambda: (
                    app.controller.mode == "compare" and app.controller.has_result and not app._busy
                ),
            )
            assert app.dashboard_titles["diff"].cget("text") == "差异合计"
            assert _card(app, "diff") == "2"
            assert _card(app, "changed") == "1"
            assert _card(app, "removed") == "1"
            assert app.notebook.tab(app.notebook.select(), "text") == "差异清单"

    def test_baseline_and_weekly_modes_run_and_export(
        self, dialogs: _Dialogs, tmp_path: Path
    ) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.left_var.set(GMV_LEFT)
            app.right_var.set(GMV_RIGHT)
            app.config_var.set(GMV_CONFIG)
            app.run_compare()
            _wait_until(root, lambda: app.controller.has_result and not app._busy)
            snapshot_dir = tmp_path / "snapshot"
            dialogs.directory = str(snapshot_dir)
            app.export_reports()
            snapshot = snapshot_dir / "diff-result.json"
            assert snapshot.is_file()

            app.set_mode("baseline")
            app.baseline_previous_var.set(str(snapshot))
            app.baseline_current_var.set(str(snapshot))
            app.run_baseline()
            _wait_until(
                root,
                lambda: (
                    app.controller.mode == "baseline"
                    and app.controller.has_result
                    and not app._busy
                ),
            )
            assert _card(app, "diff") == "6"
            assert _card(app, "added") == "0"
            assert app.dashboard_titles["added"].cget("text") == "新增差异"
            assert app.detail_title_var.get() == "基线对比完成"
            assert "无新增差异" in app.status_var.get()
            assert app.notebook.tab(app.notebook.select(), "text") == "报告正文"
            assert "基线对比报告" in app.report_text.get("1.0", "end-1c")
            baseline_out = tmp_path / "out-baseline"
            dialogs.directory = str(baseline_out)
            app.export_reports()
            for name in ("baseline-report.md", "baseline-report.html", "baseline-result.json"):
                assert (baseline_out / name).is_file()
            assert "已导出三件套" in app.status_var.get()

            app.set_mode("weekly")
            app.weekly_inputs_var.set(f"W1={snapshot};W2={snapshot}")
            app.run_weekly()
            _wait_until(
                root,
                lambda: (
                    app.controller.mode == "weekly" and app.controller.has_result and not app._busy
                ),
            )
            assert _card(app, "diff") == "6"
            assert app.dashboard_titles["diff"].cget("text") == "最新差异数"
            assert app.detail_title_var.get() == "周报汇总完成"
            assert "无新增差异" in app.status_var.get()
            weekly_out = tmp_path / "out-weekly"
            dialogs.directory = str(weekly_out)
            app.export_reports()
            for name in ("weekly-report.md", "weekly-report.html", "weekly-result.json"):
                assert (weekly_out / name).is_file()
            assert "已导出三件套" in app.status_var.get()

            app.open_report()
            assert dialogs.opened[-1].endswith("weekly-report.html")
            assert dialogs.errors == []

    def test_multi_failure_uses_mode_specific_title(self, dialogs: _Dialogs) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            app.set_mode("multi")
            app.multi_inputs_var.set("ONLY=one.csv")
            app.multi_key_var.set("id")
            app.run_multi()
            _wait_until(root, lambda: not app._busy)
            assert app.status_var.get().startswith("多方对账失败：")
            assert dialogs.errors and dialogs.errors[-1][0] == "多方对账失败"
            assert str(app.export_button["state"]) == "disabled"

    def test_mode_pickers_update_variables(self, dialogs: _Dialogs, tmp_path: Path) -> None:
        with _window() as root:
            app = gui.ReconDiffApp(root)
            left = tmp_path / "orders_left.csv"
            right = tmp_path / "orders_right.csv"
            left.write_text("id,amount\nA1,1\n", encoding="utf-8")
            right.write_text("id,amount\nA1,2\n", encoding="utf-8")
            dialogs.open_file = str(left)
            app._choose_multi_input()
            assert app.multi_inputs_var.get() == f"orders_left={left}"
            dialogs.open_file = str(right)
            app._choose_multi_input()
            assert app.multi_inputs_var.get() == f"orders_left={left};orders_right={right}"

            snapshot = tmp_path / "snap" / "diff-result.json"
            snapshot.parent.mkdir()
            snapshot.write_text("{}", encoding="utf-8")
            dialogs.open_file = str(snapshot)
            app._choose_baseline_previous()
            assert app.baseline_previous_var.get() == str(snapshot)
            app._choose_baseline_current()
            assert app.baseline_current_var.get() == str(snapshot)
            app._add_weekly_snapshot()
            assert app.weekly_inputs_var.get() == f"snap={snapshot}"
            dialogs.directory = str(tmp_path)
            app._choose_weekly_dir()
            assert app.weekly_dir_var.get() == str(tmp_path)
