"""Qoder Desktop UI injection + session jsonl watching (Windows)."""
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import re
import time

import comtypes
import comtypes.client

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetForegroundWindow.restype = wt.HWND
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.mouse_event.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_void_p]
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_void_p]
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
user32.CloseClipboard.restype = wt.BOOL
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = wt.LPVOID
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]

VK_RETURN, VK_CONTROL, VK_A, VK_V, VK_DELETE = 0x0D, 0x11, 0x41, 0x56, 0x2E
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
CF_UNICODETEXT = 13


def log_fn(fn):
    return fn


def set_clipboard(text):
    data = (text + "\0").encode("utf-16-le")
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x0002, len(data))
        if not h:
            return False
        ptr = kernel32.GlobalLock(h)
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(h)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        user32.CloseClipboard()


def _tap(vk):
    user32.keybd_event(vk, 0, 0, None)
    time.sleep(0.03)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, None)
    time.sleep(0.05)


def _combo(mod, vk):
    user32.keybd_event(mod, 0, 0, None)
    time.sleep(0.03)
    _tap(vk)
    user32.keybd_event(mod, 0, KEYEVENTF_KEYUP, None)
    time.sleep(0.05)


def _click(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
    time.sleep(0.05)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, None)


def find_qoder_hwnds(title):
    hwnds = []
    proc_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def _cb(h, l):
        if user32.IsWindowVisible(h):
            tb = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(h, tb, 256)
            cb = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(h, cb, 256)
            if tb.value == title and cb.value == "Chrome_WidgetWin_1":
                hwnds.append(h)
        return True

    user32.EnumWindows(proc_type(_cb), 0)
    return hwnds


