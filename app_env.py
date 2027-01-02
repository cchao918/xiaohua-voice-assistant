"""路径与配置管理：源码运行与打包后的程序运行统一使用。"""
import json
import os
import sys
import time

IS_WINDOWS = sys.platform == "win32"
FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR) if FROZEN else APP_DIR

if IS_WINDOWS:
    CONFIG_DIR = APP_DIR
    LOG_DIR = APP_DIR
else:
    CONFIG_DIR = os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "xiaohua-voice-assistant"
    )
    LOG_DIR = os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "xiaohua-voice-assistant"
    )
    os.makedirs(CONFIG_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(LOG_DIR, "xiaohua.log")
DEFAULT_WAKE_WORD = "小花宝宝"

DEFAULT_CONFIG = {
    "models_dir": "models",
    "keywords_file": "keywords.txt",
    "wake_word": "小花宝宝",
    "input_device": None,
    "audio_backend": "auto",
    "tts_engine": "edge",
    "tts_voice": "zh-CN-XiaoyiNeural",
    "tts_rate": "+8%",
    "tts_pitch": "+15Hz",
    "tts_volume": "+0%",
    "tts_sapi_voice": "Huihui",
    "tts_sapi_volume": 85,
    "tts_sapi_rate": 0,
    "max_speak_chars": 1500,
    "max_task_speak_chars": 300,
    "qoder_window_title": "Qoder CN",
    "projects_dir": "",
    "backend": "cli",
    "cli_command": "",
    "cli_cwd": "",
    "cli_model": "",
    "cli_permission_mode": "bypass",
    "cli_max_turns": 0,
    "cli_allowed_tools": "",
    "cli_disallowed_tools": "",
    "cli_extra_args": "",
    "wake_reply": "来啦来啦～人家来啦呀～",
    "wake_reply_rate": "-25%",
    "wake_reply_pitch": "+38Hz",
    "autostart": True,
    "new_task_per_wake": True,
    "wake_interrupt": True,
    "no_speech_prompt": "没听清，再喊我一次吧",
    "draft_prompt": "输入框里有字，先不发送",
    "conv_timeout_sec": 8,
    "max_capture_retries": 2,
    "conv_end_prompt": "我先待命啦，需要我就喊小花宝宝哦",
    "bye_prompt": "拜拜，需要我就喊小花宝宝哦",
    "reply_timeout_sec": 900,
    "busy_wait_sec": 240,
    "log_file": "xiaohua.log",
    "conversation_log_keep_days": 35,
    "llm_url": "http://192.168.3.3:3065/v1",
    "llm_api_key": "",
    "llm_model": "DeepSeek-V4.1-Flash",
    "llm_timeout_sec": 15,
}


def res_path(p):
    return p if os.path.isabs(p) else os.path.join(RES_DIR, p)


def user_path(p):
    if os.path.isabs(p):
        return p
    return os.path.join(LOG_DIR, p)


def normalize_backend(backend, new_task_per_wake=True):
    b = (backend or "cli").strip().lower()
    if b in ("desktop_new", "inject_new", "inject"):
        return "desktop_new"
    if b in ("desktop_current", "inject_current", "current"):
        return "desktop_current"
    if b == "desktop":
        return "desktop_new" if new_task_per_wake else "desktop_current"
    return "cli"


def apply_wake_defaults(cfg):
    ww = (cfg.get("wake_word") or "").strip() or DEFAULT_WAKE_WORD
    cfg["wake_word"] = ww
    if cfg.get("conv_end_prompt") == "我先待命啦，需要我就喊小花小花哦":
        cfg["conv_end_prompt"] = f"我先待命啦，需要我就喊{ww}哦"
    if cfg.get("bye_prompt") == "拜拜，需要我就喊小花小花哦":
        cfg["bye_prompt"] = f"拜拜，需要我就喊{ww}哦"
    if not (cfg.get("cli_permission_mode") or "").strip():
        cfg["cli_permission_mode"] = "bypass"
    return cfg


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    apply_wake_defaults(cfg)
    if not cfg.get("projects_dir"):
        cfg["projects_dir"] = os.path.join(os.path.expanduser("~"), ".qoder-cn", "projects")
    env_backend = (os.environ.get("XIAOHUA_BACKEND") or "").strip().lower()
    if env_backend:
        cfg["backend"] = env_backend
    cfg["backend"] = normalize_backend(cfg.get("backend"), cfg.get("new_task_per_wake", True))
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


CONV_LOG_DIR = os.path.join(LOG_DIR, "conversations")
_conv_cleaned_day = None


def conv_log_path(day=None):
    day = day or time.strftime("%Y-%m-%d")
    return os.path.join(CONV_LOG_DIR, "conversation-%s.log" % day)


def cleanup_conversation_logs(keep_days=35):
    """删除超过 keep_days 天的滚动对话日志。"""
    global _conv_cleaned_day
    today = time.strftime("%Y-%m-%d")
    _conv_cleaned_day = today
    if not os.path.isdir(CONV_LOG_DIR):
        return
    try:
        keep = max(1, int(keep_days))
    except (TypeError, ValueError):
        keep = 35
    cutoff = time.time() - keep * 86400
    for name in os.listdir(CONV_LOG_DIR):
        if not (name.startswith("conversation-") and name.endswith(".log")):
            continue
        p = os.path.join(CONV_LOG_DIR, name)
        try:
            day_str = name[len("conversation-") : -len(".log")]
            day_ts = time.mktime(time.strptime(day_str, "%Y-%m-%d"))
            old = day_ts < cutoff
        except Exception:
            try:
                old = os.path.getmtime(p) < cutoff
            except OSError:
                continue
        if old:
            try:
                os.remove(p)
            except OSError:
                pass


def log_conversation(entry, keep_days=35):
    """追加一条对话记录到按天滚动的日志文件，并定期清理过期文件。"""
    try:
        os.makedirs(CONV_LOG_DIR, exist_ok=True)
        if _conv_cleaned_day != time.strftime("%Y-%m-%d"):
            cleanup_conversation_logs(keep_days)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        app_name = entry.get("app", "")
        backend = entry.get("backend", "")
        lines = [f"[{ts}] [{app_name}] [{backend}]"]
        lines.append("用户：" + str(entry.get("user", "") or ""))
        if entry.get("reply"):
            lines.append("助手：" + str(entry["reply"]))
        speech = entry.get("speech") or ""
        if speech and speech != entry.get("reply"):
            lines.append("朗读：" + str(speech))
        if entry.get("session_id"):
            lines.append("会话：" + str(entry["session_id"]))
        if entry.get("error"):
            lines.append("错误：" + str(entry["error"]))
        lines.append("-----")
        with open(conv_log_path(), "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
