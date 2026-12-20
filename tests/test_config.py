from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

import recon_diff
from recon_diff.config import (
    ReconConfig,
    apply_config_to_context,
    build_explain_context,
    load_config,
    resolve_compare_options,
)
from recon_diff.errors import ConfigError, ReconError
from recon_diff.models import (
    DEFAULT_RULES,
    ExplainContext,
    ExplainSettings,
    SideProfile,
    ValuePair,
)

TEMPLATE = Path(recon_diff.__file__).with_name("templates") / "recon-diff.yaml.tpl"


def _write_yaml(tmp_path: Path, payload: Any, name: str = "recon-diff.yaml") -> Path:
    path = tmp_path / name
    path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path


def _cfg(**overrides: Any) -> ReconConfig:
    payload: dict[str, Any] = {"version": 1}
    payload.update(overrides)
    return ReconConfig.model_validate(payload)


def _opts(config: ReconConfig | None = None, **kwargs: Any) -> Any:
    kwargs.setdefault("left", Path("left.csv"))
    kwargs.setdefault("right", Path("right.csv"))
    return resolve_compare_options(config, **kwargs)


def test_template_loads_with_expected_values() -> None:
    config = load_config(TEMPLATE)

    assert config.version == 1
    assert config.left.name == "左表（BI 导出）"
    assert config.left.file == "left.csv"
    assert config.left.time_column == "created_at"
    assert config.left.timezone == "Asia/Shanghai"
    assert config.left.currency_column == "currency"
    assert config.left.value_columns == ["amount"]
    assert config.left.filters == ["status in ('PAID','SHIPPED','REFUNDED')"]
    assert config.right.time_column == "pay_time"
    assert config.right.value_columns == ["pay_amount"]
    assert config.right.filters == ["status in ('PAID','SHIPPED')"]
    assert config.key is not None
    assert config.key.columns == ["order_id"]
    assert config.key.mode == "exact"
    assert config.key.normalize == ["trim", "width", "case"]
    assert config.comparison.abs_tolerance == 0.01
    assert config.comparison.rel_tolerance == 0.0
    assert config.comparison.pct_tolerance == 0.0
    assert config.comparison.null_equal is False
    assert config.comparison.decimal_places == 2
    assert config.explain.rules == list(DEFAULT_RULES)
    assert config.explain.top_k == 10
    assert config.explain.min_share == 0.6
    assert config.explain.boundary_minutes == 15
    assert config.explain.cutoff is None
    assert config.explain.exchange_rates == {}
    assert config.explain.base_currency is None


def test_error_hierarchy_and_exit_code() -> None:
    error = ConfigError("坏配置", path="recon-diff.yaml")

    assert isinstance(error, ReconError)
    assert error.exit_code == 2
    assert str(error) == "recon-diff.yaml: 坏配置"
    assert str(ConfigError("无路径")) == "无路径"


def test_missing_config_file(tmp_path: Path) -> None:
    missing = tmp_path / "nope.yaml"

    with pytest.raises(ConfigError) as exc_info:
        load_config(missing)

    assert "配置文件不存在" in str(exc_info.value)
    assert str(missing) in str(exc_info.value)


@pytest.mark.parametrize("content", ["", "   \n\n", "# 只有注释\n"])
def test_empty_config_file(tmp_path: Path, content: str) -> None:
    path = tmp_path / "empty.yaml"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_config(path)

    assert "配置文件为空" in str(exc_info.value)
    assert exc_info.value.path == str(path)


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("- a\n- b\n", "顶层必须是映射"),
        ("just a string\n", "顶层必须是映射"),
        ("left: [\n", "YAML 解析失败"),
    ],
)
def test_invalid_top_level_or_yaml(tmp_path: Path, content: str, fragment: str) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_config(path)

    assert fragment in str(exc_info.value)
    assert exc_info.value.path == str(path)


