"""报告落盘：四件套写出（report.md / report.html / diff.xlsx / diff-result.json）与 diff-result.json 读写。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from recon_diff import __version__
from recon_diff.baseline import BaselineResult
from recon_diff.errors import DiffResultError, ReconError
from recon_diff.models import AttributionResult, DiffResult, ExplainContext
from recon_diff.multi import MultiBlockResult, MultiResult
from recon_diff.report import (
    ReportView,
    render_baseline_html,
    render_baseline_markdown,
    render_batch_html,
    render_batch_markdown,
    render_html,
    render_markdown,
    render_multi_blocks_html,
    render_multi_blocks_markdown,
    render_multi_html,
    render_multi_markdown,
    render_weekly_html,
    render_weekly_markdown,
    write_excel,
)
from recon_diff.weekly import WeeklyResult

if TYPE_CHECKING:
    from recon_diff.batch import BatchResult

SCHEMA_VERSION = 1

REPORT_MARKDOWN = "report.md"
REPORT_HTML = "report.html"
REPORT_EXCEL = "diff.xlsx"
DIFF_RESULT_JSON = "diff-result.json"
REPORT_FILENAMES: tuple[str, ...] = (REPORT_MARKDOWN, REPORT_HTML, REPORT_EXCEL, DIFF_RESULT_JSON)
MULTI_REPORT_MARKDOWN = "multi-report.md"
MULTI_REPORT_HTML = "multi-report.html"
MULTI_RESULT_JSON = "multi-result.json"
MULTI_REPORT_FILENAMES: tuple[str, ...] = (
    MULTI_REPORT_MARKDOWN,
    MULTI_REPORT_HTML,
    MULTI_RESULT_JSON,
)
BASELINE_REPORT_MARKDOWN = "baseline-report.md"
BASELINE_REPORT_HTML = "baseline-report.html"
BASELINE_RESULT_JSON = "baseline-result.json"
BASELINE_REPORT_FILENAMES: tuple[str, ...] = (
    BASELINE_REPORT_MARKDOWN,
    BASELINE_REPORT_HTML,
    BASELINE_RESULT_JSON,
)
WEEKLY_REPORT_MARKDOWN = "weekly-report.md"
WEEKLY_REPORT_HTML = "weekly-report.html"
WEEKLY_RESULT_JSON = "weekly-result.json"
WEEKLY_REPORT_FILENAMES: tuple[str, ...] = (
    WEEKLY_REPORT_MARKDOWN,
    WEEKLY_REPORT_HTML,
    WEEKLY_RESULT_JSON,
)
BATCH_REPORT_MARKDOWN = "batch-report.md"
BATCH_REPORT_HTML = "batch-report.html"
BATCH_RESULT_JSON = "batch-result.json"
BATCH_REPORT_FILENAMES: tuple[str, ...] = (
    BATCH_REPORT_MARKDOWN,
    BATCH_REPORT_HTML,
    BATCH_RESULT_JSON,
)


@dataclass(frozen=True)
class ReportFiles:
    """一次四件套写出的产物路径。"""

    out_dir: Path
    markdown: Path
    html: Path
    excel: Path
    json: Path


@dataclass(frozen=True)
class MultiReportFiles:
    """一次多方对账报告写出的产物路径。"""

    out_dir: Path
    markdown: Path
    html: Path
    json: Path


@dataclass(frozen=True)
class BaselineReportFiles:
    """一次基线对比报告写出的产物路径。"""

    out_dir: Path
    markdown: Path
    html: Path
    json: Path


@dataclass(frozen=True)
class WeeklyReportFiles:
    """一次周报写出的产物路径。"""

    out_dir: Path
    markdown: Path
    html: Path
    json: Path


@dataclass(frozen=True)
class BatchReportFiles:
    """一次批量对账汇总报告写出的产物路径。"""

    out_dir: Path
    markdown: Path
    html: Path
    json: Path


@dataclass(frozen=True)
class StoredDiffResult:
    """从 diff-result.json 还原出的差异结果、归因上下文与归因结果。"""

    result: DiffResult
    context: ExplainContext
    attribution: AttributionResult | None
    schema_version: int = SCHEMA_VERSION


def context_from_result(result: DiffResult) -> ExplainContext:
    """当 JSON 中没有 explain_context 时，从 DiffResult 构造最小可用的归因上下文。"""
    return ExplainContext(
        left_name=result.left_name,
        right_name=result.right_name,
        key_columns=list(result.key_columns),
        value_pairs=list(result.value_pairs),
        left_profile=result.left_profile,
        right_profile=result.right_profile,
    )


def build_result_payload(
    result: DiffResult,
    context: ExplainContext | None,
    attribution: AttributionResult | None,
) -> dict[str, Any]:
    """构造 diff-result.json 的完整 JSON 结构。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": "recon-diff",
        "tool_version": __version__,
        "diff_result": result.to_dict(),
        "explain_context": context.to_dict() if context is not None else None,
        "attribution": attribution.to_dict() if attribution is not None else None,
    }


