"""小花语音助手: 唤醒词「小花宝宝」-> 录音转写 -> 注入 Qoder 桌面端 -> 朗读回复."""
import json
import os
import queue
import re
import sys
import threading
import time

import numpy as np
import sherpa_onnx as so

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import app_env
import audio_in
import voice_io as vio
from qoder_cli import QoderCli
from qoder_ui import (
    QoderUI,
    SessionTailer,
    clean_for_speech,
    condense_task_speech,
    entry_is_action,
    extract_reply,
    find_user_message,
    norm_text,
)

EXIT_PHRASES = {"关闭语音助手", "退出语音助手", "退出小花", "关闭小花", "关机吧小花"}
BYE_PHRASES = {"拜拜", "再见", "不聊了", "先这样", "晚安", "拜拜啦", "再见啦"}


class VoiceAssistant:
    def __init__(self, cfg=None):
        self.cfg = cfg if cfg is not None else app_env.load_config()
        self._paused = threading.Event()
        self._stop_evt = threading.Event()
        self.log_path = app_env.user_path(self.cfg.get("log_file", "xiaohua.log"))
        try:
            self.conv_keep_days = int(self.cfg.get("conversation_log_keep_days", 35) or 35)
        except (TypeError, ValueError):
            self.conv_keep_days = 35
        app_env.cleanup_conversation_logs(self.conv_keep_days)
        self.log("加载模型中...")
        self._kws_dirty = False
        m = app_env.res_path(self.cfg["models_dir"])
        self.kws = vio.make_kws(m, self._resolve_keywords_file(m))
        self.vad_cfg = vio.make_vad_config(m)
        self.asr = vio.make_asr(m)
        self.tts = vio.TTS(
            engine=self.cfg.get("tts_engine", "edge"),
            voice=self.cfg.get("tts_voice", "zh-CN-XiaoyiNeural"),
            rate=self.cfg.get("tts_rate", "+8%"),
            pitch=self.cfg.get("tts_pitch", "+15Hz"),
            volume=self.cfg.get("tts_volume", "+0%"),
            sapi_voice=self.cfg.get("tts_sapi_voice", "Huihui"),
            sapi_volume=self.cfg.get("tts_sapi_volume", 85),
            sapi_rate=self.cfg.get("tts_sapi_rate", 0),
            log=self.log,
        )
        self.pending_q = queue.Queue()
        self.conv_ready = threading.Event()
        self.wake_requested = threading.Event()
        self._standby_evt = threading.Event()
        self._turn_gen = 0
        self._turn_cancel = None
        self._in_converse = False
        self.stop_after_converse = False
        self.ding_path, self.ding2_path = self._make_ding()
        self.tts.prewarm(
            [self.cfg.get("wake_reply", "来啦来啦～人家来啦呀～")],
            rate=self.cfg.get("wake_reply_rate", "-25%"),
            pitch=self.cfg.get("wake_reply_pitch", "+38Hz"),
        )
        self.tts.prewarm(
            [
                self.cfg.get("no_speech_prompt", "没听清，再喊我一次吧"),
                self._conv_end_prompt(),
                self._bye_prompt(),
                "好的，语音助手已关闭",
                "小花语音助手已启动",
            ]
        )
        self.log("模型加载完成")
        threading.Thread(target=self.qoder_worker, daemon=True).start()

    def request_wake(self):
        """托盘左键：直接开始聆听（若在暂停中则同时激活）。"""
        was_paused = self._paused.is_set()
        self._paused.clear()
        self.wake_requested.set()
        if was_paused:
            self.log("激活: 开始收音")

    def set_paused(self, paused):
        if paused:
            if not self._paused.is_set():
                self.log("暂停: 停止收音")
            self._paused.set()
            self.wake_requested.clear()
        else:
            if self._paused.is_set():
                self.log(f"激活: 开始监听唤醒词「{self._wake_word()}」")
            self._paused.clear()

    def is_paused(self):
        return self._paused.is_set()

    def _wake_word(self):
        return (self.cfg.get("wake_word") or app_env.DEFAULT_WAKE_WORD).strip() or app_env.DEFAULT_WAKE_WORD

    def _conv_end_prompt(self):
        return self.cfg.get("conv_end_prompt") or f"我先待命啦，需要我就喊{self._wake_word()}哦"

    def _bye_prompt(self):
        return self.cfg.get("bye_prompt") or f"拜拜，需要我就喊{self._wake_word()}哦"

    def request_stop(self):
        self._stop_evt.set()
        self._paused.clear()

    def request_standby(self):
        """切换交互方式后立即结束当前对话与旧任务，回到待命监听唤醒词。"""
        self._turn_gen += 1
        if self._turn_cancel is not None:
            try:
                self._turn_cancel.set()
            except Exception:
                pass
        self._standby_evt.set()
        self.wake_requested.clear()
        if not self._stop_evt.is_set():
            self._paused.clear()
        while True:
            try:
                self.pending_q.get_nowait()
            except queue.Empty:
                break
        if hasattr(self, "tts"):
            try:
                self.tts.cancel()
            except Exception:
                pass
        if not self._in_converse:
            self._standby_evt.clear()
            if not self._stop_evt.is_set():
                self.log("交互方式已切换，重新转入待命")

    def _turn_cancelled(self, turn_gen=None, cancel_evt=None):
        if cancel_evt is not None and cancel_evt.is_set():
            return True
        return turn_gen is not None and turn_gen != self._turn_gen

    def _aborted(self):
        return self._paused.is_set() or self._stop_evt.is_set() or self._standby_evt.is_set()

    def _resolve_keywords_file(self, models_dir):
        wake_word = self._wake_word()
        fallback = app_env.res_path(self.cfg.get("keywords_file", "keywords.txt"))
        safe = re.sub(r"[^\w\u4e00-\u9fff-]", "_", wake_word)
        out = app_env.user_path("keywords_%s.txt" % safe)
        p = vio.write_wake_keywords(wake_word, models_dir, out)
        if p:
            return p
        self.log(f"唤醒词「{wake_word}」生成关键词失败，回退默认 {fallback}")
        return fallback

    def request_reload_kws(self):
        self._kws_dirty = True

    def _kws_feed_hit(self, kws_stream, data):
        chunk = data.reshape(-1).astype(np.float32)
        if chunk.size == 0:
            return ""
        pk = float(np.abs(chunk).max())
        g = min(max(0.5 / max(pk, 1e-4), 1.0), 8.0)
        kws_stream.accept_waveform(vio.SAMPLE_RATE, chunk * g)
        while self.kws.is_ready(kws_stream):
            self.kws.decode_stream(kws_stream)
        res = self.kws.get_result(kws_stream)
        if res and res.strip():
            self.kws.reset_stream(kws_stream)
            return res.strip()
        return ""

    def _make_ding(self):
        import tempfile
        import wave

        sr = 24000

        def tone(dur=0.14):
            t = np.arange(int(sr * dur), dtype=np.float32) / sr
            return 0.35 * np.sin(2 * np.pi * 1046.5 * t) * np.exp(-t * 18)

        pause = np.zeros(int(sr * 0.07), dtype=np.float32)
        one = tone()
        two = np.concatenate([one, pause, tone()])
        paths = []
        for name, arr in (("xiaohua_ding.wav", one), ("xiaohua_ding2.wav", two)):
            path = os.path.join(tempfile.gettempdir(), name)
            pcm = np.clip(arr * 32767, -32768, 32767).astype("<i2")
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(pcm.tobytes())
            paths.append(path)
        return paths[0], paths[1]

    def play_ding(self, times=1):
        try:
            path = self.ding_path if times <= 1 else self.ding2_path
            vio.play_wav(path, blocking=False)
        except Exception:
            pass

    def log(self, *args):
        msg = time.strftime("[%H:%M:%S] ") + " ".join(str(a) for a in args)
        print(msg, flush=True)
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except OSError:
            pass

    def _log_conv(self, backend, user_text, reply="", speech="", session_id="", error=""):
        entry = {
            "app": "xiaohua",
            "backend": backend,
            "user": user_text or "",
            "reply": reply or "",
            "speech": speech or "",
        }
        if session_id:
            entry["session_id"] = session_id
        if error:
            entry["error"] = error
        app_env.log_conversation(entry, self.conv_keep_days)
        try:
            ts = time.strftime("[%H:%M:%S] ")
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(f"{ts}对话[{backend}] 用户: {user_text or ''}\n")
                if reply:
                    f.write(f"{ts}对话[{backend}] 助手: {reply}\n")
                if speech and speech != reply:
                    f.write(f"{ts}对话[{backend}] 朗读: {speech}\n")
                if error:
                    f.write(f"{ts}对话[{backend}] 错误: {error}\n")
        except OSError:
            pass

    # ---------------- Qoder side ----------------
    def backend_name(self):
        return app_env.normalize_backend(
            self.cfg.get("backend") or app_env.DEFAULT_CONFIG["backend"],
            self.cfg.get("new_task_per_wake", True),
        )

    def new_task_for_turn(self, first):
        mode = self.backend_name()
        if mode == "desktop_new":
            return bool(first)
        if mode == "desktop_current":
            return False
        return bool(first and self.cfg.get("new_task_per_wake", True))

    def qoder_worker(self):
        ui = None
        cli = None
        mode_label = {"cli": "CLI", "desktop_new": "注入新任务", "desktop_current": "注入当前任务"}.get(
            self.backend_name(), self.backend_name()
        )
        self.log("Qoder 交互方式:", mode_label)
        while True:
            item = self.pending_q.get()
            if len(item) == 2:
                text, new_task = item
                turn_gen, cancel_evt = None, None
            else:
                text, new_task, turn_gen, cancel_evt = item
            if self._turn_cancelled(turn_gen, cancel_evt):
                continue
            try:
                if self.backend_name() == "cli":
                    if cli is None:
                        cli = QoderCli(self.cfg, log=self.log)
                    self._handle_cli_command(cli, text, new_task, turn_gen=turn_gen, cancel_evt=cancel_evt)
                else:
                    if ui is None:
                        ui = QoderUI(self.cfg["qoder_window_title"], log=self.log)
                    self._handle_command(ui, text, new_task, turn_gen=turn_gen, cancel_evt=cancel_evt)
            except Exception as e:
                if not self._turn_cancelled(turn_gen, cancel_evt):
                    self.log("处理指令异常:", repr(e))
            finally:
                if turn_gen is None or turn_gen == self._turn_gen:
                    self.conv_ready.set()

    def _handle_cli_command(self, cli, text, new_task=False, turn_gen=None, cancel_evt=None):
        cfg = self.cfg
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        if new_task:
            cli.reset_session()
        self.log("CLI 发送:", text)
        res = cli.ask(text, log=self.log, cancel_evt=cancel_evt)
        if res.get("cancelled") or self._turn_cancelled(turn_gen, cancel_evt):
            return
        if not res.get("ok"):
            self.log("CLI 失败:", res.get("error"))
            self._log_conv("cli", text, error=res.get("error") or "CLI 失败")
            self.tts.say(res.get("error") or "命令行没回复，请检查一下 Qoder CLI")
            return
        reply = res.get("reply") or ""
        if res.get("used_action"):
            self.log("CLI 办事回复(精简朗读):", reply[:120].replace("\n", " "))
            max_task = int(cfg.get("max_task_speak_chars", 300))
            speech = vio.llm_condense_task_speech(reply, cfg, self.log, max_task)
            if not speech:
                speech = condense_task_speech(reply, max_task)
        else:
            self.log("CLI 收到回复:", reply[:120].replace("\n", " "))
            speech = clean_for_speech(reply, cfg.get("max_speak_chars", 1500))
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        self._log_conv("cli", text, reply=reply, speech=speech, session_id=res.get("session_id") or "")
        self.tts.say(speech, wait=True)

    def _handle_command(self, ui, text, new_task=False, turn_gen=None, cancel_evt=None):
        self._handle_command_inner(ui, text, new_task, turn_gen=turn_gen, cancel_evt=cancel_evt)

    def _handle_command_inner(self, ui, text, new_task=False, turn_gen=None, cancel_evt=None):
        cfg = self.cfg
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        t_send = time.time()
        if new_task:
            created = ui.new_task()
            self.log("新开任务:", created)
            if not created:
                ui.activate()
            t_send = time.time()
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        ok, reason = ui.inject(text, wait_idle_sec=cfg.get("busy_wait_sec", 240), log=self.log)
        self.log(f"注入结果: ok={ok} reason={reason}")
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        if reason == "draft":
            self._log_conv("desktop", text, error="输入框里有字，未发送")
            self.tts.say(cfg.get("draft_prompt", "输入框里有字，先不发送"))
            return
        if not ok:
            self._log_conv("desktop", text, error=f"注入失败: {reason}")
            self.tts.say("消息没发出去，请检查一下 Qoder 窗口")
            return
        path = None
        for _ in range(25):
            if self._turn_cancelled(turn_gen, cancel_evt):
                return
            path = find_user_message(cfg["projects_dir"], text, t_send)
            if path:
                break
            time.sleep(0.3)
        if not path:
            self.log("未在会话记录中找到刚发的消息，尝试点击发送按钮")
            if ui.submit_via_button():
                t_send2 = time.time()
                for _ in range(25):
                    if self._turn_cancelled(turn_gen, cancel_evt):
                        return
                    path = find_user_message(cfg["projects_dir"], text, t_send2)
                    if path:
                        break
                    time.sleep(0.3)
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        if not path:
            self.log("发送确认失败")
            self._log_conv("desktop", text, error="发送确认失败")
            self.tts.say("消息好像没发出去，请看看 Qoder 窗口")
            return
        self.log("已发送到会话:", os.path.basename(path))
        tailer = SessionTailer(path)
        deadline = time.time() + cfg.get("reply_timeout_sec", 900)
        used_action = False
        while time.time() < deadline:
            if self._turn_cancelled(turn_gen, cancel_evt):
                return
            time.sleep(0.4)
            for entry in tailer.poll():
                if entry_is_action(entry):
                    used_action = True
                reply = extract_reply(entry)
                if reply:
                    if used_action:
                        self.log("办事回复(精简朗读):", reply[:120].replace("\n", " "))
                        max_task = int(cfg.get("max_task_speak_chars", 300))
                        speech = vio.llm_condense_task_speech(reply, cfg, self.log, max_task)
                        if not speech:
                            speech = condense_task_speech(reply, max_task)
                    else:
                        self.log("收到回复:", reply[:120].replace("\n", " "))
                        speech = clean_for_speech(reply, cfg.get("max_speak_chars", 1500))
                    if self._turn_cancelled(turn_gen, cancel_evt):
                        return
                    self._log_conv(
                        "desktop", text, reply=reply, speech=speech, session_id=os.path.basename(path)
                    )
                    self.tts.say(speech, wait=True)
                    return
        if self._turn_cancelled(turn_gen, cancel_evt):
            return
        self.log("等待回复超时")
        self._log_conv("desktop", text, error="等待回复超时")
        self.tts.say("等了好久还没回复，我先不念啦")

    # ---------------- Voice side ----------------
    def capture_command(self, st, vad, wait_speech_sec=8, retry_cue=False, speak=None, speak_rate=None, speak_pitch=None):
        """Listen for one command (optional speech cue, ding, then listen immediately).
        Returns None on timeout/abort, '' on empty, else recognized text."""
        if self._aborted():
            return None
        if speak:
            # 提示音并入应答语音尾部一起播放，避免应答完毕后提示音还要额外等待启动
            self.tts.say(speak, rate=speak_rate, pitch=speak_pitch, tail_wav=self.ding_path)
            t_s = time.time()
            while not self.tts.speaking and time.time() - t_s < 1.0:
                if self._aborted():
                    return None
                st.read(1600)
            while self.tts.speaking:
                if self._aborted():
                    return None
                st.read(1600)
            time.sleep(0.01)
        else:
            self.play_ding(2 if retry_cue else 1)
        vad.reset()
        buf = np.zeros(0, dtype=np.float32)
        segs = []
        started = False
        t0 = time.time()
        last_speech = t0
        max_pk = 0.0
        while True:
            data, _ = st.read(1600)
            chunk = data.reshape(-1).astype(np.float32)
            if self._aborted():
                return None
            if self.tts.speaking:
                return None
            pk = float(np.abs(chunk).max())
            if pk > max_pk:
                max_pk = pk
            g = min(max(0.5 / max(pk, 1e-4), 1.0), 16.0)
            chunk = chunk * g
            buf = np.concatenate([buf, chunk])
            buf = vio.vad_feed(vad, buf)
            if vad.is_speech_detected():
                started = True
                last_speech = time.time()
            new = vio.vad_drain_segments(vad)
            if new:
                segs.extend(new)
            now = time.time()
            if segs and not vad.is_speech_detected():
                break
            if not started and now - t0 > wait_speech_sec:
                self.log(f"收音超时: 没检测到说话 peak={max_pk:.3f}")
                return None
            if started and now - last_speech > 4:
                vad.flush()
                segs.extend(vio.vad_drain_segments(vad))
                break
            if now - t0 > 20:
                vad.flush()
                segs.extend(vio.vad_drain_segments(vad))
                break
        if not segs:
            self.log(f"收音为空 peak={max_pk:.3f}")
            return ""
        audio = np.concatenate(segs)
        if len(audio) < int(0.25 * vio.SAMPLE_RATE):
            self.log(f"语音过短 len={len(audio)} peak={max_pk:.3f}")
            return ""
        return vio.transcribe(self.asr, audio)

    def converse(self, st, vad):
        """一次唤醒后的连续对话：没听清自动重听；告别、重试耗尽或静默超时回到监听唤醒词。"""
        cfg = self.cfg
        first = True
        max_retry = int(cfg.get("max_capture_retries", 2))
        retries = 0
        while not self._aborted():
            self.conv_ready.clear()
            text = self.capture_command(
                st,
                vad,
                wait_speech_sec=7 if first else cfg.get("conv_timeout_sec", 8),
                retry_cue=retries > 0,
                speak=cfg.get("wake_reply", "来啦来啦～人家来啦呀～") if (first and retries == 0) else None,
                speak_rate=cfg.get("wake_reply_rate", "-25%"),
                speak_pitch=cfg.get("wake_reply_pitch", "+38Hz"),
            )
            if self._aborted():
                return
            if text is None and self.tts.speaking:
                return
            if text is None or not norm_text(text):
                if retries < max_retry:
                    retries += 1
                    self.log(f"没听清，自动重试 {retries}/{max_retry}")
                    continue
                self.tts.say(
                    cfg.get("no_speech_prompt", "没听清，再喊我一次吧")
                    if first
                    else self._conv_end_prompt()
                )
                return
            retries = 0
            self.log("语音识别:", text)
            nt = norm_text(text)
            if nt in EXIT_PHRASES:
                self.tts.say("好的，语音助手已关闭", wait=True)
                os._exit(0)
            if nt in BYE_PHRASES:
                self.tts.say(self._bye_prompt(), wait=True)
                return
            is_first = self.new_task_for_turn(first)
            first = False
            self._turn_gen += 1
            cancel_evt = threading.Event()
            self._turn_cancel = cancel_evt
            self.pending_q.put((text, is_first, self._turn_gen, cancel_evt))
            interrupt_stream = self.kws.create_stream() if cfg.get("wake_interrupt", True) else None
            interrupted = False
            while not self.conv_ready.is_set() or self.tts.speaking:
                if self._aborted():
                    return
                data, _ = st.read(1600)
                if interrupt_stream is not None and self.tts.speaking:
                    hit = self._kws_feed_hit(interrupt_stream, data)
                    if hit:
                        self.log("检测到唤醒词打断:", hit)
                        self._turn_gen += 1
                        cancel_evt.set()
                        self.tts.cancel()
                        interrupted = True
                        break
            if interrupted:
                t_end = time.time() + 1.0
                while self.tts.speaking and time.time() < t_end:
                    st.read(1600)
                self.kws.reset_stream(interrupt_stream)
                time.sleep(0.05)
                continue
            time.sleep(0.15)

    def run(self):
        cfg = self.cfg
        self.tts.say("小花语音助手已启动")
        time.sleep(0.1)
        while self.tts.speaking:
            time.sleep(0.05)
        ww0 = self._wake_word()
        self.log(f"已待命，等待唤醒词「{ww0}」")
        vad = so.VoiceActivityDetector(self.vad_cfg, buffer_size_in_seconds=20)
        while not self._stop_evt.is_set():
            if self._paused.is_set():
                time.sleep(0.15)
                continue
            try:
                with audio_in.open_input_stream(cfg, vio.SAMPLE_RATE) as st:
                    kws_stream = self.kws.create_stream()
                    wake_word = self._wake_word()
                    self.log(f"麦克风已打开，监听唤醒词「{wake_word}」")
                    while not self._stop_evt.is_set() and not self._paused.is_set():
                        if self._kws_dirty:
                            self._kws_dirty = False
                            try:
                                m2 = app_env.res_path(cfg["models_dir"])
                                self.kws = vio.make_kws(m2, self._resolve_keywords_file(m2))
                                kws_stream = self.kws.create_stream()
                                wake_word = self._wake_word()
                                self.log(f"唤醒词已更新为「{wake_word}」")
                            except Exception as e:
                                self.log("更新唤醒词失败:", repr(e))
                        if self.wake_requested.is_set():
                            self.wake_requested.clear()
                            self.log("托盘唤醒: 小花")
                            self.kws.reset_stream(kws_stream)
                            self._run_converse(st, vad)
                            self.kws.reset_stream(kws_stream)
                            if self.stop_after_converse or self._stop_evt.is_set():
                                return
                            continue
                        data, _ = st.read(1600)
                        chunk = data.reshape(-1).astype(np.float32)
                        if self._paused.is_set() or self._stop_evt.is_set():
                            break
                        if self.tts.speaking:
                            self.kws.reset_stream(kws_stream)
                            continue
                        pk = float(np.abs(chunk).max())
                        g = min(max(0.5 / max(pk, 1e-4), 1.0), 8.0)
                        kws_stream.accept_waveform(vio.SAMPLE_RATE, chunk * g)
                        while self.kws.is_ready(kws_stream):
                            self.kws.decode_stream(kws_stream)
                        res = self.kws.get_result(kws_stream)
                        if not (res and res.strip()):
                            continue
                        self.log("检测到唤醒词:", res.strip())
                        self.kws.reset_stream(kws_stream)
                        self._run_converse(st, vad)
                        self.kws.reset_stream(kws_stream)
                        if self.stop_after_converse or self._stop_evt.is_set():
                            return
            except Exception as e:
                if self._stop_evt.is_set():
                    break
                self.log("音频流异常，2秒后重试:", repr(e))
                time.sleep(2)

    def _run_converse(self, st, vad):
        self._in_converse = True
        try:
            self.converse(st, vad)
        finally:
            self._in_converse = False
            if self._standby_evt.is_set():
                self._standby_evt.clear()
                if not self._paused.is_set() and not self._stop_evt.is_set():
                    self.log("交互方式已切换，重新转入待命")


if __name__ == "__main__":
    try:
        VoiceAssistant().run()
    except Exception:
        import traceback

        with open(app_env.LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%H:%M:%S] ") + "启动失败:\n" + traceback.format_exc() + "\n")
        raise