def test_non_utf8_config_file(tmp_path: Path) -> None:
    path = tmp_path / "gbk.yaml"
    path.write_bytes("version: 1\n# 中文注释\n".encode("gbk"))

    with pytest.raises(ConfigError) as exc_info:
        load_config(path)

    assert "不是有效的 UTF-8" in str(exc_info.value)


def test_utf8_bom_config_file_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "bom.yaml"
    path.write_bytes(b"\xef\xbb\xbf" + b"version: 1\nkey:\n  columns: [id]\n")

    config = load_config(path)

    assert config.key is not None
    assert config.key.columns == ["id"]


@pytest.mark.parametrize(
    ("payload", "field_path"),
    [
        ({"version": 1, "extra": 1}, "extra"),
        ({"version": 1, "left": {"bogus": 1}}, "left.bogus"),
        ({"version": 1, "right": {"value_column": ["amount"]}}, "right.value_column"),
        ({"version": 1, "key": {"columns": ["id"], "unknown": True}}, "key.unknown"),
        ({"version": 1, "comparison": {"tolerance": 0.1}}, "comparison.tolerance"),
        ({"version": 1, "explain": {"top": 5}}, "explain.top"),
    ],
)
def test_unknown_fields_report_field_path(
    tmp_path: Path, payload: dict[str, Any], field_path: str
) -> None:
    path = _write_yaml(tmp_path, payload)

    with pytest.raises(ConfigError) as exc_info:
        load_config(path)

    message = str(exc_info.value)
    assert message.startswith(f"{path}: ")
    assert "配置校验失败" in message
    assert f"{field_path}:" in message
    assert "Extra inputs are not permitted" in message


@pytest.mark.parametrize(
    ("payload", "field_path", "fragment"),
    [
        ({"version": 2}, "version", ""),
        ({"comparison": {"abs_tolerance": -0.1}}, "comparison.abs_tolerance", ""),
        ({"comparison": {"rel_tolerance": -1}}, "comparison.rel_tolerance", ""),
        ({"comparison": {"pct_tolerance": -0.01}}, "comparison.pct_tolerance", ""),
        ({"comparison": {"abs_tolerance": float("nan")}}, "comparison.abs_tolerance", ""),
        ({"comparison": {"decimal_places": 13}}, "comparison.decimal_places", ""),
        ({"comparison": {"decimal_places": -1}}, "comparison.decimal_places", ""),
        ({"explain": {"rules": ["time_window", "magic"]}}, "explain.rules", "未知归因规则: magic"),
        ({"explain": {"rules": ["grain", "grain"]}}, "explain.rules", "重复"),
        ({"explain": {"min_share": 0}}, "explain.min_share", ""),
        ({"explain": {"min_share": 1.01}}, "explain.min_share", ""),
        ({"explain": {"top_k": 0}}, "explain.top_k", ""),
        ({"explain": {"cutoff": "2026/11/01 23:59"}}, "explain.cutoff", "ISO 8601"),
        (
            {"explain": {"exchange_rates": {"USD": 0}}},
            "explain.exchange_rates",
            "exchange_rates.USD 必须大于 0",
        ),
        (
            {"explain": {"exchange_rates": {"USD": -7.1}}},
            "explain.exchange_rates",
            "exchange_rates.USD 必须大于 0",
        ),
        ({"explain": {"rounding_cap": 0}}, "explain.rounding_cap", ""),
        ({"explain": {"boundary_minutes": 181}}, "explain.boundary_minutes", ""),
        ({"left": {"timezone": "Mars/Olympus"}}, "left.timezone", "未知时区"),
        ({"right": {"timezone": "Not/AZone"}}, "right.timezone", "未知时区"),
        ({"left": {"delimiter": "ab"}}, "left.delimiter", "单个字符"),
        ({"left": {"delimiter": "\n"}}, "left.delimiter", "换行符"),
        ({"left": {"value_columns": []}}, "left.value_columns", "不能为空列表"),
        (
            {"left": {"value_columns": ["amount", "amount"]}},
            "left.value_columns",
            "重复",
        ),
        (
            {"left": {"value_columns": ["amount", " "]}},
            "left.value_columns",
            "不能为空字符串",
        ),
        ({"key": {"columns": []}}, "key.columns", ""),
        ({"key": {"columns": ["id", " id "]}}, "key.columns", "重复"),
        ({"key": {"columns": ["id"], "mode": "regex"}}, "key.mode", ""),
        (
            {"key": {"columns": ["id"], "normalize": ["trim", "lower"]}},
            "key.normalize.1",
            "Input should be 'trim'",
        ),
        ({"key": {"columns": ["id"], "normalize": ["trim", "trim"]}}, "key.normalize", "重复"),
    ],
)
def test_validation_errors_report_field_path(
    tmp_path: Path, payload: dict[str, Any], field_path: str, fragment: str
) -> None:
    path = _write_yaml(tmp_path, payload)

    with pytest.raises(ConfigError) as exc_info:
        load_config(path)

    message = str(exc_info.value)
    assert "配置校验失败" in message
    assert f"{field_path}:" in message
    assert "Value error" not in message
    if fragment:
        assert fragment in message


