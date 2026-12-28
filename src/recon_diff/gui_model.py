"""Headless GUI model: request validation, compare workflow, row views and detail text."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

from recon_diff.baseline import BaselineResult, compare_baseline_files
from recon_diff.compare import run_compare
from recon_diff.config import CompareOptions, ReconConfig, load_config, resolve_compare_options
from recon_diff.errors import ConfigError, ReconError
from recon_diff.explain import explain_run
from recon_diff.gui_preview import BlockPreview, preview_table
from recon_diff.io.blocks import parse_block_selector
from recon_diff.io.writers import (
    BaselineReportFiles,
    MultiReportFiles,
    ReportFiles,
    WeeklyReportFiles,
    write_baseline_reports,
    write_multi_reports,
    write_reports,
    write_weekly_reports,
)
from recon_diff.models import DiffItem
from recon_diff.multi import (
    MultiBlockResult,
    MultiInput,
    MultiResult,
    parse_multi_inputs,
    run_multi,
    run_multi_blocks,
)
from recon_diff.report import (
    ReportView,
    build_report,
    format_amount,
    format_ratio,
    render_baseline_markdown,
    render_multi_blocks_markdown,
    render_multi_markdown,
    render_weekly_markdown,
)
from recon_diff.report.common import ReportExplanation, ReportItem, text_value
from recon_diff.weekly import WeeklyInput, WeeklyResult, parse_weekly_inputs, run_weekly

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "recon-diff.yaml.tpl"
MAX_VISIBLE_ITEMS = 1500
MAX_DETAIL_LINES = 200
MAX_ID_LIST = 60
ALL_KINDS = "全部类型"
KIND_FILTER_LABELS: dict[str, str] = {"added": "新增", "removed": "缺失", "changed": "变更"}
KEY_MODES: tuple[str, ...] = ("exact", "fuzzy")
ENGINE_MODES: tuple[str, ...] = ("auto", "memory", "stream")
NORMALIZE_OPS: tuple[str, ...] = ("trim", "case", "width")
CARD_KEYS: tuple[str, ...] = ("diff", "added", "removed", "changed", "delta", "explained")
ExportFiles = ReportFiles | MultiReportFiles | BaselineReportFiles | WeeklyReportFiles


@dataclass(frozen=True)
class CompareRequest:
    """Raw form values from the desktop window (blank means inherit from config/defaults)."""

    left: str = ""
    right: str = ""
    config: str = ""
    key: str = ""
    value: str = ""
    abs_tolerance: str = ""
    rel_tolerance: str = ""
    key_mode: str = ""
    engine: str = ""
    normalize: tuple[str, ...] = ()
    no_explain: bool = False
    left_table: str = ""
    right_table: str = ""
    left_block: str = ""
    right_block: str = ""
    left_sheet: str | None = None
    right_sheet: str | None = None


@dataclass(frozen=True)
class MultiRequest:
    """Raw form values for the multi-party reconciliation mode."""

    inputs: str = ""
    key: str = ""
    value: str = ""
    blocks: str = ""
    by_block: bool = False
    block_key: str = ""
    block_value: str = ""
    abs_tolerance: str = ""
    rel_tolerance: str = ""
    sheets: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class MultiOptions:
    """Validated multi-party request ready to execute."""

    inputs: list[MultiInput]
    key_columns: list[str]
    value_columns: list[str] | None
    by_block: bool
    block_key_columns: dict[str, list[str]]
    block_value_columns: dict[str, list[str]]
    abs_tolerance: float
    rel_tolerance: float


@dataclass(frozen=True)
class BaselineRequest:
    """Raw form values for the baseline comparison mode."""

    previous: str = ""
    current: str = ""


@dataclass(frozen=True)
class WeeklyRequest:
    """Raw form values for the weekly summary mode."""

    inputs: str = ""
    directory: str = ""


@dataclass(frozen=True)
class ModeSummary:
    """Headless summary used by the desktop dashboard for non-compare modes."""

    mode: str
    title: str
    subtitle: str
    card_titles: tuple[str, ...]
    card_values: tuple[str, ...]
    card_tones: tuple[str, ...]
    meta: str
    health: str
    status: str
    message: str
    footnote: str
    metrics: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ExplanationRow:
    """One row of the attribution tree: a candidate explanation or the residual bucket."""

    index: int
    rule: str
    title: str
    explained_amount_text: str
    ratio_text: str
    item_count: int
    is_residual: bool = False


@dataclass(frozen=True)
class ItemFilter:
    """Filtered slice of the diff list (capped for the desktop tree)."""

    rows: tuple[ReportItem, ...]
    total: int
    truncated: bool


@dataclass(frozen=True)
class DetailContent:
    """Everything the detail panel needs to render an explanation or a diff item."""

    title: str
    subtitle: str
    metrics: tuple[tuple[str, str], ...]
    message: str
    footnote: str
    body_title: str
    body: str


def _required_file(raw: str, *, label: str) -> Path:
    text = raw.strip()
    if not text:
        raise ConfigError(f"请选择{label}")
    path = Path(text).expanduser()
    if not path.exists():
        raise ConfigError(f"{label}不存在: {path}")
    if not path.is_file():
        raise ConfigError(f"{label}不是文件: {path}")
    return path


def _parse_tolerance(raw: str, *, label: str) -> float | None:
    text = raw.strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        raise ConfigError(f"{label}必须是数值，收到: {text}") from None
    if not math.isfinite(number) or number < 0:
        raise ConfigError(f"{label}必须是 ≥ 0 的有限数值，收到: {text}")
    return number


def _split_columns(raw: str) -> list[str] | None:
    text = raw.replace("，", ",").strip()
    if not text:
        return None
    columns = [item.strip() for item in text.split(",") if item.strip()]
    return columns or None


def _split_specs(raw: str) -> list[str]:
    return [part.strip() for part in re.split(r"[\n;；]", raw) if part.strip()]


def _parse_block_overrides(raw: str, *, option: str) -> dict[str, list[str]]:
    overrides: dict[str, list[str]] = {}
    for spec in _split_specs(raw):
        if "=" not in spec:
            raise ConfigError(f"{option} 需要 ANCHOR=COL1,COL2 格式，收到: {spec}")
        anchor_raw, columns_raw = (part.strip() for part in spec.split("=", 1))
        if not anchor_raw or not columns_raw:
            raise ConfigError(f"{option} 的 ANCHOR 与列名都不能为空，收到: {spec}")
        try:
            selector = parse_block_selector(anchor_raw)
        except ValueError as exc:
            raise ConfigError(f"{option} 的 ANCHOR 无效: {exc}") from exc
        if selector.mode != "cell":
            raise ConfigError(f"{option} 的 ANCHOR 必须是数据块坐标（如 F4），收到: {anchor_raw}")
        if selector.canonical in overrides:
            raise ConfigError(f"{option} 重复指定数据块: {selector.canonical}")
        columns = _split_columns(columns_raw)
        if not columns:
            raise ConfigError(f"{option} 的列名不能为空，收到: {spec}")
        overrides[selector.canonical] = columns
    return overrides


def _compare_config(request: CompareRequest) -> ReconConfig:
    config = (
        load_config(_required_file(request.config, label="配置文件"))
        if request.config.strip()
        else ReconConfig()
    )
    for side, sheet in ((config.left, request.left_sheet), (config.right, request.right_sheet)):
        if sheet is not None:
            side.sheet = sheet
            side.block = None
    return config


def build_compare_options(request: CompareRequest) -> CompareOptions:
    """Validate the form values and merge them with the optional YAML config."""

    left = _required_file(request.left, label="左表文件")
    right = _required_file(request.right, label="右表文件")
    config_model = _compare_config(request)
    key_mode = request.key_mode.strip() or None
    if key_mode is not None and key_mode not in KEY_MODES:
        raise ConfigError(f"主键模式只能是 {' / '.join(KEY_MODES)}，收到: {key_mode}")
    engine = request.engine.strip() or None
    if engine is not None and engine not in ENGINE_MODES:
        raise ConfigError(f"引擎只能是 {' / '.join(ENGINE_MODES)}，收到: {engine}")
    normalize = [op for op in NORMALIZE_OPS if op in set(request.normalize)]
    return resolve_compare_options(
        config_model,
        left=left,
        right=right,
        left_table=request.left_table.strip() or None,
        right_table=request.right_table.strip() or None,
        engine=engine,
        key=_split_columns(request.key),
        value=_split_columns(request.value),
        abs_tolerance=_parse_tolerance(request.abs_tolerance, label="绝对容差"),
        rel_tolerance=_parse_tolerance(request.rel_tolerance, label="相对容差"),
        key_mode=key_mode,
        normalize_add=normalize,
        no_explain=request.no_explain,
        left_block=request.left_block.strip() or None,
        right_block=request.right_block.strip() or None,
    )


def _multi_inputs(request: MultiRequest, *, preview: bool = False) -> list[MultiInput]:
    specs = _split_specs(request.inputs)
    block_specs = _split_specs(request.blocks)
    if request.by_block and block_specs:
        raise ConfigError("按数据块对账不能与指定数据块同时使用")
    if preview and not specs:
        return []
    inputs = parse_multi_inputs(specs, blocks=block_specs, allow_single=preview)
    sheets = dict(request.sheets)
    return [replace(item, sheet=sheets.get(item.name)) for item in inputs]


def multi_source_paths(inputs: str) -> dict[str, Path]:
    items = _multi_inputs(MultiRequest(inputs=inputs), preview=True)
    return {item.name: item.path for item in items}


def without_block_specs(blocks: str, names: set[str]) -> str:
    return ";".join(
        spec for spec in _split_specs(blocks) if spec.partition("=")[0].strip() not in names
    )


def preview_tables(request: CompareRequest | MultiRequest) -> list[BlockPreview]:
    """Read the configured sources without requiring any reconciliation keys."""
    entries: list[BlockPreview] = []
    if isinstance(request, MultiRequest):
        for item in _multi_inputs(request, preview=True):
            entries.extend(
                preview_table(
                    item.name,
                    item.path,
                    sheet=item.sheet,
                    table=item.table,
                    block=item.block,
                    by_block=request.by_block,
                )
            )
        return entries

    config = _compare_config(request)
    for name, path, side, table, block in (
        ("左表", request.left, config.left, request.left_table, request.left_block),
        ("右表", request.right, config.right, request.right_table, request.right_block),
    ):
        if path.strip():
            entries.extend(
                preview_table(
                    name,
                    Path(path.strip()).expanduser(),
                    sheet=side.sheet,
                    table=table.strip() or side.table,
                    encoding=side.encoding,
                    delimiter=side.delimiter,
                    block=block.strip() or side.block,
                )
            )
    return entries


def build_multi_options(request: MultiRequest) -> MultiOptions:
    """Validate multi-party form values and parse data block selectors."""

    inputs = _multi_inputs(request)
    if (request.block_key.strip() or request.block_value.strip()) and not request.by_block:
        raise ConfigError("数据块主键 / 值列覆盖仅可与「按数据块对账」同时使用")
    key_columns = _split_columns(request.key)
    if not key_columns:
        raise ConfigError("多方对账需要主键列")
    abs_tolerance = _parse_tolerance(request.abs_tolerance, label="绝对容差")
    rel_tolerance = _parse_tolerance(request.rel_tolerance, label="相对容差")
    return MultiOptions(
        inputs=inputs,
        key_columns=key_columns,
        value_columns=_split_columns(request.value),
        by_block=request.by_block,
        block_key_columns=_parse_block_overrides(request.block_key, option="数据块主键覆盖"),
        block_value_columns=_parse_block_overrides(request.block_value, option="数据块值列覆盖"),
        abs_tolerance=0.01 if abs_tolerance is None else abs_tolerance,
        rel_tolerance=0.0 if rel_tolerance is None else rel_tolerance,
    )


def build_baseline_files(request: BaselineRequest) -> tuple[Path, Path]:
    """Validate the two snapshot paths used by the baseline mode."""

    previous = _required_file(request.previous, label="旧快照文件")
    current = _required_file(request.current, label="新快照文件")
    return previous, current


def build_weekly_inputs(request: WeeklyRequest) -> list[WeeklyInput]:
    """Validate weekly inputs / directory and return at least two snapshots."""

    specs = _split_specs(request.inputs)
    directory_text = request.directory.strip()
    directory: Path | None = None
    if directory_text:
        directory = Path(directory_text).expanduser()
        if not directory.exists():
            raise ConfigError(f"快照目录不存在: {directory}")
        if not directory.is_dir():
            raise ConfigError(f"快照目录不是文件夹: {directory}")
    return parse_weekly_inputs(specs, directory=directory)


class GuiController:
    """Runs compare / multi / baseline / weekly for the desktop window and owns the latest report."""

    def __init__(self) -> None:
        self.mode = "compare"
        self.view: ReportView | None = None
        self.multi_result: MultiResult | MultiBlockResult | None = None
        self.baseline_result: BaselineResult | None = None
        self.weekly_result: WeeklyResult | None = None
        self.last_export: ExportFiles | None = None
        self._diff_items: dict[str, DiffItem] = {}

    @property
    def has_result(self) -> bool:
        return any(
            result is not None
            for result in (
                self.view,
                self.multi_result,
                self.baseline_result,
                self.weekly_result,
            )
        )

    def _clear_results(self) -> None:
        self.view = None
        self.multi_result = None
        self.baseline_result = None
        self.weekly_result = None
        self.last_export = None
        self._diff_items = {}

    def run(self, request: CompareRequest) -> ReportView:
        options = build_compare_options(request)
        run = run_compare(options)
        attribution = explain_run(run) if options.explain_enabled else None
        view = build_report(run.result, attribution, run.context)
        self._clear_results()
        self.mode = "compare"
        self.view = view
        self._diff_items = {item.item_id: item for item in run.result.diff_items()}
        return view

    def run_multi(self, request: MultiRequest) -> MultiResult | MultiBlockResult:
        options = build_multi_options(request)
        if options.by_block:
            result: MultiResult | MultiBlockResult = run_multi_blocks(
                options.inputs,
                key_columns=options.key_columns,
                value_columns=options.value_columns,
                block_key_columns=options.block_key_columns,
                block_value_columns=options.block_value_columns,
                abs_tolerance=options.abs_tolerance,
                rel_tolerance=options.rel_tolerance,
            )
        else:
            result = run_multi(
                options.inputs,
                key_columns=options.key_columns,
                value_columns=options.value_columns,
                abs_tolerance=options.abs_tolerance,
                rel_tolerance=options.rel_tolerance,
            )
        self._clear_results()
        self.mode = "multi"
        self.multi_result = result
        return result

    def run_baseline(self, request: BaselineRequest) -> BaselineResult:
        previous, current = build_baseline_files(request)
        result = compare_baseline_files(previous, current)
        self._clear_results()
        self.mode = "baseline"
        self.baseline_result = result
        return result

    def run_weekly(self, request: WeeklyRequest) -> WeeklyResult:
        inputs = build_weekly_inputs(request)
        result = run_weekly(inputs)
        self._clear_results()
        self.mode = "weekly"
        self.weekly_result = result
        return result

    def diff_item(self, item_id: str) -> DiffItem | None:
        return self._diff_items.get(item_id)

    def export(self, out_dir: str | Path) -> ReportFiles:
        if self.view is None:
            raise ReconError("尚无可导出的对账结果，请先运行对账")
        files = write_reports(out_dir, self.view)
        self.last_export = files
        return files

    def export_current(self, out_dir: str | Path) -> ExportFiles:
        """Export the active mode's report bundle."""

        if self.mode == "multi":
            if self.multi_result is None:
                raise ReconError("尚无可导出的对账结果，请先运行对账")
            multi_files = write_multi_reports(out_dir, self.multi_result)
            self.last_export = multi_files
            return multi_files
        if self.mode == "baseline":
            if self.baseline_result is None:
                raise ReconError("尚无可导出的对账结果，请先运行对账")
            baseline_files = write_baseline_reports(out_dir, self.baseline_result)
            self.last_export = baseline_files
            return baseline_files
        if self.mode == "weekly":
            if self.weekly_result is None:
                raise ReconError("尚无可导出的对账结果，请先运行对账")
            weekly_files = write_weekly_reports(out_dir, self.weekly_result)
            self.last_export = weekly_files
            return weekly_files
        return self.export(out_dir)


