"""Headless GUI model: request validation, compare workflow, row views and detail text."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from recon_diff.compare import run_compare
from recon_diff.config import CompareOptions, load_config, resolve_compare_options
from recon_diff.errors import ConfigError, ReconError
from recon_diff.explain import explain_run
from recon_diff.io.writers import ReportFiles, write_reports
from recon_diff.models import DiffItem
from recon_diff.report import ReportView, build_report, format_amount
from recon_diff.report.common import ReportExplanation, ReportItem, text_value

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "recon-diff.yaml.tpl"
MAX_VISIBLE_ITEMS = 1500
MAX_DETAIL_LINES = 200
MAX_ID_LIST = 60
ALL_KINDS = "全部类型"
KIND_FILTER_LABELS: dict[str, str] = {"added": "新增", "removed": "缺失", "changed": "变更"}
KEY_MODES: tuple[str, ...] = ("exact", "fuzzy")
ENGINE_MODES: tuple[str, ...] = ("auto", "memory", "stream")
NORMALIZE_OPS: tuple[str, ...] = ("trim", "case", "width")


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


def build_compare_options(request: CompareRequest) -> CompareOptions:
    """Validate the form values and merge them with the optional YAML config."""

    left = _required_file(request.left, label="左表文件")
    right = _required_file(request.right, label="右表文件")
    config_model = None
    config_text = request.config.strip()
    if config_text:
        config_path = Path(config_text).expanduser()
        if not config_path.exists():
            raise ConfigError(f"配置文件不存在: {config_path}")
        if not config_path.is_file():
            raise ConfigError(f"配置文件不是文件: {config_path}")
        config_model = load_config(config_path)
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
    )


class GuiController:
    """Runs compare + attribution for the desktop window and owns the latest report."""

    def __init__(self) -> None:
        self.view: ReportView | None = None
        self.last_export: ReportFiles | None = None
        self._diff_items: dict[str, DiffItem] = {}

    @property
    def has_result(self) -> bool:
        return self.view is not None

    def run(self, request: CompareRequest) -> ReportView:
        options = build_compare_options(request)
        run = run_compare(options)
        attribution = explain_run(run) if options.explain_enabled else None
        view = build_report(run.result, attribution, run.context)
        self.view = view
        self.last_export = None
        self._diff_items = {item.item_id: item for item in run.result.diff_items()}
        return view

    def diff_item(self, item_id: str) -> DiffItem | None:
        return self._diff_items.get(item_id)

    def export(self, out_dir: str | Path) -> ReportFiles:
        if self.view is None:
            raise ReconError("尚无可导出的对账结果，请先运行对账")
        files = write_reports(out_dir, self.view)
        self.last_export = files
        return files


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
    "ENGINE_MODES",
    "KIND_FILTER_LABELS",
    "KEY_MODES",
    "MAX_DETAIL_LINES",
    "MAX_VISIBLE_ITEMS",
    "NORMALIZE_OPS",
    "CompareRequest",
    "DetailContent",
    "ExplanationRow",
    "GuiController",
    "ItemFilter",
    "build_compare_options",
    "build_explanation_rows",
    "explanation_detail",
    "filter_items",
    "item_detail",
    "write_template",
]