def test_valid_full_config_normalizes_values(tmp_path: Path) -> None:
    payload: dict[str, Any] = {
        "version": 1,
        "left": {
            "name": "  BI 导出 ",
            "file": " left.csv ",
            "encoding": " utf-8 ",
            "timezone": " Asia/Shanghai ",
            "time_column": " created_at ",
            "currency_column": " currency ",
            "delimiter": "\\t",
            "filters": ["status != 'CANCELLED'"],
            "value_columns": [" amount ", "fee"],
        },
        "right": {
            "name": "   ",
            "sheet": 1,
            "delimiter": "\t",
            "time_column": "   ",
            "value_columns": ["pay_amount", "pay_fee"],
        },
        "key": {
            "columns": [" order_id ", "shop_id"],
            "mode": "fuzzy",
            "normalize": ["trim", "width", "case", "number"],
        },
        "comparison": {
            "abs_tolerance": 0,
            "rel_tolerance": 0.001,
            "pct_tolerance": 0.5,
            "null_equal": True,
            "decimal_places": None,
        },
        "explain": {
            "rules": ["grain", "rounding"],
            "top_k": 3,
            "cutoff": "2026-11-01T23:59:00",
            "exchange_rates": {"usd": 7.1, " eur ": 7.8},
            "base_currency": " cny ",
            "min_share": 0.8,
            "rounding_cap": 0.5,
            "boundary_minutes": 0,
        },
    }

    config = load_config(_write_yaml(tmp_path, payload))

    assert config.left.name == "BI 导出"
    assert config.left.file == "left.csv"
    assert config.left.encoding == "utf-8"
    assert config.left.timezone == "Asia/Shanghai"
    assert config.left.time_column == "created_at"
    assert config.left.currency_column == "currency"
    assert config.left.delimiter == "\t"
    assert config.left.value_columns == ["amount", "fee"]
    assert config.right.name is None
    assert config.right.sheet == 1
    assert config.right.delimiter == "\t"
    assert config.right.time_column is None
    assert config.right.value_columns == ["pay_amount", "pay_fee"]
    assert config.key is not None
    assert config.key.columns == ["order_id", "shop_id"]
    assert config.key.mode == "fuzzy"
    assert config.key.normalize == ["trim", "width", "case", "number"]
    assert config.comparison.abs_tolerance == 0
    assert config.comparison.rel_tolerance == 0.001
    assert config.comparison.pct_tolerance == 0.5
    assert config.comparison.null_equal is True
    assert config.comparison.decimal_places is None
    assert config.explain.rules == ["grain", "rounding"]
    assert config.explain.top_k == 3
    assert config.explain.cutoff == "2026-11-01T23:59:00"
    assert config.explain.exchange_rates == {"USD": 7.1, "EUR": 7.8}
    assert config.explain.base_currency == "cny"
    assert config.explain.min_share == 0.8
    assert config.explain.rounding_cap == 0.5
    assert config.explain.boundary_minutes == 0

    settings = config.explain.to_settings()
    assert settings.base_currency == "CNY"
    assert settings.exchange_rates == {"USD": 7.1, "EUR": 7.8}
    assert settings.rules == ["grain", "rounding"]


