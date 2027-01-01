"""Qoder 会话 jsonl 解析、回复提取与语音精简（跨平台共享）。"""
import glob
import json
import os
import re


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
            if (
                '"type":"user"' not in line
                and '"type": "user"' not in line
                and "queued_command" not in line
            ):
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") == "attachment":
                att = e.get("attachment") or {}
                if att.get("type") == "queued_command":
                    for b in att.get("prompt") or []:
                        if isinstance(b, dict) and norm_text(b.get("text", "")) == target:
                            return p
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
