"""Desktop visualizer for reconciling two reports and reading the attribution."""

from __future__ import annotations

import contextlib
import ctypes
import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from math import ceil
from pathlib import Path
from threading import Thread
from time import monotonic
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont
from typing import Literal, TypeVar, cast

from recon_diff import __version__
from recon_diff.baseline import BaselineResult
from recon_diff.errors import ReconError
from recon_diff.gui_dashboard import (
    ACCENT_COLOR,
    KIND_COLORS,
    NEGATIVE_COLOR,
    POSITIVE_COLOR,
    RESIDUAL_COLOR,
    SEGMENT_COLORS,
    SEGMENT_ORDER,
    DashboardData,
    build_dashboard,
    delta_color,
    health_text,
)
from recon_diff.gui_model import (
    ALL_KINDS,
    CARD_KEYS,
    KIND_FILTER_LABELS,
    MAX_VISIBLE_ITEMS,
    BaselineRequest,
    CompareRequest,
    DetailContent,
    ExplanationRow,
    GuiController,
    ModeSummary,
    MultiRequest,
    WeeklyRequest,
    baseline_markdown,
    build_explanation_rows,
    explanation_detail,
    filter_items,
    item_detail,
    multi_markdown,
    multi_source_paths,
    preview_tables,
    summarize_baseline,
    summarize_multi,
    summarize_weekly,
    weekly_markdown,
    without_block_specs,
    write_template,
)
from recon_diff.gui_preview import SAMPLE_COLUMNS, SAMPLE_ROWS, BlockPreview
from recon_diff.multi import MultiBlockResult, MultiResult
from recon_diff.report import ReportView
from recon_diff.report.common import ReportItem
from recon_diff.weekly import WeeklyResult

BACKGROUND = "#eef3f6"
SURFACE = "#ffffff"
TEXT = "#12263a"
MUTED = "#52667a"
BORDER = "#c8d8e4"
ACCENT = ACCENT_COLOR
ACCENT_ACTIVE = "#0b544f"
FOCUS = "#1a8f88"
TINT = "#f1f7f6"
BODY_BACKGROUND = "#f7fafb"
INHERIT_LABEL = "沿用配置"
KEY_MODE_VALUES = (INHERIT_LABEL, "exact", "fuzzy")
ENGINE_VALUES = (INHERIT_LABEL, "auto", "memory", "stream")
KIND_LABELS = (
    ALL_KINDS,
    KIND_FILTER_LABELS["added"],
    KIND_FILTER_LABELS["removed"],
    KIND_FILTER_LABELS["changed"],
)
KIND_BY_LABEL = {label: kind for kind, label in KIND_FILTER_LABELS.items()}
MODE_LABELS: dict[str, str] = {
    "compare": "双表对比",
    "multi": "多方对比",
    "baseline": "基线对比",
    "weekly": "周报汇总",
}
MODE_BY_LABEL = {label: mode for mode, label in MODE_LABELS.items()}
MODE_ORDER: tuple[str, ...] = ("compare", "multi", "baseline", "weekly")
MODE_HINTS: dict[str, str] = {
    "compare": "双表对比：按主键对齐两份报表，自动识别表格数据块并给出归因。",
    "multi": "多方对比：2 方及以上报表按主键交叉核对；勾选「按数据块对账」后按相同坐标的数据块对齐。",
    "baseline": "基线对比：比较两份 diff-result.json 快照，输出新增 / 已解决 / 持续差异。",
    "weekly": "周报汇总：汇总至少 2 份 diff-result.json 快照，输出现状、相邻期变化与规则累计。",
}
MODE_RUN_LABELS: dict[str, str] = {
    "compare": "开始对账  F5",
    "multi": "开始多方对账  F5",
    "baseline": "开始基线对比  F5",
    "weekly": "生成周报  F5",
}
MODE_RUNNING_TEXT: dict[str, str] = {
    "preview": "正在识别工作表和数据块…",
    "compare": "正在对账…",
    "multi": "正在多方对账…",
    "baseline": "正在对比基线…",
    "weekly": "正在汇总周报…",
}
MODE_FAIL_LABELS: dict[str, str] = {
    "compare": "对账失败",
    "multi": "多方对账失败",
    "baseline": "基线对比失败",
    "weekly": "周报汇总失败",
}
MODE_READY_TEXT: dict[str, str] = {
    "compare": "就绪 · F5 开始对账，Ctrl+E 导出报告",
    "multi": "就绪 · 选择参与方并设置主键后按 F5 开始多方对账",
    "baseline": "就绪 · 选择两份 diff-result.json 快照后按 F5 开始基线对比",
    "weekly": "就绪 · 输入或扫描至少 2 份快照后按 F5 生成周报",
}
TONE_COLORS: dict[str, str] = {
    "negative": NEGATIVE_COLOR,
    "positive": POSITIVE_COLOR,
    "accent": ACCENT,
    "muted": MUTED,
    "added": KIND_COLORS["added"],
    "removed": KIND_COLORS["removed"],
    "changed": KIND_COLORS["changed"],
}

_Result = TypeVar("_Result")


def _run_work(work: Callable[[], _Result], future: Future[_Result]) -> None:
    try:
        result = work()
    except Exception as exc:
        future.set_exception(exc)
    else:
        future.set_result(result)


def _enable_high_dpi() -> None:
    if sys.platform != "win32":
        return
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]


def _pick_family(root: tk.Tk) -> str:
    families = set(tkfont.families(root))
    if sys.platform == "win32":
        preferred = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
    elif sys.platform == "darwin":
        preferred = ("PingFang SC", "Hiragino Sans GB", "Helvetica Neue")
    else:
        preferred = (
            "Noto Sans CJK SC",
            "Noto Sans SC",
            "WenQuanYi Micro Hei",
            "Source Han Sans SC",
            "DejaVu Sans",
        )
    for family in preferred:
        if family in families:
            return family
    return str(tkfont.nametofont("TkDefaultFont", root).actual("family"))


def gui_runtime_check() -> str:
    """Verify that Tk can create a window and return its Tcl/Tk version."""

    root = tk.Tk()
    root.withdraw()
    try:
        return str(root.tk.call("info", "patchlevel"))
    finally:
        root.destroy()


def _set_window_icon(root: tk.Tk) -> tk.PhotoImage | None:
    """Load the packaged PNG/ICO mark when the asset is available."""

    assets = Path(__file__).resolve().parent / "assets"
    if sys.platform == "win32":
        ico_path = assets / "icon.ico"
        if ico_path.is_file():
            with contextlib.suppress(tk.TclError):
                root.iconbitmap(default=str(ico_path))  # type: ignore[no-untyped-call]
    icon_path = assets / "icon.png"
    if not icon_path.is_file():
        return None
    try:
        image = tk.PhotoImage(file=str(icon_path))
        root.iconphoto(True, image)
        return image
    except tk.TclError:
        return None