@pytest.mark.parametrize("raw_delimiter", ["\t", "\\t", "tab", "TAB"])
def test_tab_delimiter_aliases(tmp_path: Path, raw_delimiter: str) -> None:
    config = load_config(_write_yaml(tmp_path, {"left": {"delimiter": raw_delimiter}}))
    assert config.left.delimiter == "\t"


def test_blank_timezone_becomes_none(tmp_path: Path) -> None:
    payload = {"left": {"timezone": "   "}, "right": {"timezone": ""}}
    config = load_config(_write_yaml(tmp_path, payload))
    assert config.left.timezone is None
    assert config.right.timezone is None


# ---------------------------------------------------------------------------
# resolve_compare_options
# ---------------------------------------------------------------------------


def test_resolve_requires_key_column() -> None:
    with pytest.raises(ConfigError, match="缺少主键列"):
        _opts()

    with pytest.raises(ConfigError, match="缺少主键列"):
        _opts(_cfg(), key=[" ", ""])


def test_resolve_defaults_without_config() -> None:
    options = _opts(key=["order_id"])

    assert options.left_file == Path("left.csv")
    assert options.right_file == Path("right.csv")
    assert options.left_name == "left"
    assert options.right_name == "right"
    assert options.key_columns == ["order_id"]
    assert options.key_mode == "exact"
    assert options.normalize == []
    assert options.left_value_columns is None
    assert options.right_value_columns is None
    assert options.abs_tolerance == 0.01
    assert options.rel_tolerance == 0.0
    assert options.null_equal is False
    assert options.decimal_places == 2
    assert options.explain_enabled is True
    assert options.explain == ExplainSettings()
    assert options.left_time_column is None
    assert options.right_currency_column is None
    assert options.left_filters == []


def test_resolve_reads_config_values() -> None:
    config = _cfg(
        left={
            "name": "BI 导出",
            "sheet": "明细",
            "encoding": "gbk",
            "delimiter": ";",
            "time_column": "created_at",
            "timezone": "Asia/Shanghai",
            "filters": ["status != 'CANCELLED'"],
            "currency_column": "currency",
            "value_columns": ["amount", "fee"],
        },
        right={
            "name": "数仓 ADS",
            "sheet": 0,
            "time_column": "pay_time",
            "timezone": "UTC",
            "filters": ["status in ('PAID','SHIPPED')"],
            "currency_column": "curr",
            "value_columns": ["pay_amount", "pay_fee"],
        },
        key={"columns": ["order_id"], "mode": "fuzzy", "normalize": ["trim", "width"]},
        comparison={
            "abs_tolerance": 0.05,
            "rel_tolerance": 0.001,
            "pct_tolerance": 2.0,
            "null_equal": True,
            "decimal_places": 4,
        },
        explain={
            "rules": ["grain", "rounding"],
            "top_k": 5,
            "cutoff": "2026-11-01 23:59:00",
            "exchange_rates": {"usd": 7.1},
            "base_currency": "cny",
            "min_share": 0.75,
            "rounding_cap": 0.3,
            "boundary_minutes": 30,
        },
    )

    options = _opts(config)

    assert options.left_name == "BI 导出"
    assert options.right_name == "数仓 ADS"
    assert options.left_sheet == "明细"
    assert options.right_sheet == 0
    assert options.left_encoding == "gbk"
    assert options.right_encoding is None
    assert options.left_delimiter == ";"
    assert options.right_delimiter is None
    assert options.key_columns == ["order_id"]
    assert options.key_mode == "fuzzy"
    assert options.normalize == ["trim", "width"]
    assert options.left_time_column == "created_at"
    assert options.right_time_column == "pay_time"
    assert options.left_timezone == "Asia/Shanghai"
    assert options.right_timezone == "UTC"
    assert options.left_currency_column == "currency"
    assert options.right_currency_column == "curr"
    assert options.left_filters == ["status != 'CANCELLED'"]
    assert options.right_filters == ["status in ('PAID','SHIPPED')"]
    assert options.left_value_columns == ["amount", "fee"]
    assert options.right_value_columns == ["pay_amount", "pay_fee"]
    assert options.abs_tolerance == 0.05
    assert options.rel_tolerance == pytest.approx(0.02)
    assert options.null_equal is True
    assert options.decimal_places == 4
    assert options.explain_enabled is True
    assert options.explain.rules == ["grain", "rounding"]
    assert options.explain.top_k == 5
    assert options.explain.cutoff == "2026-11-01 23:59:00"
    assert options.explain.exchange_rates == {"USD": 7.1}
    assert options.explain.base_currency == "CNY"
    assert options.explain.min_share == 0.75
    assert options.explain.rounding_cap == 0.3
    assert options.explain.boundary_minutes == 30


