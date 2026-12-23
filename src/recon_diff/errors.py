"""面向用户的错误类型：CLI 捕获后输出中文提示并以退出码 2 结束（不打印 traceback）。"""

from __future__ import annotations


class ReconError(Exception):
    """recon-diff 基础异常。"""

    exit_code: int = 2

    def __init__(self, message: str, *, path: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.path = path

    def __str__(self) -> str:
        if self.path:
            return f"{self.path}: {self.message}"
        return self.message


class ConfigError(ReconError):
    """配置或参数校验失败。"""


class InputError(ReconError):
    """输入文件读取失败。"""


class DiffResultError(ReconError):
    """diff-result.json 读取或解析失败。"""


class RulePluginError(ReconError):
    """自定义归因规则插件加载或执行失败。"""