def multi_markdown(result: MultiResult | MultiBlockResult) -> str:
    if isinstance(result, MultiBlockResult):
        return render_multi_blocks_markdown(result)
    return render_multi_markdown(result)


def summarize_multi(result: MultiResult | MultiBlockResult) -> ModeSummary:
    """Build the six dashboard cards and status text for multi-party results."""

    parties = "、".join(party.name for party in result.parties)
    if isinstance(result, MultiBlockResult):
        blocks = len(result.blocks)
        unmatched = len(result.unmatched_blocks)
        total = result.total_keys
        agree = result.agree_keys
        missing = result.missing_keys
        conflict = result.conflict_keys
        issues = missing + conflict + unmatched
        card_titles = (
            "问题合计",
            "未匹配数据块",
            "缺失主键",
            "冲突主键",
            "同位置数据块",
            "一致主键",
        )
        card_values = (
            str(issues),
            str(unmatched),
            str(missing),
            str(conflict),
            str(blocks),
            f"{agree}/{total}",
        )
        tones = (
            "negative" if issues else "positive",
            "negative" if unmatched else "positive",
            "negative" if missing else "positive",
            "changed" if conflict else "positive",
            "accent",
            "accent",
        )
        health = (
            f"共 {len(result.parties)} 方 · 对齐 {blocks} 个位置 · 一致 {agree}/{total} 主键"
            + (f" · 未匹配数据块 {unmatched} 个" if unmatched else "")
        )
        status = (
            f"同位置数据块多方对账完成 · {issues} 项问题"
            if issues
            else "同位置数据块多方对账完成 · 全部一致"
        )
        metrics = (
            ("参与方", f"{len(result.parties)} 方"),
            ("同位置数据块", f"{blocks} 个"),
            ("一致主键", f"{agree}/{total}"),
            ("缺失主键", str(missing)),
            ("冲突主键", str(conflict)),
        )
        message = (
            f"共 {issues} 项待核对问题；完整结论见「报告正文」。"
            if issues
            else "所有同位置数据块均一致。"
        )
        return ModeSummary(
            mode="multi",
            title="同位置数据块多方对账完成",
            subtitle=f"按相同坐标的数据块对齐 · 参与方：{parties}",
            card_titles=card_titles,
            card_values=card_values,
            card_tones=tones,
            meta=f"参与方：{parties} · 按同位置数据块对齐",
            health=health,
            status=status,
            message=message,
            footnote=f"对齐数据块 {blocks} 个 · 未匹配 {unmatched} 个",
            metrics=metrics,
        )
    total = result.total_keys
    agree = result.agree_keys
    missing = result.missing_keys
    conflict = result.conflict_keys
    issues = missing + conflict
    return ModeSummary(
        mode="multi",
        title="多方对账完成",
        subtitle=f"{len(result.parties)} 方参与 · 两两组合 {len(result.pairs)} 对",
        card_titles=("问题主键", "有差异两两组合", "缺失主键", "冲突主键", "主键总数", "一致主键"),
        card_values=(
            str(issues),
            str(result.pair_diff_count),
            str(missing),
            str(conflict),
            str(total),
            str(agree),
        ),
        card_tones=(
            "negative" if issues else "positive",
            "negative" if result.pair_diff_count else "positive",
            "negative" if missing else "positive",
            "changed" if conflict else "positive",
            "accent",
            "accent",
        ),
        meta=f"参与方：{parties} · 主键 {total} 个",
        health=(
            f"共 {total} 个主键 · 一致 {agree} · 缺失 {missing} · 冲突 {conflict} · "
            f"两两组合 {len(result.pairs)} 对"
        ),
        status=f"多方对账完成 · {issues} 项问题" if issues else "多方对账完成 · 全部一致",
        message=(
            f"共 {issues} 项待核对问题；完整结论见「报告正文」。"
            if issues
            else "所有参与方在主键与值列上均一致。"
        ),
        footnote=f"两两组合中有差异 {result.pair_diff_count} 对",
        metrics=(
            ("参与方", f"{len(result.parties)} 方"),
            ("主键总数", str(total)),
            ("一致主键", str(agree)),
            ("缺失主键", str(missing)),
            ("冲突主键", str(conflict)),
        ),
    )