def test_cli_arguments_override_config() -> None:
    config = _cfg(
        left={"name": "BI", "value_columns": ["amount", "fee"], "time_column": "created_at"},
        right={"name": "ADS", "value_columns": ["pay_amount", "pay_fee"]},
        key={"columns": ["order_id"], "mode": "fuzzy", "normalize": ["trim", "width"]},
        comparison={
            "abs_tolerance": 0.05,
            "rel_tolerance": 0.01,
            "pct_tolerance": 1.0,
            "null_equal": True,
            "decimal_places": 4,
        },
        explain={"top_k": 5, "rules": ["grain"]},
    )

    options = _opts(
        config,
        left=Path("a/b/left_export.csv"),
        right=Path("c/right_export.xlsx"),
        key=[" shop_id "],
        value=["gmv", "fee"],
        abs_tolerance=0.5,
        rel_tolerance=0.02,
        pct_tolerance=0.5,
        null_equal=False,
        key_mode="exact",
        normalize_add=["case", "trim"],
        no_explain=True,
    )

    assert options.left_file == Path("a/b/left_export.csv")
    assert options.right_file == Path("c/right_export.xlsx")
    assert options.left_name == "BI"
    assert options.right_name == "ADS"
    assert options.key_columns == ["shop_id"]
    assert options.key_mode == "exact"
    assert options.normalize == ["trim", "width", "case"]
    assert options.left_value_columns == ["gmv", "fee"]
    assert options.right_value_columns == ["gmv", "fee"]
    assert options.abs_tolerance == 0.5
    assert options.rel_tolerance == pytest.approx(0.02)
    assert options.null_equal is False
    assert options.explain_enabled is False
    assert options.decimal_places == 4
    assert options.explain.top_k == 5


def test_pct_tolerance_is_used_when_larger_than_rel_tolerance() -> None:
    config = _cfg(
        key={"columns": ["id"]},
        comparison={"rel_tolerance": 0.001, "pct_tolerance": 0.5},
    )
    assert _opts(config).rel_tolerance == pytest.approx(0.005)

    config_small_pct = _cfg(
        key={"columns": ["id"]},
        comparison={"rel_tolerance": 0.002, "pct_tolerance": 0.1},
    )
    assert _opts(config_small_pct).rel_tolerance == pytest.approx(0.002)

    options = _opts(_cfg(key={"columns": ["id"]}), pct_tolerance=2.5)
    assert options.rel_tolerance == pytest.approx(0.025)


def test_names_fall_back_to_file_stems() -> None:
    config = _cfg(left={"name": "   "}, right={"name": ""})

    options = _opts(
        config,
        key=["id"],
        left=Path("exports/bi_export.csv"),
        right=Path("warehouse/ads_export.xlsx"),
    )

    assert options.left_name == "bi_export"
    assert options.right_name == "ads_export"


