"""core/term.py —— 终端彩色输出辅助（ANSI 转义码）。

仅用于美化 CLI 输出。Windows 旧控制台可能不支持 ANSI，已通过 colorama 风格
的 VT 序列启用；若终端不支持颜色，会安全回退为纯文本。

颜色遵循「越重要越醒目」原则：
- 标题 / 分隔线：青色（cyan）
- 工具调用：黄色（yellow）标题 + 灰色（dim）摘要
- 答案：绿色（green）前缀
- 错误：红色（red）
- 状态提示：品红（magenta）
"""
from __future__ import annotations

import os
import sys

# ANSI 颜色码
_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"

_CODES = {
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
    "white": "\033[37m",
    "gray": "\033[90m",
    "b_red": "\033[91m",
    "b_green": "\033[92m",
    "b_yellow": "\033[93m",
    "b_blue": "\033[94m",
    "b_magenta": "\033[95m",
    "b_cyan": "\033[96m",
}


def _enable_windows_ansi() -> None:
    """Windows 10+ 控制台默认支持 VT，但有时需手动开启。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for stream in (sys.stdout, sys.stderr):
            handle = getattr(stream, "fileno", lambda: -1)()
            if handle < 0:
                continue
            # 尝试获取控制台句柄并开启 ENABLE_VIRTUAL_TERMINAL_PROCESSING
            get_handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_ulong()
            kernel32.GetConsoleMode(get_handle, ctypes.byref(mode))
            kernel32.SetConsoleMode(get_handle, mode.value | 0x0004)
    except Exception:  # noqa: BLE001 —— 开启失败就退化为纯文本
        pass


_enable_windows_ansi()

# 是否真正输出颜色（当 stdout 被重定向到文件时禁用，避免污染日志）
_COLOR_OK = sys.stdout.isatty() if hasattr(sys.stdout, "isatty") else False


def _wrap(text: str, *styles: str) -> str:
    """给文本包上颜色样式；不支持颜色时原样返回。"""
    if not _COLOR_OK:
        return text
    codes = "".join(_CODES.get(s, "") for s in styles)
    return f"{codes}{text}{_RESET}"


def style(text: str, *styles: str) -> str:
    return _wrap(text, *styles)


def bold(text: str) -> str:
    return _wrap(text, "b_white")


def dim(text: str) -> str:
    return _wrap(text, "gray")


def c_red(text: str) -> str:
    return _wrap(text, "b_red")


def c_green(text: str) -> str:
    return _wrap(text, "b_green")


def c_yellow(text: str) -> str:
    return _wrap(text, "b_yellow")


def c_blue(text: str) -> str:
    return _wrap(text, "b_blue")


def c_magenta(text: str) -> str:
    return _wrap(text, "b_magenta")


def c_cyan(text: str) -> str:
    return _wrap(text, "b_cyan")


def _display_width(text: str) -> int:
    """计算显示宽度：中文等全角字符按 2 计，其余按 1 计。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)


def box(text: str, width: int = 60) -> str:
    """给文字加一个带边框的标题块（正确处理中文宽度）。"""
    inner = width - 4  # 去掉 │ 和两侧空格
    top = "╭" + "─" * (width - 2) + "╮"
    bottom = "╰" + "─" * (width - 2) + "╯"
    lines = []
    for line in text.split("\n"):
        pad = inner - _display_width(line)
        lines.append(f"│ {line}{' ' * max(0, pad)} │")
    return "\n".join([top] + lines + [bottom])