class QoderUI:
    def __init__(self, title, log=print):
        self.title = title
        self.log = log
        self.hwnd = None
        self.root = None
        self.uia = None
        comtypes.CoInitialize()

    def _ensure_uia(self):
        if self.uia is None:
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as UIA
            self.UIA = UIA
            self.uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)

    def refresh(self):
        self._ensure_uia()
        hs = find_qoder_hwnds(self.title)
        if not hs:
            self.hwnd = None
            self.root = None
            return False
        if self.hwnd not in hs:
            self.hwnd = hs[0]
            self.root = self.uia.ElementFromHandle(self.hwnd)
        return True

    def _find_all(self, type_id):
        cond = self.uia.CreatePropertyCondition(self.UIA.UIA_ControlTypePropertyId, type_id)
        found = self.root.FindAll(self.UIA.TreeScope_Descendants, cond)
        return [found.GetElement(i) for i in range(found.Length)]

    def find_editor(self):
        for e in self._find_all(self.UIA.UIA_EditControlTypeId):
            try:
                cls = e.CurrentClassName or ""
                if "loop-rich-editor" in cls or e.CurrentName == "发送任务消息":
                    return e
            except Exception:
                continue
        return None

    def editor_text(self):
        try:
            e = self.find_editor()
            if e is None:
                return None
            vp = e.GetCurrentPattern(self.UIA.UIA_ValuePatternId).QueryInterface(self.UIA.IUIAutomationValuePattern)
            return vp.CurrentValue
        except Exception:
            return None

    def is_busy(self):
        try:
            for e in self._find_all(self.UIA.UIA_ButtonControlTypeId):
                nm = e.CurrentName or ""
                if "停止生成" in nm:
                    return True
        except Exception:
            pass
        return False

    def activate(self):
        if not self.refresh():
            return False
        if user32.IsIconic(self.hwnd):
            user32.ShowWindow(self.hwnd, 9)
            time.sleep(0.3)
        user32.SetForegroundWindow(self.hwnd)
        time.sleep(0.2)
        return user32.GetForegroundWindow() == self.hwnd

    def inject(self, text, wait_idle_sec=240, log=print):
        if not self.refresh():
            return False, "no_window"
        t0 = time.time()
        while self.is_busy():
            if time.time() - t0 > wait_idle_sec:
                return False, "busy"
            time.sleep(0.5)
        if not self.activate():
            log("inject: SetForegroundWindow 未生效，仍尝试点击激活")
        cur = self.editor_text()
        if cur is None:
            return False, "no_editor"
        if cur.strip():
            return False, "draft"
        self.refresh()
        ed = self.find_editor()
        if ed is None:
            return False, "no_editor"
        r = ed.CurrentBoundingRectangle
        cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        _click(cx, cy)
        time.sleep(0.25)
        try:
            ed.SetFocus()
        except Exception:
            pass
        time.sleep(0.15)
        if not set_clipboard(text):
            return False, "clipboard"
        _combo(VK_CONTROL, VK_A)
        _tap(VK_DELETE)
        _combo(VK_CONTROL, VK_V)
        time.sleep(0.35)
        got = self.editor_text() or ""
        if text.strip() not in (got or "").strip() and got.strip() != text.strip():
            log(f"inject: 粘贴后输入框内容不符: {got!r}")
            _combo(VK_CONTROL, VK_A)
            _tap(VK_DELETE)
            try:
                vp = ed.GetCurrentPattern(self.UIA.UIA_ValuePatternId).QueryInterface(self.UIA.IUIAutomationValuePattern)
                vp.SetValue(text)
                time.sleep(0.25)
            except Exception as ex:
                log(f"inject: ValuePattern 回退失败 {ex!r}")
                return False, "paste_failed"
            got = self.editor_text() or ""
            if text.strip() not in got:
                return False, "paste_failed"
        _tap(VK_RETURN)
        time.sleep(0.3)
        return True, "ok"

    def new_task(self):
        """Click 「新的任务」 to start a fresh chat session."""
        try:
            if not self.refresh():
                return False
            for e in self._find_all(self.UIA.UIA_ButtonControlTypeId):
                try:
                    nm = (e.CurrentName or "").strip()
                except Exception:
                    continue
                if nm in ("新的任务", "新建任务", "新任务", "新建对话", "新对话"):
                    e.GetCurrentPattern(self.UIA.UIA_InvokePatternId).QueryInterface(
                        self.UIA.IUIAutomationInvokePattern
                    ).Invoke()
                    time.sleep(0.9)
                    return True
        except Exception:
            pass
        return False

    def submit_via_button(self):
        try:
            if not self.refresh():
                return False
            for e in self._find_all(self.UIA.UIA_ButtonControlTypeId):
                nm = e.CurrentName or ""
                if "发送" in nm and "重新发送" not in nm and "编辑" not in nm:
                    e.GetCurrentPattern(self.UIA.UIA_InvokePatternId).QueryInterface(
                        self.UIA.IUIAutomationInvokePattern
                    ).Invoke()
                    time.sleep(0.4)
                    return True
        except Exception:
            pass
        return False


def norm_text(s):
    return re.sub(r"[\s。，、？！,.!?；;：:\"'“”‘’（）()]+", "", s or "")


def find_user_message(projects_dir, text, since_ts):
    target = norm_text(text)
    pat = os.path.join(projects_dir, "*", "*.jsonl")
    cands = []
    for p in glob.glob(pat):
        try:
            if os.path.getmtime(p) + 3 >= since_ts:
                cands.append((os.path.getmtime(p), p))
        except OSError:
            pass
    cands.sort(reverse=True)
    for _, p in cands:
        try:
            with open(p, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 400000))
                blob = f.read().decode("utf-8", "ignore")
        except OSError:
            continue
        for line in reversed(blob.splitlines()):
            if '"type":"user"' not in line and '"type": "user"' not in line:
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") != "user":
                continue
            hit = False
            hi = e.get("humanInput")
            if isinstance(hi, dict) and norm_text(hi.get("text", "")) == target:
                hit = True
            msg = e.get("message") or {}
            if not hit and isinstance(msg, dict):
                for b in msg.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "text" and norm_text(b.get("text", "")) == target:
                        hit = True
                        break
            if hit:
                return p
    return None


