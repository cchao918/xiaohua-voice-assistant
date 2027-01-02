"""Qoder CLI 后端：通过 print 模式（-p）非交互调用，解析 stream-json 输出。"""
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import threading
import time

from qoder_session import ACTION_TOOLS

CLI_CANDIDATES = ("qodercn", "qoderclicn", "qoder", "qodercli")


def find_cli(cfg):
    cmd = (cfg.get("cli_command") or "").strip()
    if cmd:
        p = os.path.expanduser(cmd)
        if os.path.sep in p:
            return p if os.path.isfile(p) and os.access(p, os.X_OK) else None
        return shutil.which(p)
    for name in CLI_CANDIDATES:
        p = shutil.which(name)
        if p:
            return p
    for d in (os.path.expanduser("~/.local/bin"), os.path.expanduser("~/.qoder-cn/bin")):
        for name in CLI_CANDIDATES:
            p = os.path.join(d, name)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return None


def cli_version(cfg, timeout=10):
    exe = find_cli(cfg)
    if not exe:
        return False, "未找到 Qoder CLI，请先安装 Qoder CLI（qoderclicn）"
    try:
        r = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except Exception as e:
        return False, f"运行失败：{e}"
    out = (r.stdout or r.stderr or "").strip().splitlines()
    ver = out[-1].strip() if out else ""
    if r.returncode == 0 and ver:
        return True, ver
    return False, f"返回码 {r.returncode}：{ver or '无输出'}"


def build_args(cfg, exe, text, session_id=None, partial=False):
    args = [exe, "--output-format", "stream-json"]
    if partial:
        args.append("--include-partial-messages")
    cwd = (cfg.get("cli_cwd") or "").strip()
    if cwd:
        args += ["-w", os.path.expanduser(cwd)]
    model = (cfg.get("cli_model") or "").strip()
    if model:
        args += ["--model", model]
    mode = (cfg.get("cli_permission_mode") or "bypass").strip() or "bypass"
    if mode == "bypass":
        args.append("--dangerously-skip-permissions")
    elif mode == "accept_edits":
        args += ["--permission-mode", "accept_edits"]
    try:
        max_turns = int(cfg.get("cli_max_turns") or 0)
    except (TypeError, ValueError):
        max_turns = 0
    if max_turns > 0:
        args += ["--max-turns", str(max_turns)]
    allowed = (cfg.get("cli_allowed_tools") or "").strip()
    if allowed:
        args.append(f"--allowed-tools={allowed}")
    disallowed = (cfg.get("cli_disallowed_tools") or "").strip()
    if disallowed:
        args.append(f"--disallowed-tools={disallowed}")
    if session_id:
        args += ["--resume", session_id]
    extra = (cfg.get("cli_extra_args") or "").strip()
    if extra:
        args += shlex.split(extra)
    args += ["-p", text]
    return args


