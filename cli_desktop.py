"""Qoder CLI 桌面版（cli_desktop）：托盘启动的本地 qoderclicn 图形前端。"""
import html
import json
import os
import re
import subprocess
import sys
import time

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import app_env
import qoder_cli
from qoder_cli import build_args, cli_version, find_cli, list_sessions
from xiaohua_tray import STYLE, make_cat_icon

CONFIG_PATH = os.path.join(app_env.CONFIG_DIR, "cli_desktop.json")
LINUX_AUTOSTART = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "autostart",
    "cli-desktop.desktop",
)
LOCK_FH = None

DEFAULT_CFG = {
    "cli_command": "",
    "cli_cwd": "",
    "cli_model": "",
    "cli_permission_mode": "default",
    "cli_max_turns": 0,
    "cli_allowed_tools": "",
    "cli_disallowed_tools": "",
    "cli_extra_args": "",
    "reply_timeout_sec": 900,
    "autostart": False,
    "voice_active": True,
    "models_dir": "models",
    "keywords_file": "keywords.txt",
    "input_device": None,
}

EXTRA_STYLE = """
QWidget#root, QDialog#settingsRoot { background: #FFF6F0; }
QWidget#chatInner { background: #FFF6F0; }
QScrollArea#chatScroll { background: #FFF6F0; border: none; }
QLabel#bubbleUser { background: #FFE4DA; border-radius: 12px; padding: 10px 12px; color: #4A3B36; }
QLabel#bubbleAssistant { background: #FFFFFF; border: 1px solid #F3D9C9; border-radius: 12px; padding: 10px 12px; color: #4A3B36; }
QLabel#bubbleTool { background: #FFF0EA; border: 1px dashed #EFD3C2; border-radius: 8px; padding: 6px 10px; color: #B07A66; font-size: 12px; }
QLabel#bubbleSystem { color: #B59A8E; font-size: 12px; padding: 2px 4px; }
QLabel#bubbleError { background: #FFECEC; border: 1px solid #FFC9C9; border-radius: 10px; padding: 8px 10px; color: #C05050; }
QLabel#who { color: #E8758A; font-weight: bold; font-size: 12px; }
QLabel#statusLine { color: #B59A8E; font-weight: normal; }
QLabel#voiceTag { color: #E8758A; font-weight: bold; }
QPlainTextEdit#input { background: #FFFBF8; border: 1px solid #EFD3C2; border-radius: 10px; padding: 6px; color: #4A3B36; }
QPushButton#send { background: #FFB3C1; color: #FFFFFF; border: none; border-radius: 10px; padding: 10px 20px; font-weight: bold; }
QPushButton#send:hover { background: #FF9FB0; }
QPushButton#stop { background: #FFF0EA; color: #D97A8C; border: 1px solid #F3D9C9; border-radius: 10px; padding: 10px 16px; }
QPushButton#stop:hover { background: #FFE4DA; }
"""


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_cfg(cfg):
    os.makedirs(app_env.CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def autostart_cmd():
    if app_env.FROZEN:
        return f'"{sys.executable}"'
    launcher = os.path.join(BASE, "start_cli_desktop.sh")
    if os.path.exists(launcher):
        return f'"{launcher}"'
    return f'"{os.path.join(BASE, ".venv", "bin", "python")}" "{os.path.join(BASE, "cli_desktop.py")}"'


def set_autostart(enable):
    if enable:
        os.makedirs(os.path.dirname(LINUX_AUTOSTART), exist_ok=True)
        icon = os.path.join(BASE, "assets", "xiaohua.png")
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            "Name=Qoder CLI 桌面版",
            "Comment=托盘启动的本地 Qoder CLI 图形前端",
            f"Exec={autostart_cmd()}",
        ]
        if os.path.exists(icon):
            lines.append(f"Icon={icon}")
        lines += ["Terminal=false", "X-GNOME-Autostart-enabled=true", "Hidden=false"]
        with open(LINUX_AUTOSTART, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    else:
        try:
            os.remove(LINUX_AUTOSTART)
        except FileNotFoundError:
            pass


def is_autostart():
    return os.path.exists(LINUX_AUTOSTART)


def md_to_html(text):
    """极简 Markdown -> Qt 富文本 HTML。"""
    t = (text or "").replace("\r\n", "\n")
    blocks = []
    parts = re.split(r"```[a-zA-Z0-9_-]*\n?", t)
    for i, part in enumerate(parts):
        if i % 2 == 1:
            blocks.append(
                "<pre style='background:#F7F1EC; border-radius:6px; padding:8px; white-space:pre-wrap;'>"
                + html.escape(part.rstrip("\n"))
                + "</pre>"
            )
            continue
        if not part:
            continue
        esc = html.escape(part)
        esc = re.sub(r"`([^`\n]+)`", r"<code style='background:#F7F1EC;'>\1</code>", esc)
        esc = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", esc)
        esc = re.sub(r"(?m)^\s{0,3}#{1,6}\s*(.+)$", r"<b>\1</b>", esc)
        esc = re.sub(r"(?m)^\s*[-*+]\s+(.+)$", r"• \1", esc)
        esc = re.sub(
            r"(https?://[^\s<]+)",
            r"<a href='\1' style='color:#E8758A;'>\1</a>",
            esc,
        )
        esc = esc.replace("\n", "<br>")
        blocks.append(esc)
    return "<div>" + "".join(blocks) + "</div>"


def summarize_tool_input(inp):
    if not isinstance(inp, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern", "query", "url", "description"):
        v = inp.get(key)
        if isinstance(v, str) and v.strip():
            s = v.strip().replace("\n", " ")
            return s[:100] + ("…" if len(s) > 100 else "")
    try:
        s = json.dumps(inp, ensure_ascii=False)
    except Exception:
        s = str(inp)
    return s[:100] + ("…" if len(s) > 100 else "")


class RunWorker(QThread):
    signal = Signal(dict)

    def __init__(self, args, cwd, timeout=900):
        super().__init__()
        self.args = args
        self.cwd = cwd
        self.timeout = float(timeout)
        self.proc = None
        self._cancel = False

    def cancel(self):
        self._cancel = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass

    def run(self):
        env = os.environ.copy()
        env.setdefault("NO_COLOR", "1")
        try:
            self.proc = subprocess.Popen(
                self.args,
                cwd=self.cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except Exception as e:
            self.signal.emit({"kind": "error", "message": f"启动 Qoder CLI 失败：{e}"})
            self.signal.emit({"kind": "done", "returncode": -1})
            return

        import queue
        import threading

        lines = queue.Queue()
        stderr_buf = []

        def _out():
            try:
                for ln in self.proc.stdout:
                    lines.put(ln)
            finally:
                lines.put(None)

        def _err():
            try:
                for ln in self.proc.stderr:
                    stderr_buf.append(ln)
                    if len(stderr_buf) > 200:
                        del stderr_buf[:100]
            except Exception:
                pass

        threading.Thread(target=_out, daemon=True).start()
        threading.Thread(target=_err, daemon=True).start()

        streamed_any = False
        shown_any = False
        seen_tools = set()
        session_id = None
        is_error = False
        error_text = ""
        result_text = ""
        deadline = time.time() + self.timeout
        timed_out = False

        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                timed_out = True
                break
            try:
                item = lines.get(timeout=min(0.3, remaining))
            except queue.Empty:
                if self.proc.poll() is not None and lines.empty():
                    continue
                continue
            if item is None:
                break
            s = item.strip()
            if not s:
                continue
            try:
                ev = json.loads(s)
            except Exception:
                continue
            if not isinstance(ev, dict):
                continue
            typ = ev.get("type")
            if typ == "system":
                sid = ev.get("session_id")
                if sid and sid != session_id:
                    session_id = sid
                    self.signal.emit({"kind": "init", "session_id": sid, "model": ev.get("model", "")})
            elif typ == "stream_event":
                inner = ev.get("event") or {}
                it = inner.get("type")
                if it == "content_block_start":
                    cb = inner.get("content_block") or {}
                    ct = cb.get("type")
                    if ct == "text":
                        self.signal.emit({"kind": "text_done"})
                    elif ct == "tool_use":
                        self.signal.emit({"kind": "text_done"})
                        self.signal.emit({"kind": "tool_start", "name": cb.get("name") or ""})
                    elif ct == "thinking":
                        self.signal.emit({"kind": "status", "text": "正在思考…"})
                elif it == "content_block_delta":
                    d = inner.get("delta") or {}
                    if d.get("type") == "text_delta" and d.get("text"):
                        streamed_any = True
                        shown_any = True
                        self.signal.emit({"kind": "delta", "text": d["text"]})
            elif typ == "assistant":
                msg = ev.get("message") or {}
                for b in msg.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text":
                        t = (b.get("text") or "").strip()
                        if t and not streamed_any:
                            shown_any = True
                            self.signal.emit({"kind": "assistant_text", "text": t})
                    elif b.get("type") == "tool_use":
                        tid = b.get("id") or ""
                        if tid in seen_tools:
                            continue
                        seen_tools.add(tid)
                        self.signal.emit({"kind": "text_done"})
                        self.signal.emit(
                            {
                                "kind": "tool",
                                "name": b.get("name") or "",
                                "summary": summarize_tool_input(b.get("input") or {}),
                            }
                        )
                    elif b.get("type") == "thinking":
                        self.signal.emit({"kind": "status", "text": "正在思考…"})
            elif typ == "result":
                sid = ev.get("session_id")
                if sid:
                    session_id = sid
                res = ev.get("result")
                if isinstance(res, str) and res.strip():
                    result_text = res.strip()
                subtype = ev.get("subtype")
                if ev.get("is_error") or (subtype and subtype != "success"):
                    is_error = True
                    error_text = result_text or ev.get("error_message") or ev.get("error") or str(subtype or "执行失败")

        if timed_out:
            try:
                self.proc.kill()
            except Exception:
                pass
        try:
            rc = self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
            rc = self.proc.poll() if self.proc.poll() is not None else -1
        time.sleep(0.05)
        stderr_tail = "".join(stderr_buf[-20:]).strip()

        if self._cancel:
            self.signal.emit({"kind": "done", "cancelled": True, "returncode": rc, "session_id": session_id})
            return
        if timed_out:
            self.signal.emit({"kind": "error", "message": "等待 Qoder CLI 回复超时"})
        elif is_error or not (shown_any or result_text):
            blob = f"{error_text}\n{stderr_tail}".lower()
            if "not logged in" in blob or "未登录" in blob or "/login" in blob:
                msg = "Qoder CLI 还没登录，请先在终端运行 qoderclicn login 完成登录"
            else:
                msg = (error_text or stderr_tail or "Qoder CLI 没有返回内容").strip()[:300]
            self.signal.emit({"kind": "error", "message": msg})
        elif result_text and not shown_any:
            self.signal.emit({"kind": "assistant_text", "text": result_text})
        self.signal.emit(
            {
                "kind": "result",
                "result": result_text,
                "session_id": session_id,
                "is_error": is_error,
                "returncode": rc,
            }
        )
        self.signal.emit({"kind": "done", "cancelled": False, "returncode": rc, "session_id": session_id})


class ChatView(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setObjectName("chatScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("chatInner")
        self.vbox = QVBoxLayout(inner)
        self.vbox.setContentsMargins(14, 12, 14, 12)
        self.vbox.setSpacing(8)
        self.vbox.addStretch(1)
        self.setWidget(inner)
        self._stream_bubble = None
        self._stream_text = ""

    def _insert(self, widget):
        self.vbox.insertWidget(self.vbox.count() - 1, widget)

    @staticmethod
    def _bubble_width(html_text):
        plain = re.sub(r"<[^>]+>", "", html_text or "")
        plain = html.unescape(plain)
        longest = max((len(ln) for ln in plain.split("\n")), default=0)
        return min(620, max(220, int(longest * 13.5) + 36))

    def _scroll_bottom(self):
        sb = self.verticalScrollBar()
        QTimer.singleShot(0, lambda: sb.setValue(sb.maximum()))

    def _add_bubble(self, html_text, obj_name, align="left", who=None):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        col = QVBoxLayout()
        col.setSpacing(2)
        if who:
            lbl_who = QLabel(who)
            lbl_who.setObjectName("who")
            col.addWidget(lbl_who)
        bubble = QLabel(html_text)
        bubble.setObjectName(obj_name)
        bubble.setTextFormat(Qt.RichText)
        bubble.setWordWrap(True)
        bubble.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        bubble.setOpenExternalLinks(True)
        bubble.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        bubble.setMaximumWidth(620)
        bubble.setMinimumWidth(self._bubble_width(html_text))
        col.addWidget(bubble)
        if align == "right":
            h.addStretch(1)
            h.addLayout(col)
        else:
            h.addLayout(col)
            h.addStretch(1)
        self._insert(row)
        self._scroll_bottom()
        return bubble

    def add_user(self, text):
        self.end_assistant()
        esc = html.escape(text).replace("\n", "<br>")
        self._add_bubble(esc, "bubbleUser", align="right", who="你")

    def add_system(self, text):
        esc = html.escape(text)
        self._add_bubble(esc, "bubbleSystem", align="left")

    def add_error(self, text):
        self.end_assistant()
        esc = html.escape(text).replace("\n", "<br>")
        self._add_bubble(esc, "bubbleError", align="left")

    def add_tool(self, name, summary):
        self.end_assistant()
        txt = f"🔧 调用工具：<b>{html.escape(name or '工具')}</b>"
        if summary:
            txt += f"<br><span style='color:#B59A8E;'>{html.escape(summary)}</span>"
        self._add_bubble(txt, "bubbleTool", align="left")

    def start_assistant(self):
        if self._stream_bubble is not None:
            return
        self._stream_text = ""
        self._stream_bubble = self._add_bubble("…", "bubbleAssistant", align="left", who="Qoder CLI")
        # 给气泡加一个小标题容器里的 who 已由 _add_bubble 创建

    def append_delta(self, text):
        if self._stream_bubble is None:
            self.start_assistant()
            self._stream_text = ""
        self._stream_text += text
        html_text = md_to_html(self._stream_text)
        self._stream_bubble.setMinimumWidth(self._bubble_width(html_text))
        self._stream_bubble.setText(html_text)
        self._scroll_bottom()

    def add_assistant_text(self, text):
        self.end_assistant()
        b = self._add_bubble(md_to_html(text), "bubbleAssistant", align="left", who="Qoder CLI")
        self._stream_bubble = None
        return b

    def end_assistant(self):
        if self._stream_bubble is not None:
            if self._stream_text:
                self._stream_bubble.setText(md_to_html(self._stream_text))
            elif self._stream_bubble.text() == "…":
                self._stream_bubble.setText("")
        self._stream_bubble = None
        self._stream_text = ""

    def clear_all(self):
        self.end_assistant()
        while self.vbox.count() > 1:
            item = self.vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()


class SettingsDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Qoder CLI 桌面版 · 设置")
        self.setObjectName("settingsRoot")
        self.setStyleSheet(STYLE + EXTRA_STYLE)
        self.setMinimumWidth(540)
        self.cfg = dict(cfg)
        form = QFormLayout(self)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.ed_command = QLineEdit(cfg.get("cli_command", ""))
        self.ed_command.setPlaceholderText("留空自动检测（qoderclicn / qodercn / qoder）")
        self.ed_cwd = QLineEdit(cfg.get("cli_cwd", ""))
        self.ed_cwd.setPlaceholderText("留空使用用户主目录")
        self.ed_model = QLineEdit(cfg.get("cli_model", ""))
        self.ed_model.setPlaceholderText("留空使用 CLI 默认模型")
        self.cb_perm = QComboBox()
        self.cb_perm.addItem("默认权限（遇到需授权操作会停下）", "default")
        self.cb_perm.addItem("自动接受文件编辑（accept_edits）", "accept_edits")
        self.cb_perm.addItem("跳过所有权限检查（无人值守推荐）", "bypass")
        pidx = self.cb_perm.findData(cfg.get("cli_permission_mode", "default"))
        self.cb_perm.setCurrentIndex(max(0, pidx))
        self.sp_turns = QSpinBox()
        self.sp_turns.setRange(0, 200)
        self.sp_turns.setSpecialValueText("不限")
        self.sp_turns.setSuffix(" 轮")
        try:
            self.sp_turns.setValue(int(cfg.get("cli_max_turns", 0) or 0))
        except (TypeError, ValueError):
            self.sp_turns.setValue(0)
        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(30, 3600)
        self.sp_timeout.setSuffix(" 秒")
        self.sp_timeout.setValue(int(cfg.get("reply_timeout_sec", 900)))
        self.ed_allowed = QLineEdit(cfg.get("cli_allowed_tools", ""))
        self.ed_allowed.setPlaceholderText("如 Read,Write,Bash（留空不限制）")
        self.ed_disallowed = QLineEdit(cfg.get("cli_disallowed_tools", ""))
        self.ed_disallowed.setPlaceholderText("如 Bash（留空不禁止）")
        self.ed_extra = QLineEdit(cfg.get("cli_extra_args", ""))
        self.ed_extra.setPlaceholderText("其他 CLI 参数，如 --reasoning-effort high")
        self.chk_autostart = QCheckBox("开机自动启动（启动后缩在托盘里待命）")
        self.chk_autostart.setChecked(is_autostart())
        self.btn_test = QPushButton("检测 CLI")
        self.btn_test.setObjectName("ghost")
        self.btn_test.setFixedHeight(28)
        self.btn_test.clicked.connect(self._test_cli)
        self.lbl_test = QLabel("")
        self.lbl_test.setObjectName("hint")
        self.lbl_test.setWordWrap(True)
        row_test = QHBoxLayout()
        row_test.addWidget(self.btn_test)
        row_test.addWidget(self.lbl_test, 1)
        form.addRow("CLI 路径：", self.ed_command)
        form.addRow("工作目录：", self.ed_cwd)
        form.addRow("模型：", self.ed_model)
        form.addRow("权限模式：", self.cb_perm)
        form.addRow("最大轮数：", self.sp_turns)
        form.addRow("回复超时：", self.sp_timeout)
        form.addRow("允许工具：", self.ed_allowed)
        form.addRow("禁止工具：", self.ed_disallowed)
        form.addRow("额外参数：", self.ed_extra)
        form.addRow("", self.chk_autostart)
        form.addRow("", row_test)
        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("ghost")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("保存设置")
        btn_ok.clicked.connect(self._ok)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        form.addRow("", btns)

    def _test_cli(self):
        cfg = {"cli_command": self.ed_command.text().strip(), "cli_cwd": self.ed_cwd.text().strip()}
        exe = find_cli(cfg)
        if not exe:
            self.lbl_test.setText("没找到 Qoder CLI，请先安装 qoderclicn 或填写路径")
            return
        ok, msg = cli_version(cfg)
        self.lbl_test.setText(f"CLI 可用：{os.path.basename(exe)} {msg}" if ok else f"检测失败：{msg}")

    def _ok(self):
        cfg = dict(self.cfg)
        cfg.update(
            {
                "cli_command": self.ed_command.text().strip(),
                "cli_cwd": self.ed_cwd.text().strip(),
                "cli_model": self.ed_model.text().strip(),
                "cli_permission_mode": self.cb_perm.currentData(),
                "cli_max_turns": self.sp_turns.value(),
                "reply_timeout_sec": self.sp_timeout.value(),
                "cli_allowed_tools": self.ed_allowed.text().strip(),
                "cli_disallowed_tools": self.ed_disallowed.text().strip(),
                "cli_extra_args": self.ed_extra.text().strip(),
                "autostart": self.chk_autostart.isChecked(),
            }
        )
        self.cfg = cfg
        self.accept()


class VoiceListener(QThread):
    recognized = Signal(str)
    state = Signal(str)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            import numpy as np
            import sherpa_onnx as so
            import sounddevice as sd
            import voice_io as vio
        except Exception as e:
            self.state.emit(f"语音组件加载失败：{e}")
            return
        try:
            models_dir = app_env.res_path(self.cfg.get("models_dir", "models"))
            kws = vio.make_kws(models_dir, app_env.res_path(self.cfg.get("keywords_file", "keywords.txt")))
            vad_cfg = vio.make_vad_config(models_dir)
            asr = vio.make_asr(models_dir)
        except Exception as e:
            self.state.emit(f"语音模型加载失败：{e}")
            return
        if self._stop:
            return
        try:
            with sd.InputStream(
                device=self.cfg.get("input_device"),
                samplerate=vio.SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=1600,
            ) as st:
                kws_stream = kws.create_stream()
                self.state.emit("等待唤醒词「小花小花」")
                while not self._stop:
                    data, _ = st.read(1600)
                    chunk = data.reshape(-1).astype(np.float32)
                    pk = float(np.abs(chunk).max())
                    g = min(max(0.5 / max(pk, 1e-4), 1.0), 8.0)
                    kws_stream.accept_waveform(vio.SAMPLE_RATE, chunk * g)
                    while kws.is_ready(kws_stream):
                        kws.decode_stream(kws_stream)
                    res = kws.get_result(kws_stream)
                    if not (res and res.strip()):
                        continue
                    kws.reset_stream(kws_stream)
                    self.state.emit("听到唤醒词，请说指令…")
                    text = self._capture(st, so, np, vio, vad_cfg, asr)
                    if self._stop:
                        break
                    if text:
                        self.recognized.emit(text)
                        self.state.emit("等待唤醒词「小花小花」")
                    else:
                        self.state.emit("没听清，再喊我一次吧")
        except Exception as e:
            if not self._stop:
                self.state.emit(f"麦克风异常：{e}")

    def _capture(self, st, so, np, vio, vad_cfg, asr):
        vad = so.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=20)
        vad.reset()
        buf = np.zeros(0, dtype=np.float32)
        segs = []
        started = False
        t0 = time.time()
        last_speech = t0
        while not self._stop:
            data, _ = st.read(1600)
            chunk = data.reshape(-1).astype(np.float32)
            pk = float(np.abs(chunk).max())
            g = min(max(0.5 / max(pk, 1e-4), 1.0), 16.0)
            chunk = chunk * g
            buf = np.concatenate([buf, chunk])
            buf = vio.vad_feed(vad, buf)
            if vad.is_speech_detected():
                started = True
                last_speech = time.time()
            new = vio.vad_drain_segments(vad)
            if new:
                segs.extend(new)
            now = time.time()
            if segs and not vad.is_speech_detected():
                break
            if not started and now - t0 > 7:
                return ""
            if started and now - last_speech > 4:
                vad.flush()
                segs.extend(vio.vad_drain_segments(vad))
                break
            if now - t0 > 20:
                vad.flush()
                segs.extend(vio.vad_drain_segments(vad))
                break
        if not segs:
            return ""
        audio = np.concatenate(segs)
        if len(audio) < int(0.25 * vio.SAMPLE_RATE):
            return ""
        try:
            return vio.transcribe(asr, audio)
        except Exception:
            return ""


class MainWindow(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.session_id = None
        self.worker = None
        self.busy = False
        self.tray = None
        self._allow_close = False
        self._tray_hint_shown = False
        self._cli_ver = ""
        self.voice_thread = None
        self.voice_active = False
        self.setWindowTitle("Qoder CLI 桌面版")
        self.setObjectName("root")
        self.setStyleSheet(STYLE + EXTRA_STYLE)
        self.resize(880, 700)
        self.setMinimumSize(640, 480)
        self._build()
        self._probe_cli()
        self._refresh_header()
        self.set_voice_active(bool(self.cfg.get("voice_active", True)), persist=False)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(2)
        lbl_title = QLabel("Qoder CLI 桌面版")
        lbl_title.setObjectName("big")
        self.lbl_sub = QLabel("")
        self.lbl_sub.setObjectName("hint")
        self.lbl_sub.setWordWrap(True)
        left.addWidget(lbl_title)
        left.addWidget(self.lbl_sub)
        head.addLayout(left, 1)
        self.btn_new = QPushButton("新建会话")
        self.btn_new.setObjectName("ghost")
        self.btn_new.clicked.connect(self.new_session)
        self.btn_history = QPushButton("历史会话")
        self.btn_history.setObjectName("ghost")
        self.btn_history.clicked.connect(self.history)
        self.btn_settings = QPushButton("设置")
        self.btn_settings.setObjectName("ghost")
        self.btn_settings.clicked.connect(self.open_settings)
        head.addWidget(self.btn_new)
        head.addWidget(self.btn_history)
        head.addWidget(self.btn_settings)
        root.addLayout(head)

        self.chat = ChatView()
        root.addWidget(self.chat, 1)

        prog = QHBoxLayout()
        self.lbl_voice = QLabel("")
        self.lbl_voice.setObjectName("voiceTag")
        prog.addWidget(self.lbl_voice)
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("statusLine")
        prog.addWidget(self.lbl_status, 1)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setObjectName("stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop)
        prog.addWidget(self.btn_stop)
        root.addLayout(prog)

        inp = QHBoxLayout()
        inp.setSpacing(8)
        self.ed_input = QPlainTextEdit()
        self.ed_input.setObjectName("input")
        self.ed_input.setPlaceholderText("输入要对 Qoder CLI 说的话，Enter 发送，Shift+Enter 换行…")
        self.ed_input.setFixedHeight(74)
        self.ed_input.installEventFilter(self)
        inp.addWidget(self.ed_input, 1)
        self.btn_send = QPushButton("发送")
        self.btn_send.setObjectName("send")
        self.btn_send.setFixedHeight(74)
        self.btn_send.clicked.connect(self.send)
        inp.addWidget(self.btn_send)
        root.addLayout(inp)

        self.chat.add_system("已在托盘待命喵～输入内容就能和本机 Qoder CLI 对话。Enter 发送，Shift+Enter 换行。")

    def eventFilter(self, obj, event):
        if obj is self.ed_input and event.type() == event.Type.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
                self.send()
                return True
        return super().eventFilter(obj, event)

    def _probe_cli(self):
        try:
            ok, msg = cli_version(self.cfg)
            self._cli_ver = msg if ok else ""
        except Exception:
            self._cli_ver = ""

    def _refresh_header(self):
        exe = find_cli(self.cfg)
        cli_txt = os.path.basename(exe) if exe else "未找到"
        if exe and self._cli_ver:
            cli_txt += " " + self._cli_ver
        sid = (self.session_id[:8] + "…") if self.session_id else "新会话"
        cwd = (self.cfg.get("cli_cwd") or "").strip() or os.path.expanduser("~")
        self.lbl_sub.setText(f"CLI：{cli_txt}　·　会话：{sid}　·　目录：{cwd}")

    def _set_busy(self, busy):
        self.busy = busy
        self.btn_send.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        self.btn_new.setEnabled(not busy)
        self.btn_history.setEnabled(not busy)

    def toggle_voice(self):
        self.set_voice_active(not self.voice_active)

    def set_voice_active(self, active, persist=True):
        self.voice_active = bool(active)
        if self.voice_active:
            if self.voice_thread is None or not self.voice_thread.isRunning():
                self.voice_thread = VoiceListener(self.cfg)
                self.voice_thread.recognized.connect(self._on_voice_text)
                self.voice_thread.state.connect(self._on_voice_state)
                self.voice_thread.start()
        else:
            if self.voice_thread is not None:
                self.voice_thread.stop()
                self.voice_thread.wait(3000)
                self.voice_thread = None
        if persist:
            self.cfg["voice_active"] = self.voice_active
            save_cfg(self.cfg)
        self._update_voice_ui()

    def _update_voice_ui(self):
        if self.voice_active:
            self.lbl_voice.setText("🎤 收音已激活")
        else:
            self.lbl_voice.setText("🔇 收音已暂停")
        if self.tray is not None and hasattr(self.tray, "refresh_voice"):
            self.tray.refresh_voice()

    def _on_voice_state(self, msg):
        if self.voice_active and not self.busy:
            self.lbl_status.setText(f"语音：{msg}")

    def _on_voice_text(self, text):
        if self.busy:
            self.ed_input.setPlainText(text)
            self.lbl_status.setText("收到语音，当前还在回复，已填入输入框")
            return
        self.ed_input.setPlainText(text)
        self.send()

    def send(self):
        if self.busy:
            return
        text = self.ed_input.toPlainText().strip()
        if not text:
            return
        exe = find_cli(self.cfg)
        if not exe:
            self.chat.add_error("未找到 Qoder CLI，请先安装 qoderclicn，或在设置里填写 CLI 路径。")
            return
        cwd = (self.cfg.get("cli_cwd") or "").strip()
        cwd = os.path.expanduser(cwd) if cwd else os.path.expanduser("~")
        if not os.path.isdir(cwd):
            cwd = os.path.expanduser("~")
        args = build_args(self.cfg, exe, text, self.session_id, partial=True)
        self.chat.add_user(text)
        self.ed_input.clear()
        self.lbl_status.setText("正在思考…")
        self._set_busy(True)
        self.worker = RunWorker(args, cwd, self.cfg.get("reply_timeout_sec", 900))
        self.worker.signal.connect(self._on_event)
        self.worker.finished.connect(self._on_worker_finished)
        self.worker.start()

    def _on_event(self, ev):
        kind = ev.get("kind")
        if kind == "init":
            sid = ev.get("session_id")
            if sid:
                self.session_id = sid
                self._refresh_header()
        elif kind == "status":
            self.lbl_status.setText(ev.get("text") or "处理中…")
        elif kind == "delta":
            self.chat.append_delta(ev.get("text") or "")
            self.lbl_status.setText("正在回复…")
        elif kind == "text_done":
            self.chat.end_assistant()
        elif kind == "tool_start":
            self.lbl_status.setText(f"调用工具：{ev.get('name') or '工具'}…")
        elif kind == "tool":
            self.chat.add_tool(ev.get("name") or "", ev.get("summary") or "")
            self.lbl_status.setText("正在继续…")
        elif kind == "assistant_text":
            self.chat.add_assistant_text(ev.get("text") or "")
            self.lbl_status.setText("正在回复…")
        elif kind == "error":
            self.chat.add_error(ev.get("message") or "出错了")
        elif kind == "result":
            sid = ev.get("session_id")
            if sid:
                self.session_id = sid
                self._refresh_header()
        elif kind == "done":
            self.chat.end_assistant()
            self._set_busy(False)
            if ev.get("cancelled"):
                self.chat.add_system("已停止生成。")
                self.lbl_status.setText("已停止")
            else:
                self.lbl_status.setText("就绪")
            self._refresh_header()

    def _on_worker_finished(self):
        self.worker = None

    def stop(self):
        if self.worker is not None:
            self.worker.cancel()
            self.lbl_status.setText("正在停止…")

    def new_session(self):
        if self.busy:
            self.lbl_status.setText("正在运行，先点「停止」再新建会话喵")
            return
        self.session_id = None
        self.chat.clear_all()
        self.chat.add_system("已新建会话，开始和 Qoder CLI 对话吧喵～")
        self._refresh_header()
        self.lbl_status.setText("新会话")

    def history(self):
        if self.busy:
            self.lbl_status.setText("正在运行，先点「停止」再看历史会话喵")
            return
        sessions = list_sessions(self.cfg)
        if not sessions:
            QMessageBox.information(self, "历史会话", "当前目录没有找到历史会话喵")
            return
        items = [f"{s['title']}（{s['when']}）" for s in sessions]
        item, ok = QInputDialog.getItem(self, "历史会话", "选择要恢复的会话：", items, 0, False)
        if not ok or not item:
            return
        idx = items.index(item)
        s = sessions[idx]
        self.session_id = s["session_id"]
        self.chat.clear_all()
        self.chat.add_system(f"已恢复会话：{s['title']}，直接输入继续对话喵～")
        self._refresh_header()
        self.lbl_status.setText("已恢复会话")

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() == QDialog.Accepted:
            self.cfg = dlg.cfg
            save_cfg(self.cfg)
            try:
                set_autostart(bool(self.cfg.get("autostart")))
            except Exception:
                pass
            self._probe_cli()
            self._refresh_header()
            self.lbl_status.setText("设置已保存喵～")

    def show_and_raise(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_raise()

    def closeEvent(self, event):
        if self._allow_close or self.tray is None:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._tray_hint_shown and self.tray is not None:
            self.tray.showMessage("Qoder CLI 桌面版", "已缩到托盘，点击小猫图标随时打开喵", make_cat_icon(), 3000)
            self._tray_hint_shown = True

    def quit_app(self):
        self._allow_close = True
        if self.worker is not None:
            try:
                self.worker.cancel()
            except Exception:
                pass
        if self.voice_thread is not None:
            try:
                self.voice_thread.stop()
                self.voice_thread.wait(2000)
            except Exception:
                pass
            self.voice_thread = None
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()


class CliTray(QSystemTrayIcon):
    def __init__(self, win):
        super().__init__(make_cat_icon())
        self.win = win
        self.menu = QMenu()
        self.act_voice = QAction("暂停", self.menu)
        self.act_voice.triggered.connect(win.toggle_voice)
        self.act_settings = QAction("设置", self.menu)
        self.act_settings.triggered.connect(win.open_settings)
        self.act_quit = QAction("退出", self.menu)
        self.act_quit.triggered.connect(win.quit_app)
        self.menu.addAction(self.act_voice)
        self.menu.addAction(self.act_settings)
        self.menu.addAction(self.act_quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)
        self.refresh_voice()

    def refresh_voice(self):
        active = self.win.voice_active
        self.act_voice.setText("暂停" if active else "激活")
        if active:
            self.setToolTip("Qoder CLI 桌面版\n收音：已激活（说「小花小花」唤醒）\n左键：打开/隐藏窗口\n右键：菜单")
        else:
            self.setToolTip("Qoder CLI 桌面版\n收音：已暂停\n左键：打开/隐藏窗口\n右键：菜单")

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.win.toggle_window()


def acquire_single_instance():
    global LOCK_FH
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.CreateMutexW(None, False, "Local\\CliDesktopTray")
        return k32.GetLastError() != 183
    import fcntl
    import tempfile

    path = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "cli-desktop.lock")
    fh = open(path, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    fh.write(str(os.getpid()))
    fh.flush()
    LOCK_FH = fh
    return True


def main():
    if not acquire_single_instance():
        return
    if not sys.platform.startswith("win") and os.environ.get("QT_QPA_PLATFORM", "").startswith("dxcb"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    icon = make_cat_icon()
    app.setWindowIcon(icon)
    cfg = load_cfg()
    try:
        if cfg.get("autostart"):
            set_autostart(True)
    except Exception:
        pass
    win = MainWindow(cfg)
    win.setWindowIcon(icon)
    tray = CliTray(win)
    win.tray = tray
    win._update_voice_ui()
    tray.show()
    if "--show" in sys.argv:
        win.show()
    else:
        tray.showMessage("Qoder CLI 桌面版", "已在托盘待命喵～点击小猫图标打开窗口", icon, 4000)
    app.exec()


if __name__ == "__main__":
    main()
