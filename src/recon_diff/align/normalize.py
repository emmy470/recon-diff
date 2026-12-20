"""主键与值归一化：全角转半角、数值/日期解析、文本归一化。

本模块不依赖 pandas / pydantic，便于单测和复用；所有函数都对脏数据保持宽容：
无法解析的值返回 None 或保留原文，不抛异常（显式非法参数除外）。
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

NORMALIZE_OPS: tuple[str, ...] = ("trim", "width", "case", "number")

NULL_TOKENS: frozenset[str] = frozenset({"", "-", "--", "na", "n/a", "null", "none", "nan", "nil"})

_FULLWIDTH_TABLE = str.maketrans(
    {
        **{chr(0xFF01 + offset): chr(0x21 + offset) for offset in range(94)},
        "\u3000": " ",
        "\uffe5": "\u00a5",
    }
)

_CURRENCY_SYMBOLS = "\u00a5\uffe5$\u20ac\u00a3"
_SIGNS: dict[str, int] = {"+": 1, "-": -1, "\u2212": -1, "\ufe63": -1}
_NUMERIC_RE = re.compile(r"^(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")

_DATETIME_FORMATS: tuple[str, ...] = (
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S.%f",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y.%m.%d %H:%M:%S",
    "%Y.%m.%d",
    "%Y年%m月%d日 %H:%M:%S",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
    "%Y%m%d %H:%M:%S",
    "%Y%m%d%H%M%S",
    "%Y%m%d",
)


def to_width_half(value: str) -> str:
    """全角 ASCII 字符（含全角数字/字母/符号、全角空格、全角￥）转半角。"""
    return value.translate(_FULLWIDTH_TABLE)


def is_null(value: object) -> bool:
    """判断是否为约定的空值记号（空串、-、--、NA、N/A、null、none、nan、nil）。"""
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, float) and math.isnan(value):
        return True
    text = to_width_half(str(value)).strip().lower()
    return text in NULL_TOKENS


def _parse_decimal_text(raw: str) -> Decimal | None:
    text = raw.strip()
    if not text:
        return None
    parenthesized = False
    if text.startswith("(") and text.endswith(")"):
        parenthesized = True
        text = text[1:-1].strip()
        if not text:
            return None

    seen_symbol = False
    seen_sign = False
    negative = False
    while text:
        char = text[0]
        if char in _CURRENCY_SYMBOLS and not seen_symbol:
            seen_symbol = True
            text = text[1:].lstrip()
            continue
        if char in _SIGNS and not seen_sign:
            seen_sign = True
            negative = _SIGNS[char] < 0
            text = text[1:].lstrip()
            continue
        break
    if not _NUMERIC_RE.match(text):
        return None
    if parenthesized and negative:
        return None
    try:
        parsed = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None
    if parenthesized or negative:
        parsed = -parsed
    if parsed.is_zero():
        return Decimal(0)
    return parsed


def parse_decimal(value: object) -> Decimal | None:
    """尽力把值解析为有限 Decimal；无法解析或为空值记号时返回 None。

    支持：int / float / Decimal、全角数字、千分位逗号、货币符号前缀
    （¥ ￥ $ € £）、显式正负号与 Unicode 减号（− ﹣）、会计括号负数 ``(123.45)``、
    科学计数法。百分比、带单位后缀等歧义写法不解析。
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return Decimal(str(value))
    if not isinstance(value, str):
        return None
    text = to_width_half(value).strip()
    if not text:
        return None
    return _parse_decimal_text(text)


def parse_number(value: object) -> Decimal | None:
    """``parse_decimal`` 的别名：供比较层按「是否为数值」判断。"""
    return parse_decimal(value)


def canonical_decimal(value: Decimal) -> str:
    """输出无科学计数法、无多余尾零的规范数值字符串（零统一为 ``"0"``）。"""
    if not value.is_finite():
        raise ValueError("只能规范化有限数值")
    if value.is_zero():
        return "0"
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def round_half_up(value: Decimal | float | int | str, places: int = 2) -> Decimal:
    """按四舍五入（ROUND_HALF_UP，负数 .5 远离零）保留指定小数位。"""
    if isinstance(places, bool) or not isinstance(places, int) or places < 0:
        raise ValueError("places 必须是非负整数")
    if isinstance(value, bool):
        raise TypeError("布尔值不能参与数值舍入")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("无法对非有限数值舍入")
        dec = Decimal(str(value))
    elif isinstance(value, str):
        parsed = parse_decimal(value)
        if parsed is None:
            raise ValueError(f"无法解析为数值: {value!r}")
        dec = parsed
    else:
        raise TypeError(f"不支持的数值类型: {type(value).__name__}")
    if not dec.is_finite():
        raise ValueError("无法对非有限数值舍入")
    precision = max(28, len(dec.as_tuple().digits) + places + 2)
    with localcontext() as context:
        context.prec = precision
        quantum = Decimal(1).scaleb(-places)
        return dec.quantize(quantum, rounding=ROUND_HALF_UP)