def summarize_baseline(result: BaselineResult) -> ModeSummary:
    """Build the six dashboard cards and status text for baseline results."""

    new_count = len(result.new_entries)
    resolved = len(result.resolved_entries)
    persistent = len(result.persistent_entries)
    changed = result.persistent_changed_count
    current_ratio = format_ratio(result.current_explained_ratio)
    return ModeSummary(
        mode="baseline",
        title="基线对比完成",
        subtitle="比较两份 diff-result.json 的新增 / 已解决 / 持续差异",
        card_titles=(
            "当前差异数",
            "新增差异",
            "已解决差异",
            "持续且变化",
            "差异净额变化",
            "当前解释率",
        ),
        card_values=(
            str(result.current_diff_count),
            str(new_count),
            str(resolved),
            str(changed),
            format_amount(result.amount_delta_change, signed=True),
            current_ratio,
        ),
        card_tones=(
            "negative" if result.current_diff_count else "positive",
            "negative" if new_count else "positive",
            "accent" if resolved else "muted",
            "changed" if changed else "muted",
            "negative" if result.amount_delta_change > 0 else "positive",
            "accent" if result.current_explained_ratio is not None else "muted",
        ),
        meta=f"旧快照 {result.previous_diff_count} 项 → 新快照 {result.current_diff_count} 项",
        health=(
            f"新增 {new_count} · 已解决 {resolved} · 持续 {persistent}（变化 {changed}） · "
            f"差异净额变化 {format_amount(result.amount_delta_change, signed=True)}"
        ),
        status=(
            "基线对比完成 · 出现新增差异"
            if result.has_new_differences
            else "基线对比完成 · 无新增差异"
        ),
        message=(
            f"旧快照：{result.previous_file}；新快照：{result.current_file}。"
            "完整结论见「报告正文」。"
        ),
        footnote=(
            f"持续差异中 {changed} 项发生变化"
            if changed
            else f"持续差异 {persistent} 项，数值与说明均未变化"
        ),
        metrics=(
            ("新增差异", str(new_count)),
            ("已解决", str(resolved)),
            ("持续差异", str(persistent)),
            ("当前差异", str(result.current_diff_count)),
            ("当前解释率", current_ratio),
        ),
    )


