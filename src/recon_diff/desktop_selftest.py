"""Built-in end-to-end desktop smoke test for packaged applications."""

from __future__ import annotations

import contextlib
import tempfile
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from unittest.mock import patch

_LEFT_CSV = """order_id,created_at,status,currency,amount
A1,2026-10-31 09:00:00,PAID,CNY,100.00
A2,2026-10-31 10:00:00,PAID,CNY,200.00
A3,2026-10-31 11:00:00,REFUNDED,CNY,300.00
A4,2026-10-31 11:30:00,PAID,CNY,400.00
"""

_RIGHT_CSV = """order_id,paid_at,status,currency,pay_amount
A1,2026-10-31 09:00:00,PAID,CNY,100.00
A2,2026-10-31 10:00:00,PAID,CNY,200.00
A4,2026-10-31 11:30:00,PAID,CNY,350.00
"""

_BLOCK_LEFT_CSV = """销售报表
,order_id,amount
,A1,100.00
,A2,200.00
,A3,300.00
"""

_BLOCK_RIGHT_CSV = """销售报表
,order_id,amount
,A1,100.00
,A2,250.00
"""

_CONFIG_YAML = """version: 1
left:
  name: "左表 · 订单导出"
  time_column: created_at
  filters:
    - "status in ('PAID','SHIPPED','REFUNDED')"
  currency_column: currency
  value_columns: [amount]
right:
  name: "右表 · 支付表"
  time_column: paid_at
  filters:
    - "status in ('PAID','SHIPPED')"
  currency_column: currency
  value_columns: [pay_amount]
key:
  columns: [order_id]
  mode: exact
comparison:
  abs_tolerance: 0.01
  rel_tolerance: 0.0
  null_equal: false
  decimal_places: 2
explain:
  rules:
    - time_window
    - filter_membership
    - currency
    - dedup_key
    - grain
    - rounding
    - late_arrival
  top_k: 10
  base_currency: CNY
  exchange_rates:
    USD: 7.1
  min_share: 0.4
"""


def _wait_for(
    root: Any,
    condition: Callable[[], bool],
    label: str,
    *,
    errors: Sequence[str] = (),
    timeout: float = 25.0,
) -> None:
    deadline = monotonic() + timeout
    while True:
        if errors:
            raise RuntimeError("；".join(errors))
        if condition():
            return
        if monotonic() >= deadline:
            raise RuntimeError(f"桌面自检超时：{label}")
        root.update()
        sleep(0.01)


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _write_fixture(base: Path) -> tuple[Path, Path, Path]:
    left = base / "left.csv"
    right = base / "right.csv"
    config = base / "config.yaml"
    left.write_text(_LEFT_CSV, encoding="utf-8")
    right.write_text(_RIGHT_CSV, encoding="utf-8")
    config.write_text(_CONFIG_YAML, encoding="utf-8")
    return left, right, config


def _write_preview_workbook(base: Path) -> Path:
    from openpyxl import Workbook

    path = base / "preview.xlsx"
    workbook = Workbook()
    daily = workbook.active
    daily.title = "日报"
    daily["B2"] = "销售日报"
    daily.append([])
    daily.append([None, "id", "amount", "note", None, "sku", "qty"])
    for index in range(1, 4):
        daily.append([None, f"K{index}", index * 100, "正常", None, f"S{index}", index * 10])
    invalid = workbook.create_sheet("异常表")
    invalid["F4"] = invalid["G4"] = "id"
    invalid["F5"] = "K1"
    invalid["G5"] = 10
    workbook.save(path)
    return path