def build_multi_payload(result: MultiResult | MultiBlockResult) -> dict[str, Any]:
    """构造 multi-result.json 的完整 JSON 结构。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": "recon-diff",
        "tool_version": __version__,
        "multi_result": result.to_dict(),
    }


def build_baseline_payload(result: BaselineResult) -> dict[str, Any]:
    """构造 baseline-result.json 的完整 JSON 结构。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": "recon-diff",
        "tool_version": __version__,
        "baseline_result": result.to_dict(),
    }


def build_weekly_payload(result: WeeklyResult) -> dict[str, Any]:
    """构造 weekly-result.json 的完整 JSON 结构。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": "recon-diff",
        "tool_version": __version__,
        "weekly_result": result.to_dict(),
    }


def build_batch_payload(result: BatchResult) -> dict[str, Any]:
    """构造 batch-result.json 的完整 JSON 结构。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": "recon-diff",
        "tool_version": __version__,
        "batch_result": result.to_dict(),
    }


def _write_text(path: Path, text: str) -> Path:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ReconError(f"无法写入文件: {exc}", path=str(path)) from exc
    return path


def write_diff_result_json(
    path: str | Path,
    *,
    result: DiffResult,
    context: ExplainContext | None,
    attribution: AttributionResult | None,
) -> Path:
    """写出 diff-result.json（UTF-8、两空格缩进、末尾换行）。"""
    payload = build_result_payload(result, context, attribution)
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    return _write_text(Path(path), text)


def write_multi_result_json(path: str | Path, result: MultiResult | MultiBlockResult) -> Path:
    """写出 multi-result.json（UTF-8、两空格缩进、末尾换行）。"""
    payload = build_multi_payload(result)
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    return _write_text(Path(path), text)


def write_baseline_result_json(path: str | Path, result: BaselineResult) -> Path:
    """写出 baseline-result.json（UTF-8、两空格缩进、末尾换行）。"""
    payload = build_baseline_payload(result)
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    return _write_text(Path(path), text)


def write_weekly_result_json(path: str | Path, result: WeeklyResult) -> Path:
    """写出 weekly-result.json（UTF-8、两空格缩进、末尾换行）。"""
    payload = build_weekly_payload(result)
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    return _write_text(Path(path), text)


def write_batch_result_json(path: str | Path, result: BatchResult) -> Path:
    """写出 batch-result.json（UTF-8、两空格缩进、末尾换行）。"""
    payload = build_batch_payload(result)
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    return _write_text(Path(path), text)