def test_value_columns_only_one_side_declared() -> None:
    only_left = _cfg(left={"value_columns": ["amount"]})
    with pytest.raises(ConfigError) as exc_info:
        _opts(only_left, key=["id"])
    assert "right.value_columns" in str(exc_info.value)
    assert "必须同时声明" in str(exc_info.value)

    only_right = _cfg(right={"value_columns": ["amount"]})
    with pytest.raises(ConfigError) as exc_info:
        _opts(only_right, key=["id"])
    assert "left.value_columns" in str(exc_info.value)
    assert "必须同时声明" in str(exc_info.value)


def test_value_columns_count_mismatch() -> None:
    config = _cfg(
        left={"value_columns": ["amount", "fee"]},
        right={"value_columns": ["pay_amount"]},
    )

    with pytest.raises(ConfigError) as exc_info:
        _opts(config, key=["id"])

    message = str(exc_info.value)
    assert "数量必须一致" in message
    assert "左 2 列，右 1 列" in message


def test_value_columns_auto_when_both_unset() -> None:
    options = _opts(_cfg(key={"columns": ["id"]}))
    assert options.left_value_columns is None
    assert options.right_value_columns is None


def test_blank_cli_value_is_rejected() -> None:
    with pytest.raises(ConfigError, match="--value 不能为空"):
        _opts(key=["id"], value=["  ", ""])


def test_duplicate_cli_key_is_rejected() -> None:
    with pytest.raises(ConfigError, match="主键列存在重复项"):
        _opts(key=["id", " id "])


def test_invalid_key_mode_and_normalize() -> None:
    with pytest.raises(ConfigError) as exc_info:
        _opts(key=["id"], key_mode="regex")
    assert "--key-mode 只能是 exact 或 fuzzy" in str(exc_info.value)
    assert "regex" in str(exc_info.value)

    with pytest.raises(ConfigError) as exc_info:
        _opts(key=["id"], normalize_add=["lower"])
    assert "未知归一化操作: lower" in str(exc_info.value)


@pytest.mark.parametrize(
    ("argument", "label"),
    [
        ("abs_tolerance", "abs_tolerance"),
        ("rel_tolerance", "rel_tolerance"),
        ("pct_tolerance", "pct_tolerance"),
    ],
)
@pytest.mark.parametrize("bad_value", [-0.1, -1.0, float("nan"), float("inf")])
def test_invalid_cli_tolerances(argument: str, label: str, bad_value: float) -> None:
    with pytest.raises(ConfigError) as exc_info:
        _opts(key=["id"], **{argument: bad_value})

    message = str(exc_info.value)
    assert label in message
    assert "必须是 ≥ 0 的有限数值" in message


def test_null_equal_follows_config_unless_cli_overrides() -> None:
    config = _cfg(key={"columns": ["id"]}, comparison={"null_equal": True})
    assert _opts(config).null_equal is True
    assert _opts(config, null_equal=False).null_equal is False

    default_config = _cfg(key={"columns": ["id"]})
    assert _opts(default_config, null_equal=True).null_equal is True


# ---------------------------------------------------------------------------
# build_explain_context / apply_config_to_context
# ---------------------------------------------------------------------------


def _sample_context() -> ExplainContext:
    config = _cfg(
        left={
            "time_column": "created_at",
            "timezone": "Asia/Shanghai",
            "currency_column": "currency",
            "filters": ["status != 'CANCELLED'"],
        },
        right={
            "time_column": "pay_time",
            "timezone": "Asia/Shanghai",
            "currency_column": "currency",
            "filters": ["status in ('PAID',)"],
        },
        comparison={"abs_tolerance": 0.05, "rel_tolerance": 0.001, "decimal_places": 4},
        explain={"top_k": 5, "rules": ["grain", "rounding"]},
    )
    options = _opts(config, key=["order_id"], value=["amount"])
    return build_explain_context(
        options,
        value_pairs=[ValuePair("amount", "amount")],
        left_profile=SideProfile(
            row_count=2, value_counts={"status": {"PAID": 2}}, hour_counts={"23": 2}
        ),
        right_profile=SideProfile(row_count=1, hour_counts={"23": 1}),
        left_columns=["order_id", "amount", "status"],
        right_columns=["order_id", "amount", "status"],
    )


