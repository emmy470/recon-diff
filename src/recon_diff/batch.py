"""v0.5 批量对账：YAML 定义多个 compare / multi 任务，逐任务执行并汇总。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from recon_diff.compare import run_compare
from recon_diff.config import (
    ReconConfig,
    format_validation_error,
    load_config,
    resolve_compare_options,
)
from recon_diff.errors import ConfigError, ReconError
from recon_diff.explain import explain_run
from recon_diff.io.blocks import parse_block_selector
from recon_diff.io.writers import (
    MULTI_REPORT_HTML,
    MULTI_REPORT_MARKDOWN,
    MULTI_RESULT_JSON,
    write_multi_reports,
    write_reports,
)
from recon_diff.multi import (
    MultiBlockResult,
    MultiInput,
    MultiResult,
    parse_multi_inputs,
    run_multi,
    run_multi_blocks,
)
from recon_diff.report import build_report

BatchCommand = Literal["compare", "multi"]
BatchStatus = Literal["ok", "differences", "error", "skipped"]
BatchTaskStatus = BatchStatus
NormalizeOp = Literal["trim", "width", "case", "number"]

_ZERO = Decimal("0")
_CENT = Decimal("0.01")
_PERCENT = Decimal("0.01")


def _format_amount(value: float, *, signed: bool = False) -> str:
    amount = Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)
    if amount == _ZERO:
        return "0.00"
    if signed and amount > _ZERO:
        return f"+{amount:.2f}"
    return f"{amount:.2f}"


def _format_ratio(value: float) -> str:
    percent = (Decimal(str(value)) * Decimal(100)).quantize(_PERCENT, rounding=ROUND_HALF_UP)
    return f"{percent:.2f}%"


def _split_columns(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _normalize_columns(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = _split_columns(value)
    elif isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
    else:
        raise ValueError("列名必须是逗号分隔字符串或列名列表")
    if not items:
        raise ValueError("不能为空")
    if len(set(items)) != len(items):
        raise ValueError("列名列表存在重复项")
    return items


def _normalize_block_columns(value: Any) -> dict[str, list[str]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError('必须是 数据块坐标 -> 列名 的映射（如 {"F4": ["sku"]}）')
    result: dict[str, list[str]] = {}
    for anchor_raw, columns_raw in value.items():
        try:
            selector = parse_block_selector(anchor_raw)
        except ValueError as exc:
            raise ValueError(f"数据块坐标无效: {exc}") from exc
        if selector.mode != "cell":
            raise ValueError(f"数据块坐标必须是 A1 形式（如 F4），收到: {anchor_raw!r}")
        if selector.canonical in result:
            raise ValueError(f"重复指定数据块: {selector.canonical}")
        if isinstance(columns_raw, str):
            columns = _split_columns(columns_raw)
        elif isinstance(columns_raw, list):
            columns = [str(item).strip() for item in columns_raw if str(item).strip()]
        else:
            raise ValueError("列名必须是逗号分隔字符串或列名列表")
        if not columns:
            raise ValueError(f"数据块 {selector.canonical} 的列名不能为空")
        if len(set(columns)) != len(columns):
            raise ValueError(f"数据块 {selector.canonical} 的列名列表存在重复项")
        result[selector.canonical] = columns
    return result


class BatchTaskConfig(BaseModel):
    """批量对账中的单个任务定义。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    command: BatchCommand = "compare"
    out: str | None = None
    key: list[str] | None = None
    value: list[str] | None = None
    abs_tolerance: float | None = Field(default=None, ge=0)
    rel_tolerance: float | None = Field(default=None, ge=0)
    null_equal: bool | None = None
    normalize: list[NormalizeOp] = Field(default_factory=list)

    # compare 专用
    config: str | None = None
    left: str | None = None
    right: str | None = None
    left_table: str | None = None
    right_table: str | None = None
    left_block: str | None = None
    right_block: str | None = None
    engine: Literal["auto", "memory", "stream"] | None = None
    key_mode: Literal["exact", "fuzzy"] | None = None
    no_explain: bool = False

    # multi 专用
    inputs: list[str] | None = None
    tables: list[str] = Field(default_factory=list)
    sheets: list[str] = Field(default_factory=list)
    blocks: list[str] = Field(default_factory=list)
    by_block: bool = False
    block_keys: dict[str, list[str]] = Field(default_factory=dict)
    block_values: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("任务名称不能为空")
        if any(separator in cleaned for separator in ("/", "\\")) or cleaned in (".", ".."):
            raise ValueError("任务名称不能包含路径分隔符，也不能是 . 或 ..")
        return cleaned

    @field_validator("out", mode="before")
    @classmethod
    def _check_out(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip().replace("\\", "/").rstrip("/")
        if not text:
            raise ValueError("out 不能为空字符串")
        if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
            raise ValueError("out 必须是相对输出目录的子目录，不能是绝对路径")
        parts = text.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError("out 不能包含 . / .. 或空路径段")
        return text

    @field_validator("key", "value", mode="before")
    @classmethod
    def _check_columns(cls, value: Any) -> list[str] | None:
        return _normalize_columns(value)

    @field_validator("left_block", "right_block", mode="before")
    @classmethod
    def _check_block(cls, value: Any) -> str | None:
        if value is None:
            return None
        try:
            return parse_block_selector(value).canonical
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("block_keys", "block_values", mode="before")
    @classmethod
    def _check_block_columns(cls, value: Any) -> dict[str, list[str]]:
        return _normalize_block_columns(value)

    @field_validator("abs_tolerance", "rel_tolerance")
    @classmethod
    def _check_tolerance(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("容差必须是有限数值")
        return value

    @field_validator("inputs")
    @classmethod
    def _check_inputs(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("inputs 的每一项都不能为空")
        return cleaned

    @field_validator("normalize")
    @classmethod
    def _check_normalize(cls, value: list[NormalizeOp]) -> list[NormalizeOp]:
        if len(set(value)) != len(value):
            raise ValueError("normalize 存在重复项")
        return value

    @model_validator(mode="after")
    def _check_command_fields(self) -> Self:
        if self.command == "compare":
            if (
                self.inputs is not None
                or self.tables
                or self.sheets
                or self.blocks
                or self.by_block
                or self.block_keys
                or self.block_values
            ):
                raise ValueError(
                    "command=compare 的任务不能使用 multi 专用字段"
                    "（inputs / tables / sheets / blocks / by_block / block_keys / block_values）"
                )
            if not self.left or not self.right:
                raise ValueError("command=compare 的任务必须提供 left 与 right")
        else:
            if (
                self.config is not None
                or self.left is not None
                or self.right is not None
                or self.left_table is not None
                or self.right_table is not None
                or self.left_block is not None
                or self.right_block is not None
                or self.engine is not None
                or self.key_mode is not None
                or self.no_explain
            ):
                raise ValueError(
                    "command=multi 的任务不能使用 compare 专用字段"
                    "（config / left / right / left_table / right_table / left_block / "
                    "right_block / engine / key_mode / no_explain）"
                )
            if not self.inputs or len(self.inputs) < 2:
                raise ValueError(
                    "command=multi 的任务必须用 inputs 提供至少 2 个参与方（NAME=PATH）"
                )
            if not self.key:
                raise ValueError("command=multi 的任务必须提供 key")
            if self.by_block and self.blocks:
                raise ValueError("by_block 不能与 blocks 同时使用")
            if (self.block_keys or self.block_values) and not self.by_block:
                raise ValueError("block_keys / block_values 仅可与 by_block 同时使用")
        return self


class BatchConfig(BaseModel):
    """批量对账 YAML 顶层结构。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    version: Literal[1] = 1
    name: str | None = None
    tasks: list[BatchTaskConfig] = Field(min_length=1)

    @field_validator("name", mode="before")
    @classmethod
    def _check_batch_name(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _check_unique_tasks(self) -> Self:
        names = [task.name for task in self.tasks]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"任务名称存在重复: {', '.join(duplicates)}")
        outs = [task.out or task.name for task in self.tasks]
        duplicate_outs = sorted({item for item in outs if outs.count(item) > 1})
        if duplicate_outs:
            raise ValueError(f"任务输出子目录存在重复: {', '.join(duplicate_outs)}")
        return self


def load_batch_config(path: str | Path) -> BatchConfig:
    """读取并校验批量对账 YAML；任何问题抛出 ConfigError（带字段路径）。"""
    file_path = Path(path)
    if not file_path.exists():
        raise ConfigError("批量对账配置文件不存在", path=str(file_path))
    if file_path.is_dir():
        raise ConfigError("批量对账配置路径是目录，不是文件", path=str(file_path))
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"批量对账配置文件不是有效的 UTF-8 文本: {exc}", path=str(file_path)
        ) from exc
    except OSError as exc:
        raise ConfigError(f"无法读取批量对账配置文件: {exc}", path=str(file_path)) from exc
    try:
        payload = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败: {exc}", path=str(file_path)) from exc
    if payload is None:
        raise ConfigError("批量对账配置文件为空", path=str(file_path))
    if not isinstance(payload, dict):
        raise ConfigError("批量对账配置文件顶层必须是映射（mapping）", path=str(file_path))
    try:
        return BatchConfig.model_validate(payload)
    except ValidationError as exc:
        raise ConfigError(
            f"配置校验失败: {format_validation_error(exc)}", path=str(file_path)
        ) from exc


@dataclass
class BatchTaskResult:
    """单个批量任务的执行结果。"""

    index: int
    name: str
    command: str
    status: BatchStatus
    exit_code: int | None
    summary: str
    error: str | None = None
    out_dir: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "command": self.command,
            "status": self.status,
            "exit_code": self.exit_code,
            "summary": self.summary,
            "error": self.error,
            "out_dir": self.out_dir,
            "metrics": dict(self.metrics),
            "files": list(self.files),
        }


@dataclass
class BatchResult:
    """批量对账的完整结果（供报告层与 JSON 使用）。"""

    name: str | None
    source: str
    fail_fast: bool
    tasks: list[BatchTaskResult]

    @property
    def total(self) -> int:
        return len(self.tasks)

    @property
    def succeeded(self) -> int:
        return sum(1 for task in self.tasks if task.status == "ok")

    @property
    def differences(self) -> int:
        return sum(1 for task in self.tasks if task.status == "differences")

    @property
    def errors(self) -> int:
        return sum(1 for task in self.tasks if task.status == "error")

    @property
    def skipped(self) -> int:
        return sum(1 for task in self.tasks if task.status == "skipped")

    @property
    def has_failures(self) -> bool:
        return self.errors > 0 or self.differences > 0

    @property
    def exit_code(self) -> int:
        if self.errors > 0:
            return 2
        if self.differences > 0:
            return 1
        return 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source": self.source,
            "fail_fast": self.fail_fast,
            "summary": {
                "total": self.total,
                "succeeded": self.succeeded,
                "differences": self.differences,
                "errors": self.errors,
                "skipped": self.skipped,
                "has_failures": self.has_failures,
                "stopped_early": self.skipped > 0,
                "exit_code": self.exit_code,
            },
            "tasks": [task.to_dict() for task in self.tasks],
        }


def _resolve_path(base_dir: Path, raw: str) -> Path:
    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate
    return (base_dir / candidate).resolve()


def _resolve_input_specs(base_dir: Path, specs: list[str]) -> list[str]:
    resolved: list[str] = []
    for spec in specs:
        text = spec.strip()
        if "=" in text:
            name, raw = (part.strip() for part in text.split("=", 1))
            if not name or not raw:
                raise ConfigError(f"inputs 格式错误: {spec!r}（应为 NAME=PATH）")
            resolved.append(f"{name}={_resolve_path(base_dir, raw)}")
        elif text:
            resolved.append(str(_resolve_path(base_dir, text)))
        else:
            raise ConfigError("inputs 的每一项都不能为空")
    return resolved


def _run_compare_task(
    task: BatchTaskConfig, base_dir: Path, out_dir: Path | None
) -> tuple[int, str, dict[str, Any]]:
    config_model: ReconConfig | None = None
    if task.config is not None:
        config_model = load_config(_resolve_path(base_dir, task.config))
    left = _resolve_path(base_dir, task.left or "")
    right = _resolve_path(base_dir, task.right or "")
    options = resolve_compare_options(
        config_model,
        left=left,
        right=right,
        left_table=task.left_table,
        right_table=task.right_table,
        left_block=task.left_block,
        right_block=task.right_block,
        engine=task.engine,
        key=list(task.key) if task.key else None,
        value=list(task.value) if task.value else None,
        abs_tolerance=task.abs_tolerance,
        rel_tolerance=task.rel_tolerance,
        null_equal=task.null_equal,
        key_mode=task.key_mode,
        normalize_add=list(task.normalize) if task.normalize else None,
        no_explain=task.no_explain,
    )
    run = run_compare(options)
    attribution = explain_run(run) if options.explain_enabled else None
    if out_dir is not None:
        write_reports(out_dir, build_report(run.result, attribution, run.context))
    result = run.result
    metrics: dict[str, Any] = {
        "diff_count": result.diff_count,
        "added": len(result.added),
        "removed": len(result.removed),
        "changed": len(result.changed),
        "total_rows_left": result.total_rows_left,
        "total_rows_right": result.total_rows_right,
        "matched_rows": result.matched_rows,
        "unchanged_rows": result.unchanged_rows,
        "total_amount_delta": result.total_amount_delta,
        "total_abs_delta": result.total_abs_delta,
        "explained_ratio": attribution.explained_ratio if attribution is not None else None,
    }
    if result.diff_count == 0:
        summary = (
            f"无差异（左 {result.total_rows_left} 行 / 右 {result.total_rows_right} 行，"
            f"匹配 {result.matched_rows} 行）"
        )
    else:
        ratio = _format_ratio(attribution.explained_ratio) if attribution is not None else "未归因"
        summary = (
            f"差异 {result.diff_count} 项（新增 {len(result.added)} / 缺失 "
            f"{len(result.removed)} / 变更 {len(result.changed)}），净差额 "
            f"{_format_amount(result.total_amount_delta, signed=True)}，解释率 {ratio}"
        )
    exit_code = 1 if result.has_differences else 0
    return exit_code, summary, metrics


def _run_multi_task(
    task: BatchTaskConfig, base_dir: Path, out_dir: Path | None
) -> tuple[int, str, dict[str, Any]]:
    resolved_inputs = _resolve_input_specs(base_dir, task.inputs or [])
    parsed_inputs: list[MultiInput] = parse_multi_inputs(
        resolved_inputs,
        tables=task.tables,
        sheets=task.sheets,
        blocks=task.blocks,
    )
    key_columns = list(task.key or [])
    value_columns = list(task.value) if task.value else None
    abs_tolerance = 0.01 if task.abs_tolerance is None else task.abs_tolerance
    rel_tolerance = 0.0 if task.rel_tolerance is None else task.rel_tolerance
    null_equal = False if task.null_equal is None else task.null_equal
    result_multi: MultiResult | MultiBlockResult
    if task.by_block:
        result_multi = run_multi_blocks(
            parsed_inputs,
            key_columns=key_columns,
            value_columns=value_columns,
            block_key_columns=task.block_keys,
            block_value_columns=task.block_values,
            abs_tolerance=abs_tolerance,
            rel_tolerance=rel_tolerance,
            null_equal=null_equal,
            normalize=list(task.normalize),
        )
    else:
        result_multi = run_multi(
            parsed_inputs,
            key_columns=key_columns,
            value_columns=value_columns,
            abs_tolerance=abs_tolerance,
            rel_tolerance=rel_tolerance,
            null_equal=null_equal,
            normalize=list(task.normalize),
        )
    if out_dir is not None:
        write_multi_reports(out_dir, result_multi)
    metrics: dict[str, Any] = {
        "total_keys": result_multi.total_keys,
        "agree_keys": result_multi.agree_keys,
        "missing_keys": result_multi.missing_keys,
        "conflict_keys": result_multi.conflict_keys,
    }
    summary = (
        f"主键 {result_multi.total_keys}：一致 {result_multi.agree_keys} / 部分缺失 "
        f"{result_multi.missing_keys} / 值冲突 {result_multi.conflict_keys}"
    )
    if isinstance(result_multi, MultiBlockResult):
        metrics.update(
            {
                "matched_blocks": len(result_multi.blocks),
                "unmatched_blocks": len(result_multi.unmatched_blocks),
            }
        )
        summary += (
            f"；同位置数据块 可比较 {len(result_multi.blocks)} / "
            f"未对齐 {len(result_multi.unmatched_blocks)}"
        )
    exit_code = 1 if result_multi.has_differences else 0
    return exit_code, summary, metrics


def _task_output_names(command: str) -> list[str]:
    if command == "compare":
        return ["report.md", "report.html", "diff.xlsx", "diff-result.json"]
    return [MULTI_REPORT_MARKDOWN, MULTI_REPORT_HTML, MULTI_RESULT_JSON]


def run_batch(
    config: BatchConfig,
    *,
    base_dir: Path,
    source: str | None = None,
    fail_fast: bool = False,
    out_root: str | Path | None = None,
) -> BatchResult:
    """逐任务执行批量对账；默认继续执行并汇总失败项，``fail_fast`` 时跳过剩余任务。"""
    root = Path(out_root) if out_root is not None else None
    results: list[BatchTaskResult] = []
    stopped = False
    for index, task in enumerate(config.tasks, start=1):
        task_dir = root / (task.out or task.name) if root is not None else None
        if stopped:
            results.append(
                BatchTaskResult(
                    index=index,
                    name=task.name,
                    command=task.command,
                    status="skipped",
                    exit_code=None,
                    summary="因 --fail-fast 跳过",
                )
            )
            continue
        try:
            if task.command == "compare":
                exit_code, summary, metrics = _run_compare_task(task, base_dir, task_dir)
            else:
                exit_code, summary, metrics = _run_multi_task(task, base_dir, task_dir)
            status: BatchStatus = "ok" if exit_code == 0 else "differences"
            results.append(
                BatchTaskResult(
                    index=index,
                    name=task.name,
                    command=task.command,
                    status=status,
                    exit_code=exit_code,
                    summary=summary,
                    out_dir=str(task_dir) if task_dir is not None else None,
                    metrics=metrics,
                    files=_task_output_names(task.command) if task_dir is not None else [],
                )
            )
            if exit_code != 0 and fail_fast:
                stopped = True
        except ReconError as exc:
            results.append(
                BatchTaskResult(
                    index=index,
                    name=task.name,
                    command=task.command,
                    status="error",
                    exit_code=2,
                    summary=f"错误：{exc}",
                    error=str(exc),
                )
            )
            if fail_fast:
                stopped = True
        except OSError as exc:
            message = f"文件读写失败: {exc}"
            results.append(
                BatchTaskResult(
                    index=index,
                    name=task.name,
                    command=task.command,
                    status="error",
                    exit_code=2,
                    summary=f"错误：{message}",
                    error=message,
                )
            )
            if fail_fast:
                stopped = True
    return BatchResult(
        name=config.name,
        source=source or "",
        fail_fast=fail_fast,
        tasks=results,
    )