def summarize_weekly(result: WeeklyResult) -> ModeSummary:
    """Build the six dashboard cards and status text for weekly results."""

    latest = result.latest_snapshot
    first = result.first_snapshot
    coverage = "" if result.attribution_complete else " · 部分快照未含归因"
    return ModeSummary(
        mode="weekly",
        title="周报汇总完成",
        subtitle=f"汇总 {result.snapshot_count} 期 diff-result.json 快照",
        card_titles=(
            "最新差异数",
            "累计新增",
            "累计解决",
            "累计持续",
            "最新净额差额",
            "最新解释率",
        ),
        card_values=(
            str(latest.diff_count),
            str(result.new_total),
            str(result.resolved_total),
            str(result.persistent_total),
            format_amount(latest.total_amount_delta, signed=True),
            format_ratio(latest.explained_ratio),
        ),
        card_tones=(
            "negative" if latest.diff_count else "positive",
            "negative" if result.new_total else "positive",
            "accent" if result.resolved_total else "muted",
            "changed" if result.persistent_total else "muted",
            "accent",
            "accent" if latest.explained_ratio is not None else "muted",
        ),
        meta=f"共 {result.snapshot_count} 期 · {first.label} → {latest.label}",
        health=(
            f"累计新增 {result.new_total} · 解决 {result.resolved_total} · "
            f"持续 {result.persistent_total} · 最新新增 {result.latest_new_count}{coverage}"
        ),
        status=(
            "周报汇总完成 · 最新一期出现新增差异"
            if result.has_new_differences
            else "周报汇总完成 · 无新增差异"
        ),
        message=f"最新一期：{latest.label}，差异 {latest.diff_count} 项。完整结论见「报告正文」。",
        footnote=f"快照：{first.label} → {latest.label}",
        metrics=(
            ("快照期数", str(result.snapshot_count)),
            ("累计新增", str(result.new_total)),
            ("累计解决", str(result.resolved_total)),
            ("累计持续", str(result.persistent_total)),
            ("最新差异", str(latest.diff_count)),
        ),
    )