class SessionTailer:
    def __init__(self, path):
        self.path = path
        self.pos = os.path.getsize(path)

    def poll(self):
        out = []
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return out
        if not data:
            return out
        end = data.rfind(b"\n")
        if end < 0:
            return out
        complete = data[: end + 1]
        self.pos += len(complete)
        for line in complete.decode("utf-8", "ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
        return out


def extract_reply(entry):
    if not isinstance(entry, dict):
        return None
    if entry.get("type") != "assistant" or entry.get("isSidechain"):
        return None
    msg = entry.get("message")
    if not isinstance(msg, dict) or msg.get("role") != "assistant":
        return None
    if msg.get("stop_reason") != "end_turn":
        return None
    parts = []
    for b in msg.get("content") or []:
        if isinstance(b, dict) and b.get("type") == "text":
            t = (b.get("text") or "").strip()
            if t:
                parts.append(t)
    text = "\n".join(parts).strip()
    return text or None


ACTION_TOOLS = {"Bash", "PowerShell", "Edit", "Write", "MultiEdit", "NotebookEdit", "present_files", "mcp_call"}

_RESULT_KW = (
    "完成", "搞定", "做好", "修好", "弄好", "改好", "建好", "装好", "设置好", "成功", "失败",
    "结果", "结论", "总结", "最终", "答案", "已经", "已帮你", "已为你", "已修", "已改",
    "已删", "已加", "已保存", "生效", "好了", "可以了", "现在", "目前", "还差", "没能",
    "无法", "没成功", "可用", "需要注意", "提醒",
)
_GUIDE_KW = (
    "需要你", "需要我", "要不要", "请问", "确认", "你看", "可以吗", "是否", "选哪",
    "选择", "请告诉我", "方便的话", "要我", "行吗", "好吗",
)
_PROCESS_KW = (
    "接下来", "然后我", "随后", "正在", "步骤", "查看", "读取", "搜索", "运行", "执行",
    "测试", "检查", "尝试", "调用", "报错", "日志", "命令行", "终端", "脚本", "我先",
)


def entry_is_action(entry):
    """该条会话记录是否包含会动手干活的工具调用（区别于纯查询/闲聊）。"""
    if not isinstance(entry, dict):
        return False
    msg = entry.get("message") or {}
    for b in msg.get("content") or []:
        if isinstance(b, dict) and b.get("type") == "tool_use":
            nm = b.get("name") or ""
            if nm in ACTION_TOOLS or nm.startswith("mcp__"):
                return True
    return False


def condense_task_speech(raw, max_chars=300):
    """办事类回复的语音精简版：只留关键信息、需要用户确认的问题和最终结果。"""
    t = raw or ""
    t = re.sub(r"```[\s\S]*?```", "\n", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", "", t)
    t = "\n".join(ln for ln in t.splitlines() if not re.match(r"^\s*\|.*\|\s*$", ln))
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*\d+[.)、]\s*", "", t, flags=re.M)
    t = re.sub(r"[*_>#~]+", " ", t)
    t = t.replace("°C", "摄氏度").replace("℃", "摄氏度").replace("°", "度")
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", t)
    sents = []
    for ln in t.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        for s in re.split(r"(?<=[。！？!?；;])", ln):
            s = s.strip()
            if s:
                sents.append(s)
    if not sents:
        return ""
    kept = []
    for s in sents:
        if "？" in s or "?" in s or any(k in s for k in _GUIDE_KW):
            kept.append(s)
        elif any(k in s for k in _RESULT_KW) and not any(p in s for p in _PROCESS_KW):
            kept.append(s)
    if not kept:
        return clean_for_speech(raw, max_chars)
    out = "".join(kept)
    if max_chars and len(out) > max_chars:
        head = kept[0]
        tail = kept[-1] if len(kept) > 1 else ""
        mids = [s for s in kept[1:-1] if "？" in s or "?" in s or any(k in s for k in _GUIDE_KW)]
        out = (head + "".join(mids) + tail)[:max_chars]
    return out


def clean_for_speech(text, max_chars=1500):
    t = text or ""
    t = re.sub(r"```[\s\S]*?```", "代码省略。", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", "链接", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.M)
    t = re.sub(r"[*_>#|~]+", " ", t)
    t = t.replace("°C", "摄氏度").replace("℃", "摄氏度").replace("°", "度")
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", t)
    t = re.sub(r"\n+", "。", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"([。！？，、；：])\1+", r"\1", t)
    t = re.sub(r"^[。，；：]+", "", t)
    t = t.strip()
    if max_chars and len(t) > max_chars:
        t = t[:max_chars] + "。后面内容太长，我就不念啦。"
    return t