def run_gui_self_test() -> None:
    """Exercise preview, compare, multi/baseline/weekly, export, and template through real Tk."""

    import tkinter as tk
    from tkinter import filedialog, messagebox

    from . import gui

    root = tk.Tk()
    root.withdraw()
    original = (
        filedialog.asksaveasfilename,
        filedialog.askdirectory,
        messagebox.showinfo,
        messagebox.showwarning,
        messagebox.showerror,
        webbrowser.open,
    )
    errors: list[str] = []
    opened: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="recon-diff-selftest-") as temp:
            base = Path(temp)
            left, right, config = _write_fixture(base)
            export_dir = base / "out"
            template_path = base / "template.yaml"

            def record_error(*args: Any, **_kwargs: Any) -> str:
                errors.append(": ".join(str(arg) for arg in args))
                return "ok"

            def show_info(*_args: Any, **_kwargs: Any) -> str:
                return "ok"

            def fake_open(url: str, *_args: Any, **_kwargs: Any) -> bool:
                opened.append(url)
                return True

            filedialog.asksaveasfilename = lambda **_kwargs: str(template_path)
            filedialog.askdirectory = lambda **_kwargs: str(export_dir)
            messagebox.showinfo = show_info
            messagebox.showwarning = record_error
            messagebox.showerror = record_error
            webbrowser.open = fake_open

            app = gui.ReconDiffApp(root)
            app.left_var.set(str(left))
            app.right_var.set(str(right))
            app.config_var.set(str(config))
            app.run_compare()
            _wait_for(
                root,
                lambda: app.view is not None and not app._busy,
                "对账",
                errors=errors,
            )

            _expect(
                app.dashboard_cards["diff"][1].cget("text") == "2",
                "差异合计应为 2",
            )
            _expect(app.dashboard_cards["added"][1].cget("text") == "0", "新增应为 0")
            _expect(app.dashboard_cards["removed"][1].cget("text") == "1", "缺失应为 1")
            _expect(app.dashboard_cards["changed"][1].cget("text") == "1", "变更应为 1")
            _expect(
                app.dashboard_cards["delta"][1].cget("text") == "-350.00",
                "总差额应为 -350.00",
            )
            _expect(
                app.dashboard_cards["explained"][1].cget("text") == "85.71%",
                "解释率应为 85.71%",
            )
            _expect(
                "已解释 300.00（85.71%）" in app.health_var.get(),
                "健康概览未显示已解释金额",
            )
            _expect(app.visible_count_var.get() == "显示 2 / 2", "差异清单计数错误")
            explanation_ids = app.explanation_tree.get_children()
            _expect(explanation_ids == ("exp:0", "residual"), "归因结论应有 2 行")
            _expect("过滤口径差异" in app.detail_title_var.get(), "默认详情不是 filter_membership")
            body = app.detail_body.get("1.0", "end-1c")
            _expect("REFUNDED" in body and "removed-1" in body, "归因证据不完整")
            _expect("removed-1" in app.detail_footnote_var.get(), "涉及差异脚注缺失")

            app.explanation_tree.selection_set("residual")
            app._on_explanation_select()
            _expect(app.detail_title_var.get() == "未解释残差", "残差详情标题错误")
            _expect(app.metric_tiles[0][2].cget("text") == "50.00", "残差金额应为 50.00")
            _expect("A4" in app.detail_body.get("1.0", "end-1c"), "残差详情未列出 A4")

            item_ids = app.item_tree.get_children()
            _expect(len(item_ids) == 2, "差异清单应有 2 行")

            def item_id_for(key: str) -> str:
                for iid in item_ids:
                    values = app.item_tree.item(iid, "values")
                    if values[2] == key:
                        return str(iid)
                raise RuntimeError(f"差异清单未找到主键 {key}")

            app.item_tree.selection_set(item_id_for("A3"))
            app._on_item_select()
            _expect(app.detail_title_var.get() == "缺失 · A3", "缺失项详情标题错误")
            _expect("300" in app.detail_body.get("1.0", "end-1c"), "缺失项详情缺少金额")

            app.item_tree.selection_set(item_id_for("A4"))
            app._on_item_select()
            _expect(app.detail_title_var.get() == "变更 · A4", "变更项详情标题错误")
            body = app.detail_body.get("1.0", "end-1c")
            _expect("400" in body and "350" in body, "变更项详情缺少前后值")
            _expect("pay_amount" in app.detail_message_var.get(), "变更说明缺少列名")

            app.kind_filter_var.set("缺失")
            _expect(len(app.item_tree.get_children()) == 1, "类型过滤后应剩 1 行")
            app.search_var.set("A4")
            _expect(len(app.item_tree.get_children()) == 0, "关键字过滤后应为 0 行")
            _expect(app.visible_count_var.get() == "显示 0 / 0", "过滤计数错误")
            app.search_var.set("")
            app.kind_filter_var.set("全部类型")
            _expect(len(app.item_tree.get_children()) == 2, "清空过滤后应恢复 2 行")

            app.item_tree.selection_set(item_id_for("A4"))
            app._on_item_select()
            copied: list[str] = []
            with (
                patch.object(root, "clipboard_clear", copied.clear),
                patch.object(root, "clipboard_append", copied.append),
            ):
                app._copy_detail()
            _expect(len(copied) == 1 and "变更 · A4" in copied[0], "复制详情内容错误")
            _expect("已复制详情" in app.status_var.get(), "复制详情状态未更新")

            app.export_reports()
            for name in ("report.md", "report.html", "diff.xlsx", "diff-result.json"):
                _expect((export_dir / name).is_file(), f"导出缺少 {name}")
            html = (export_dir / "report.html").read_text(encoding="utf-8")
            _expect("filter_membership" in html and "-350.00" in html, "HTML 报告内容不完整")
            _expect(str(app.open_report_button["state"]) == "normal", "导出后打开报告按钮未启用")
            app.open_report()
            _expect(bool(opened) and opened[0].endswith("report.html"), "未调用浏览器打开报告")

            app.config_var.set("")
            app.right_var.set("")
            app.left_var.set(str(_write_preview_workbook(base)))
            app.preview_button.invoke()
            _wait_for(root, lambda: not app._busy, "表格预览", errors=errors)
            _expect(
                [(item.area, item.row_count) for item in app._preview_entries.values()]
                == [("B4:D7", 3), ("F4:G7", 3)],
                "日报预览未识别两个数据块",
            )
            _expect(len(app.preview_data.get_children()) == 3, "日报样本行数错误")
            app.preview_sheet_box.set("异常表")
            app.preview_sheet_box.event_generate("<<ComboboxSelected>>")
            _wait_for(root, lambda: not app._busy, "切换工作表", errors=errors)
            note = app.preview_note_var.get()
            _expect("异常表 · F4:G5" in note and "列名重复" in note, "工作表预览异常定位错误")

            # 数据块识别：标题行 + 前置空列，表头从 B2 开始。
            block_left = base / "block_left.csv"
            block_right = base / "block_right.csv"
            block_left.write_text(_BLOCK_LEFT_CSV, encoding="utf-8")
            block_right.write_text(_BLOCK_RIGHT_CSV, encoding="utf-8")
            app.set_mode("compare")
            app.left_var.set(str(block_left))
            app.right_var.set(str(block_right))
            app.key_var.set("order_id")
            app.value_var.set("amount")
            app.left_block_var.set("auto")
            app.right_block_var.set("auto")
            app.explain_var.set(False)
            _wait_for(
                root,
                lambda: not app._busy and app._preview_timer is None,
                "更换文件后刷新预览",
                errors=errors,
            )
            _expect(
                [(item.area, item.row_count) for item in app._preview_entries.values()]
                == [("B2:C5", 3), ("B2:C4", 2)],
                "更换文件后未刷新数据块",
            )
            app.run_compare()
            _wait_for(root, lambda: not app._busy, "数据块对比", errors=errors)
            _expect(not app._preview_open, "对账后未返回看板")
            _expect(app.dashboard_cards["diff"][1].cget("text") == "2", "数据块对比差异应为 2")
            _expect(
                app.dashboard_cards["delta"][1].cget("text") == "-250.00",
                "数据块对比总差额应为 -250.00",
            )
            _expect(
                app.dashboard_cards["changed"][1].cget("text") == "1",
                "数据块对比变更应为 1",
            )
            _expect(
                app.dashboard_cards["removed"][1].cget("text") == "1",
                "数据块对比缺失应为 1",
            )
            _expect("左表 3 行" in app.result_meta_var.get(), "数据块对比行数不正确")
            _expect("右表 2 行" in app.result_meta_var.get(), "数据块对比行数不正确")

            # 多方对比：按同位置数据块 B2 对齐。
            app.set_mode("multi")
            app.multi_inputs_var.set(f"BI={block_left};DW={block_right}")
            app.multi_key_var.set("order_id")
            app.multi_by_block_var.set(True)
            app.multi_block_key_var.set("B2=order_id")
            app.multi_block_value_var.set("B2=amount")
            app.run_multi()
            _wait_for(root, lambda: not app._busy, "同位置数据块多方对账", errors=errors)
            _expect(app.dashboard_cards["diff"][1].cget("text") == "2", "多方对账问题应为 2")
            _expect(app.dashboard_titles["diff"].cget("text") == "问题合计", "多模式卡片标题错误")
            _expect("对齐 1 个位置" in app.health_var.get(), "多方对账未显示数据块对齐信息")
            _expect(
                app.notebook.tab(app.notebook.select(), "text")  # type: ignore[no-untyped-call]
                == "报告正文",
                "多模式结果未切到报告正文",
            )
            _expect(
                "按同位置数据块" in app.report_text.get("1.0", "end-1c"),
                "多方对账报告正文不完整",
            )
            _expect(
                app.detail_title_var.get() == "同位置数据块多方对账完成", "多方对账详情标题错误"
            )
            multi_out = base / "out-multi"
            export_dir = multi_out
            app.export_reports()
            for name in ("multi-report.md", "multi-report.html", "multi-result.json"):
                _expect((multi_out / name).is_file(), f"多方对账导出缺少 {name}")
            _expect("已导出三件套" in app.status_var.get(), "多方对账导出状态错误")
            opened.clear()
            app.open_report()
            _expect(bool(opened) and opened[0].endswith("multi-report.html"), "未打开多方对账报告")

            snapshot = (base / "out" / "diff-result.json").resolve()

            # 基线对比：用同一份快照验证流程与导出。
            app.set_mode("baseline")
            app.baseline_previous_var.set(str(snapshot))
            app.baseline_current_var.set(str(snapshot))
            app.run_baseline()
            _wait_for(root, lambda: not app._busy, "基线对比", errors=errors)
            _expect(app.dashboard_cards["diff"][1].cget("text") == "2", "基线对比当前差异应为 2")
            _expect(app.dashboard_cards["added"][1].cget("text") == "0", "基线对比新增应为 0")
            _expect(app.detail_title_var.get() == "基线对比完成", "基线对比详情标题错误")
            baseline_out = base / "out-baseline"
            export_dir = baseline_out
            app.export_reports()
            for name in ("baseline-report.md", "baseline-report.html", "baseline-result.json"):
                _expect((baseline_out / name).is_file(), f"基线对比导出缺少 {name}")

            # 周报汇总：两份快照输入。
            app.set_mode("weekly")
            app.weekly_inputs_var.set(f"W1={snapshot};W2={snapshot}")
            app.run_weekly()
            _wait_for(root, lambda: not app._busy, "周报汇总", errors=errors)
            _expect(app.dashboard_cards["diff"][1].cget("text") == "2", "周报最新差异应为 2")
            _expect(app.detail_title_var.get() == "周报汇总完成", "周报详情标题错误")
            _expect("周报：" in app.report_text.get("1.0", "end-1c"), "周报报告正文不完整")
            weekly_out = base / "out-weekly"
            export_dir = weekly_out
            app.export_reports()
            for name in ("weekly-report.md", "weekly-report.html", "weekly-result.json"):
                _expect((weekly_out / name).is_file(), f"周报导出缺少 {name}")

            app.set_mode("compare")
            app.create_template()
            _expect(template_path.is_file(), "未写出配置模板")
            _expect("version: 1" in template_path.read_text(encoding="utf-8"), "配置模板内容错误")
            _expect(not errors, "；".join(errors))
    finally:
        (
            filedialog.asksaveasfilename,
            filedialog.askdirectory,
            messagebox.showinfo,
            messagebox.showwarning,
            messagebox.showerror,
            webbrowser.open,
        ) = original
        with contextlib.suppress(Exception):
            root.destroy()
