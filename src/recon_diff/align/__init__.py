"""对齐基础层：归一化与主键构造。"""

from recon_diff.align.keyer import KeySpec, build_key, build_keys, display_key
from recon_diff.align.matcher import (
    FUZZY_THRESHOLD,
    KeyGroup,
    KeyPair,
    MatchResult,
    group_by_key,
    match_keys,
)
from recon_diff.align.normalize import (
    NORMALIZE_OPS,
    NULL_TOKENS,
    canonical_category,
    canonical_decimal,
    format_datetime,
    is_null,
    normalize_key_value,
    normalize_text,
    parse_datetime,
    parse_decimal,
    parse_number,
    round_half_up,
    to_width_half,
)

__all__ = [
    "FUZZY_THRESHOLD",
    "NORMALIZE_OPS",
    "NULL_TOKENS",
    "KeyGroup",
    "KeyPair",
    "KeySpec",
    "MatchResult",
    "build_key",
    "build_keys",
    "canonical_category",
    "canonical_decimal",
    "display_key",
    "format_datetime",
    "group_by_key",
    "is_null",
    "match_keys",
    "normalize_key_value",
    "normalize_text",
    "parse_datetime",
    "parse_decimal",
    "parse_number",
    "round_half_up",
    "to_width_half",
]