def baseline_markdown(result: BaselineResult) -> str:
    return render_baseline_markdown(result)


def weekly_markdown(result: WeeklyResult) -> str:
    return render_weekly_markdown(result)


def build_explanation_rows(view: ReportView) -> tuple[ExplanationRow, ...]:
    """Candidate explanations in engine order, followed by the unexplained residual row."""

    attribution = view.attribution
    if attribution is None or not view.has_differences:
        return ()
    rows = [
        ExplanationRow(
            index=index,
            rule=explanation.rule,
            title=explanation.title,
            explained_amount_text=explanation.explained_amount_text,
            ratio_text=explanation.ratio_text,
            item_count=explanation.item_count,
        )
        for index, explanation in enumerate(view.explanations)
    ]
    rows.append(
        ExplanationRow(
            index=-1,
            rule="residual",
            title="未解释残差",
            explained_amount_text=view.residual_amount_text,
            ratio_text=view.residual_ratio_text,
            item_count=len(view.residual_item_ids),
            is_residual=True,
        )
    )
    return tuple(rows)


def filter_items(
    view: ReportView,
    *,
    query: str = "",
    kind: str = "",
    limit: int = MAX_VISIBLE_ITEMS,
) -> ItemFilter:
    """Filter diff rows by kind and free text (key / item id / detail), capped for display."""

    normalized = query.strip().casefold()
    if not kind and not normalized:
        total = len(view.items)
        rows = view.items[:limit]
        return ItemFilter(rows=tuple(rows), total=total, truncated=total > len(rows))
    matches: list[ReportItem] = []
    total = 0
    for item in view.items:
        if kind and item.kind != kind:
            continue
        if normalized:
            haystacks = (item.key, item.item_id, item.detail, item.kind_label)
            if not any(normalized in value.casefold() for value in haystacks):
                continue
        total += 1
        if len(matches) < limit:
            matches.append(item)
    return ItemFilter(rows=tuple(matches), total=total, truncated=total > len(matches))


