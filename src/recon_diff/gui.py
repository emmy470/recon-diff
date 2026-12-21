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
from typing import Literal, TypeVar

from recon_diff import __version__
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
    KIND_FILTER_LABELS,
    MAX_VISIBLE_ITEMS,
    CompareRequest,
    DetailContent,
    ExplanationRow,
    GuiController,
    build_explanation_rows,
    explanation_detail,
    filter_items,
    item_detail,
    write_template,
)
from recon_diff.report import ReportView
from recon_diff.report.common import ReportItem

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
        self.view: ReportView | None = None
        self.dashboard_data: DashboardData | None = None
        self.dashboard_cards: dict[str, tuple[tk.Frame, tk.Label]] = {}
        self._explanation_rows: tuple[ExplanationRow, ...] = ()
        self._items_by_id: dict[str, ReportItem] = {}
        self._current_detail: DetailContent | None = None
        self.metric_tiles: list[tuple[tk.Frame, tk.Label, tk.Label]] = []
        self._busy = False
        self._poll_id: str | None = None
        self._future: Future[ReportView] | None = None
        self._started_at = 0.0
        self._initial_run_id: str | None = None
        self._scale = max(1.0, self.root.winfo_fpixels("1i") / 96)
        self._icon_image = _set_window_icon(root)
        self._family = _pick_family(root)

        self.left_var = tk.StringVar(root, value=str(left) if left else "")
        self.right_var = tk.StringVar(root, value=str(right) if right else "")
        self.config_var = tk.StringVar(root, value=str(config) if config else "")
        self.key_var = tk.StringVar(root)
        self.value_var = tk.StringVar(root)
        self.abs_var = tk.StringVar(root)
        self.rel_var = tk.StringVar(root)
        self.key_mode_var = tk.StringVar(root, value=INHERIT_LABEL)
        self.engine_var = tk.StringVar(root, value=INHERIT_LABEL)
        self.left_table_var = tk.StringVar(root)
        self.right_table_var = tk.StringVar(root)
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
        self.search_var.trace_add("write", self._on_item_filter_changed)
        self.kind_filter_var.trace_add("write", self._on_item_filter_changed)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Destroy>", self._on_destroy, add="+")
        if self.left_var.get().strip() and self.right_var.get().strip():
            self._initial_run_id = self.root.after(150, self.run_compare)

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
        self._build_footer(outer)
        self.root.bind("<F5>", lambda _event: self.run_compare())
        self.root.bind("<Control-Return>", lambda _event: self.run_compare())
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

        row_files = ttk.Frame(inputs, style="Panel.TFrame")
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

        row_config = ttk.Frame(inputs, style="Panel.TFrame")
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

        row_options = ttk.Frame(inputs, style="Panel.TFrame")
        row_options.grid(row=2, column=0, sticky="ew", pady=(self._px(8), 0))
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
        self.run_button = ttk.Button(
            row_options, text="开始对账  F5", command=self.run_compare, style="Accent.TButton"
        )
        self.run_button.pack(side=tk.RIGHT)
        ttk.Checkbutton(row_options, text="执行归因", variable=self.explain_var).pack(
            side=tk.RIGHT, padx=(0, self._px(10))
        )

        row_tables = ttk.Frame(inputs, style="Panel.TFrame")
        row_tables.grid(row=3, column=0, sticky="ew", pady=(self._px(7), 0))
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

    def _build_dashboard(self, outer: ttk.Frame) -> None:
        dashboard = ttk.Frame(outer, padding=(self._px(12), self._px(8)), style="Panel.TFrame")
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
            tk.Label(
                body, text=title, background=SURFACE, foreground=MUTED, font=(self._family, 9)
            ).pack(anchor="w", pady=(self._px(3), 0))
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
        )

    def run_compare(self) -> None:
        if self._busy:
            return
        if self._initial_run_id is not None:
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(self._initial_run_id)
            self._initial_run_id = None
        request = self._collect_request()
        self._started_at = monotonic()
        self._set_busy(True)
        self.status_var.set("正在对账…")
        future: Future[ReportView] = Future()
        self._future = future
        Thread(
            target=_run_work, args=(lambda: self.controller.run(request), future), daemon=True
        ).start()
        self._poll_id = self.root.after(60, self._poll_work)

    def _poll_work(self) -> None:
        future = self._future
        if future is None:
            return
        if not future.done():
            self._poll_id = self.root.after(60, self._poll_work)
            return
        self._poll_id = None
        try:
            view = future.result()
        except Exception as exc:
            self._set_busy(False)
            self.status_var.set(f"对账失败：{exc}")
            messagebox.showerror("对账失败", str(exc), parent=self.root)
            return
        self._set_busy(False)
        self._on_result(view)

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
        has_view = self.view is not None and not self._busy
        self.export_button.configure(state=tk.NORMAL if has_view else tk.DISABLED)
        exported = self.controller.last_export is not None
        self.open_report_button.configure(
            state=tk.NORMAL if exported and not self._busy else tk.DISABLED
        )

    def _set_card(self, key: str, text: str, color: str) -> None:
        bar, value = self.dashboard_cards[key]
        bar.configure(background=color)
        value.configure(text=text, foreground=color)

    def _on_result(self, view: ReportView) -> None:
        self.view = view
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
        if self.view is None or self._busy:
            return
        last = self.controller.last_export
        initial = last.out_dir if last is not None else self._launch_directory / "recon-diff-out"
        directory = filedialog.askdirectory(
            parent=self.root, title="选择报告输出目录", initialdir=str(initial)
        )
        if not directory:
            return
        try:
            files = self.controller.export(directory)
        except ReconError as exc:
            self.status_var.set(f"导出失败：{exc}")
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        self.status_var.set(f"已导出四件套：{files.out_dir}")
        self._refresh_actions()
        messagebox.showinfo(
            "导出完成",
            f"已写出 report.md / report.html / diff.xlsx / diff-result.json\n{files.out_dir}",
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
