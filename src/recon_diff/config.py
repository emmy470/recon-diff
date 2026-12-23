"""recon-diff.yaml 配置解析、校验，以及 CLI 参数与配置的合并（CLI 显式参数优先）。"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator

from recon_diff.errors import ConfigError
from recon_diff.io.blocks import parse_block_selector
from recon_diff.models import DEFAULT_RULES, ExplainContext, ExplainSettings

NormalizeOp = Literal["trim", "width", "case", "number"]
NORMALIZE_OPS: tuple[str, ...] = ("trim", "width", "case", "number")
KEY_MODES: tuple[str, ...] = ("exact", "fuzzy")
ENGINE_MODES: tuple[str, ...] = ("auto", "memory", "stream")


def _validate_timezone(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"未知时区: {value}") from exc
    return value


def _validate_column_list(value: list[str] | None, *, allow_none: bool) -> list[str] | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError("不能为空")
    cleaned = [str(item).strip() for item in value]
    if any(not item for item in cleaned):
        raise ValueError("列名不能为空字符串")
    if len(set(cleaned)) != len(cleaned):
        raise ValueError("列名列表存在重复项")
    return cleaned


class SideConfig(BaseModel):
    """单侧（left / right）的读取与口径声明。"""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    file: str | None = None
    sheet: str | int | None = None
    table: str | None = None
    block: str | None = None
    encoding: str | None = None
    delimiter: str | None = None
    time_column: str | None = None
    timezone: str | None = None
    filters: list[str] = Field(default_factory=list)
    currency_column: str | None = None
    value_columns: list[str] | None = None

    @field_validator(
        "name",
        "file",
        "table",
        "encoding",
        "timezone",
        "time_column",
        "currency_column",
        mode="before",
    )
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str | None) -> str | None:
        return _validate_timezone(value)

    @field_validator("delimiter", mode="before")
    @classmethod
    def _check_delimiter(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            if value.strip().lower() in {"\\t", "tab"}:
                return "\t"
            if value in "\r\n":
                raise ValueError("delimiter 不能是换行符")
            if len(value) != 1:
                raise ValueError("delimiter 必须是单个字符，例如 ','、';' 或 '\\t'")
        return value

    @field_validator("block", mode="before")
    @classmethod
    def _check_block(cls, value: Any) -> str | None:
        if value is None:
            return None
        try:
            return parse_block_selector(value).canonical
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("value_columns")
    @classmethod
    def _check_value_columns(cls, value: list[str] | None) -> list[str] | None:
        cleaned = _validate_column_list(value, allow_none=True)
        if cleaned is not None and not cleaned:
            raise ValueError(
                "value_columns 不能为空列表；留空表示与对侧同位置配对或自动取全部公共列"
            )
        return cleaned


class KeyConfig(BaseModel):
    """主键声明：列、匹配模式与归一化操作。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    columns: list[str] = Field(min_length=1)
    mode: Literal["exact", "fuzzy"] = "exact"
    normalize: list[NormalizeOp] = Field(default_factory=list)

    @field_validator("columns")
    @classmethod
    def _check_columns(cls, value: list[str]) -> list[str]:
        cleaned = _validate_column_list(value, allow_none=False)
        assert cleaned is not None
        return cleaned

    @field_validator("normalize")
    @classmethod
    def _check_normalize(cls, value: list[NormalizeOp]) -> list[NormalizeOp]:
        if len(set(value)) != len(value):
            raise ValueError("normalize 存在重复项")
        return value


class ComparisonConfig(BaseModel):
    """值比较参数：容差、空值策略与舍入位数。"""

    model_config = ConfigDict(extra="forbid")

    abs_tolerance: float = Field(default=0.01, ge=0)
    rel_tolerance: float = Field(default=0.0, ge=0)
    pct_tolerance: float = Field(default=0.0, ge=0)
    null_equal: bool = False
    decimal_places: int | None = Field(default=2, ge=0, le=12)

    @field_validator("abs_tolerance", "rel_tolerance", "pct_tolerance")
    @classmethod
    def _check_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("容差必须是有限数值")
        return value