class ReconDiffApp:
    """Single-window reconciliation workspace shared by the script and packaged GUI."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        left: str | Path = "",
        right: str | Path = "",
        config: str | Path = "",
    ) -> None:
        self.root = root
        self.controller = GuiController()
        self._launch_directory = Path.cwd()
        self._mode = "compare"
        self._pending_mode = "compare"
        self.view: ReportView | None = None
        self.dashboard_data: DashboardData | None = None
        self.dashboard_cards: dict[str, tuple[tk.Frame, tk.Label]] = {}
        self.dashboard_titles: dict[str, tk.Label] = {}
        self._default_card_titles: dict[str, str] = {}
        self._explanation_rows: tuple[ExplanationRow, ...] = ()
        self._items_by_id: dict[str, ReportItem] = {}
        self._current_detail: DetailContent | None = None
        self.metric_tiles: list[tuple[tk.Frame, tk.Label, tk.Label]] = []
        self._busy = False
        self._poll_id: str | None = None
        self._future: Future[object] | None = None
        self._started_at = 0.0
        self._initial_run_id: str | None = None
        self._preview_open = False
        self._preview_dirty = False
        self._preview_timer: str | None = None
        self._preview_focus = ""
        self._preview_entries: dict[str, BlockPreview] = {}
        self._compare_sheets: dict[str, str] = {}
        self._multi_sheets: dict[str, str] = {}
        self._multi_paths: dict[str, Path] = {}
        self._scale = max(1.0, self.root.winfo_fpixels("1i") / 96)
        self._icon_image = _set_window_icon(root)
        self._family = _pick_family(root)

        self.mode_var = tk.StringVar(root, value=MODE_LABELS["compare"])
        self.left_var = tk.StringVar(root, value=str(left) if left else "")
        self.right_var = tk.StringVar(root, value=str(right) if right else "")
        self.config_var = tk.StringVar(root, value=str(config) if config else "")
        self._source_files = {
            str(variable): Path(variable.get().strip()) if variable.get().strip() else None
            for variable in (self.left_var, self.right_var, self.config_var)
        }
        self.key_var = tk.StringVar(root)
        self.value_var = tk.StringVar(root)
        self.abs_var = tk.StringVar(root)
        self.rel_var = tk.StringVar(root)
        self.key_mode_var = tk.StringVar(root, value=INHERIT_LABEL)
        self.engine_var = tk.StringVar(root, value=INHERIT_LABEL)
        self.left_table_var = tk.StringVar(root)
        self.right_table_var = tk.StringVar(root)
        self.left_block_var = tk.StringVar(root)
        self.right_block_var = tk.StringVar(root)
        self.multi_inputs_var = tk.StringVar(root)
        self.multi_key_var = tk.StringVar(root)
        self.multi_value_var = tk.StringVar(root)
        self.multi_blocks_var = tk.StringVar(root)
        self.multi_block_key_var = tk.StringVar(root)
        self.multi_block_value_var = tk.StringVar(root)
        self.multi_abs_var = tk.StringVar(root)
        self.multi_rel_var = tk.StringVar(root)
        self.multi_by_block_var = tk.BooleanVar(root, value=False)
        self.baseline_previous_var = tk.StringVar(root)
        self.baseline_current_var = tk.StringVar(root)
        self.weekly_inputs_var = tk.StringVar(root)
        self.weekly_dir_var = tk.StringVar(root)
        self.mode_hint_var = tk.StringVar(root, value=MODE_HINTS["compare"])
        self.source_hint_var = tk.StringVar(root)
        self.preview_count_var = tk.StringVar(root)
        self.preview_title_var = tk.StringVar(root)
        self.preview_note_var = tk.StringVar(root)
        self.preview_columns_var = tk.StringVar(root)
        self.trim_var = tk.BooleanVar(root, value=False)
        self.case_var = tk.BooleanVar(root, value=False)
        self.width_var = tk.BooleanVar(root, value=False)
        self.explain_var = tk.BooleanVar(root, value=True)
        self.search_var = tk.StringVar(root)
        self.kind_filter_var = tk.StringVar(root, value=ALL_KINDS)
        self.visible_count_var = tk.StringVar(root, value="显示 0 / 0")
        self.health_var = tk.StringVar(root, value="尚未对账 · 选择左右报表后点击「开始对账」")
        self.result_meta_var = tk.StringVar(root, value="")
        self.status_var = tk.StringVar(root, value="就绪 · F5 开始对账，Ctrl+E 导出报告")
        self.detail_title_var = tk.StringVar(root, value="选择左侧条目查看详情")
        self.detail_subtitle_var = tk.StringVar(root, value="")
        self.detail_message_var = tk.StringVar(root, value="")
        self.detail_footnote_var = tk.StringVar(root, value="")
        self.detail_body_title_var = tk.StringVar(root, value="")

        self._build()
        self._apply_mode()
        for variable in (
            self.left_var,
            self.right_var,
            self.config_var,
            self.left_table_var,
            self.right_table_var,
            self.left_block_var,
            self.right_block_var,
            self.multi_inputs_var,
            self.multi_blocks_var,
            self.multi_by_block_var,
        ):
            variable.trace_add("write", self._on_source_change)
        self.search_var.trace_add("write", self._on_item_filter_changed)
        self.kind_filter_var.trace_add("write", self._on_item_filter_changed)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Destroy>", self._on_destroy, add="+")
        if self.left_var.get().strip() and self.right_var.get().strip():
            initial = self.run_compare if self.config_var.get().strip() else self.toggle_preview
            self._initial_run_id = self.root.after(150, initial)

    def _px(self, value: int) -> int:
        return round(value * self._scale)

    def _build(self) -> None:
        self.root.title(f"recon-diff {__version__} — 报表对账与差异归因")
        width = min(self._px(1280), self.root.winfo_screenwidth() - self._px(54))
        height = min(self._px(860), self.root.winfo_screenheight() - self._px(86))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(width, self._px(980)), min(height, self._px(680)))
        self.root.configure(background=BACKGROUND)
        self._configure_styles()

        outer = ttk.Frame(self.root, padding=self._px(12))
        outer.pack(fill=tk.BOTH, expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)

        self._build_header(outer)
        self._build_inputs(outer)
        self._build_dashboard(outer)
        self._build_results(outer)
        self._build_preview(outer)
        self._build_footer(outer)
        self.root.bind("<F5>", lambda _event: self.run_current())
        self.root.bind("<Control-Return>", lambda _event: self.run_current())
        self.root.bind("<Control-e>", lambda _event: self.export_reports())

    def _build_header(self, outer: ttk.Frame) -> None:
        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="ew", pady=(0, self._px(8)))
        header.columnconfigure(1, weight=1)
        if self._icon_image is not None:
            factor = max(1, ceil(self._icon_image.width() / self._px(40)))
            self._header_icon = self._icon_image.subsample(factor)
            ttk.Label(header, image=self._header_icon).grid(row=0, column=0, padx=(0, self._px(10)))
        ttk.Label(header, text="recon-diff · 报表对账与差异归因", style="Title.TLabel").grid(
            row=0, column=1, sticky="w"
        )
        ttk.Label(
            header, text=f"v{__version__}  ·  本地离线 · 数据不出本机", style="Muted.TLabel"
        ).grid(row=0, column=2, sticky="e")

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        family = self._family
        style.configure(".", font=(family, 10), foreground=TEXT, background=BACKGROUND)
        style.configure("TLabel", padding=0)
        style.configure("Title.TLabel", font=(family, 17, "bold"))
        style.configure("Muted.TLabel", font=(family, 9), foreground=MUTED)
        style.configure("Panel.TFrame", background=SURFACE)
        style.configure("Panel.TLabel", background=SURFACE)
        style.configure(
            "Muted.Panel.TLabel", background=SURFACE, foreground=MUTED, font=(family, 9)
        )
        style.configure("Heading.Panel.TLabel", background=SURFACE, font=(family, 10, "bold"))
        style.configure("DetailTitle.Panel.TLabel", background=SURFACE, font=(family, 13, "bold"))
        style.configure("TButton", padding=(self._px(9), self._px(4)), bordercolor=BORDER)
        style.map("TButton", bordercolor=[("focus", FOCUS)])
        style.configure(
            "Accent.TButton", foreground=SURFACE, background=ACCENT, font=(family, 10, "bold")
        )
        style.map(
            "Accent.TButton",
            background=[("disabled", "#d5e4e2"), ("active", ACCENT_ACTIVE)],
            foreground=[("disabled", MUTED)],
        )
        style.configure("TCheckbutton", background=SURFACE, foreground=TEXT)
        style.map("TCheckbutton", background=[("active", SURFACE)])
        style.configure("TEntry", fieldbackground=SURFACE, bordercolor=BORDER)
        style.map("TEntry", bordercolor=[("focus", FOCUS)])
        style.configure(
            "TCombobox", fieldbackground=SURFACE, background=SURFACE, bordercolor=BORDER
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", SURFACE)],
            selectbackground=[("readonly", SURFACE)],
            selectforeground=[("readonly", TEXT)],
            bordercolor=[("focus", FOCUS)],
        )
        style.configure(
            "Treeview",
            background=SURFACE,
            fieldbackground=SURFACE,
            bordercolor=BORDER,
            rowheight=max(
                self._px(26),
                tkfont.Font(root=self.root, family=family, size=10).metrics("linespace")
                + self._px(5),
            ),
        )
        style.configure(
            "Treeview.Heading", font=(family, 9, "bold"), background="#e3eef0", foreground=TEXT
        )
        style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", SURFACE)])
        style.configure("TPanedwindow", background=BACKGROUND, sashwidth=self._px(8))
        style.configure("TNotebook", background=BACKGROUND, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            padding=(self._px(14), self._px(5)),
            background="#e3edf1",
            foreground=MUTED,
            font=(family, 10),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", SURFACE)],
            foreground=[("selected", ACCENT)],
        )
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#d9e6e5")
        for orient, sticky in (("Vertical", "ns"), ("Horizontal", "ew")):
            style_name = f"{orient}.TScrollbar"
            style.layout(
                style_name,
                [
                    (
                        f"{orient}.Scrollbar.trough",
                        {
                            "sticky": sticky,
                            "children": [(f"{orient}.Scrollbar.thumb", {"sticky": "nswe"})],
                        },
                    )
                ],
            )
            style.configure(
                style_name,
                arrowsize=self._px(10),
                gripcount=0,
                bordercolor=SURFACE,
                background=BORDER,
                troughcolor=SURFACE,
                lightcolor=BORDER,
                darkcolor=BORDER,
            )

    def _build_inputs(self, outer: ttk.Frame) -> None:
        inputs = ttk.Frame(outer, padding=self._px(10), style="Panel.TFrame")
        inputs.grid(row=1, column=0, sticky="ew", pady=(0, self._px(8)))
        inputs.columnconfigure(0, weight=1)

        mode_row = ttk.Frame(inputs, style="Panel.TFrame")
        mode_row.grid(row=0, column=0, sticky="ew", pady=(0, self._px(7)))
        ttk.Label(mode_row, text="对账模式", style="Heading.Panel.TLabel").pack(side=tk.LEFT)
        mode_box = ttk.Combobox(
            mode_row,
            textvariable=self.mode_var,
            values=tuple(MODE_LABELS[mode] for mode in MODE_ORDER),
            width=12,
            state="readonly",
        )
        mode_box.pack(side=tk.LEFT, padx=(self._px(6), self._px(10)))
        mode_box.bind("<<ComboboxSelected>>", self._on_mode_change)
        ttk.Label(mode_row, textvariable=self.mode_hint_var, style="Muted.Panel.TLabel").pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

        # --- compare frame (kept as the first/default mode) -------------------
        self.compare_frame = ttk.Frame(inputs, style="Panel.TFrame")
        self.compare_frame.grid(row=1, column=0, sticky="ew")
        self.compare_frame.columnconfigure(0, weight=1)
        compare = self.compare_frame

        row_files = ttk.Frame(compare, style="Panel.TFrame")
        row_files.grid(row=0, column=0, sticky="ew")
        row_files.columnconfigure(1, weight=1)
        row_files.columnconfigure(5, weight=1)
        ttk.Label(row_files, text="左表报表", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        self.left_entry = ttk.Entry(row_files, textvariable=self.left_var, width=1)
        self.left_entry.grid(row=0, column=1, sticky="ew")
        ttk.Button(row_files, text="选择…", command=self._choose_left).grid(
            row=0, column=2, padx=(self._px(6), self._px(14))
        )
        ttk.Label(row_files, text="右表报表", style="Heading.Panel.TLabel").grid(
            row=0, column=4, sticky="w", padx=(0, self._px(6))
        )
        self.right_entry = ttk.Entry(row_files, textvariable=self.right_var, width=1)
        self.right_entry.grid(row=0, column=5, sticky="ew")
        ttk.Button(row_files, text="选择…", command=self._choose_right).grid(
            row=0, column=6, padx=(self._px(6), 0)
        )

        row_config = ttk.Frame(compare, style="Panel.TFrame")
        row_config.grid(row=1, column=0, sticky="ew", pady=(self._px(7), 0))
        row_config.columnconfigure(1, weight=1)
        row_config.columnconfigure(6, weight=1)
        row_config.columnconfigure(8, weight=1)
        ttk.Label(row_config, text="对账配置", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        self.config_entry = ttk.Entry(row_config, textvariable=self.config_var, width=1)
        self.config_entry.grid(row=0, column=1, sticky="ew")
        ttk.Button(row_config, text="选择…", command=self._choose_config).grid(
            row=0, column=2, padx=(self._px(6), self._px(4))
        )
        ttk.Button(row_config, text="生成模板…", command=self.create_template).grid(
            row=0, column=3, padx=(0, self._px(14))
        )
        ttk.Label(row_config, text="主键列", style="Heading.Panel.TLabel").grid(
            row=0, column=5, sticky="w", padx=(0, self._px(6))
        )
        self.key_entry = ttk.Entry(row_config, textvariable=self.key_var, width=1)
        self.key_entry.grid(row=0, column=6, sticky="ew")
        ttk.Label(row_config, text="值列", style="Heading.Panel.TLabel").grid(
            row=0, column=7, sticky="w", padx=(self._px(12), self._px(6))
        )
        self.value_entry = ttk.Entry(row_config, textvariable=self.value_var, width=1)
        self.value_entry.grid(row=0, column=8, sticky="ew")

        row_blocks = ttk.Frame(compare, style="Panel.TFrame")
        row_blocks.grid(row=2, column=0, sticky="ew", pady=(self._px(7), 0))
        ttk.Label(row_blocks, text="左表数据块", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        ttk.Entry(row_blocks, textvariable=self.left_block_var, width=14).grid(
            row=0, column=1, sticky="w"
        )
        ttk.Label(row_blocks, text="右表数据块", style="Heading.Panel.TLabel").grid(
            row=0, column=2, sticky="w", padx=(self._px(14), self._px(6))
        )
        ttk.Entry(row_blocks, textvariable=self.right_block_var, width=14).grid(
            row=0, column=3, sticky="w"
        )
        ttk.Label(
            row_blocks,
            text="留空 = 自动识别 / 沿用配置；可填 auto / none / 序号 / A1 坐标（如 C3）",
            style="Muted.Panel.TLabel",
        ).grid(row=0, column=4, sticky="w", padx=(self._px(10), 0))

        row_options = ttk.Frame(compare, style="Panel.TFrame")
        row_options.grid(row=3, column=0, sticky="ew", pady=(self._px(8), 0))
        ttk.Label(row_options, text="绝对容差", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(row_options, textvariable=self.abs_var, width=7).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(10))
        )
        ttk.Label(row_options, text="相对容差", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(row_options, textvariable=self.rel_var, width=7).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(10))
        )
        ttk.Label(row_options, text="主键模式", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Combobox(
            row_options,
            textvariable=self.key_mode_var,
            values=KEY_MODE_VALUES,
            width=8,
            state="readonly",
        ).pack(side=tk.LEFT, padx=(self._px(4), self._px(10)))
        ttk.Label(row_options, text="引擎", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Combobox(
            row_options,
            textvariable=self.engine_var,
            values=ENGINE_VALUES,
            width=8,
            state="readonly",
        ).pack(side=tk.LEFT, padx=(self._px(4), self._px(10)))
        ttk.Checkbutton(row_options, text="执行归因", variable=self.explain_var).pack(
            side=tk.LEFT, padx=(self._px(4), 0)
        )

        row_tables = ttk.Frame(compare, style="Panel.TFrame")
        row_tables.grid(row=4, column=0, sticky="ew", pady=(self._px(7), 0))
        ttk.Label(row_tables, text="追加归一化", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        for text, variable in (
            ("去空白", self.trim_var),
            ("忽略大小写", self.case_var),
            ("全角转半角", self.width_var),
        ):
            ttk.Checkbutton(row_tables, text=text, variable=variable).pack(
                side=tk.LEFT, padx=(self._px(4), 0)
            )
        ttk.Label(row_tables, text="   ", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Label(row_tables, text="DuckDB 表名", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Label(row_tables, text="左", style="Muted.Panel.TLabel").pack(
            side=tk.LEFT, padx=(self._px(6), self._px(3))
        )
        ttk.Entry(row_tables, textvariable=self.left_table_var, width=12).pack(side=tk.LEFT)
        ttk.Label(row_tables, text="右", style="Muted.Panel.TLabel").pack(
            side=tk.LEFT, padx=(self._px(8), self._px(3))
        )
        ttk.Entry(row_tables, textvariable=self.right_table_var, width=12).pack(side=tk.LEFT)
        ttk.Label(
            row_tables,
            text="仅 .duckdb / .ddb 文件需要；容差、主键模式、引擎留空时沿用配置或默认值",
            style="Muted.Panel.TLabel",
        ).pack(side=tk.LEFT, padx=(self._px(10), 0))

        # --- multi frame ------------------------------------------------------
        self.multi_frame = ttk.Frame(inputs, style="Panel.TFrame")
        self.multi_frame.grid(row=1, column=0, sticky="ew")
        self.multi_frame.columnconfigure(1, weight=1)
        self.multi_frame.columnconfigure(5, weight=1)
        multi = self.multi_frame
        ttk.Label(multi, text="参与方输入", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        self.multi_inputs_entry = ttk.Entry(multi, textvariable=self.multi_inputs_var, width=1)
        self.multi_inputs_entry.grid(row=0, column=1, columnspan=4, sticky="ew")
        ttk.Button(multi, text="添加文件…", command=self._choose_multi_input).grid(
            row=0, column=5, sticky="w", padx=(self._px(6), 0)
        )
        ttk.Label(
            multi,
            text="NAME=路径，多个用 ; 分隔；省略 NAME 时取文件名",
            style="Muted.Panel.TLabel",
        ).grid(row=0, column=6, sticky="w", padx=(self._px(10), 0))

        multi_row1 = ttk.Frame(multi, style="Panel.TFrame")
        multi_row1.grid(row=1, column=0, columnspan=7, sticky="ew", pady=(self._px(7), 0))
        multi_row1.columnconfigure(1, weight=1)
        multi_row1.columnconfigure(4, weight=1)
        ttk.Label(multi_row1, text="主键列", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        ttk.Entry(multi_row1, textvariable=self.multi_key_var, width=1).grid(
            row=0, column=1, sticky="ew"
        )
        ttk.Label(multi_row1, text="值列", style="Heading.Panel.TLabel").grid(
            row=0, column=3, sticky="w", padx=(self._px(14), self._px(6))
        )
        ttk.Entry(multi_row1, textvariable=self.multi_value_var, width=1).grid(
            row=0, column=4, sticky="ew"
        )
        ttk.Checkbutton(
            multi_row1,
            text="按数据块对账（--by-block）",
            variable=self.multi_by_block_var,
        ).grid(row=0, column=5, sticky="w", padx=(self._px(14), 0))

        multi_row2 = ttk.Frame(multi, style="Panel.TFrame")
        multi_row2.grid(row=2, column=0, columnspan=7, sticky="ew", pady=(self._px(7), 0))
        ttk.Label(multi_row2, text="数据块", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(multi_row2, textvariable=self.multi_blocks_var, width=30).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(14))
        )
        ttk.Label(multi_row2, text="绝对容差", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(multi_row2, textvariable=self.multi_abs_var, width=7).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(10))
        )
        ttk.Label(multi_row2, text="相对容差", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(multi_row2, textvariable=self.multi_rel_var, width=7).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(10))
        )
        ttk.Label(
            multi_row2,
            text="数据块格式 NAME=auto / NAME=2 / NAME=F4，多个用 ; 分隔；不能与「按数据块对账」同用",
            style="Muted.Panel.TLabel",
        ).pack(side=tk.LEFT)

        multi_row3 = ttk.Frame(multi, style="Panel.TFrame")
        multi_row3.grid(row=3, column=0, columnspan=7, sticky="ew", pady=(self._px(7), 0))
        ttk.Label(multi_row3, text="数据块主键", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(multi_row3, textvariable=self.multi_block_key_var, width=26).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(14))
        )
        ttk.Label(multi_row3, text="数据块值列", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(multi_row3, textvariable=self.multi_block_value_var, width=26).pack(
            side=tk.LEFT, padx=(self._px(4), self._px(14))
        )
        ttk.Label(
            multi_row3,
            text="仅按数据块对账时填写：F4=sku、F4=qty，多个用 ; 分隔",
            style="Muted.Panel.TLabel",
        ).pack(side=tk.LEFT)

        # --- baseline frame ---------------------------------------------------
        self.baseline_frame = ttk.Frame(inputs, style="Panel.TFrame")
        self.baseline_frame.grid(row=1, column=0, sticky="ew")
        self.baseline_frame.columnconfigure(1, weight=1)
        self.baseline_frame.columnconfigure(4, weight=1)
        baseline = self.baseline_frame
        ttk.Label(baseline, text="旧快照", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        self.baseline_previous_entry = ttk.Entry(
            baseline, textvariable=self.baseline_previous_var, width=1
        )
        self.baseline_previous_entry.grid(row=0, column=1, sticky="ew")
        ttk.Button(baseline, text="选择…", command=self._choose_baseline_previous).grid(
            row=0, column=2, padx=(self._px(6), self._px(14))
        )
        ttk.Label(baseline, text="新快照", style="Heading.Panel.TLabel").grid(
            row=0, column=3, sticky="w", padx=(0, self._px(6))
        )
        self.baseline_current_entry = ttk.Entry(
            baseline, textvariable=self.baseline_current_var, width=1
        )
        self.baseline_current_entry.grid(row=0, column=4, sticky="ew")
        ttk.Button(baseline, text="选择…", command=self._choose_baseline_current).grid(
            row=0, column=5, padx=(self._px(6), 0)
        )
        ttk.Label(
            baseline,
            text="选择两份 diff-result.json 快照（compare 命令或双表模式导出产物）",
            style="Muted.Panel.TLabel",
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(self._px(7), 0))

        # --- weekly frame -----------------------------------------------------
        self.weekly_frame = ttk.Frame(inputs, style="Panel.TFrame")
        self.weekly_frame.grid(row=1, column=0, sticky="ew")
        self.weekly_frame.columnconfigure(1, weight=1)
        self.weekly_frame.columnconfigure(4, weight=1)
        weekly = self.weekly_frame
        ttk.Label(weekly, text="快照输入", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._px(6))
        )
        self.weekly_inputs_entry = ttk.Entry(weekly, textvariable=self.weekly_inputs_var, width=1)
        self.weekly_inputs_entry.grid(row=0, column=1, sticky="ew")
        ttk.Button(weekly, text="选择快照…", command=self._add_weekly_snapshot).grid(
            row=0, column=2, padx=(self._px(6), self._px(14))
        )
        ttk.Label(weekly, text="快照目录", style="Heading.Panel.TLabel").grid(
            row=0, column=3, sticky="w", padx=(0, self._px(6))
        )
        self.weekly_dir_entry = ttk.Entry(weekly, textvariable=self.weekly_dir_var, width=1)
        self.weekly_dir_entry.grid(row=0, column=4, sticky="ew")
        ttk.Button(weekly, text="选择目录…", command=self._choose_weekly_dir).grid(
            row=0, column=5, padx=(self._px(6), 0)
        )
        ttk.Label(
            weekly,
            text="输入格式 LABEL=路径（多个用 ; 分隔），目录会递归扫描 diff-result.json；至少需要 2 份快照",
            style="Muted.Panel.TLabel",
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(self._px(7), 0))

        # --- shared action row ------------------------------------------------
        action_row = ttk.Frame(inputs, style="Panel.TFrame")
        action_row.grid(row=2, column=0, sticky="ew", pady=(self._px(8), 0))
        action_row.columnconfigure(0, weight=1)
        ttk.Label(
            action_row,
            textvariable=self.source_hint_var,
            width=1,
            style="Muted.Panel.TLabel",
        ).grid(row=0, column=0, sticky="ew")
        self.preview_button = ttk.Button(action_row, text="表格预览", command=self.toggle_preview)
        self.preview_button.grid(row=0, column=1, padx=self._px(8))
        self.run_button = ttk.Button(
            action_row, text="开始对账  F5", command=self.run_current, style="Accent.TButton"
        )
        self.run_button.grid(row=0, column=2, sticky="e")

        self._mode_frames: dict[str, ttk.Frame] = {
            "compare": self.compare_frame,
            "multi": self.multi_frame,
            "baseline": self.baseline_frame,
            "weekly": self.weekly_frame,
        }

    def _build_dashboard(self, outer: ttk.Frame) -> None:
        dashboard = ttk.Frame(outer, padding=(self._px(12), self._px(8)), style="Panel.TFrame")
        self.dashboard_frame = dashboard
        dashboard.grid(row=2, column=0, sticky="ew", pady=(0, self._px(8)))
        dashboard.columnconfigure(0, weight=1)

        title_row = ttk.Frame(dashboard, style="Panel.TFrame")
        title_row.grid(row=0, column=0, sticky="ew")
        title_row.columnconfigure(0, weight=1)
        ttk.Label(title_row, text="对账概览", style="Heading.Panel.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(title_row, textvariable=self.result_meta_var, style="Muted.Panel.TLabel").grid(
            row=0, column=1, sticky="e"
        )

        cards = ttk.Frame(dashboard, style="Panel.TFrame")
        cards.grid(row=1, column=0, sticky="ew", pady=(self._px(6), self._px(5)))
        specs = (
            ("diff", "差异合计", NEGATIVE_COLOR),
            ("added", "新增（右表多出）", KIND_COLORS["added"]),
            ("removed", "缺失（左表多出）", KIND_COLORS["removed"]),
            ("changed", "变更（值不同）", KIND_COLORS["changed"]),
            ("delta", "总差额（右−左）", NEGATIVE_COLOR),
            ("explained", "解释率", ACCENT),
        )
        self._default_card_titles = {key: title for key, title, _ in specs}
        for index, (key, title, color) in enumerate(specs):
            cards.columnconfigure(index, weight=1, uniform="card")
            card = tk.Frame(
                cards,
                background=SURFACE,
                highlightbackground=BORDER,
                highlightthickness=1,
                bd=0,
            )
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else self._px(6), 0))
            bar = tk.Frame(card, background=color, width=self._px(3))
            bar.pack(side=tk.LEFT, fill=tk.Y)
            body = tk.Frame(card, background=SURFACE)
            body.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(self._px(8), self._px(6)))
            title_label = tk.Label(
                body, text=title, background=SURFACE, foreground=MUTED, font=(self._family, 9)
            )
            title_label.pack(anchor="w", pady=(self._px(3), 0))
            self.dashboard_titles[key] = title_label
            value = tk.Label(
                body,
                text="—",
                background=SURFACE,
                foreground=color,
                font=(self._family, 15, "bold"),
            )
            value.pack(anchor="w", pady=(0, self._px(3)))
            self.dashboard_cards[key] = (bar, value)

        self.dashboard_canvas = tk.Canvas(
            dashboard, height=self._px(6), width=1, highlightthickness=0, background="#e4edf7"
        )
        self.dashboard_canvas.grid(row=2, column=0, sticky="ew")
        self.dashboard_canvas.bind(
            "<Configure>", lambda _event: self._draw_dashboard(self.dashboard_data)
        )
        self.health_label = ttk.Label(
            dashboard, textvariable=self.health_var, style="Muted.Panel.TLabel"
        )
        self.health_label.grid(row=3, column=0, sticky="ew", pady=(self._px(5), 0))

    def _build_preview(self, outer: ttk.Frame) -> None:
        panel = self.preview_frame = ttk.Frame(outer)
        panel.columnconfigure(0, weight=4, uniform="preview")
        panel.columnconfigure(1, weight=6, uniform="preview")
        panel.rowconfigure(0, weight=1)
        regions = ttk.Frame(panel, style="Panel.TFrame", padding=self._px(10))
        regions.grid(row=0, column=0, sticky="nsew", padx=(0, self._px(8)))
        regions.columnconfigure(0, weight=1)
        regions.rowconfigure(1, weight=1)
        header = ttk.Frame(regions, style="Panel.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, self._px(8)))
        ttk.Label(header, text="数据块", style="DetailTitle.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Button(header, text="刷新", command=self.refresh_preview).pack(side=tk.RIGHT)
        ttk.Label(header, textvariable=self.preview_count_var, style="Muted.Panel.TLabel").pack(
            side=tk.LEFT, padx=self._px(10)
        )
        self.preview_tree = self._tree(
            regions,
            1,
            "browse",
            [
                ("name", "来源", 64, "w"),
                ("sheet", "工作表", 72, "w"),
                ("area", "范围", 94, "w"),
                ("rows", "数据行", 62, "e"),
                ("status", "状态", 56, "center"),
            ],
            height=6,
        )
        self.preview_tree.tag_configure("error", foreground=NEGATIVE_COLOR, background="#fff1ee")
        self.preview_tree.tag_configure("selected", foreground=ACCENT, background=TINT)
        self.preview_tree.bind("<<TreeviewSelect>>", self._show_preview_block)
        ttk.Label(
            regions,
            text="单击只预览。「当前」为对账所用的数据块。",
            style="Muted.Panel.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(self._px(6), 0))

        detail = ttk.Frame(panel, style="Panel.TFrame", padding=self._px(10))
        detail.grid(row=0, column=1, sticky="nsew")
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(3, weight=1)
        toolbar = ttk.Frame(detail, style="Panel.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(0, weight=1)
        ttk.Label(
            toolbar, textvariable=self.preview_title_var, style="DetailTitle.Panel.TLabel", width=1
        ).grid(row=0, column=0, sticky="ew")
        ttk.Label(toolbar, text="工作表", style="Muted.Panel.TLabel").grid(
            row=0, column=1, padx=self._px(6)
        )
        self.preview_sheet_box = ttk.Combobox(toolbar, state="disabled", width=16)
        self.preview_sheet_box.grid(row=0, column=2)
        self.preview_sheet_box.bind("<<ComboboxSelected>>", self._change_preview_sheet)
        self.preview_note = ttk.Label(
            detail, textvariable=self.preview_note_var, style="Panel.TLabel", width=1
        )
        self.preview_note.grid(row=1, column=0, sticky="ew", pady=self._px(7))
        self.preview_note.bind(
            "<Configure>",
            lambda event: self.preview_note.configure(wraplength=max(200, event.width)),
        )
        columns = ttk.Frame(detail, style="Panel.TFrame")
        columns.grid(row=2, column=0, sticky="ew", pady=(0, self._px(7)))
        ttk.Label(columns, text="列名", style="Muted.Panel.TLabel").pack(side=tk.LEFT)
        ttk.Entry(columns, textvariable=self.preview_columns_var, state="readonly").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(self._px(6), 0)
        )
        self.preview_data = self._tree(detail, 3, "browse", (), height=SAMPLE_ROWS)

    def _build_results(self, outer: ttk.Frame) -> None:
        self.panes = ttk.Panedwindow(outer, orient=tk.HORIZONTAL)
        self.panes.grid(row=3, column=0, sticky="nsew")

        left_panel = ttk.Frame(self.panes, padding=self._px(6), style="Panel.TFrame")
        left_panel.columnconfigure(0, weight=1)
        left_panel.rowconfigure(0, weight=1)
        self.notebook = ttk.Notebook(left_panel)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self._build_explanation_tab()
        self._build_items_tab()
        self._build_report_tab()
        self.panes.add(left_panel, weight=5)

        right_panel = ttk.Frame(self.panes, padding=self._px(10), style="Panel.TFrame")
        right_panel.columnconfigure(0, weight=1)
        right_panel.rowconfigure(5, weight=1)
        title_row = ttk.Frame(right_panel, style="Panel.TFrame")
        title_row.grid(row=0, column=0, sticky="ew")
        title_row.columnconfigure(0, weight=1)
        self.detail_title_label = ttk.Label(
            title_row,
            textvariable=self.detail_title_var,
            style="DetailTitle.Panel.TLabel",
            width=1,
            justify=tk.LEFT,
        )
        self.detail_title_label.grid(row=0, column=0, sticky="ew")
        self.detail_title_label.bind(
            "<Configure>",
            lambda event: self.detail_title_label.configure(wraplength=max(200, event.width)),
        )
        ttk.Button(title_row, text="复制详情", command=self._copy_detail).grid(
            row=0, column=1, padx=(self._px(8), 0)
        )
        ttk.Label(
            right_panel,
            textvariable=self.detail_subtitle_var,
            style="Muted.Panel.TLabel",
            width=1,
        ).grid(row=1, column=0, sticky="ew", pady=(self._px(2), 0))

        chips = tk.Frame(right_panel, background=SURFACE)
        chips.grid(row=2, column=0, sticky="ew", pady=(self._px(8), self._px(6)))
        for index in range(5):
            chips.columnconfigure(index, weight=1, uniform="metric")
            tile = tk.Frame(chips, background=TINT)
            tile.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else self._px(6), 0))
            name_label = tk.Label(
                tile,
                text="",
                background=TINT,
                foreground=MUTED,
                font=(self._family, 8),
                anchor="w",
            )
            name_label.pack(anchor="w", padx=self._px(8), pady=(self._px(4), 0))
            value_label = tk.Label(
                tile,
                text="",
                background=TINT,
                foreground=TEXT,
                font=(self._family, 12, "bold"),
                anchor="w",
            )
            value_label.pack(anchor="w", padx=self._px(8), pady=(0, self._px(5)))
            self.metric_tiles.append((tile, name_label, value_label))

        self.detail_message_label = ttk.Label(
            right_panel,
            textvariable=self.detail_message_var,
            style="Panel.TLabel",
            width=1,
            justify=tk.LEFT,
        )
        self.detail_message_label.grid(row=3, column=0, sticky="ew")
        self.detail_message_label.bind(
            "<Configure>",
            lambda event: self.detail_message_label.configure(wraplength=max(200, event.width)),
        )
        self.detail_footnote_label = ttk.Label(
            right_panel,
            textvariable=self.detail_footnote_var,
            style="Muted.Panel.TLabel",
            width=1,
            justify=tk.LEFT,
        )
        self.detail_footnote_label.grid(row=4, column=0, sticky="ew", pady=(self._px(4), 0))
        self.detail_footnote_label.bind(
            "<Configure>",
            lambda event: self.detail_footnote_label.configure(wraplength=max(200, event.width)),
        )

        body_frame = ttk.Frame(right_panel, style="Panel.TFrame")
        body_frame.grid(row=5, column=0, sticky="nsew", pady=(self._px(8), 0))
        body_frame.columnconfigure(0, weight=1)
        body_frame.rowconfigure(1, weight=1)
        ttk.Label(
            body_frame, textvariable=self.detail_body_title_var, style="Heading.Panel.TLabel"
        ).grid(row=0, column=0, sticky="w", pady=(0, self._px(3)))
        self.detail_body = self._text_panel(body_frame, 1, BODY_BACKGROUND, height=6, sticky="nsew")
        self.panes.add(right_panel, weight=7)
        self.panes.bind("<Map>", self._set_initial_split)
        self._clear_detail()

    def _build_explanation_tab(self) -> None:
        exp_tab = ttk.Frame(self.notebook, padding=self._px(4), style="Panel.TFrame")
        exp_tab.columnconfigure(0, weight=1)
        exp_tab.rowconfigure(0, weight=1)
        self.explanation_tree = self._tree(
            exp_tab,
            0,
            "browse",
            (
                ("title", "归因结论", 202, "w"),
                ("rule", "规则", 140, "w"),
                ("amount", "解释金额", 80, "e"),
                ("ratio", "解释率", 68, "e"),
                ("items", "覆盖", 46, "e"),
            ),
            height=5,
        )
        self.explanation_tree.bind("<<TreeviewSelect>>", self._on_explanation_select)
        self.explanation_tree.tag_configure("explanation", foreground=ACCENT)
        self.explanation_tree.tag_configure("residual", foreground=RESIDUAL_COLOR)
        ttk.Label(
            exp_tab,
            text="按解释金额降序；「未解释残差」为未被任何规则认领的差异部分。",
            style="Muted.Panel.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(self._px(4), 0))
        self._explanation_tab = exp_tab
        self.notebook.add(exp_tab, text="归因结论")

    def _build_items_tab(self) -> None:
        items_tab = ttk.Frame(self.notebook, padding=self._px(4), style="Panel.TFrame")
        items_tab.columnconfigure(0, weight=1)
        items_tab.rowconfigure(1, weight=1)
        filters = ttk.Frame(items_tab, style="Panel.TFrame")
        filters.grid(row=0, column=0, sticky="ew", pady=(0, self._px(5)))
        filters.columnconfigure(1, weight=1)
        ttk.Label(filters, text="搜索", style="Muted.Panel.TLabel").grid(
            row=0, column=0, padx=(0, self._px(4))
        )
        self.search_entry = ttk.Entry(filters, textvariable=self.search_var, width=8)
        self.search_entry.grid(row=0, column=1, sticky="ew")
        ttk.Combobox(
            filters,
            textvariable=self.kind_filter_var,
            values=KIND_LABELS,
            width=8,
            state="readonly",
        ).grid(row=0, column=2, padx=(self._px(6), 0))
        ttk.Label(filters, textvariable=self.visible_count_var, style="Muted.Panel.TLabel").grid(
            row=0, column=3, padx=(self._px(8), 0)
        )
        self.item_tree = self._tree(
            items_tab,
            1,
            "browse",
            (
                ("item_id", "编号", 80, "w"),
                ("kind", "类型", 50, "center"),
                ("key", "主键", 110, "w"),
                ("delta", "差额", 84, "e"),
                ("detail", "说明", 200, "w"),
            ),
            height=8,
        )
        self.item_tree.bind("<<TreeviewSelect>>", self._on_item_select)
        for kind, color in KIND_COLORS.items():
            self.item_tree.tag_configure(kind, foreground=color)
        self._items_tab = items_tab
        self.notebook.add(items_tab, text="差异清单")

    def _build_report_tab(self) -> None:
        report_tab = ttk.Frame(self.notebook, padding=self._px(4), style="Panel.TFrame")
        report_tab.columnconfigure(0, weight=1)
        report_tab.rowconfigure(1, weight=1)
        ttk.Label(
            report_tab,
            text="完整 Markdown 报告（可由底部按钮导出三件套）",
            style="Muted.Panel.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, self._px(4)))
        self.report_text = self._text_panel(report_tab, 1, BODY_BACKGROUND, height=8, sticky="nsew")
        self._report_tab = report_tab
        self.notebook.add(report_tab, text="报告正文")

    def _build_footer(self, outer: ttk.Frame) -> None:
        actions = ttk.Frame(outer)
        actions.grid(row=4, column=0, sticky="ew", pady=(self._px(6), self._px(2)))
        actions.columnconfigure(0, weight=1)
        ttk.Label(actions, textvariable=self.status_var, style="Muted.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=self._px(110))
        self.progress.grid(row=0, column=1, padx=(self._px(10), self._px(10)))
        self.progress.grid_remove()
        self.export_button = ttk.Button(
            actions, text="导出四件套…", command=self.export_reports, state=tk.DISABLED
        )
        self.export_button.grid(row=0, column=2, padx=(0, self._px(6)))
        self.open_report_button = ttk.Button(
            actions, text="打开 HTML 报告", command=self.open_report, state=tk.DISABLED
        )
        self.open_report_button.grid(row=0, column=3)

    def _tree(
        self,
        parent: ttk.Frame,
        row: int,
        mode: Literal["browse", "extended"],
        specs: Sequence[tuple[str, str, int, Literal["w", "center", "e"]]],
        *,
        height: int,
        horizontal: bool = True,
    ) -> ttk.Treeview:
        frame = ttk.Frame(parent, style="Panel.TFrame")
        frame.grid(row=row, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(
            frame,
            columns=[column[0] for column in specs],
            show="headings",
            selectmode=mode,
            height=height,
        )
        for index, (column, title, width, anchor) in enumerate(specs):
            tree.heading(column, text=title)
            tree.column(
                column,
                width=self._px(width),
                anchor=anchor,
                stretch=index == (len(specs) - 1 if horizontal else 0),
            )
        tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=vertical.set)
        if horizontal:
            scrollbar = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=tree.xview)
            scrollbar.grid(row=1, column=0, sticky="ew")
            tree.configure(xscrollcommand=scrollbar.set)
        return tree

    def _text_panel(
        self,
        parent: ttk.Frame,
        row: int,
        background: str,
        *,
        height: int,
        sticky: str,
    ) -> tk.Text:
        widget = tk.Text(
            parent,
            width=1,
            height=height,
            wrap="word",
            state=tk.DISABLED,
            takefocus=True,
            background=background,
            foreground=TEXT,
            font=(self._family, 9),
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=FOCUS,
            padx=self._px(8),
            pady=self._px(6),
            exportselection=False,
        )
        widget.grid(row=row, column=0, sticky=sticky)
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=widget.yview)
        scrollbar.grid(row=row, column=1, sticky="ns")
        widget.configure(yscrollcommand=scrollbar.set)
        widget.bind("<Tab>", lambda _event: self._move_focus(widget.tk_focusNext()))
        widget.bind("<Shift-Tab>", lambda _event: self._move_focus(widget.tk_focusPrev()))
        return widget

    @staticmethod
    def _move_focus(target: tk.Misc | None) -> str:
        if target is not None:
            target.focus_set()
        return "break"

    def _set_initial_split(self, _event: object) -> None:
        if self.panes.winfo_width() > 1:
            self.panes.tk.call(
                str(self.panes), "sashpos", 0, round(self.panes.winfo_width() * 0.45)
            )
            self.panes.unbind("<Map>")

    @staticmethod
    def _set_text(widget: tk.Text, text: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", text)
        widget.configure(state=tk.DISABLED)
        widget.yview_moveto(0.0)

    def _choose_left(self) -> None:
        self._choose_table(self.left_var, "选择左表报表")

    def _choose_right(self) -> None:
        self._choose_table(self.right_var, "选择右表报表")

    def _choose_table(self, variable: tk.StringVar, title: str) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title=title,
            filetypes=(
                ("报表文件", "*.csv *.tsv *.xlsx *.xlsm *.parquet *.duckdb *.ddb"),
                ("所有文件", "*.*"),
            ),
        )
        if path:
            variable.set(path)

    def _choose_config(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择 recon-diff 配置",
            filetypes=(("YAML", "*.yaml *.yml"), ("所有文件", "*.*")),
        )
        if path:
            self.config_var.set(path)

    def _choose_multi_input(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="添加参与方报表",
            filetypes=(
                ("报表文件", "*.csv *.tsv *.xlsx *.xlsm *.parquet *.duckdb *.ddb"),
                ("所有文件", "*.*"),
            ),
        )
        if not path:
            return
        name = Path(path).stem or f"P{len(self.multi_inputs_var.get().split(';')) + 1}"
        existing = self.multi_inputs_var.get().strip()
        entry = f"{name}={path}"
        self.multi_inputs_var.set(f"{existing};{entry}" if existing else entry)

    def _choose_baseline_previous(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择旧快照 diff-result.json",
            filetypes=(("JSON", "*.json"), ("所有文件", "*.*")),
        )
        if path:
            self.baseline_previous_var.set(path)

    def _choose_baseline_current(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择新快照 diff-result.json",
            filetypes=(("JSON", "*.json"), ("所有文件", "*.*")),
        )
        if path:
            self.baseline_current_var.set(path)

    def _add_weekly_snapshot(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="添加快照 diff-result.json",
            filetypes=(("JSON", "*.json"), ("所有文件", "*.*")),
        )
        if not path:
            return
        label = Path(path).parent.name or Path(path).stem
        existing = self.weekly_inputs_var.get().strip()
        entry = f"{label}={path}"
        self.weekly_inputs_var.set(f"{existing};{entry}" if existing else entry)

    def _choose_weekly_dir(self) -> None:
        directory = filedialog.askdirectory(parent=self.root, title="选择快照目录")
        if directory:
            self.weekly_dir_var.set(directory)

    def create_template(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="保存配置模板",
            defaultextension=".yaml",
            initialfile="recon-diff.yaml",
            filetypes=(("YAML", "*.yaml *.yml"), ("所有文件", "*.*")),
        )
        if not path:
            return
        try:
            target = write_template(path)
        except ReconError as exc:
            self.status_var.set(f"生成模板失败：{exc}")
            messagebox.showerror("生成模板失败", str(exc), parent=self.root)
            return
        self.status_var.set(f"已生成配置模板：{target}")
        messagebox.showinfo("已生成配置模板", f"配置模板已写入\n{target}", parent=self.root)

    def _update_source_hint(self) -> None:
        sheets = self._multi_sheets if self._mode == "multi" else self._compare_sheets
        if self._mode in ("compare", "multi") and sheets:
            self.source_hint_var.set(
                "已切换工作表 · "
                + "  /  ".join(f"{name}：{sheet}" for name, sheet in sheets.items())
            )
        else:
            self.source_hint_var.set("本地离线运行 · 结果不发起任何网络请求")

    def _on_source_change(self, variable: str, *_args: str) -> None:
        self._cancel_initial_run()
        if variable == str(self.multi_inputs_var):
            with contextlib.suppress(ReconError):
                paths = multi_source_paths(self.multi_inputs_var.get())
                changed = {
                    name for name, path in self._multi_paths.items() if paths.get(name) != path
                }
                for name, path in paths.items():
                    if self._multi_paths.get(name) != path:
                        self._preview_focus = name
                        break
                self._multi_paths = paths
                for name in changed:
                    self._multi_sheets.pop(name, None)
                if changed and self.multi_blocks_var.get():
                    self.multi_blocks_var.set(
                        without_block_specs(self.multi_blocks_var.get(), changed)
                    )
        else:
            file_changed = False
            if variable in self._source_files:
                raw = str(self.root.getvar(variable)).strip()
                current = Path(raw) if raw else None
                previous = self._source_files[variable]
                self._source_files[variable] = current
                if previous != current:
                    if variable == str(self.config_var):
                        self._compare_sheets.clear()
                    file_changed = previous is not None
            for name, path_var, table, block in (
                ("左表", self.left_var, self.left_table_var, self.left_block_var),
                ("右表", self.right_var, self.right_table_var, self.right_block_var),
            ):
                if variable in (str(path_var), str(table), str(block)):
                    self._preview_focus = name
                if variable == str(path_var) and file_changed:
                    self._compare_sheets.pop(name, None)
                    if block.get():
                        block.set("")
                    if table.get():
                        table.set("")
        self._update_source_hint()
        if self._preview_open:
            self.refresh_preview(defer=True)

    def _change_preview_sheet(self, _event: object | None = None) -> None:
        entry = self._preview_entries.get(self.preview_tree.focus())
        sheet = self.preview_sheet_box.get()
        if entry is None or sheet not in entry.sheets or sheet == entry.sheet:
            return
        if self._mode == "multi":
            self._multi_sheets[entry.name] = sheet
            self.multi_blocks_var.set(
                without_block_specs(self.multi_blocks_var.get(), {entry.name})
            )
        else:
            self._compare_sheets[entry.name] = sheet
            block = self.left_block_var if entry.name == "左表" else self.right_block_var
            block.set("")
        self._preview_focus = entry.name
        self._update_source_hint()
        self.refresh_preview()

    def toggle_preview(self) -> None:
        if self._preview_open:
            self._hide_preview()
        elif not self._busy and self._mode in ("compare", "multi"):
            self._preview_open = True
            self._preview_focus = ""
            self.dashboard_frame.grid_remove()
            self.panes.grid_remove()
            self.preview_frame.grid(row=2, column=0, rowspan=2, sticky="nsew")
            self.preview_button.configure(text="返回看板")
            self.refresh_preview()

    def _hide_preview(self) -> None:
        if not self._preview_open:
            return
        self._preview_open = self._preview_dirty = False
        self._cancel_preview_timer()
        self._clear_preview("")
        self.preview_frame.grid_remove()
        self.dashboard_frame.grid()
        self.panes.grid()
        self.preview_button.configure(text="表格预览")
        self.status_var.set(MODE_READY_TEXT[self._mode])
        self._refresh_actions()

    def _clear_preview(self, note: str) -> None:
        self._preview_entries.clear()
        self.preview_tree.delete(*self.preview_tree.get_children())
        self.preview_data.delete(*self.preview_data.get_children())
        self.preview_data.configure(columns=())
        self.preview_count_var.set("")
        self.preview_title_var.set("表格预览")
        self.preview_sheet_box.set("")
        self.preview_sheet_box.configure(values=(), state="disabled")
        self.preview_columns_var.set("")
        self.preview_note.configure(foreground=MUTED)
        self.preview_note_var.set(note)

    def _cancel_preview_timer(self) -> None:
        if self._preview_timer is not None:
            self.root.after_cancel(self._preview_timer)
            self._preview_timer = None

    def refresh_preview(self, *, defer: bool = False) -> None:
        if not self._preview_open:
            return
        self._cancel_preview_timer()
        self._clear_preview(MODE_RUNNING_TEXT["preview"])
        self.status_var.set(MODE_RUNNING_TEXT["preview"])
        if self._busy:
            self._preview_dirty = True
            return
        if defer:
            self._preview_timer = self.root.after(220, self.refresh_preview)
            return
        self._preview_dirty = False
        request = (
            self._collect_multi_request() if self._mode == "multi" else self._collect_request()
        )
        self._start_run("preview", lambda: preview_tables(request))

    def _on_preview(self, entries: list[BlockPreview]) -> None:
        if not entries:
            self._clear_preview("请先选择一份报表，无需填写主键即可预览。")
            self.status_var.set(self.preview_note_var.get())
            return
        errors = sum(bool(item.error) for item in entries)
        self.preview_count_var.set(f"{len(entries) - errors} 个可用 · {errors} 个异常")
        for index, item in enumerate(entries):
            iid = f"preview:{index}"
            self._preview_entries[iid] = item
            tag = "error" if item.error else "selected" if item.selected else "available"
            status = "异常" if item.error else "当前" if item.selected else "可用"
            count = item.row_count if item.row_count is not None else "—"
            self.preview_tree.insert(
                "",
                tk.END,
                iid=iid,
                tags=(tag,),
                values=(item.name, item.sheet or "—", item.area, count, status),
            )
        choices = [
            key for key, item in self._preview_entries.items() if item.name == self._preview_focus
        ]
        if not choices:
            choices = list(self._preview_entries)
        first = next(
            (key for key in choices if self._preview_entries[key].error),
            next((key for key in choices if self._preview_entries[key].selected), choices[0]),
        )
        self.preview_tree.selection_set(first)
        self.preview_tree.focus(first)
        self.preview_tree.see(first)
        self._show_preview_block()
        self.status_var.set(
            f"预览发现 {errors} 处异常 · 单击异常行查看原因"
            if errors
            else "预览已刷新 · 切换工作表将同步用于对账，原文件保持不变"
        )

    def _show_preview_block(self, _event: object | None = None) -> None:
        selection = self.preview_tree.selection()
        if not selection or selection[0] not in self._preview_entries:
            return
        self.preview_tree.focus(selection[0])
        item = self._preview_entries[selection[0]]
        self._preview_focus = item.name
        self.preview_title_var.set(f"{item.name} · {item.path.name}")
        self.preview_sheet_box.configure(
            values=item.sheets, state="readonly" if item.sheets else "disabled"
        )
        self.preview_sheet_box.set(item.sheet or "—")
        self.preview_columns_var.set("  /  ".join(name or "（空列名）" for name in item.columns))
        location = " · ".join(part for part in (item.sheet, item.area) if part and part != "—")
        if item.error:
            note = f"{location}：{item.error}" if location else item.error
        else:
            note = f"{location} · {item.row_count} 行 × {len(item.columns)} 列"
            if item.row_count and item.row_count > SAMPLE_ROWS:
                note += f" · 预览前 {SAMPLE_ROWS} 行"
            if len(item.columns) > SAMPLE_COLUMNS:
                note += f" · 仅显示前 {SAMPLE_COLUMNS} 列"
        self.preview_note.configure(foreground=NEGATIVE_COLOR if item.error else ACCENT)
        self.preview_note_var.set(note)
        tree = self.preview_data
        tree.delete(*tree.get_children())
        keys = [f"field{index}" for index in range(min(len(item.columns), SAMPLE_COLUMNS))]
        tree.configure(columns=keys)
        for index, key in enumerate(keys):
            title = item.columns[index] or "（空列名）"
            tree.heading(key, text=" ↵ ".join(title.splitlines()), anchor="w")
            width = self._px(max(90, min(220, 18 + len(title) * 13)))
            tree.column(key, width=width, minwidth=width, anchor="w")
        for row in item.sample:
            tree.insert("", tk.END, values=[" ↵ ".join(value.splitlines()) for value in row])
        tree.xview_moveto(0)

    def _collect_request(self) -> CompareRequest:
        return CompareRequest(
            left=self.left_var.get(),
            right=self.right_var.get(),
            config=self.config_var.get(),
            key=self.key_var.get(),
            value=self.value_var.get(),
            abs_tolerance=self.abs_var.get(),
            rel_tolerance=self.rel_var.get(),
            key_mode="" if self.key_mode_var.get() == INHERIT_LABEL else self.key_mode_var.get(),
            engine="" if self.engine_var.get() == INHERIT_LABEL else self.engine_var.get(),
            normalize=tuple(
                op
                for op, variable in (
                    ("trim", self.trim_var),
                    ("case", self.case_var),
                    ("width", self.width_var),
                )
                if variable.get()
            ),
            no_explain=not self.explain_var.get(),
            left_table=self.left_table_var.get(),
            right_table=self.right_table_var.get(),
            left_block=self.left_block_var.get(),
            right_block=self.right_block_var.get(),
            left_sheet=self._compare_sheets.get("左表"),
            right_sheet=self._compare_sheets.get("右表"),
        )

    def _collect_multi_request(self) -> MultiRequest:
        return MultiRequest(
            inputs=self.multi_inputs_var.get(),
            key=self.multi_key_var.get(),
            value=self.multi_value_var.get(),
            blocks=self.multi_blocks_var.get(),
            by_block=self.multi_by_block_var.get(),
            block_key=self.multi_block_key_var.get(),
            block_value=self.multi_block_value_var.get(),
            sheets=tuple(self._multi_sheets.items()),
            abs_tolerance=self.multi_abs_var.get(),
            rel_tolerance=self.multi_rel_var.get(),
        )

    def _collect_baseline_request(self) -> BaselineRequest:
        return BaselineRequest(
            previous=self.baseline_previous_var.get(),
            current=self.baseline_current_var.get(),
        )

    def _collect_weekly_request(self) -> WeeklyRequest:
        return WeeklyRequest(
            inputs=self.weekly_inputs_var.get(),
            directory=self.weekly_dir_var.get(),
        )

    def set_mode(self, mode: str) -> None:
        if mode not in MODE_LABELS:
            raise ValueError(f"未知对账模式: {mode}")
        self.mode_var.set(MODE_LABELS[mode])
        self._apply_mode()

    def _on_mode_change(self, _event: object | None = None) -> None:
        self._apply_mode()

    def _apply_mode(self) -> None:
        mode = MODE_BY_LABEL.get(self.mode_var.get(), "compare")
        if mode != self._mode:
            self._cancel_initial_run()
            self._hide_preview()
        self._mode = mode
        self._update_source_hint()
        if mode in ("compare", "multi"):
            self.preview_button.grid()
        else:
            self.preview_button.grid_remove()
        for name, frame in self._mode_frames.items():
            if name == mode:
                frame.grid()
            else:
                frame.grid_remove()
        self.mode_hint_var.set(MODE_HINTS[mode])
        self.run_button.configure(text=MODE_RUN_LABELS[mode])
        self.export_button.configure(text="导出四件套…" if mode == "compare" else "导出三件套…")
        if not self._busy:
            self.status_var.set(MODE_READY_TEXT[mode])

    def run_current(self) -> None:
        self._apply_mode()
        mode = self._mode
        if mode == "multi":
            self.run_multi()
        elif mode == "baseline":
            self.run_baseline()
        elif mode == "weekly":
            self.run_weekly()
        else:
            self.run_compare()

    def run_compare(self) -> None:
        if self._busy:
            return
        request = self._collect_request()
        self._start_run("compare", lambda: self.controller.run(request))

    def run_multi(self) -> None:
        if self._busy:
            return
        request = self._collect_multi_request()
        self._start_run("multi", lambda: self.controller.run_multi(request))

    def run_baseline(self) -> None:
        if self._busy:
            return
        request = self._collect_baseline_request()
        self._start_run("baseline", lambda: self.controller.run_baseline(request))

    def run_weekly(self) -> None:
        if self._busy:
            return
        request = self._collect_weekly_request()
        self._start_run("weekly", lambda: self.controller.run_weekly(request))

    def _cancel_initial_run(self) -> None:
        if self._initial_run_id is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._initial_run_id)
            self._initial_run_id = None

    def _start_run(self, mode: str, work: Callable[[], object]) -> None:
        if self._busy:
            return
        if mode != "preview":
            self._hide_preview()
        self._cancel_initial_run()
        self._pending_mode = mode
        self._started_at = monotonic()
        self._set_busy(True)
        self.status_var.set(MODE_RUNNING_TEXT[mode])
        future: Future[object] = Future()
        self._future = future
        Thread(target=_run_work, args=(work, future), daemon=True).start()
        self._poll_id = self.root.after(60, self._poll_work)

    def _poll_work(self) -> None:
        future = self._future
        if future is None:
            return
        if not future.done():
            self._poll_id = self.root.after(60, self._poll_work)
            return
        self._poll_id = None
        self._future = None
        if self._pending_mode == "preview":
            self._set_busy(False)
            if not self._preview_open:
                self.status_var.set(MODE_READY_TEXT[self._mode])
                return
            if self._preview_dirty:
                self.refresh_preview()
                return
            try:
                previews = future.result()
            except Exception as exc:
                self._clear_preview(f"无法预览：{exc}")
                self.preview_note.configure(foreground=NEGATIVE_COLOR)
                self.status_var.set("无法预览 · 请检查文件或配置")
                return
            self._on_preview(cast(list[BlockPreview], previews))
            return
        try:
            result = future.result()
        except Exception as exc:
            self._set_busy(False)
            label = MODE_FAIL_LABELS.get(self._pending_mode, "对账失败")
            self.status_var.set(f"{label}：{exc}")
            messagebox.showerror(label, str(exc), parent=self.root)
            return
        self._set_busy(False)
        self._on_any_result(self._pending_mode, result)

    def _on_any_result(self, mode: str, result: object) -> None:
        if mode == "multi":
            self._on_multi_result(cast(MultiResult | MultiBlockResult, result))
        elif mode == "baseline":
            self._on_baseline_result(cast(BaselineResult, result))
        elif mode == "weekly":
            self._on_weekly_result(cast(WeeklyResult, result))
        else:
            self._on_result(cast(ReportView, result))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.run_button.configure(state=tk.DISABLED if busy else tk.NORMAL)
        if busy:
            self.progress.grid()
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.grid_remove()
        self._refresh_actions()

    def _refresh_actions(self) -> None:
        can_export = not self._busy and not self._preview_open
        self.preview_button.configure(
            state=tk.DISABLED if self._busy and not self._preview_open else tk.NORMAL
        )
        has_result = self.controller.has_result and can_export
        self.export_button.configure(state=tk.NORMAL if has_result else tk.DISABLED)
        exported = self.controller.last_export is not None
        self.open_report_button.configure(
            state=tk.NORMAL if exported and can_export else tk.DISABLED
        )

    def _set_card(self, key: str, text: str, color: str) -> None:
        bar, value = self.dashboard_cards[key]
        bar.configure(background=color)
        value.configure(text=text, foreground=color)

    def _on_result(self, view: ReportView) -> None:
        self.view = view
        for key, title in self._default_card_titles.items():
            self.dashboard_titles[key].configure(text=title)
        data = build_dashboard(view)
        self.dashboard_data = data
        self._set_card(
            "diff", str(data.diff_count), POSITIVE_COLOR if data.diff_count == 0 else NEGATIVE_COLOR
        )
        self._set_card("added", str(data.added), KIND_COLORS["added"])
        self._set_card("removed", str(data.removed), KIND_COLORS["removed"])
        self._set_card("changed", str(data.changed), KIND_COLORS["changed"])
        self._set_card("delta", data.total_delta_text, delta_color(data.total_delta))
        explained_color = ACCENT if data.has_attribution else MUTED
        self._set_card("explained", data.explained_ratio_text, explained_color)
        self.result_meta_var.set(
            f"左表 {data.total_rows_left} 行 · 右表 {data.total_rows_right} 行 · "
            f"匹配 {data.matched} 行 · 一致 {data.unchanged} 行"
        )
        self.health_var.set(health_text(data))
        self._draw_dashboard(data)
        self._refresh_items()
        self._render_explanations(view)
        elapsed = monotonic() - self._started_at
        if data.has_differences:
            self.status_var.set(
                f"对账完成 · 发现 {data.diff_count} 项差异 · 总差额 {data.total_delta_text} · "
                f"用时 {elapsed:.2f} s"
            )
        else:
            self.status_var.set(f"对账完成 · 两表一致 · 用时 {elapsed:.2f} s")
        self._refresh_actions()

    def _on_multi_result(self, result: MultiResult | MultiBlockResult) -> None:
        self._on_summary_result(summarize_multi(result), multi_markdown(result))

    def _on_baseline_result(self, result: BaselineResult) -> None:
        self._on_summary_result(summarize_baseline(result), baseline_markdown(result))

    def _on_weekly_result(self, result: WeeklyResult) -> None:
        self._on_summary_result(summarize_weekly(result), weekly_markdown(result))

    def _on_summary_result(self, summary: ModeSummary, markdown: str) -> None:
        self.view = None
        for key, title, value, tone in zip(
            CARD_KEYS,
            summary.card_titles,
            summary.card_values,
            summary.card_tones,
            strict=True,
        ):
            self.dashboard_titles[key].configure(text=title)
            self._set_card(key, value, TONE_COLORS.get(tone, ACCENT))
        self.result_meta_var.set(summary.meta)
        self.health_var.set(summary.health)
        self.dashboard_data = None
        self._draw_dashboard(None)
        self.explanation_tree.delete(*self.explanation_tree.get_children())
        self.item_tree.delete(*self.item_tree.get_children())
        self._explanation_rows = ()
        self._items_by_id = {}
        self.visible_count_var.set("显示 0 / 0")
        self._set_text(self.report_text, markdown)
        elapsed = monotonic() - self._started_at
        self.status_var.set(f"{summary.status} · 用时 {elapsed:.2f} s")
        self._show_detail(
            DetailContent(
                title=summary.title,
                subtitle=summary.subtitle,
                metrics=summary.metrics,
                message=summary.message,
                footnote=summary.footnote,
                body_title="报告正文",
                body=markdown,
            )
        )
        self.notebook.select(self._report_tab)  # type: ignore[no-untyped-call]
        self._refresh_actions()

    def _draw_dashboard(self, data: DashboardData | None) -> None:
        canvas = self.dashboard_canvas
        canvas.delete("all")
        if data is None or data.segment_total == 0:
            return
        width = canvas.winfo_width()
        start = 0
        cumulative = 0
        for name in SEGMENT_ORDER:
            count = dict(data.segments).get(name, 0)
            if count <= 0:
                continue
            cumulative += count
            end = round(width * cumulative / data.segment_total)
            if end > start:
                canvas.create_rectangle(
                    start, 0, end, self._px(6), fill=SEGMENT_COLORS[name], outline=""
                )
                start = end

    def _render_explanations(self, view: ReportView) -> None:
        rows = build_explanation_rows(view)
        self._explanation_rows = rows
        self.explanation_tree.delete(*self.explanation_tree.get_children())
        for row in rows:
            iid = "residual" if row.is_residual else f"exp:{row.index}"
            self.explanation_tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(
                    row.title,
                    row.rule,
                    row.explained_amount_text,
                    row.ratio_text,
                    str(row.item_count),
                ),
                tags=("residual" if row.is_residual else "explanation",),
            )
        if rows:
            first = "residual" if rows[0].is_residual else f"exp:{rows[0].index}"
            self.explanation_tree.selection_set(first)
            self.explanation_tree.focus(first)
            self.notebook.select(self._explanation_tab)  # type: ignore[no-untyped-call]
            self._on_explanation_select()
            return
        if not view.has_differences:
            self.notebook.select(self._explanation_tab)  # type: ignore[no-untyped-call]
            data = self.dashboard_data
            if data is not None:
                self._show_detail(
                    DetailContent(
                        title="两表一致，无差异",
                        subtitle="按当前主键、值列与容差比较，未发现新增 / 缺失 / 变更项",
                        metrics=(
                            ("左表行数", str(data.total_rows_left)),
                            ("右表行数", str(data.total_rows_right)),
                            ("匹配行数", str(data.matched)),
                            ("一致行数", str(data.unchanged)),
                            ("总差额", data.total_delta_text),
                        ),
                        message="无需归因；可点击「导出四件套…」生成留档报告。",
                        footnote="",
                        body_title="说明",
                        body=(
                            f"左表主金额合计 {data.left_amount_text}，"
                            f"右表主金额合计 {data.right_amount_text}。"
                        ),
                    )
                )
            return
        children = self.item_tree.get_children()
        self.notebook.select(self._items_tab)  # type: ignore[no-untyped-call]
        if children:
            self.item_tree.selection_set(children[0])
            self.item_tree.focus(children[0])
            self._on_item_select()
        else:
            self._clear_detail()

    def _refresh_items(self) -> None:
        self.item_tree.delete(*self.item_tree.get_children())
        if self.view is None:
            self._items_by_id = {}
            self.visible_count_var.set("显示 0 / 0")
            return
        kind = KIND_BY_LABEL.get(self.kind_filter_var.get(), "")
        result = filter_items(
            self.view,
            query=self.search_var.get(),
            kind=kind,
            limit=MAX_VISIBLE_ITEMS,
        )
        self._items_by_id = {item.item_id: item for item in result.rows}
        for item in result.rows:
            self.item_tree.insert(
                "",
                tk.END,
                iid=item.item_id,
                values=(item.item_id, item.kind_label, item.key, item.delta_text, item.detail),
                tags=(item.kind,),
            )
        suffix = f"（仅展示前 {MAX_VISIBLE_ITEMS} 项）" if result.truncated else ""
        self.visible_count_var.set(f"显示 {len(result.rows)} / {result.total}{suffix}")

    def _on_item_filter_changed(self, *_args: str) -> None:
        if self.view is None:
            return
        self._refresh_items()

    def _on_explanation_select(self, _event: object | None = None) -> None:
        selection = self.explanation_tree.selection()
        if not selection or self.view is None:
            return
        iid = selection[0]
        row: ExplanationRow | None = None
        if iid == "residual":
            row = next((item for item in self._explanation_rows if item.is_residual), None)
        elif iid.startswith("exp:"):
            index = int(iid.split(":", 1)[1])
            row = next(
                (
                    item
                    for item in self._explanation_rows
                    if not item.is_residual and item.index == index
                ),
                None,
            )
        if row is None:
            return
        try:
            detail = explanation_detail(self.view, row)
        except ReconError as exc:
            self.status_var.set(str(exc))
            return
        self._show_detail(detail)

    def _on_item_select(self, _event: object | None = None) -> None:
        selection = self.item_tree.selection()
        if not selection or self.view is None:
            return
        item = self._items_by_id.get(selection[0])
        if item is None:
            return
        self._show_detail(item_detail(item, self.controller.diff_item(item.item_id)))

    def _show_detail(self, detail: DetailContent) -> None:
        self._current_detail = detail
        self.detail_title_var.set(detail.title)
        self.detail_subtitle_var.set(detail.subtitle)
        for index, (tile, name_label, value_label) in enumerate(self.metric_tiles):
            if index < len(detail.metrics):
                name, value = detail.metrics[index]
                name_label.configure(text=name)
                value_label.configure(text=value)
                tile.grid()
            else:
                tile.grid_remove()
        self.detail_message_var.set(detail.message)
        self.detail_footnote_var.set(detail.footnote)
        self.detail_body_title_var.set(detail.body_title)
        self._set_text(self.detail_body, detail.body)

    def _clear_detail(self) -> None:
        self._current_detail = None
        self.detail_title_var.set("选择左侧条目查看详情")
        self.detail_subtitle_var.set("")
        for tile, name_label, value_label in self.metric_tiles:
            name_label.configure(text="")
            value_label.configure(text="")
            tile.grid_remove()
        self.detail_message_var.set("")
        self.detail_footnote_var.set("")
        self.detail_body_title_var.set("提示")
        self._set_text(
            self.detail_body,
            "运行对账后，在左侧「归因结论」或「差异清单」中选择条目，这里会显示归因证据、"
            "建议核对项与变更前后值。",
        )

    def _copy_detail(self) -> None:
        detail = self._current_detail
        if detail is None:
            self.status_var.set("当前没有可复制的详情")
            return
        lines = [detail.title]
        if detail.subtitle:
            lines.append(detail.subtitle)
        if detail.metrics:
            lines.append("")
            lines.extend(f"{name}：{value}" for name, value in detail.metrics)
        if detail.message:
            lines.extend(["", detail.message])
        if detail.footnote:
            lines.extend(["", detail.footnote])
        if detail.body:
            lines.extend(["", f"【{detail.body_title}】", detail.body])
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(lines))
        self.status_var.set("已复制详情到剪贴板")

    def export_reports(self) -> None:
        if not self.controller.has_result or self._busy or self._preview_open:
            return
        last = self.controller.last_export
        initial = last.out_dir if last is not None else self._launch_directory / "recon-diff-out"
        directory = filedialog.askdirectory(
            parent=self.root, title="选择报告输出目录", initialdir=str(initial)
        )
        if not directory:
            return
        try:
            files = self.controller.export_current(directory)
        except ReconError as exc:
            self.status_var.set(f"导出失败：{exc}")
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        if self.controller.mode == "compare":
            self.status_var.set(f"已导出四件套：{files.out_dir}")
            summary = "已写出 report.md / report.html / diff.xlsx / diff-result.json"
        else:
            names = f"{files.markdown.name} / {files.html.name} / {files.json.name}"
            self.status_var.set(f"已导出三件套：{files.out_dir}")
            summary = f"已写出 {names}"
        self._refresh_actions()
        messagebox.showinfo(
            "导出完成",
            f"{summary}\n{files.out_dir}",
            parent=self.root,
        )

    def open_report(self) -> None:
        files = self.controller.last_export
        if files is None or not files.html.is_file():
            self.status_var.set("请先点击「导出四件套…」")
            return
        try:
            opened = webbrowser.open(files.html.resolve().as_uri())
        except OSError as exc:
            messagebox.showerror("无法打开报告", str(exc), parent=self.root)
            return
        if opened:
            self.status_var.set(f"已在默认浏览器打开：{files.html}")
        else:
            self.status_var.set(f"未能自动打开浏览器，请手动打开：{files.html}")

    def _close(self) -> None:
        if self._poll_id is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._poll_id)
            self._poll_id = None
        self.root.destroy()

    def _on_destroy(self, event: tk.Event[tk.Misc]) -> None:
        if event.widget is not self.root:
            return
        self._cancel_initial_run()
        self._cancel_preview_timer()
        if self._poll_id is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._poll_id)
            self._poll_id = None


def run_gui(
    left: str | Path = "",
    right: str | Path = "",
    config: str | Path = "",
) -> int:
    _enable_high_dpi()
    root = tk.Tk()
    try:
        ReconDiffApp(root, left=left, right=right, config=config)
        root.mainloop()
    finally:
        with contextlib.suppress(tk.TclError):
            root.destroy()
    return 0