def load_diff_result_json(path: str | Path) -> StoredDiffResult:
    """读取并校验 diff-result.json；任何格式或结构问题抛出 DiffResultError。"""
    file_path = Path(path)
    if not file_path.exists():
        raise DiffResultError(f"diff-result 文件不存在: {file_path}")
    if file_path.is_dir():
        raise DiffResultError("diff-result 路径是目录，不是文件", path=str(file_path))
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DiffResultError("diff-result 文件不是有效的 UTF-8 文本", path=str(file_path)) from exc
    except OSError as exc:
        raise DiffResultError(f"无法读取 diff-result 文件: {exc}", path=str(file_path)) from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DiffResultError(f"diff-result 不是合法 JSON: {exc}", path=str(file_path)) from exc
    if not isinstance(payload, dict):
        raise DiffResultError("diff-result 顶层必须是 JSON 对象", path=str(file_path))

    version = payload.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise DiffResultError(
            f"不支持的 diff-result schema_version: {version}（当前支持 {SCHEMA_VERSION}）",
            path=str(file_path),
        )
    raw_result = payload.get("diff_result")
    if not isinstance(raw_result, dict):
        raise DiffResultError("diff-result 缺少 diff_result 对象", path=str(file_path))
    try:
        result = DiffResult.from_dict(raw_result)
    except (KeyError, TypeError, ValueError) as exc:
        raise DiffResultError(
            f"diff-result 的 diff_result 结构无效: {exc}", path=str(file_path)
        ) from exc

    raw_context = payload.get("explain_context")
    try:
        if raw_context is None:
            context = context_from_result(result)
        elif isinstance(raw_context, dict):
            context = ExplainContext.from_dict(
                raw_context,
                left_profile=result.left_profile,
                right_profile=result.right_profile,
            )
        else:
            raise TypeError("explain_context 必须是对象或 null")
    except (KeyError, TypeError, ValueError) as exc:
        raise DiffResultError(
            f"diff-result 的 explain_context 结构无效: {exc}", path=str(file_path)
        ) from exc

    raw_attribution = payload.get("attribution")
    try:
        if raw_attribution is None:
            attribution = None
        elif isinstance(raw_attribution, dict):
            attribution = AttributionResult.from_dict(raw_attribution)
        else:
            raise TypeError("attribution 必须是对象或 null")
    except (KeyError, TypeError, ValueError) as exc:
        raise DiffResultError(
            f"diff-result 的 attribution 结构无效: {exc}", path=str(file_path)
        ) from exc

    return StoredDiffResult(
        result=result,
        context=context,
        attribution=attribution,
        schema_version=int(version),
    )


