from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from recon_diff import __version__, desktop


def _require_display() -> None:
    """Probe Tk with a throwaway root created inside the test body (sys capture is configured)."""

    tk = pytest.importorskip("tkinter")
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"无可用图形显示：{exc}")
    window.destroy()


class TestStartupLog:
    def test_windows_uses_localappdata(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(desktop.sys, "platform", "win32")
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        assert desktop._startup_log_path() == tmp_path / "recon-diff" / "startup-error.log"

    def test_windows_falls_back_to_home(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(desktop.sys, "platform", "win32")
        monkeypatch.setenv("LOCALAPPDATA", "")
        monkeypatch.setattr(desktop.Path, "home", classmethod(lambda _cls: tmp_path))
        expected = tmp_path / "AppData" / "Local" / "recon-diff" / "startup-error.log"
        assert desktop._startup_log_path() == expected

    def test_macos_uses_library_logs(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(desktop.sys, "platform", "darwin")
        monkeypatch.setattr(desktop.Path, "home", classmethod(lambda _cls: tmp_path))
        expected = tmp_path / "Library" / "Logs" / "recon-diff" / "startup-error.log"
        assert desktop._startup_log_path() == expected

    def test_linux_uses_xdg_state_home(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(desktop.sys, "platform", "linux")
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
        assert desktop._startup_log_path() == tmp_path / "recon-diff" / "startup-error.log"

    def test_linux_defaults_to_dot_local_state(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(desktop.sys, "platform", "linux")
        monkeypatch.delenv("XDG_STATE_HOME", raising=False)
        monkeypatch.setattr(desktop.Path, "home", classmethod(lambda _cls: tmp_path))
        expected = tmp_path / ".local" / "state" / "recon-diff" / "startup-error.log"
        assert desktop._startup_log_path() == expected


class TestStartupLogWriting:
    def test_write_log_records_traceback(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        target = tmp_path / "logs" / "startup-error.log"
        monkeypatch.setattr(desktop, "_startup_log_path", lambda: target)
        try:
            raise RuntimeError("启动失败")
        except RuntimeError as exc:
            log = desktop._write_startup_log(exc)
        assert log == target
        text = target.read_text(encoding="utf-8")
        assert "Traceback" in text
        assert "RuntimeError: 启动失败" in text

    def test_write_log_returns_none_when_unwritable(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(desktop, "_startup_log_path", lambda: tmp_path)
        assert desktop._write_startup_log(RuntimeError("x")) is None


class TestStartupErrorMessage:
    def test_reports_log_path_and_returns_two(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        log = tmp_path / "startup-error.log"
        monkeypatch.setattr(desktop.sys, "platform", "linux")
        monkeypatch.setattr(desktop, "_startup_log_path", lambda: log)
        assert desktop._show_startup_error(RuntimeError("boom"), show_dialog=True) == 2
        err = capsys.readouterr().err
        assert "无法启动 recon-diff 图形界面" in err
        assert "boom" in err
        assert "诊断日志" in err
        assert str(log) in err
        assert log.is_file()

    def test_reports_without_log_path(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(desktop.sys, "platform", "linux")
        monkeypatch.setattr(desktop, "_write_startup_log", lambda _error: None)
        assert desktop._show_startup_error(RuntimeError("boom"), show_dialog=True) == 2
        err = capsys.readouterr().err
        assert "boom" in err
        assert "诊断日志" not in err

    def test_windows_message_box_when_dialog_enabled(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        calls: list[tuple[Any, ...]] = []

        def message_box(*args: Any) -> int:
            calls.append(args)
            return 1

        fake_windll = SimpleNamespace(user32=SimpleNamespace(MessageBoxW=message_box))
        monkeypatch.setattr(desktop, "ctypes", SimpleNamespace(windll=fake_windll))
        monkeypatch.setattr(desktop.sys, "platform", "win32")
        monkeypatch.setattr(desktop, "_write_startup_log", lambda _error: None)
        assert desktop._show_startup_error(RuntimeError("boom"), show_dialog=True) == 2
        assert len(calls) == 1
        assert "boom" in calls[0][1]
        assert calls[0][2] == "recon-diff"
        assert calls[0][3] == 0x10
        capsys.readouterr()

    def test_windows_message_box_skipped_when_dialog_disabled(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        calls: list[tuple[Any, ...]] = []
        fake_windll = SimpleNamespace(
            user32=SimpleNamespace(MessageBoxW=lambda *args: calls.append(args) or 1)
        )
        monkeypatch.setattr(desktop, "ctypes", SimpleNamespace(windll=fake_windll))
        monkeypatch.setattr(desktop.sys, "platform", "win32")
        monkeypatch.setattr(desktop, "_write_startup_log", lambda _error: None)
        assert desktop._show_startup_error(RuntimeError("boom"), show_dialog=False) == 2
        assert calls == []
        assert "boom" in capsys.readouterr().err


class TestStdStreams:
    def test_replaces_missing_streams(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(desktop.sys, "stdout", None)
        monkeypatch.setattr(desktop.sys, "stderr", None)
        desktop._ensure_std_streams()
        out, err = desktop.sys.stdout, desktop.sys.stderr
        assert out is not None and err is not None
        out.write("ok")
        err.write("ok")
        out.close()
        err.close()

    def test_keeps_existing_streams(self, monkeypatch: pytest.MonkeyPatch) -> None:
        out = io.StringIO()
        err = io.StringIO()
        monkeypatch.setattr(desktop.sys, "stdout", out)
        monkeypatch.setattr(desktop.sys, "stderr", err)
        desktop._ensure_std_streams()
        assert desktop.sys.stdout is out
        assert desktop.sys.stderr is err


class TestDesktopMain:
    def test_version_flag(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as info:
            desktop.main(["--version"])
        assert info.value.code == 0
        assert capsys.readouterr().out.strip() == f"recon-diff {__version__}"

    def test_check_runtime(self, capsys: pytest.CaptureFixture[str]) -> None:
        _require_display()
        assert desktop.main(["--check-runtime"]) == 0
        out = capsys.readouterr().out
        assert out.startswith("Tkinter ")
        assert out.strip().endswith("可用")

    def test_self_test(self, capsys: pytest.CaptureFixture[str]) -> None:
        _require_display()
        assert desktop.main(["--self-test"]) == 0
        assert "桌面流程自检通过" in capsys.readouterr().out

    def test_launches_gui_with_paths(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _require_display()
        gui_module = pytest.importorskip("recon_diff.gui")
        calls: list[tuple[str, str, str]] = []

        def fake_run_gui(*, left: str = "", right: str = "", config: str = "") -> int:
            calls.append((left, right, config))
            return 0

        monkeypatch.setattr(gui_module, "run_gui", fake_run_gui)
        assert desktop.main(["--left", "L", "--right", "R", "--config", "C"]) == 0
        assert calls == [("L", "R", "C")]

    def test_launch_failure_shows_dialog_and_returns_two(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _require_display()
        gui_module = pytest.importorskip("recon_diff.gui")
        recorded: list[tuple[str, bool]] = []

        def boom(**_kwargs: Any) -> int:
            raise RuntimeError("Tk 初始化失败")

        def fake_error(error: BaseException, *, show_dialog: bool) -> int:
            recorded.append((str(error), show_dialog))
            return 2

        monkeypatch.setattr(gui_module, "run_gui", boom)
        monkeypatch.setattr(desktop, "_show_startup_error", fake_error)
        assert desktop.main([]) == 2
        assert recorded == [("Tk 初始化失败", True)]

    def test_check_runtime_failure_has_no_dialog(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _require_display()
        gui_module = pytest.importorskip("recon_diff.gui")
        recorded: list[tuple[str, bool]] = []

        def boom() -> str:
            raise RuntimeError("无显示")

        def fake_error(error: BaseException, *, show_dialog: bool) -> int:
            recorded.append((str(error), show_dialog))
            return 2

        monkeypatch.setattr(gui_module, "gui_runtime_check", boom)
        monkeypatch.setattr(desktop, "_show_startup_error", fake_error)
        assert desktop.main(["--check-runtime"]) == 2
        assert recorded == [("无显示", False)]

    def test_self_test_failure_has_no_dialog(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _require_display()
        recorded: list[tuple[str, bool]] = []

        def boom() -> None:
            raise RuntimeError("自检失败")

        def fake_error(error: BaseException, *, show_dialog: bool) -> int:
            recorded.append((str(error), show_dialog))
            return 2

        monkeypatch.setattr(desktop, "run_gui_self_test", boom)
        monkeypatch.setattr(desktop, "_show_startup_error", fake_error)
        assert desktop.main(["--self-test"]) == 2
        assert recorded == [("自检失败", False)]

    def test_missing_tkinter_reports_startup_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        recorded: list[tuple[str, bool]] = []
        real_import = __import__

        def fake_import(
            name: str,
            globals_: Any = None,
            locals_: Any = None,
            fromlist: Any = (),
            level: int = 0,
        ) -> Any:
            if name == "recon_diff.gui" or (level >= 1 and name == "gui"):
                raise ImportError("No module named 'tkinter'")
            return real_import(name, globals_, locals_, fromlist, level)

        def fake_error(error: BaseException, *, show_dialog: bool) -> int:
            recorded.append((str(error), show_dialog))
            return 2

        monkeypatch.setattr(desktop, "_show_startup_error", fake_error)
        monkeypatch.setattr("builtins.__import__", fake_import)
        assert desktop.main(["--check-runtime"]) == 2
        assert len(recorded) == 1
        assert "tkinter" in recorded[0][0]
        assert recorded[0][1] is False

    def test_ensure_streams_is_called_before_parsing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(desktop.sys, "stdout", None)
        monkeypatch.setattr(desktop.sys, "stderr", None)
        with pytest.raises(SystemExit):
            desktop.main(["--version"])
        out, err = desktop.sys.stdout, desktop.sys.stderr
        assert out is not None and err is not None
        out.close()
        err.close()
