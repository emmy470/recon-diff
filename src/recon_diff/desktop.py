"""Standalone desktop startup and diagnostics when no console is attached."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import os
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .desktop_selftest import run_gui_self_test


def _startup_log_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "recon-diff" / "startup-error.log"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "recon-diff" / "startup-error.log"
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "recon-diff" / "startup-error.log"


def _write_startup_log(error: BaseException) -> Path | None:
    try:
        log = _startup_log_path()
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(traceback.format_exception(error)), encoding="utf-8")
    except (OSError, RuntimeError):
        return None
    return log


def _show_startup_error(error: BaseException, *, show_dialog: bool) -> int:
    message = f"无法启动 recon-diff 图形界面：\n{error}"
    if (log := _write_startup_log(error)) is not None:
        message += f"\n\n诊断日志：{log}"
    if sys.stderr is not None:
        print(message, file=sys.stderr)
    if sys.platform == "win32" and show_dialog:
        with contextlib.suppress(AttributeError, OSError):
            ctypes.windll.user32.MessageBoxW(None, message, "recon-diff", 0x10)  # type: ignore[attr-defined]
    return 2


def _ensure_std_streams() -> None:
    """Windowed builds have no stdout/stderr; give argparse a sink instead of None."""

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_std_streams()
    parser = argparse.ArgumentParser(
        prog="recon-diff-gui",
        description="recon-diff 桌面可视化。预填左右表时，无配置先预览，有配置直接对账。",
    )
    parser.add_argument("--version", action="version", version=f"recon-diff {__version__}")
    parser.add_argument("--left", default="", help="左表文件（可选）")
    parser.add_argument("--right", default="", help="右表文件（可选）")
    parser.add_argument("--config", default="", help="对账配置 YAML（可选）")
    parser.add_argument("--check-runtime", action="store_true", help="检查图形环境，不打开主窗口")
    parser.add_argument(
        "--self-test", action="store_true", help="用内置样例自检桌面预览、对账与报告导出后退出"
    )
    args = parser.parse_args(argv)
    try:
        if args.self_test:
            run_gui_self_test()
            if sys.stdout is not None:
                print("桌面流程自检通过")
            return 0
        from .gui import gui_runtime_check, run_gui

        if args.check_runtime:
            version = gui_runtime_check()
            if sys.stdout is not None:
                print(f"Tkinter {version} 可用")
            return 0
        return run_gui(left=args.left, right=args.right, config=args.config)
    except Exception as exc:
        return _show_startup_error(exc, show_dialog=not (args.check_runtime or args.self_test))


if __name__ == "__main__":
    raise SystemExit(main())