class ExplainConfig(BaseModel):
    """归因引擎参数。"""

    model_config = ConfigDict(extra="forbid")

    plugins: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=lambda: list(DEFAULT_RULES))
    top_k: int = Field(default=10, ge=1, le=100)
    cutoff: str | None = None
    exchange_rates: dict[str, float] = Field(default_factory=dict)
    base_currency: str | None = None
    min_share: float = Field(default=0.6, gt=0, le=1)
    rounding_cap: float | None = Field(default=None, gt=0)
    boundary_minutes: int = Field(default=15, ge=0, le=180)

    @field_validator("base_currency", mode="before")
    @classmethod
    def _check_base_currency(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("plugins")
    @classmethod
    def _check_plugins(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            name = item.strip()
            if not name:
                raise ValueError("插件名不能为空")
            if any(character.isspace() for character in name):
                raise ValueError(f"插件名不能包含空白字符: {item!r}")
            if name in DEFAULT_RULES:
                raise ValueError(f"插件名与内置规则冲突: {name}")
            cleaned.append(name)
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("plugins 存在重复项")
        return cleaned

    @field_validator("rules")
    @classmethod
    def _check_rules(cls, value: list[str], info: ValidationInfo) -> list[str]:
        enabled_plugins = list(info.data.get("plugins", []))
        available = list(DEFAULT_RULES) + [
            name for name in enabled_plugins if name not in DEFAULT_RULES
        ]
        unknown = [rule for rule in value if rule not in available]
        if unknown:
            plugin_hint = f"；已启用插件: {', '.join(enabled_plugins)}" if enabled_plugins else ""
            raise ValueError(
                f"未知归因规则: {', '.join(unknown)}（可选: {', '.join(available)}）{plugin_hint}"
            )
        if len(set(value)) != len(value):
            raise ValueError("rules 存在重复项")
        return value

    @field_validator("cutoff")
    @classmethod
    def _check_cutoff(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            dt.datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(
                "cutoff 必须是 ISO 8601 时间，例如 '2026-11-01 23:59:00' 或 '2026-11-01T23:59:00'"
            ) from exc
        return value

    @field_validator("exchange_rates")
    @classmethod
    def _check_rates(cls, value: dict[str, float]) -> dict[str, float]:
        cleaned: dict[str, float] = {}
        for code, rate in value.items():
            key = str(code).strip().upper()
            if not key:
                raise ValueError("exchange_rates 的币种代码不能为空")
            if not math.isfinite(rate) or rate <= 0:
                raise ValueError(f"exchange_rates.{code} 必须大于 0")
            cleaned[key] = float(rate)
        return cleaned

    def to_settings(self) -> ExplainSettings:
        return ExplainSettings(
            rules=list(self.rules),
            plugins=list(self.plugins),
            top_k=self.top_k,
            cutoff=self.cutoff,
            exchange_rates=dict(self.exchange_rates),
            base_currency=self.base_currency.upper() if self.base_currency else None,
            min_share=self.min_share,
            rounding_cap=self.rounding_cap,
            boundary_minutes=self.boundary_minutes,
        )


class ReconConfig(BaseModel):
    """recon-diff.yaml 顶层配置。"""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    engine: Literal["auto", "memory", "stream"] = "auto"
    left: SideConfig = Field(default_factory=SideConfig)
    right: SideConfig = Field(default_factory=SideConfig)
    key: KeyConfig | None = None
    comparison: ComparisonConfig = Field(default_factory=ComparisonConfig)
    explain: ExplainConfig = Field(default_factory=ExplainConfig)


def format_validation_error(exc: ValidationError) -> str:
    """把 pydantic 校验错误格式化为「字段路径: 原因」列表。"""
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ())) or "(root)"
        message = str(error.get("msg", "无效值"))
        prefix = "Value error, "
        if message.startswith(prefix):
            message = message[len(prefix) :]
        parts.append(f"{location}: {message}")
    return "; ".join(parts)


def load_config(path: str | Path) -> ReconConfig:
    """读取并校验 YAML 配置；任何问题抛出 ConfigError（带字段路径）。"""
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(f"配置文件不存在: {config_path}")
    try:
        text = config_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(f"配置文件不是有效的 UTF-8 文本: {exc}", path=str(config_path)) from exc
    try:
        payload = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败: {exc}", path=str(config_path)) from exc
    if payload is None:
        raise ConfigError("配置文件为空", path=str(config_path))
    if not isinstance(payload, dict):
        raise ConfigError("配置文件顶层必须是映射（mapping）", path=str(config_path))
    try:
        return ReconConfig.model_validate(payload)
    except ValidationError as exc:
        raise ConfigError(
            f"配置校验失败: {format_validation_error(exc)}", path=str(config_path)
        ) from exc


@dataclass
class CompareOptions:
    """合并了配置文件与 CLI 参数后的对账运行参数。"""

    left_file: Path
    right_file: Path
    left_name: str
    right_name: str
    left_sheet: str | int | None = None
    right_sheet: str | int | None = None
    left_source_table: str | None = None
    right_source_table: str | None = None
    left_block: str = "auto"
    right_block: str = "auto"
    left_encoding: str | None = None
    right_encoding: str | None = None
    left_delimiter: str | None = None
    right_delimiter: str | None = None
    key_columns: list[str] = field(default_factory=list)
    key_mode: str = "exact"
    normalize: list[str] = field(default_factory=list)
    left_time_column: str | None = None
    right_time_column: str | None = None
    left_timezone: str | None = None
    right_timezone: str | None = None
    left_currency_column: str | None = None
    right_currency_column: str | None = None
    left_filters: list[str] = field(default_factory=list)
    right_filters: list[str] = field(default_factory=list)
    left_value_columns: list[str] | None = None
    right_value_columns: list[str] | None = None
    abs_tolerance: float = 0.01
    rel_tolerance: float = 0.0
    null_equal: bool = False
    decimal_places: int | None = 2
    explain: ExplainSettings = field(default_factory=ExplainSettings)
    explain_enabled: bool = True
    engine: str = "auto"


def resolve_compare_options(
    config: ReconConfig | None,
    *,
    left: Path,
    right: Path,
    left_table: str | None = None,
    right_table: str | None = None,
    left_block: str | None = None,
    right_block: str | None = None,
    engine: str | None = None,
    key: list[str] | None = None,
    value: list[str] | None = None,
    abs_tolerance: float | None = None,
    rel_tolerance: float | None = None,
    pct_tolerance: float | None = None,
    null_equal: bool | None = None,
    key_mode: str | None = None,
    normalize_add: list[str] | None = None,
    no_explain: bool = False,
) -> CompareOptions:
    """按「CLI 显式参数 > 配置文件 > 默认值」的优先级合并参数。"""
    comparison = config.comparison if config else ComparisonConfig()
    key_cfg = config.key if config else None
    left_cfg = config.left if config else SideConfig()
    right_cfg = config.right if config else SideConfig()
    explain_settings = config.explain.to_settings() if config else ExplainSettings()

    key_columns = list(key) if key else (list(key_cfg.columns) if key_cfg else [])
    key_columns = [column.strip() for column in key_columns if column.strip()]
    if not key_columns:
        raise ConfigError("缺少主键列：请通过 --key 指定，或在配置文件的 key.columns 中声明")
    if len(set(key_columns)) != len(key_columns):
        raise ConfigError(f"主键列存在重复项: {', '.join(key_columns)}")

    mode = key_mode or (key_cfg.mode if key_cfg else "exact")
    if mode not in KEY_MODES:
        raise ConfigError(f"--key-mode 只能是 {' 或 '.join(KEY_MODES)}，收到: {mode}")

    normalize: list[str] = []
    for op in list(key_cfg.normalize if key_cfg else []) + list(normalize_add or []):
        if op not in NORMALIZE_OPS:
            raise ConfigError(f"未知归一化操作: {op}（可选: {', '.join(NORMALIZE_OPS)}）")
        if op not in normalize:
            normalize.append(op)

    left_values: list[str] | None
    right_values: list[str] | None
    if value:
        cli_values = [item.strip() for item in value if item.strip()]
        if not cli_values:
            raise ConfigError("--value 不能为空")
        left_values = cli_values
        right_values = list(cli_values)
    elif left_cfg.value_columns is not None or right_cfg.value_columns is not None:
        if left_cfg.value_columns is None or right_cfg.value_columns is None:
            missing = (
                "left.value_columns" if left_cfg.value_columns is None else "right.value_columns"
            )
            raise ConfigError(
                f"配置校验失败: {missing}: 左右两侧必须同时声明 value_columns（或都留空自动推断）"
            )
        if len(left_cfg.value_columns) != len(right_cfg.value_columns):
            raise ConfigError(
                "配置校验失败: left.value_columns / right.value_columns: 数量必须一致"
                f"（左 {len(left_cfg.value_columns)} 列，右 {len(right_cfg.value_columns)} 列）"
            )
        left_values = list(left_cfg.value_columns)
        right_values = list(right_cfg.value_columns)
    else:
        left_values = None
        right_values = None

    abs_tol = comparison.abs_tolerance if abs_tolerance is None else abs_tolerance
    rel_tol = comparison.rel_tolerance if rel_tolerance is None else rel_tolerance
    pct_tol = comparison.pct_tolerance if pct_tolerance is None else pct_tolerance
    for label, number in (
        ("abs_tolerance", abs_tol),
        ("rel_tolerance", rel_tol),
        ("pct_tolerance", pct_tol),
    ):
        if not math.isfinite(number) or number < 0:
            raise ConfigError(f"{label} 必须是 ≥ 0 的有限数值，收到: {number}")
    effective_rel = max(rel_tol, pct_tol / 100.0)

    left_source_table: str | None
    if left_table is not None:
        left_source_table = left_table.strip()
        if not left_source_table:
            raise ConfigError("--left-table 不能为空")
    else:
        left_source_table = left_cfg.table
    right_source_table: str | None
    if right_table is not None:
        right_source_table = right_table.strip()
        if not right_source_table:
            raise ConfigError("--right-table 不能为空")
    else:
        right_source_table = right_cfg.table

    def resolve_block(cli_value: str | None, config_value: str | None, option: str) -> str:
        if cli_value is not None:
            if not cli_value.strip():
                raise ConfigError(f"{option} 不能为空")
            try:
                return parse_block_selector(cli_value).canonical
            except ValueError as exc:
                raise ConfigError(f"{option}: {exc}") from exc
        if config_value is not None:
            return config_value
        return "auto"

    left_block_value = resolve_block(left_block, left_cfg.block, "--left-block")
    right_block_value = resolve_block(right_block, right_cfg.block, "--right-block")

    engine_value: str = config.engine if config else "auto"
    if engine is not None:
        engine_value = engine.strip().lower()
    if engine_value not in ENGINE_MODES:
        raise ConfigError(f"engine 只能是 {' / '.join(ENGINE_MODES)}，收到: {engine_value}")

    return CompareOptions(
        left_file=Path(left),
        right_file=Path(right),
        left_name=left_cfg.name or Path(left).stem,
        right_name=right_cfg.name or Path(right).stem,
        left_sheet=left_cfg.sheet,
        right_sheet=right_cfg.sheet,
        left_source_table=left_source_table,
        right_source_table=right_source_table,
        left_block=left_block_value,
        right_block=right_block_value,
        left_encoding=left_cfg.encoding,
        right_encoding=right_cfg.encoding,
        left_delimiter=left_cfg.delimiter,
        right_delimiter=right_cfg.delimiter,
        key_columns=key_columns,
        key_mode=mode,
        normalize=normalize,
        left_time_column=left_cfg.time_column,
        right_time_column=right_cfg.time_column,
        left_timezone=left_cfg.timezone,
        right_timezone=right_cfg.timezone,
        left_currency_column=left_cfg.currency_column,
        right_currency_column=right_cfg.currency_column,
        left_filters=list(left_cfg.filters),
        right_filters=list(right_cfg.filters),
        left_value_columns=left_values,
        right_value_columns=right_values,
        abs_tolerance=abs_tol,
        rel_tolerance=effective_rel,
        null_equal=comparison.null_equal if null_equal is None else null_equal,
        decimal_places=comparison.decimal_places,
        explain=explain_settings,
        explain_enabled=not no_explain,
        engine=engine_value,
    )


def build_explain_context(
    options: CompareOptions,
    *,
    value_pairs: list[Any],
    left_profile: Any,
    right_profile: Any,
    left_columns: list[str],
    right_columns: list[str],
) -> ExplainContext:
    """从已完成比对的参数构造归因上下文（供 compare 与 diff-result.json 使用）。"""
    return ExplainContext(
        left_name=options.left_name,
        right_name=options.right_name,
        key_columns=list(options.key_columns),
        value_pairs=list(value_pairs),
        time_column_left=options.left_time_column,
        time_column_right=options.right_time_column,
        timezone_left=options.left_timezone,
        timezone_right=options.right_timezone,
        currency_column_left=options.left_currency_column,
        currency_column_right=options.right_currency_column,
        filters_left=list(options.left_filters),
        filters_right=list(options.right_filters),
        abs_tolerance=options.abs_tolerance,
        rel_tolerance=options.rel_tolerance,
        decimal_places=options.decimal_places,
        settings=options.explain,
        left_profile=left_profile,
        right_profile=right_profile,
        left_columns=list(left_columns),
        right_columns=list(right_columns),
    )


def apply_config_to_context(context: ExplainContext, config: ReconConfig) -> ExplainContext:
    """explain 命令：用显式传入的配置覆盖已保存上下文里的归因参数与口径声明。"""
    left = config.left
    right = config.right
    return replace(
        context,
        time_column_left=left.time_column or context.time_column_left,
        time_column_right=right.time_column or context.time_column_right,
        timezone_left=left.timezone or context.timezone_left,
        timezone_right=right.timezone or context.timezone_right,
        currency_column_left=left.currency_column or context.currency_column_left,
        currency_column_right=right.currency_column or context.currency_column_right,
        filters_left=list(left.filters) if left.filters else context.filters_left,
        filters_right=list(right.filters) if right.filters else context.filters_right,
        settings=config.explain.to_settings(),
    )
