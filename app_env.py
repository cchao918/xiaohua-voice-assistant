"""路径与配置管理：源码运行与 PyInstaller 打包后的 exe 运行统一使用。"""
import json
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR) if FROZEN else APP_DIR

CONFIG_PATH = os.path.join(APP_DIR, "config.json")
LOG_PATH = os.path.join(APP_DIR, "xiaohua.log")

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
    return p if os.path.isabs(p) else os.path.join(APP_DIR, p)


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
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