def test_build_explain_context_and_round_trip() -> None:
    context = _sample_context()

    assert context.left_name == "left"
    assert context.right_name == "right"
    assert context.key_columns == ["order_id"]
    assert context.value_pairs == [ValuePair("amount", "amount")]
    assert context.primary_left_value == "amount"
    assert context.primary_right_value == "amount"
    assert context.time_column_left == "created_at"
    assert context.time_column_right == "pay_time"
    assert context.timezone_left == "Asia/Shanghai"
    assert context.timezone_right == "Asia/Shanghai"
    assert context.currency_column_left == "currency"
    assert context.currency_column_right == "currency"
    assert context.filters_left == ["status != 'CANCELLED'"]
    assert context.filters_right == ["status in ('PAID',)"]
    assert context.abs_tolerance == 0.05
    assert context.rel_tolerance == 0.001
    assert context.decimal_places == 4
    assert context.settings.top_k == 5
    assert context.settings.rules == ["grain", "rounding"]
    assert context.left_profile.row_count == 2
    assert context.right_profile.row_count == 1
    assert context.left_columns == ["order_id", "amount", "status"]

    payload = context.to_dict()
    restored = ExplainContext.from_dict(
        payload,
        left_profile=context.left_profile,
        right_profile=context.right_profile,
    )
    assert restored == context


def test_primary_value_columns_none_without_value_pairs() -> None:
    context = ExplainContext(
        left_name="l",
        right_name="r",
        key_columns=["id"],
        value_pairs=[],
    )
    assert context.primary_left_value is None
    assert context.primary_right_value is None


def test_apply_config_to_context_overrides_only_explicit_values() -> None:
    original = _sample_context()
    override = _cfg(
        left={"time_column": "new_time", "filters": []},
        right={"timezone": "UTC", "filters": ["status = 'DONE'"]},
        explain={"top_k": 20, "rules": ["grain"], "base_currency": "usd"},
    )

    updated = apply_config_to_context(original, override)

    assert updated is not original
    assert updated.time_column_left == "new_time"
    assert updated.time_column_right == "pay_time"
    assert updated.timezone_left == "Asia/Shanghai"
    assert updated.timezone_right == "UTC"
    assert updated.currency_column_left == "currency"
    assert updated.currency_column_right == "currency"
    assert updated.filters_left == ["status != 'CANCELLED'"]
    assert updated.filters_right == ["status = 'DONE'"]
    assert updated.settings.top_k == 20
    assert updated.settings.rules == ["grain"]
    assert updated.settings.base_currency == "USD"
    assert updated.abs_tolerance == 0.05
    assert updated.rel_tolerance == 0.001
    assert updated.decimal_places == 4
    assert updated.left_profile == original.left_profile
    assert updated.right_profile == original.right_profile
    # 原上下文不被就地修改
    assert original.settings.top_k == 5
    assert original.filters_right == ["status in ('PAID',)"]


def test_apply_config_to_context_with_only_explain_section() -> None:
    original = _sample_context()

    updated = apply_config_to_context(original, _cfg())

    assert updated.time_column_left == "created_at"
    assert updated.time_column_right == "pay_time"
    assert updated.timezone_left == "Asia/Shanghai"
    assert updated.timezone_right == "Asia/Shanghai"
    assert updated.currency_column_left == "currency"
    assert updated.currency_column_right == "currency"
    assert updated.filters_left == ["status != 'CANCELLED'"]
    assert updated.filters_right == ["status in ('PAID',)"]
    assert updated.settings == ExplainSettings()
    assert updated.abs_tolerance == 0.05
    assert updated.decimal_places == 4