def normalize_text(value: object, ops: Iterable[str] = ()) -> str:
    """按 ``width → trim → case → number`` 的固定顺序应用文本归一化。

    ``number`` 尝试把文本解析为数值并输出规范数值字符串（如 ``0012.50`` → ``12.5``）；
    若无法解析为数值则保持原文本。未知操作抛出 ValueError。
    """
    op_set = set(ops)
    unknown = sorted(op for op in op_set if op not in NORMALIZE_OPS)
    if unknown:
        raise ValueError(f"未知归一化操作: {', '.join(unknown)}")
    text = "" if value is None else str(value)
    if "width" in op_set:
        text = to_width_half(text)
    if "trim" in op_set:
        text = text.strip()
    if "case" in op_set:
        text = text.lower()
    if "number" in op_set:
        parsed = parse_decimal(text)
        if parsed is not None:
            return canonical_decimal(parsed)
    return text


def normalize_key_value(value: object, ops: Iterable[str] = ()) -> str:
    """主键单元格归一化：空值记号统一为 ``""``，其余按 ``normalize_text`` 处理。"""
    if is_null(value):
        return ""
    return normalize_text(value, ops)


def canonical_category(value: object) -> str:
    """分类列规范化（供过滤/集中度归因统计）：空值 → ``""``，其余全角转半角并去空白。"""
    if is_null(value):
        return ""
    return to_width_half(str(value)).strip()


def _resolve_timezone(tz_name: str | None) -> dt.tzinfo | None:
    if tz_name is None:
        return None
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"未知时区: {tz_name}") from exc


def _parse_datetime_text(text: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        pass
    for fmt in _DATETIME_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_datetime(value: object, tz_name: str | None = None) -> dt.datetime | None:
    """解析时间值为 datetime；无法解析或为空值记号时返回 None。

    - 支持 ISO 8601（空格或 T 分隔、带时区/Z/微秒）、``YYYY/MM/DD``、``YYYY.MM.DD``、
      中文日期、紧凑 ``YYYYMMDD`` 及带时间变体；
    - ``tz_name`` 为 IANA 时区名：naive 时间按该时区解释，aware 时间转换到该时区；
    - 未给 ``tz_name`` 时保持原样（naive 仍为 naive，aware 保留原偏移）。
    """
    tzinfo = _resolve_timezone(tz_name)
    if value is None or is_null(value):
        return None
    parsed: dt.datetime | None
    if isinstance(value, dt.datetime):
        parsed = value
    elif isinstance(value, dt.date):
        parsed = dt.datetime(value.year, value.month, value.day)
    elif isinstance(value, str):
        text = to_width_half(value).strip()
        parsed = _parse_datetime_text(text)
    else:
        return None
    if parsed is None:
        return None
    if tzinfo is not None:
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=tzinfo)
        return parsed.astimezone(tzinfo)
    return parsed


def format_datetime(value: object, tz_name: str | None = None) -> str | None:
    """解析并格式化为 ``YYYY-MM-DD HH:MM:SS``（有微秒时附加 ``.ffffff``）。"""
    parsed = parse_datetime(value, tz_name)
    if parsed is None:
        return None
    text = parsed.strftime("%Y-%m-%d %H:%M:%S")
    if parsed.microsecond:
        text = f"{text}.{parsed.microsecond:06d}"
    return text


__all__ = [
    "NORMALIZE_OPS",
    "NULL_TOKENS",
    "canonical_category",
    "canonical_decimal",
    "format_datetime",
    "is_null",
    "normalize_key_value",
    "normalize_text",
    "parse_datetime",
    "parse_decimal",
    "parse_number",
    "round_half_up",
    "to_width_half",
]
