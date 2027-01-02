"""小花语音助手 · 托盘与设置界面。左键激活/暂停并气泡提示，右键菜单。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    import ctypes
    import winreg

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import app_env

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "XiaohuaVoiceAssistant"
LINUX_AUTOSTART = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "autostart",
    "xiaohua-voice-assistant.desktop",
)
LOCK_FH = None
CFG_PATH = app_env.CONFIG_PATH
LOG_PATH = app_env.LOG_PATH

VOICES = [
    ("晓伊 · 清纯活泼少女（推荐）", "zh-CN-XiaoyiNeural"),
    ("晓晓 · 温柔少女", "zh-CN-XiaoxiaoNeural"),
    ("云希 · 阳光少年", "zh-CN-YunxiNeural"),
    ("云健 · 沉稳男声", "zh-CN-YunjianNeural"),
    ("晓北 · 东北话", "zh-CN-liaoning-XiaobeiNeural"),
    ("晓妮 · 陕西话", "zh-CN-shaanxi-XiaoniNeural"),
]

ASSIST = {"ready": False, "a": None}


def load_cfg():
    return app_env.load_config()


def save_cfg(cfg):
    app_env.save_config(cfg)


def icon_path():
    if IS_WINDOWS:
        return os.path.join(BASE, "assets", "xiaohua.ico")
    if app_env.FROZEN:
        installed = "/usr/share/icons/hicolor/256x256/apps/xiaohua-voice-assistant.png"
        if os.path.exists(installed):
            return installed
    for p in (os.path.join(BASE, "assets", "xiaohua.png"), os.path.join(app_env.RES_DIR, "assets", "xiaohua.png")):
        if os.path.exists(p):
            return p
    return ""


def autostart_cmd():
    if IS_WINDOWS:
        if app_env.FROZEN:
            return f'"{sys.executable}"'
        pyw = os.path.join(BASE, ".venv", "Scripts", "pythonw.exe")
        script = os.path.join(BASE, "xiaohua_tray.py")
        return f'"{pyw}" "{script}"'
    if app_env.FROZEN:
        return f'"{sys.executable}"'
    launcher = os.path.join(BASE, "start_xiaohua.sh")
    if os.path.exists(launcher):
        return f'"{launcher}"'
    return f'"{os.path.join(BASE, ".venv", "bin", "python")}" "{os.path.join(BASE, "xiaohua_tray.py")}"'


def set_autostart(enable):
    if IS_WINDOWS:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, autostart_cmd())
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass
        return
    if enable:
        os.makedirs(os.path.dirname(LINUX_AUTOSTART), exist_ok=True)
        icon = icon_path()
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            "Name=小花语音助手",
            "Comment=语音唤醒并对话 Qoder CLI / Qoder CN",
            f"Exec={autostart_cmd()}",
        ]
        if icon:
            lines.append(f"Icon={icon}")
        lines += [
            "Terminal=false",
            "X-GNOME-Autostart-enabled=true",
            "Hidden=false",
        ]
        with open(LINUX_AUTOSTART, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    else:
        try:
            os.remove(LINUX_AUTOSTART)
        except FileNotFoundError:
            pass


def is_autostart():
    if IS_WINDOWS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as k:
                v, _ = winreg.QueryValueEx(k, APP_NAME)
                return v == autostart_cmd()
        except OSError:
            return False
    if not os.path.exists(LINUX_AUTOSTART):
        return False
    try:
        with open(LINUX_AUTOSTART, "r", encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return False
    return "Hidden=true" not in content


def _draw_cat(p, s):
    """画一只三花猫头像 (0..1 坐标系按 s 缩放)。"""
    p.setRenderHint(QPainter.Antialiasing, True)

    def poly(pts, color):
        path = QPainterPath()
        path.moveTo(pts[0][0] * s, pts[0][1] * s)
        for x, y in pts[1:]:
            path.lineTo(x * s, y * s)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPath(path)

    def ell(cx, cy, rx, ry, color):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF((cx - rx) * s, (cy - ry) * s, rx * 2 * s, ry * 2 * s))

    # 耳朵
    poly([(0.13, 0.46), (0.20, 0.07), (0.48, 0.24)], "#F4A64A")
    poly([(0.87, 0.46), (0.80, 0.07), (0.52, 0.24)], "#4A4442")
    poly([(0.21, 0.40), (0.25, 0.17), (0.40, 0.27)], "#FFB9C6")
    poly([(0.79, 0.40), (0.75, 0.17), (0.60, 0.27)], "#FFB9C6")

    # 头
    ell(0.5, 0.58, 0.41, 0.37, "#FFF7EC")
    head = QPainterPath()
    head.addEllipse(QRectF(0.09 * s, 0.21 * s, 0.82 * s, 0.74 * s))
    p.save()
    p.setClipPath(head)
    ell(0.30, 0.33, 0.22, 0.17, "#F4A64A")
    ell(0.77, 0.43, 0.17, 0.15, "#4A4442")
    ell(0.80, 0.68, 0.09, 0.07, "#F4A64A")
    p.restore()

    # 眼睛
    for ex in (0.37, 0.63):
        ell(ex, 0.58, 0.078, 0.088, "#3A2E2B")
        ell(ex - 0.026, 0.545, 0.027, 0.031, "#FFFFFF")
        ell(ex + 0.022, 0.612, 0.012, 0.013, "#FFFFFF")
    # 腮红
    ell(0.25, 0.69, 0.07, 0.04, "#FFC6CF")
    ell(0.75, 0.69, 0.07, 0.04, "#FFC6CF")

    # 鼻子
    poly([(0.465, 0.665), (0.535, 0.665), (0.50, 0.705)], "#FF93A6")

    # 嘴巴 ω
    pen = QPen(QColor("#6B4C42"), max(1.2, 0.022 * s))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for sign in (-1, 1):
        path = QPainterPath()
        path.moveTo(0.50 * s, 0.705 * s)
        path.quadTo((0.50 + sign * 0.035) * s, 0.755 * s, (0.50 + sign * 0.085) * s, 0.712 * s)
        p.drawPath(path)

    # 胡须
    wpen = QPen(QColor("#D9B9A4"), max(1.0, 0.014 * s))
    wpen.setCapStyle(Qt.RoundCap)
    p.setPen(wpen)
    for sign in (-1, 1):
        p.drawLine((0.5 + sign * 0.24) * s, 0.64 * s, (0.5 + sign * 0.40) * s, 0.62 * s)
        p.drawLine((0.5 + sign * 0.24) * s, 0.69 * s, (0.5 + sign * 0.40) * s, 0.71 * s)


def make_cat_icon():
    icon = QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 128, 256):
        pix = QPixmap(sz, sz)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        _draw_cat(p, sz)
        p.end()
        icon.addPixmap(pix)
    return icon


STYLE = """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei", sans-serif; font-size: 13px; color: #4A3B36; }
QWidget#root { background: #FFF6F0; }
QScrollArea { background: #FFF6F0; border: none; }
QGroupBox { background: #FFFFFF; border: 1px solid #F3D9C9; border-radius: 12px;
            margin-top: 12px; padding: 12px 12px 4px 12px; font-weight: bold; color: #E8758A; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; }
QLineEdit, QSpinBox, QComboBox { background: #FFFBF8; border: 1px solid #EFD3C2;
            border-radius: 8px; padding: 3px 8px; min-height: 18px; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border: 1px solid #FF9FB0; }
QCheckBox { spacing: 8px; font-weight: normal; }
QPushButton { background: #FFB3C1; color: #FFFFFF; border: none; border-radius: 10px;
            padding: 8px 16px; font-weight: bold; }
QPushButton:hover { background: #FF9FB0; }
QPushButton:pressed { background: #F58CA1; }
QPushButton#ghost { background: #FFF0EA; color: #D97A8C; border: 1px solid #F3D9C9; }
QPushButton#ghost:hover { background: #FFE4DA; }
QLabel#hint { color: #B59A8E; font-weight: normal; }
QLabel#status { color: #E8758A; font-weight: bold; }
QLabel#big { font-size: 20px; font-weight: bold; color: #E8758A; }
"""


def _parse_rate(s):
    try:
        return int(str(s).replace("%", "").replace("+", "").strip())
    except Exception:
        return 8


def _parse_pitch(s):
    try:
        return int(str(s).replace("Hz", "").replace("+", "").strip())
    except Exception:
        return 15


class SettingsWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("小花语音助手 · 设置")
        self.setObjectName("root")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(600)
        self.tray = None
        self._build()
        self._load()
        scr = QApplication.primaryScreen()
        avail_h = scr.availableGeometry().height() if scr is not None else 900
        self.resize(600, min(860, max(520, avail_h - 120)))

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("root")
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        root = QVBoxLayout(inner)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(6)

        head = QVBoxLayout()
        lbl_title = QLabel("小花语音助手")
        lbl_title.setObjectName("big")
        lbl_sub = QLabel("左键点击托盘里的小猫头像可切换激活/暂停并弹出气泡提示，右键菜单可打开设置或退出喵～")
        lbl_sub.setObjectName("hint")
        head.addWidget(lbl_title)
        head.addWidget(lbl_sub)
        root.addLayout(head)

        # ---- 常规 ----
        g1 = QGroupBox("常规")
        v1 = QVBoxLayout(g1)
        self.chk_autostart = QCheckBox("开机自动启动（启动后缩在托盘里待命）")
        self.lbl_wake_hint = QLabel("左键点击托盘小猫头像或右键菜单「激活/暂停」控制对唤醒词「小花宝宝」的监听开关（暂停立即停止收音），切换时会弹出气泡提示。")
        self.lbl_wake_hint.setObjectName("hint")
        self.lbl_wake_hint.setWordWrap(True)
        v1.addWidget(self.chk_autostart)
        v1.addWidget(self.lbl_wake_hint)
        root.addWidget(g1)

        # ---- Qoder 交互方式 ----
        gcli = QGroupBox("Qoder 交互方式（默认 CLI，可切换桌面端注入）")
        fcli = QFormLayout(gcli)
        fcli.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        fcli.setHorizontalSpacing(10)
        fcli.setVerticalSpacing(5)
        self.cb_backend = QComboBox()
        self.cb_backend.addItem("Qoder CLI（命令行交互，默认）", "cli")
        self.cb_backend.addItem("注入新任务（每次唤醒新建 Qoder 任务）", "desktop_new")
        self.cb_backend.addItem("注入当前任务（直接注入当前打开的任务）", "desktop_current")
        self.ed_cli_command = QLineEdit()
        self.ed_cli_command.setPlaceholderText("留空自动检测（qodercn / qoderclicn / qoder）")
        self.ed_cli_cwd = QLineEdit()
        self.ed_cli_cwd.setPlaceholderText("留空使用用户主目录")
        self.ed_cli_model = QLineEdit()
        self.ed_cli_model.setPlaceholderText("留空使用 CLI 默认模型")
        self.cb_cli_perm = QComboBox()
        self.cb_cli_perm.addItem("跳过所有权限检查（默认，无人值守推荐）", "bypass")
        self.cb_cli_perm.addItem("默认权限（遇到需授权操作会停下）", "default")
        self.cb_cli_perm.addItem("自动接受文件编辑（accept_edits）", "accept_edits")
        self.sp_cli_turns = QSpinBox()
        self.sp_cli_turns.setRange(0, 200)
        self.sp_cli_turns.setSpecialValueText("不限")
        self.sp_cli_turns.setSuffix(" 轮")
        self.ed_cli_allowed = QLineEdit()
        self.ed_cli_allowed.setPlaceholderText("如 Read,Write,Bash（留空不限制）")
        self.ed_cli_disallowed = QLineEdit()
        self.ed_cli_disallowed.setPlaceholderText("如 Bash（留空不禁止）")
        self.ed_cli_extra = QLineEdit()
        self.ed_cli_extra.setPlaceholderText("其他 CLI 参数，如 --reasoning-effort high")
        self.btn_test_cli = QPushButton("检测 CLI")
        self.btn_test_cli.setObjectName("ghost")
        self.btn_test_cli.setFixedHeight(28)
        self.btn_test_cli.clicked.connect(self._test_cli)
        row_cli_test = QHBoxLayout()
        row_cli_test.addWidget(self.btn_test_cli)
        row_cli_test.addStretch(1)
        lbl_cli_hint = QLabel("默认使用 Qoder CLI（首次使用请先在终端运行 qoderclicn login 登录）；也可以切换为「注入新任务」（每次唤醒新建 Qoder 桌面任务）或「注入当前任务」（直接注入当前打开的任务）。CLI 参数随时可编辑，切回 CLI 立即生效。")
        lbl_cli_hint.setObjectName("hint")
        lbl_cli_hint.setWordWrap(True)
        fcli.addRow("交互方式：", self.cb_backend)
        fcli.addRow("CLI 路径：", self.ed_cli_command)
        fcli.addRow("工作目录：", self.ed_cli_cwd)
        fcli.addRow("模型：", self.ed_cli_model)
        fcli.addRow("权限模式：", self.cb_cli_perm)
        fcli.addRow("最大轮数：", self.sp_cli_turns)
        fcli.addRow("允许工具：", self.ed_cli_allowed)
        fcli.addRow("禁止工具：", self.ed_cli_disallowed)
        fcli.addRow("额外参数：", self.ed_cli_extra)
        fcli.addRow("", row_cli_test)
        fcli.addRow("", lbl_cli_hint)
        self.cli_widgets = [
            self.ed_cli_command,
            self.ed_cli_cwd,
            self.ed_cli_model,
            self.cb_cli_perm,
            self.sp_cli_turns,
            self.ed_cli_allowed,
            self.ed_cli_disallowed,
            self.ed_cli_extra,
            self.btn_test_cli,
        ]
        self.cb_backend.currentIndexChanged.connect(self._update_backend_state)
        root.addWidget(gcli)

        # ---- 唤醒与对话 ----
        g2 = QGroupBox("唤醒与对话")
        f2 = QFormLayout(g2)
        f2.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        f2.setHorizontalSpacing(10)
        f2.setVerticalSpacing(5)
        self.ed_wake_word = QLineEdit()
        self.ed_wake_word.setPlaceholderText("小花宝宝")
        self.ed_wake_reply = QLineEdit()
        self.ed_wake_reply.setPlaceholderText("来啦来啦～人家来啦呀～")
        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(3, 30)
        self.sp_timeout.setSuffix(" 秒")
        self.sp_retries = QSpinBox()
        self.sp_retries.setRange(0, 5)
        self.sp_retries.setSuffix(" 次")
        self.chk_new_task = QCheckBox("CLI：每次唤醒新开一个 Qoder CLI 会话（连续对话留在同一个会话里）")
        self.chk_wake_interrupt = QCheckBox("朗读回复时支持唤醒词打断（说唤醒词立即停止朗读并重新聆听）")
        f2.addRow("唤醒词：", self.ed_wake_word)
        f2.addRow("唤醒应答语：", self.ed_wake_reply)
        f2.addRow("连续对话等待：", self.sp_timeout)
        f2.addRow("没听清自动重试：", self.sp_retries)
        f2.addRow("", self.chk_new_task)
        f2.addRow("", self.chk_wake_interrupt)
        root.addWidget(g2)

        # ---- 提示语 ----
        g3 = QGroupBox("提示语")
        f3 = QFormLayout(g3)
        f3.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        f3.setHorizontalSpacing(10)
        f3.setVerticalSpacing(5)
        self.ed_no_speech = QLineEdit()
        self.ed_conv_end = QLineEdit()
        self.ed_bye = QLineEdit()
        f3.addRow("没听清时：", self.ed_no_speech)
        f3.addRow("回到待命时：", self.ed_conv_end)
        f3.addRow("说再见时：", self.ed_bye)
        root.addWidget(g3)

        # ---- 音色与朗读 ----
        g4 = QGroupBox("音色与朗读")
        f4 = QFormLayout(g4)
        f4.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        f4.setHorizontalSpacing(10)
        f4.setVerticalSpacing(5)
        self.cb_engine = QComboBox()
        self.cb_engine.addItem("微软神经网络语音（更自然，需联网）", "edge")
        self.cb_engine.addItem("系统离线语音（备用）", "sapi")
        self.cb_voice = QComboBox()
        for label, code in VOICES:
            self.cb_voice.addItem(label, code)
        self.sp_rate = QSpinBox()
        self.sp_rate.setRange(-50, 100)
        self.sp_rate.setSuffix("%")
        self.sp_pitch = QSpinBox()
        self.sp_pitch.setRange(-50, 50)
        self.sp_pitch.setSuffix("Hz")
        self.sp_maxchars = QSpinBox()
        self.sp_maxchars.setRange(200, 6000)
        self.sp_maxchars.setSingleStep(100)
        self.sp_maxchars.setSuffix(" 字")
        self.btn_test = QPushButton("试听当前音色")
        self.btn_test.setObjectName("ghost")
        self.btn_test.setFixedHeight(28)
        self.btn_test.clicked.connect(self._test_voice)
        row_test = QHBoxLayout()
        row_test.addWidget(self.btn_test)
        row_test.addStretch(1)
        lbl_rate_hint = QLabel("语速/音调越大越活泼，负值会更软萌")
        lbl_rate_hint.setObjectName("hint")
        f4.addRow("朗读引擎：", self.cb_engine)
        f4.addRow("音色：", self.cb_voice)
        f4.addRow("语速：", self.sp_rate)
        f4.addRow("音调：", self.sp_pitch)
        f4.addRow("最大朗读字数：", self.sp_maxchars)
        f4.addRow("", row_test)
        f4.addRow("", lbl_rate_hint)
        root.addWidget(g4)

        # ---- 底部按钮 ----
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_wake = QPushButton("立即唤醒小花")
        self.btn_wake.setObjectName("ghost")
        self.btn_wake.clicked.connect(self._wake_now)
        self.btn_log = QPushButton("打开日志")
        self.btn_log.setObjectName("ghost")
        self.btn_log.clicked.connect(self._open_log)
        self.btn_quit = QPushButton("退出小花")
        self.btn_quit.setObjectName("ghost")
        self.btn_quit.clicked.connect(self._quit)
        self.btn_save = QPushButton("保存设置")
        self.btn_save.clicked.connect(self._save)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setObjectName("ghost")
        self.btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_wake)
        row.addWidget(self.btn_log)
        row.addWidget(self.btn_quit)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        row.addWidget(self.btn_save)

        footer = QWidget()
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(16, 8, 16, 12)
        fl.setSpacing(6)
        fl.addLayout(row)
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("status")
        fl.addWidget(self.lbl_status)
        outer.addWidget(footer)

    def _update_backend_state(self):
        # CLI 参数始终可编辑，切回 CLI 后直接生效
        is_cli = self.cb_backend.currentData() == "cli"
        for w in self.cli_widgets:
            w.setEnabled(True)
        if hasattr(self, "chk_new_task"):
            self.chk_new_task.setEnabled(is_cli)
            self.chk_new_task.setToolTip(
                "" if is_cli else "注入模式由交互方式决定：注入新任务每次唤醒新建，注入当前任务不新建。"
            )

    def _refresh_wake_hint(self, ww):
        self.lbl_wake_hint.setText(
            f"左键点击托盘小猫头像或右键菜单「激活/暂停」控制对唤醒词「{ww}」的监听开关（暂停立即停止收音），切换时会弹出气泡提示。"
        )

    def _load(self):
        cfg = load_cfg()
        self.chk_autostart.setChecked(is_autostart())
        ww = cfg.get("wake_word") or app_env.DEFAULT_WAKE_WORD
        self._refresh_wake_hint(ww)
        self.ed_wake_word.setText(ww)
        self.ed_wake_reply.setText(cfg.get("wake_reply", "来啦来啦～人家来啦呀～"))
        self.sp_timeout.setValue(int(cfg.get("conv_timeout_sec", 8)))
        self.sp_retries.setValue(int(cfg.get("max_capture_retries", 2)))
        self.chk_new_task.setChecked(bool(cfg.get("new_task_per_wake", True)))
        self.chk_wake_interrupt.setChecked(bool(cfg.get("wake_interrupt", True)))
        self.ed_no_speech.setText(cfg.get("no_speech_prompt", "没听清，再喊我一次吧"))
        self.ed_conv_end.setText(cfg.get("conv_end_prompt", "我先待命啦，需要我就喊小花宝宝哦"))
        self.ed_bye.setText(cfg.get("bye_prompt", "拜拜，需要我就喊小花宝宝哦"))
        idx = self.cb_engine.findData(cfg.get("tts_engine", "edge"))
        self.cb_engine.setCurrentIndex(max(0, idx))
        vidx = self.cb_voice.findData(cfg.get("tts_voice", "zh-CN-XiaoyiNeural"))
        self.cb_voice.setCurrentIndex(max(0, vidx))
        self.sp_rate.setValue(_parse_rate(cfg.get("tts_rate", "+8%")))
        self.sp_pitch.setValue(_parse_pitch(cfg.get("tts_pitch", "+15Hz")))
        self.sp_maxchars.setValue(int(cfg.get("max_speak_chars", 1500)))
        backend = app_env.normalize_backend(
            cfg.get("backend", app_env.DEFAULT_CONFIG["backend"]),
            cfg.get("new_task_per_wake", True),
        )
        bidx = self.cb_backend.findData(backend)
        self.cb_backend.setCurrentIndex(max(0, bidx))
        self.ed_cli_command.setText(cfg.get("cli_command", ""))
        self.ed_cli_cwd.setText(cfg.get("cli_cwd", ""))
        self.ed_cli_model.setText(cfg.get("cli_model", ""))
        pidx = self.cb_cli_perm.findData(cfg.get("cli_permission_mode", "bypass"))
        self.cb_cli_perm.setCurrentIndex(max(0, pidx))
        try:
            self.sp_cli_turns.setValue(int(cfg.get("cli_max_turns", 0) or 0))
        except (TypeError, ValueError):
            self.sp_cli_turns.setValue(0)
        self.ed_cli_allowed.setText(cfg.get("cli_allowed_tools", ""))
        self.ed_cli_disallowed.setText(cfg.get("cli_disallowed_tools", ""))
        self.ed_cli_extra.setText(cfg.get("cli_extra_args", ""))
        self._update_backend_state()

    def _flash(self, msg):
        self.lbl_status.setText(msg)
        QTimer.singleShot(4000, lambda: self.lbl_status.setText("") if self.lbl_status.text() == msg else None)

    def _apply_to_tts(self, a, cfg):
        t = a.tts
        t.engine = cfg["tts_engine"]
        t.voice = cfg["tts_voice"]
        t.rate = cfg["tts_rate"]
        t.pitch = cfg["tts_pitch"]

    def _save(self):
        try:
            cfg = load_cfg()
            old_wake_word = cfg.get("wake_word") or app_env.DEFAULT_WAKE_WORD
            new_wake_word = self.ed_wake_word.text().strip() or app_env.DEFAULT_WAKE_WORD
            old_backend = app_env.normalize_backend(
                cfg.get("backend"), cfg.get("new_task_per_wake", True)
            )
            new_backend = self.cb_backend.currentData()
            cfg.update(
                {
                    "autostart": self.chk_autostart.isChecked(),
                    "wake_word": new_wake_word,
                    "wake_reply": self.ed_wake_reply.text().strip() or "来啦来啦～",
                    "conv_timeout_sec": self.sp_timeout.value(),
                    "max_capture_retries": self.sp_retries.value(),
                    "new_task_per_wake": self.chk_new_task.isChecked(),
                    "wake_interrupt": self.chk_wake_interrupt.isChecked(),
                    "no_speech_prompt": self.ed_no_speech.text().strip() or "没听清，再喊我一次吧",
                    "conv_end_prompt": self.ed_conv_end.text().strip() or app_env.DEFAULT_CONFIG["conv_end_prompt"],
                    "bye_prompt": self.ed_bye.text().strip() or app_env.DEFAULT_CONFIG["bye_prompt"],
                    "tts_engine": self.cb_engine.currentData(),
                    "tts_voice": self.cb_voice.currentData(),
                    "tts_rate": f"{self.sp_rate.value():+d}%",
                    "tts_pitch": f"{self.sp_pitch.value():+d}Hz",
                    "max_speak_chars": self.sp_maxchars.value(),
                    "backend": self.cb_backend.currentData(),
                    "cli_command": self.ed_cli_command.text().strip(),
                    "cli_cwd": self.ed_cli_cwd.text().strip(),
                    "cli_model": self.ed_cli_model.text().strip(),
                    "cli_permission_mode": self.cb_cli_perm.currentData(),
                    "cli_max_turns": self.sp_cli_turns.value(),
                    "cli_allowed_tools": self.ed_cli_allowed.text().strip(),
                    "cli_disallowed_tools": self.ed_cli_disallowed.text().strip(),
                    "cli_extra_args": self.ed_cli_extra.text().strip(),
                }
            )
            save_cfg(cfg)
            set_autostart(cfg["autostart"])
            a = ASSIST.get("a")
            if a is not None:
                a.cfg.update(cfg)
                self._apply_to_tts(a, cfg)
                if new_wake_word != old_wake_word:
                    a.request_reload_kws()
                if new_backend != old_backend and hasattr(a, "request_standby"):
                    a.request_standby()
            self._refresh_wake_hint(new_wake_word)
            msg = "已保存喵～设置马上生效"
            if new_wake_word != old_wake_word:
                msg += "，唤醒词已更新"
            if new_backend != old_backend:
                msg += "，已重新转入待命"
            self._flash(msg)
        except Exception as e:
            self._flash(f"保存失败：{e}")

    def _test_voice(self):
        a = ASSIST.get("a")
        if a is None:
            self._flash("小花还在加载模型，稍等一下喵")
            return
        try:
            cfg = load_cfg()
            cfg.update(
                {
                    "tts_engine": self.cb_engine.currentData(),
                    "tts_voice": self.cb_voice.currentData(),
                    "tts_rate": f"{self.sp_rate.value():+d}%",
                    "tts_pitch": f"{self.sp_pitch.value():+d}Hz",
                }
            )
            self._apply_to_tts(a, cfg)
            a.cfg.update(cfg)
            a.tts.say("来啦来啦～我是小花呀，有什么可以帮你喵？")
            self._flash("正在试听～")
        except Exception as e:
            self._flash(f"试听失败：{e}")

    def _test_cli(self):
        from qoder_cli import cli_version, find_cli

        cfg = load_cfg()
        cfg.update(
            {
                "cli_command": self.ed_cli_command.text().strip(),
                "cli_cwd": self.ed_cli_cwd.text().strip(),
            }
        )
        exe = find_cli(cfg)
        if not exe:
            self._flash("没找到 Qoder CLI，请先安装 qoderclicn 或填写路径")
            return
        ok, msg = cli_version(cfg)
        if ok:
            self._flash(f"CLI 可用：{os.path.basename(exe)} {msg}")
        else:
            self._flash(f"CLI 检测失败：{msg}")

    def _wake_now(self):
        a = ASSIST.get("a")
        if a is None:
            self._flash("小花还在加载模型，稍等一下喵")
            return
        a.request_wake()
        self._flash("小花马上来啦～")

    def _open_log(self):
        if os.path.exists(LOG_PATH):
            if IS_WINDOWS:
                os.startfile(LOG_PATH)
            else:
                subprocess.Popen(["xdg-open", LOG_PATH], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self._flash("还没有日志文件喵")

    def _quit(self):
        ret = QMessageBox.question(
            self, "退出小花", "确定要退出小花语音助手吗？退出后需要重新启动才会在托盘待命喵。"
        )
        if ret == QMessageBox.Yes:
            if self.tray is not None:
                self.tray.hide()
            os._exit(0)

    def open_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        self.hide()
        event.ignore()


class CatTray(QSystemTrayIcon):
    def __init__(self, win):
        super().__init__(make_cat_icon())
        self.win = win
        self._last_toggle_ts = 0.0
        self.setToolTip("小花语音助手\n左键：激活/暂停\n右键：菜单")
        self.menu = QMenu()
        self.act_toggle = QAction("激活", self.menu)
        self.act_settings = QAction("设置", self.menu)
        self.act_quit = QAction("退出", self.menu)
        self.menu.addAction(self.act_toggle)
        self.menu.addAction(self.act_settings)
        self.menu.addAction(self.act_quit)
        self.act_toggle.triggered.connect(self._toggle_active)
        self.act_settings.triggered.connect(self.win.open_window)
        self.act_quit.triggered.connect(self._quit)
        self.menu.aboutToShow.connect(self._refresh_menu)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)
        self._refresh_menu()

    def _is_active(self):
        a = ASSIST.get("a")
        return a is not None and not a.is_paused()

    def _refresh_menu(self):
        self.act_toggle.setText("暂停" if self._is_active() else "激活")

    def _notify(self, msg):
        try:
            self.showMessage("小花语音助手", msg, self.icon(), 2500)
        except Exception:
            pass

    def _toggle_active(self):
        a = ASSIST.get("a")
        if a is None:
            self.win._flash("小花还在加载模型，稍等一下喵")
            self._notify("小花还在加载模型，稍等一下喵")
            return
        if a.is_paused():
            a.set_paused(False)
            ww = a._wake_word() if hasattr(a, "_wake_word") else (load_cfg().get("wake_word") or app_env.DEFAULT_WAKE_WORD)
            self._notify(f"已激活，说「{ww}」就能唤醒我喵～")
        else:
            a.set_paused(True)
            self._notify("已暂停，停止收音啦喵～")
        self._refresh_menu()

    def _quit(self):
        a = ASSIST.get("a")
        if a is not None:
            try:
                a.request_stop()
            except Exception:
                pass
        self.hide()
        os._exit(0)

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            now = time.time()
            if now - self._last_toggle_ts < 0.35:
                return
            self._last_toggle_ts = now
            self._toggle_active()


def _run_assistant():
    try:
        import xiaohua

        a = xiaohua.VoiceAssistant()
        ASSIST["a"] = a
        ASSIST["ready"] = True
        a.run()
    except Exception:
        import traceback

        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%H:%M:%S] ") + "托盘启动语音助手失败:\n" + traceback.format_exc() + "\n")


def acquire_single_instance():
    global LOCK_FH
    if IS_WINDOWS:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW(None, False, "Local\\XiaohuaVoiceAssistantTray")
        return k32.GetLastError() != 183
    import fcntl

    path = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "xiaohua-voice-assistant.lock")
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
    if "--cli" in sys.argv:
        os.environ["XIAOHUA_BACKEND"] = "cli"
    if "--backend" in sys.argv:
        i = sys.argv.index("--backend")
        if i + 1 < len(sys.argv):
            os.environ["XIAOHUA_BACKEND"] = sys.argv[i + 1]
    if not acquire_single_instance():
        return
    if not IS_WINDOWS and os.environ.get("QT_QPA_PLATFORM", "").startswith("dxcb"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    icon = make_cat_icon()
    app.setWindowIcon(icon)
    cfg = load_cfg()
    try:
        if cfg.get("autostart", True):
            set_autostart(True)
    except Exception:
        pass
    win = SettingsWindow()
    win.setWindowIcon(icon)
    tray = CatTray(win)
    win.tray = tray
    tray.show()
    if "--settings" in sys.argv:
        win.open_window()
    ww = cfg.get("wake_word") or app_env.DEFAULT_WAKE_WORD
    QTimer.singleShot(
        1500,
        lambda: tray.showMessage("小花语音助手", f"小花已经在托盘待命啦～说「{ww}」就能唤醒我；左键可切换激活/暂停喵", icon, 4000),
    )
    threading.Thread(target=_run_assistant, daemon=True).start()
    app.exec()


if __name__ == "__main__":
    main()

