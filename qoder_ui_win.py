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