def _join_ids(ids: tuple[str, ...], limit: int = MAX_ID_LIST) -> str:
    if len(ids) <= limit:
        return ", ".join(ids)
    return f"{', '.join(ids[:limit])} …（共 {len(ids)} 项）"


def explanation_detail(view: ReportView, row: ExplanationRow) -> DetailContent:
    """Detail panel content for a candidate explanation or the residual bucket."""

    attribution = view.attribution
    if attribution is None:
        raise ConfigError("本次对账未执行归因")
    if row.is_residual:
        items = view.residual_items
        lines = [
            f"{item.item_id} · {item.kind_label} · {item.key} · 差额 {item.delta_text} · {item.detail}"
            for item in items[:MAX_DETAIL_LINES]
        ]
        if len(items) > MAX_DETAIL_LINES:
            lines.append(f"…（共 {len(items)} 项，完整清单请导出 diff.xlsx）")
        ids = tuple(view.residual_item_ids)
        return DetailContent(
            title="未解释残差",
            subtitle="未被任何归因规则解释的差异部分",
            metrics=(
                ("残差金额", view.residual_amount_text),
                ("残差净额", view.residual_net_amount_text),
                ("残差占比", view.residual_ratio_text),
                ("残差条目", f"{len(ids)} 项"),
            ),
            message=(
                "所有差异均已被归因规则解释，无未解释残差。"
                if not ids
                else "可核对口径声明（时间列、过滤条件、币种、容差或归因规则）后重新对账。"
            ),
            footnote=f"残差条目：{_join_ids(ids)}" if ids else "残差条目：无",
            body_title="残差差异项",
            body="\n".join(lines) if lines else "无",
        )
    if row.index < 0 or row.index >= len(view.explanations):
        raise ConfigError(f"归因序号无效: {row.index}")
    explanation: ReportExplanation = view.explanations[row.index]
    body = explanation.evidence_json
    if explanation.details:
        body += "\n\n—— 规则参数 ——\n" + explanation.details_json
    return DetailContent(
        title=explanation.title,
        subtitle=f"归因规则 {explanation.rule}",
        metrics=(
            ("解释金额", explanation.explained_amount_text),
            ("净额", explanation.net_amount_text),
            ("解释率", explanation.ratio_text),
            ("置信度", explanation.confidence_text),
            ("覆盖条目", f"{explanation.item_count} 项"),
        ),
        message=explanation.suggestion or "—",
        footnote=f"涉及差异（{explanation.item_count} 项）：{_join_ids(explanation.item_ids)}",
        body_title="证据",
        body=body,
    )


