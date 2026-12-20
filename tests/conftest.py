from __future__ import annotations

from collections.abc import Iterator

import pytest
import rich.console


@pytest.fixture(autouse=True)
def _disable_legacy_windows_renderer(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """CI 的 Windows runner 会捕获 stdout（非真实控制台）且代码页为 cp1252；

    禁用 rich 的 legacy Windows 控制台写入路径，避免中文输出在测试捕获时触发 UnicodeEncodeError。
    """
    monkeypatch.setattr(rich.console, "detect_legacy_windows", lambda: False)
    yield
