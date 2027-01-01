"""Qoder 桌面端操作入口：按平台选择 Windows(UIA) 或 Linux(X11)，并导出共享会话解析函数。"""
import sys

from qoder_session import (
    ACTION_TOOLS,
    SessionTailer,
    clean_for_speech,
    condense_task_speech,
    entry_is_action,
    extract_reply,
    find_user_message,
    norm_text,
)

if sys.platform == "win32":
    from qoder_ui_win import QoderUI
else:
    from qoder_ui_linux import QoderUI

__all__ = [
    "ACTION_TOOLS",
    "QoderUI",
    "SessionTailer",
    "clean_for_speech",
    "condense_task_speech",
    "entry_is_action",
    "extract_reply",
    "find_user_message",
    "norm_text",
]