def _row_json(row: dict[str, object] | None) -> str:
    if row is None:
        return "—"
    return json.dumps(row, ensure_ascii=False, indent=2, default=str)


def _change_lines(item: ReportItem) -> list[str]:
    lines: list[str] = []
    for change in item.changes:
        left = text_value(change.left) or "(空)"
        right = text_value(change.right) or "(空)"
        line = f"{change.column}: {left} → {right}"
        if change.numeric and change.delta is not None:
            line += f"（差额 {format_amount(change.delta, signed=True)}）"
        lines.append(line)
    return lines


def item_detail(item: ReportItem, diff_item: DiffItem | None = None) -> DetailContent:
    """Detail panel content for one diff item: values, indexes, times and raw row JSON."""

    metrics = (
        ("差额", item.delta_text),
        ("金额", item.amount_text),
        ("左表行号", item.left_index_text),
        ("右表行号", item.right_index_text),
    )
    time_parts: list[str] = []
    if item.time_left:
        time_parts.append(f"左表时间 {item.time_left}")
    if item.time_right:
        time_parts.append(f"右表时间 {item.time_right}")
    if diff_item is None:
        return DetailContent(
            title=f"{item.kind_label} · {item.key}",
            subtitle=f"{item.item_id} · {item.kind}",
            metrics=metrics,
            message=item.detail,
            footnote=" · ".join(time_parts),
            body_title="说明",
            body=item.detail,
        )
    sections: list[str] = []
    if item.kind == "changed":
        body_title = "变更字段"
        lines = _change_lines(item)
        if lines:
            sections.append("\n".join(lines))
        if diff_item.left is not None:
            sections.append("左表整行\n" + _row_json(diff_item.left))
        if diff_item.right is not None:
            sections.append("右表整行\n" + _row_json(diff_item.right))
    elif item.kind == "added":
        body_title = "右表整行"
        sections.append(_row_json(diff_item.right))
    else:
        body_title = "左表整行"
        sections.append(_row_json(diff_item.left))
    return DetailContent(
        title=f"{item.kind_label} · {item.key}",
        subtitle=f"{item.item_id} · {item.kind}",
        metrics=metrics,
        message=item.detail,
        footnote=" · ".join(time_parts),
        body_title=body_title,
        body="\n\n".join(sections) if sections else "—",
    )


