"""小花语音助手命令行版（无界面）：复用 VoiceAssistant 语音主流程，不依赖 Qt 托盘。

用法：
  python3 xiaohua_cli.py                  常驻监听唤醒词，终端输出日志
  python3 xiaohua_cli.py --once           唤起并完成一次对话后退出
  python3 xiaohua_cli.py --text "你好"    只发一条文字给 CLI 后端并打印回复
  python3 xiaohua_cli.py --text "你好" --speak   同上并朗读回复
"""
import argparse
import os
import signal
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import app_env


def _text_mode(cfg, text, speak):
    if (cfg.get("backend") or "cli").strip().lower() != "cli":
        print("文字模式只支持 CLI 后端（backend=cli）", file=sys.stderr)
        return 2
    import voice_io as vio
    from qoder_cli import QoderCli
    from qoder_session import clean_for_speech, condense_task_speech

    keep_days = int(cfg.get("conversation_log_keep_days", 35) or 35)
    cli = QoderCli(cfg, log=print)
    res = cli.ask(text, log=print)
    if not res.get("ok"):
        err = res.get("error") or "CLI 失败"
        print("CLI 失败:", err, file=sys.stderr)
        app_env.log_conversation(
            {"app": "xiaohua", "backend": "cli", "user": text, "error": err}, keep_days
        )
        return 1
    reply = res.get("reply") or ""
    print(reply)
    speech = ""
    if res.get("used_action"):
        max_task = int(cfg.get("max_task_speak_chars", 300))
        speech = vio.llm_condense_task_speech(reply, cfg, print, max_task) or condense_task_speech(
            reply, max_task
        )
    else:
        speech = clean_for_speech(reply, cfg.get("max_speak_chars", 1500))
    if speak:
        tts = vio.TTS(
            engine=cfg.get("tts_engine", "edge"),
            voice=cfg.get("tts_voice", "zh-CN-XiaoyiNeural"),
            rate=cfg.get("tts_rate", "+8%"),
            pitch=cfg.get("tts_pitch", "+15Hz"),
            volume=cfg.get("tts_volume", "+0%"),
            sapi_voice=cfg.get("tts_sapi_voice", "Huihui"),
            sapi_volume=cfg.get("tts_sapi_volume", 85),
            sapi_rate=cfg.get("tts_sapi_rate", 0),
            log=print,
        )
        tts.say(speech, wait=True)
    app_env.log_conversation(
        {
            "app": "xiaohua",
            "backend": "cli",
            "user": text,
            "reply": reply,
            "speech": speech,
            "session_id": res.get("session_id") or "",
        },
        keep_days,
    )
    return 0


def _voice_mode(cfg, once):
    from xiaohua import VoiceAssistant

    va = VoiceAssistant(cfg=cfg)
    if once:
        va.stop_after_converse = True

    def _on_signal(signum, frame):
        va.log("收到退出信号，正在停止...")
        va.request_stop()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    va.run()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="小花语音助手命令行版（无界面）")
    ap.add_argument("--config", help="配置文件路径（默认 ~/.config/xiaohua-voice-assistant/config.json）")
    ap.add_argument("--text", help="文字模式：发一条指令给 CLI 后端并打印回复，不启用语音")
    ap.add_argument("--speak", action="store_true", help="文字模式下同时朗读回复")
    ap.add_argument("--once", action="store_true", help="语音模式：完成一次唤醒对话后退出")
    args = ap.parse_args(argv)

    if args.config:
        app_env.CONFIG_PATH = os.path.abspath(os.path.expanduser(args.config))
        os.makedirs(os.path.dirname(app_env.CONFIG_PATH), exist_ok=True)
    cfg = app_env.load_config()

    if args.text is not None:
        return _text_mode(cfg, args.text, args.speak)
    return _voice_mode(cfg, args.once)


if __name__ == "__main__":
    sys.exit(main())
