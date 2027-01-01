"""Qoder CN 窗口注入（Linux X11：xdotool + xclip）与会话跟踪。"""
import os
import shutil
import subprocess
import time


class QoderUI:
    def __init__(self, title, log=print):
        self.title = title
        self.log = log
        self.wid = None

    def _run(self, *args, **kwargs):
        timeout = kwargs.pop("timeout", 5)
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=timeout, **kwargs)
        except Exception as e:
            self.log(f"命令执行失败 {args[0]}: {e!r}")
            return None

    def _find_wid(self, visible_only=False):
        cmd = ["xdotool", "search"]
        if visible_only:
            cmd.append("--onlyvisible")
        cmd += ["--class", "qoder-cn"]
        r = self._run(*cmd)
        if not r or not r.stdout.strip():
            return None
        for wid in r.stdout.split():
            nm = self._run("xdotool", "getwindowname", wid)
            if nm and nm.stdout.strip() == self.title:
                return wid
        return None

    def refresh(self):
        for _ in range(3):
            wid = self._find_wid()
            if wid:
                self.wid = wid
                return True
            time.sleep(0.05)
        r = self._run("wmctrl", "-lx")
        if r:
            for line in r.stdout.splitlines():
                parts = line.split(None, 4)
                if len(parts) >= 5 and parts[2].startswith("qoder-cn.") and parts[4].strip() == self.title:
                    self.wid = str(int(parts[0], 16))
                    return True
        self.wid = None
        return False

    def _active_window(self):
        r = self._run("xdotool", "getactivewindow")
        return r.stdout.strip() if r and r.stdout.strip() else ""

    def _rectangle(self):
        r = self._run("xdotool", "getwindowgeometry", "--shell", self.wid)
        if not r or r.returncode != 0:
            return None
        vals = {}
        for line in r.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
        try:
            return int(vals["X"]), int(vals["Y"]), int(vals["WIDTH"]), int(vals["HEIGHT"])
        except (KeyError, ValueError):
            return None

    def activate(self):
        for _ in range(3):
            if not self.refresh():
                time.sleep(0.15)
                continue
            hexid = hex(int(self.wid))
            st = self._run("xprop", "-id", self.wid, "_NET_WM_STATE")
            if st and "_NET_WM_STATE_HIDDEN" in st.stdout:
                self._run("wmctrl", "-i", "-r", hexid, "-b", "remove,hidden")
                self._run("xdotool", "windowmap", self.wid)
                time.sleep(0.2)
            if self._active_window() == self.wid:
                return True
            self._run("wmctrl", "-i", "-a", hexid)
            self._run("xdotool", "windowactivate", self.wid)
            for _ in range(10):
                time.sleep(0.1)
                if self._active_window() == self.wid:
                    return True
            rect = self._rectangle()
            if rect:
                x, y, w, h = rect
                self._run("xdotool", "mousemove", str(int(x + w * 0.5)), str(int(y + h * 0.012)), "click", "1")
                for _ in range(10):
                    time.sleep(0.1)
                    if self._active_window() == self.wid:
                        return True
        return bool(self.wid) and self._active_window() == self.wid

    def _set_clipboard(self, text):
        if shutil.which("xclip"):
            cmd = ["xclip", "-selection", "clipboard", "-i"]
        elif shutil.which("xsel"):
            cmd = ["xsel", "--clipboard", "--input"]
        else:
            return False
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), timeout=3, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception as e:
            self.log(f"设置剪贴板失败: {e!r}")
            return False

    def _read_clipboard(self):
        try:
            r = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, timeout=2)
            return r.stdout if r.returncode == 0 else None
        except Exception:
            return None

    def _write_clipboard(self, data):
        try:
            subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=data, timeout=3,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    def _key(self, *keys):
        self._run("xdotool", "key", "--clearmodifiers", *keys)

    def _click_composer(self):
        rect = self._rectangle()
        if not rect:
            return
        x, y, w, h = rect
        cx = int(x + w * 0.60)
        cy = int(y + h * 0.92)
        self._run("xdotool", "mousemove", str(cx), str(cy), "click", "1")
        time.sleep(0.12)

    def editor_text(self):
        return None

    def is_busy(self):
        return False

    def inject(self, text, wait_idle_sec=240, log=print):
        if not self.refresh():
            return False, "no_window"
        if not self.activate():
            log("inject: 窗口激活失败，放弃注入")
            return False, "activate_failed"
        old_clip = self._read_clipboard()
        self._click_composer()
        # 先清空剪贴板再全选复制：能读出内容说明焦点在输入框且已有草稿，或焦点不在输入框
        self._write_clipboard(b"")
        time.sleep(0.08)
        self._key("ctrl+a")
        time.sleep(0.08)
        self._key("ctrl+c")
        time.sleep(0.5)
        draft = self._read_clipboard() or b""
        if draft.strip():
            log("inject: 输入框里有草稿，不覆盖")
            if old_clip is not None:
                self._write_clipboard(old_clip)
            return False, "draft"
        if not self._set_clipboard(text):
            if old_clip is not None:
                self._write_clipboard(old_clip)
            return False, "clipboard"
        self._key("ctrl+a")
        self._key("ctrl+v")
        time.sleep(0.35)
        self._key("Return")
        time.sleep(0.3)
        if old_clip is not None:
            self._write_clipboard(old_clip)
        return True, "ok"

    def new_task(self):
        script = os.path.expanduser("~/.local/bin/qoder-new-task.sh")
        if os.path.exists(script):
            try:
                r = subprocess.run([script], capture_output=True, text=True, timeout=30)
                if r.returncode == 0:
                    time.sleep(0.3)
                    return True
                self.log(f"new_task: qoder-new-task.sh 失败 rc={r.returncode}")
            except Exception as e:
                self.log(f"new_task: qoder-new-task.sh 异常: {e!r}")
        if not self.activate():
            self.refresh()
        self._run("xdotool", "keyup", "Super_L", "Super_R", "Alt_L", "Alt_R", "Control_L", "Control_R")
        time.sleep(0.1)
        self._key("Super_L+space")
        time.sleep(0.9)
        return True

    def submit_via_button(self):
        return False