def write_reports(out_dir: str | Path, view: ReportView) -> ReportFiles:
    """把同一份报告视图写成四件套：report.md / report.html / diff.xlsx / diff-result.json。"""
    directory = Path(out_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReconError(f"无法创建输出目录: {exc}", path=str(directory)) from exc
    files = ReportFiles(
        out_dir=directory,
        markdown=directory / REPORT_MARKDOWN,
        html=directory / REPORT_HTML,
        excel=directory / REPORT_EXCEL,
        json=directory / DIFF_RESULT_JSON,
    )
    _write_text(files.markdown, render_markdown(view))
    _write_text(files.html, render_html(view))
    try:
        write_excel(view, files.excel)
    except OSError as exc:
        raise ReconError(f"无法写入 Excel 工作簿: {exc}", path=str(files.excel)) from exc
    write_diff_result_json(
        files.json,
        result=view.result,
        context=view.context,
        attribution=view.attribution,
    )
    return files


def write_multi_reports(
    out_dir: str | Path, result: MultiResult | MultiBlockResult
) -> MultiReportFiles:
    """把多方对账结果写成 multi-report.md / multi-report.html / multi-result.json。"""
    directory = Path(out_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReconError(f"无法创建输出目录: {exc}", path=str(directory)) from exc
    files = MultiReportFiles(
        out_dir=directory,
        markdown=directory / MULTI_REPORT_MARKDOWN,
        html=directory / MULTI_REPORT_HTML,
        json=directory / MULTI_RESULT_JSON,
    )
    if isinstance(result, MultiBlockResult):
        _write_text(files.markdown, render_multi_blocks_markdown(result))
        _write_text(files.html, render_multi_blocks_html(result))
    else:
        _write_text(files.markdown, render_multi_markdown(result))
        _write_text(files.html, render_multi_html(result))
    write_multi_result_json(files.json, result)
    return files


def write_baseline_reports(out_dir: str | Path, result: BaselineResult) -> BaselineReportFiles:
    """把基线对比结果写成 baseline-report.md / baseline-report.html / baseline-result.json。"""
    directory = Path(out_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReconError(f"无法创建输出目录: {exc}", path=str(directory)) from exc
    files = BaselineReportFiles(
        out_dir=directory,
        markdown=directory / BASELINE_REPORT_MARKDOWN,
        html=directory / BASELINE_REPORT_HTML,
        json=directory / BASELINE_RESULT_JSON,
    )
    _write_text(files.markdown, render_baseline_markdown(result))
    _write_text(files.html, render_baseline_html(result))
    write_baseline_result_json(files.json, result)
    return files


def write_weekly_reports(out_dir: str | Path, result: WeeklyResult) -> WeeklyReportFiles:
    """把周报结果写成 weekly-report.md / weekly-report.html / weekly-result.json。"""
    directory = Path(out_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReconError(f"无法创建输出目录: {exc}", path=str(directory)) from exc
    files = WeeklyReportFiles(
        out_dir=directory,
        markdown=directory / WEEKLY_REPORT_MARKDOWN,
        html=directory / WEEKLY_REPORT_HTML,
        json=directory / WEEKLY_RESULT_JSON,
    )
    _write_text(files.markdown, render_weekly_markdown(result))
    _write_text(files.html, render_weekly_html(result))
    write_weekly_result_json(files.json, result)
    return files


def write_batch_reports(out_dir: str | Path, result: BatchResult) -> BatchReportFiles:
    """把批量对账汇总写成 batch-report.md / batch-report.html / batch-result.json。"""
    directory = Path(out_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReconError(f"无法创建输出目录: {exc}", path=str(directory)) from exc
    files = BatchReportFiles(
        out_dir=directory,
        markdown=directory / BATCH_REPORT_MARKDOWN,
        html=directory / BATCH_REPORT_HTML,
        json=directory / BATCH_RESULT_JSON,
    )
    _write_text(files.markdown, render_batch_markdown(result))
    _write_text(files.html, render_batch_html(result))
    write_batch_result_json(files.json, result)
    return files


__all__ = [
    "BASELINE_REPORT_FILENAMES",
    "BASELINE_REPORT_HTML",
    "BASELINE_REPORT_MARKDOWN",
    "BASELINE_RESULT_JSON",
    "DIFF_RESULT_JSON",
    "MULTI_REPORT_FILENAMES",
    "MULTI_REPORT_HTML",
    "MULTI_REPORT_MARKDOWN",
    "MULTI_RESULT_JSON",
    "REPORT_EXCEL",
    "REPORT_FILENAMES",
    "REPORT_HTML",
    "REPORT_MARKDOWN",
    "SCHEMA_VERSION",
    "WEEKLY_REPORT_FILENAMES",
    "WEEKLY_REPORT_HTML",
    "WEEKLY_REPORT_MARKDOWN",
    "WEEKLY_RESULT_JSON",
    "BaselineReportFiles",
    "MultiReportFiles",
    "ReportFiles",
    "StoredDiffResult",
    "WeeklyReportFiles",
    "build_baseline_payload",
    "build_multi_payload",
    "build_result_payload",
    "build_weekly_payload",
    "context_from_result",
    "load_diff_result_json",
    "write_baseline_reports",
    "write_baseline_result_json",
    "write_diff_result_json",
    "write_multi_reports",
    "write_multi_result_json",
    "write_reports",
    "write_weekly_reports",
    "write_weekly_result_json",
]
