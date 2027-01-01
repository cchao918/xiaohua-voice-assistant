"""路径与配置管理：源码运行与打包后的程序运行统一使用。"""
import json
import os
import sys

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

DEFAULT_CONFIG = {
    "models_dir": "models",
    "keywords_file": "keywords.txt",
    "input_device": None,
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
    "backend": "desktop",
    "cli_command": "",
    "cli_cwd": "",
    "cli_model": "",
    "cli_permission_mode": "default",
    "cli_max_turns": 0,
    "cli_allowed_tools": "",
    "cli_disallowed_tools": "",
    "cli_extra_args": "",
    "wake_reply": "来啦来啦～人家来啦呀～",
    "wake_reply_rate": "-25%",
    "wake_reply_pitch": "+38Hz",
    "autostart": True,
    "new_task_per_wake": True,
    "no_speech_prompt": "没听清，再喊我一次吧",
    "draft_prompt": "输入框里有字，先不发送",
    "conv_timeout_sec": 8,
    "max_capture_retries": 2,
    "conv_end_prompt": "我先待命啦，需要我就喊小花小花哦",
    "bye_prompt": "拜拜，需要我就喊小花小花哦",
    "reply_timeout_sec": 900,
    "busy_wait_sec": 240,
    "log_file": "xiaohua.log",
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
    if not cfg.get("projects_dir"):
        cfg["projects_dir"] = os.path.join(os.path.expanduser("~"), ".qoder-cn", "projects")
    env_backend = (os.environ.get("XIAOHUA_BACKEND") or "").strip().lower()
    if env_backend:
        cfg["backend"] = env_backend
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