def write_template(target: str | Path, *, overwrite: bool = False) -> Path:
    """Write the bundled ``recon-diff.yaml`` template to the chosen path."""

    path = Path(target).expanduser()
    if path.is_dir():
        raise ConfigError(f"目标路径是目录: {path}")
    if path.exists() and not overwrite:
        raise ConfigError(f"目标文件已存在: {path}")
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ConfigError(f"无法写入配置模板: {exc}", path=str(path)) from exc
    return path


__all__ = [
    "ALL_KINDS",
    "CARD_KEYS",
    "ENGINE_MODES",
    "KIND_FILTER_LABELS",
    "KEY_MODES",
    "MAX_DETAIL_LINES",
    "MAX_VISIBLE_ITEMS",
    "NORMALIZE_OPS",
    "BaselineRequest",
    "CompareRequest",
    "DetailContent",
    "ExplanationRow",
    "GuiController",
    "ItemFilter",
    "ModeSummary",
    "MultiOptions",
    "MultiRequest",
    "WeeklyRequest",
    "baseline_markdown",
    "build_compare_options",
    "build_explanation_rows",
    "build_baseline_files",
    "build_multi_options",
    "build_weekly_inputs",
    "explanation_detail",
    "filter_items",
    "item_detail",
    "multi_markdown",
    "summarize_baseline",
    "summarize_multi",
    "summarize_weekly",
    "weekly_markdown",
    "write_template",
]