def list_sessions(cfg, timeout=15):
    """列出当前工作目录的历史会话，返回 [{title, when, session_id}]。"""
    exe = find_cli(cfg)
    if not exe:
        return []
    cwd = (cfg.get("cli_cwd") or "").strip()
    cwd = os.path.expanduser(cwd) if cwd else os.path.expanduser("~")
    if not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    try:
        r = subprocess.run(
            [exe, "--list-sessions"],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except Exception:
        return []
    out = []
    for line in (r.stdout or "").splitlines():
        m = re.match(r"^\s*\d+\.\s+(.*?)\s+\(([^)]*)\)\s+\[([0-9a-fA-F-]+)\]\s*$", line)
        if m:
            out.append({"title": m.group(1).strip(), "when": m.group(2).strip(), "session_id": m.group(3)})
    return out


class _State:
    def __init__(self):
        self.session_id = None
        self.result_text = ""
        self.assistant_texts = []
        self.raw = []
        self.used_action = False
        self.is_error = False
        self.error_text = ""

    def feed(self, line):
        s = (line or "").strip()
        if not s:
            return
        try:
            ev = json.loads(s)
        except Exception:
            self.raw.append(s)
            return
        if not isinstance(ev, dict):
            self.raw.append(s)
            return
        typ = ev.get("type")
        if typ == "system":
            sid = ev.get("session_id")
            if not sid and isinstance(ev.get("session"), dict):
                sid = ev["session"].get("id")
            if sid:
                self.session_id = sid
            return
        if typ == "assistant":
            msg = ev.get("message") or {}
            texts = []
            for b in msg.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    t = (b.get("text") or "").strip()
                    if t:
                        texts.append(t)
                elif b.get("type") == "tool_use":
                    nm = b.get("name") or ""
                    if nm in ACTION_TOOLS or nm.startswith("mcp__"):
                        self.used_action = True
            if texts:
                self.assistant_texts.append("\n".join(texts))
            return
        if typ == "result":
            sid = ev.get("session_id")
            if sid:
                self.session_id = sid
            res = ev.get("result")
            if isinstance(res, str) and res.strip():
                self.result_text = res.strip()
            subtype = ev.get("subtype")
            if ev.get("is_error") or (subtype and subtype != "success"):
                self.is_error = True
                msg = res if isinstance(res, str) else ""
                msg = msg or ev.get("error_message") or ev.get("error") or subtype or "执行失败"
                self.error_text = str(msg)
            return

    def reply(self):
        if self.result_text:
            return self.result_text
        if self.assistant_texts:
            return self.assistant_texts[-1]
        return "\n".join(self.raw).strip()


def _friendly_error(err, stderr_tail):
    blob = f"{err or ''}\n{stderr_tail or ''}"
    low = blob.lower()
    if "not logged in" in low or "未登录" in blob or "/login" in low:
        return "Qoder CLI 还没登录，请先在终端运行 qoderclicn login 完成登录"
    return (err or stderr_tail or "Qoder CLI 没有返回内容").strip()[:200]


def run_cli(args, cfg, log=print, cancel_evt=None):
    """运行 Qoder CLI 并收集回复，返回 dict(ok, reply, used_action, session_id, error, returncode)。"""
    timeout = float(cfg.get("reply_timeout_sec", 900))
    cwd = (cfg.get("cli_cwd") or "").strip()
    cwd = os.path.expanduser(cwd) if cwd else os.path.expanduser("~")
    if not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    env = os.environ.copy()
    env.setdefault("NO_COLOR", "1")
    log("CLI 执行:", " ".join(shlex.quote(a) for a in args[:8]) + (" ..." if len(args) > 8 else ""))
    try:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except FileNotFoundError:
        return {
            "ok": False,
            "reply": "",
            "used_action": False,
            "session_id": None,
            "error": "未找到 Qoder CLI，请先安装 Qoder CLI（qoderclicn）或在设置里填写 CLI 路径",
            "returncode": -1,
        }
    except Exception as e:
        return {
            "ok": False,
            "reply": "",
            "used_action": False,
            "session_id": None,
            "error": f"启动 Qoder CLI 失败：{e}",
            "returncode": -1,
        }

    lines = queue.Queue()
    stderr_buf = []

    def _read_stdout():
        try:
            for line in proc.stdout:
                lines.put(line)
        finally:
            lines.put(None)

    def _read_stderr():
        try:
            for line in proc.stderr:
                stderr_buf.append(line)
                if len(stderr_buf) > 200:
                    del stderr_buf[:100]
        except Exception:
            pass

    threading.Thread(target=_read_stdout, daemon=True).start()
    threading.Thread(target=_read_stderr, daemon=True).start()

    state = _State()
    deadline = time.time() + timeout
    timed_out = False
    cancelled = False
    eof = False
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            timed_out = True
            break
        if cancel_evt is not None and cancel_evt.is_set():
            cancelled = True
            break
        try:
            item = lines.get(timeout=min(0.5, remaining))
        except queue.Empty:
            if cancel_evt is not None and cancel_evt.is_set():
                cancelled = True
                break
            if proc.poll() is not None:
                continue
            continue
        if item is None:
            eof = True
            break
        state.feed(item)
    if timed_out or cancelled:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        rc = proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        rc = proc.poll() if proc.poll() is not None else -1
    time.sleep(0.05)
    stderr_tail = "".join(stderr_buf[-20:]).strip()

    reply = state.reply()
    if cancelled:
        return {
            "ok": False,
            "reply": reply,
            "used_action": state.used_action,
            "session_id": state.session_id,
            "error": "",
            "returncode": rc,
            "cancelled": True,
        }
    if timed_out:
        return {
            "ok": False,
            "reply": reply,
            "used_action": state.used_action,
            "session_id": state.session_id,
            "error": "等待 Qoder CLI 回复超时",
            "returncode": rc,
        }
    if state.is_error or not reply:
        err = _friendly_error(state.error_text, stderr_tail)
        return {
            "ok": False,
            "reply": reply,
            "used_action": state.used_action,
            "session_id": state.session_id,
            "error": err,
            "returncode": rc,
        }
    if rc not in (0, None) and not reply:
        return {
            "ok": False,
            "reply": "",
            "used_action": state.used_action,
            "session_id": state.session_id,
            "error": _friendly_error("", stderr_tail),
            "returncode": rc,
        }
    return {
        "ok": True,
        "reply": reply,
        "used_action": state.used_action,
        "session_id": state.session_id,
        "error": "",
        "returncode": rc,
    }


class QoderCli:
    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.log = log
        self.session_id = None

    def reset_session(self):
        self.session_id = None

    def ask(self, text, log=None, cancel_evt=None):
        log = log or self.log
        exe = find_cli(self.cfg)
        if not exe:
            return {
                "ok": False,
                "reply": "",
                "used_action": False,
                "session_id": self.session_id,
                "error": "未找到 Qoder CLI，请先安装 Qoder CLI（qoderclicn）或在设置里填写 CLI 路径",
                "returncode": -1,
            }
        args = build_args(self.cfg, exe, text, self.session_id)
        res = run_cli(args, self.cfg, log, cancel_evt=cancel_evt)
        if res.get("session_id") and not res.get("cancelled"):
            self.session_id = res["session_id"]
        return res
