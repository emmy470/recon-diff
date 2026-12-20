"""差异比较层：容差比较与行级差异引擎。"""

from recon_diff.compare.differ import (
    MAX_PROFILE_CATEGORIES,
    CompareRun,
    diff_tables,
    resolve_value_pairs,
    run_compare,
)
from recon_diff.compare.tolerance import (
    ToleranceSpec,
    ValueComparison,
    compare_values,
    decimal_to_float,
)

__all__ = [
    "MAX_PROFILE_CATEGORIES",
    "CompareRun",
    "ToleranceSpec",
    "ValueComparison",
    "compare_values",
    "decimal_to_float",
    "diff_tables",
    "resolve_value_pairs",
    "run_compare",
]
