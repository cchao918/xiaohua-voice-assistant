"""Voice engines: wake word (sherpa-onnx KWS), VAD, ASR (SenseVoice), TTS (edge-tts / SAPI)."""
import asyncio
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave

import numpy as np
import sherpa_onnx as so

SAMPLE_RATE = 16000
VAD_WINDOW = 512
IS_WINDOWS = sys.platform == "win32"


def make_kws(models_dir, keywords_file):
    k = os.path.join(models_dir, "kws")
    return so.KeywordSpotter(
        tokens=os.path.join(k, "tokens.txt"),
        encoder=os.path.join(k, "encoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx"),
        decoder=os.path.join(k, "decoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx"),
        joiner=os.path.join(k, "joiner-epoch-99-avg-1-chunk-16-left-64.int8.onnx"),
        keywords_file=keywords_file,
        num_threads=2,
        sample_rate=SAMPLE_RATE,
        feature_dim=80,
        max_active_paths=4,
        keywords_score=1.0,
        keywords_threshold=0.25,
    )


_PINYIN_INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r", "z", "c", "s", "y", "w")


def build_wake_keywords(wake_word, models_dir):
    """把中文唤醒词转成 KWS 模型的 tokens 行，失败返回 None。"""
    try:
        from pypinyin import Style, pinyin
    except Exception:
        return None
    tokens_path = os.path.join(models_dir, "kws", "tokens.txt")
    try:
        with open(tokens_path, "r", encoding="utf-8") as f:
            vocab = {line.split()[0] for line in f if line.strip()}
    except OSError:
        return None
    word = (wake_word or "").strip()
    if not word:
        return None
    toks = []
    chars = []
    for ch in word:
        if not ("\u4e00" <= ch <= "\u9fff"):
            continue
        try:
            py = pinyin(ch, style=Style.TONE, heteronym=False, errors="ignore")[0][0]
        except Exception:
            return None
        if not py:
            return None
        initial = ""
        for ini in _PINYIN_INITIALS:
            if py.startswith(ini) and len(py) > len(ini):
                initial = ini
                break
        final = py[len(initial):]
        if initial and final and initial in vocab and final in vocab:
            toks.extend([initial, final])
        elif py in vocab:
            toks.append(py)
        else:
            return None
        chars.append(ch)
    if not chars:
        return None
    text = "".join(chars)
    return " ".join(toks) + " @" + text + "\n"


def write_wake_keywords(wake_word, models_dir, out_path):
    """生成唤醒词关键词文件，成功返回路径，失败返回 None。"""
    line = build_wake_keywords(wake_word, models_dir)
    if not line:
        return None
    try:
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(line)
        return out_path
    except OSError:
        return None


def make_vad_config(models_dir, min_silence=0.5):
    cfg = so.VadModelConfig()
    cfg.silero_vad = so.SileroVadModelConfig(
        model=os.path.join(models_dir, "silero_vad.onnx"),
        threshold=0.5,
        min_silence_duration=min_silence,
        min_speech_duration=0.25,
        window_size=VAD_WINDOW,
    )
    cfg.sample_rate = SAMPLE_RATE
    cfg.num_threads = 1
    cfg.debug = False
    return cfg


def make_asr(models_dir):
    sv = os.path.join(models_dir, "sense-voice")
    return so.OfflineRecognizer.from_sense_voice(
        model=os.path.join(sv, "model.int8.onnx"),
        tokens=os.path.join(sv, "tokens.txt"),
        num_threads=4,
        use_itn=True,
        language="zh",
    )


def transcribe(asr, audio):
    st = asr.create_stream()
    st.accept_waveform(SAMPLE_RATE, np.asarray(audio, dtype=np.float32))
    asr.decode_stream(st)
    return (st.result.text or "").strip()


def vad_feed(vad, buf):
    """Feed leftover buffer in window_size chunks; return remaining samples."""
    n = len(buf)
    i = 0
    while n - i >= VAD_WINDOW:
        vad.accept_waveform(buf[i : i + VAD_WINDOW])
        i += VAD_WINDOW
    return buf[i:]


def vad_drain_segments(vad):
    segs = []
    while not vad.empty():
        front = vad.front
        s = front() if callable(front) else front
        segs.append(np.array(s.samples, dtype=np.float32))
        vad.pop()
    return segs


def split_sentences(text, max_len=60):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    parts = re.split(r"(?<=[。！？!?;；])", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_len:
            cut = max(p.rfind("，", 0, max_len), p.rfind(",", 0, max_len), p.rfind(" ", 0, max_len))
            if cut <= 5:
                cut = max_len - 1
            out.append(p[: cut + 1].strip())
            p = p[cut + 1 :].strip()
        if p:
            out.append(p)
    return out


def _linux_play_cmd():
    if shutil.which("paplay"):
        return ["paplay"]
    if shutil.which("pw-play"):
        return ["pw-play"]
    if shutil.which("aplay"):
        return ["aplay", "-q"]
    return None


def play_wav(path, blocking=True, cancel_evt=None, proc_box=None):
    """播放 wav：Windows 用 winsound，Linux 用 paplay/pw-play/aplay，缺失时回退 sounddevice。"""
    if cancel_evt is not None and cancel_evt.is_set():
        return
    if IS_WINDOWS:
        import winsound

        flags = winsound.SND_FILENAME | winsound.SND_NODEFAULT
        flags |= winsound.SND_SYNC if blocking else winsound.SND_ASYNC
        winsound.PlaySound(path, flags)
        return
    cmd = _linux_play_cmd()
    if cmd:
        try:
            if blocking and cancel_evt is not None:
                proc = subprocess.Popen(cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if proc_box is not None:
                    proc_box[0] = proc
                while proc.poll() is None:
                    if cancel_evt.is_set():
                        try:
                            proc.terminate()
                        except Exception:
                            pass
                        try:
                            proc.wait(timeout=0.5)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                        break
                    time.sleep(0.03)
                if proc_box is not None:
                    proc_box[0] = None
            elif blocking:
                subprocess.run(cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
            else:
                subprocess.Popen(cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception:
            pass
    if cancel_evt is not None and cancel_evt.is_set():
        return
    try:
        import sounddevice as sd
    except Exception as e:
        raise RuntimeError("没有可用的播放器（paplay/pw-play/aplay），也没装 sounddevice") from e

    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if blocking:
        sd.play(data, sr)
        sd.wait()
    else:
        sd.play(data, sr)


class TTS:
    """Neural TTS (edge-tts) spoken sentence by sentence, fallback to SAPI (Windows) / espeak-ng (Linux)."""

    def __init__(
        self,
        engine="edge",
        voice="zh-CN-XiaoyiNeural",
        rate="+8%",
        pitch="+15Hz",
        volume="+0%",
        sapi_voice="Huihui",
        sapi_volume=85,
        sapi_rate=0,
        log=print,
    ):
        self.q = queue.Queue()
        self.log = log
        self.speaking = False
        self.engine = engine
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.volume = volume
        self._sapi_voice = sapi_voice
        self._sapi_volume = sapi_volume
        self._sapi_rate = sapi_rate
        self._espeak = None
        self._tmp_wav = os.path.join(tempfile.gettempdir(), "xiaohua_tts.wav")
        self._cache = {}
        self._synth_lock = threading.Lock()
        self._cancel = threading.Event()
        self._play_box = [None]
        self._gen = 0
        threading.Thread(target=self._worker, daemon=True).start()

    def cancel(self):
        self._gen += 1
        self._cancel.set()
        while True:
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                break
            if len(item) > 1 and item[1] is not None:
                try:
                    item[1].set()
                except Exception:
                    pass
        proc = self._play_box[0]
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass

    async def _edge_stream(self, text, voice=None, rate=None, pitch=None):
        import edge_tts

        c = edge_tts.Communicate(
            text,
            voice or self.voice,
            rate=rate or self.rate,
            pitch=pitch or self.pitch,
            volume=self.volume,
        )
        buf = bytearray()
        async for chunk in c.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                buf.extend(chunk["data"])
        return bytes(buf)

    def _edge_synth(self, text, voice=None, rate=None, pitch=None):
        v, r, pt = voice or self.voice, rate or self.rate, pitch or self.pitch
        key = (text, v, r, pt, self.volume)
        mp3 = self._cache.get(key)
        if mp3 is not None:
            return mp3
        with self._synth_lock:
            mp3 = self._cache.get(key)
            if mp3 is None:
                mp3 = asyncio.run(self._edge_stream(text, v, r, pt))
                if mp3:
                    self._cache[key] = mp3
        return mp3

    def _edge_try(self, text, voice=None, rate=None, pitch=None, tries=2, tail_wav=None):
        last = None
        for _ in range(tries):
            try:
                self._say_edge(text, voice, rate, pitch, tail_wav=tail_wav)
                return True
            except Exception as e:
                last = e
                time.sleep(0.35)
        raise last

    def prewarm(self, texts, voice=None, rate=None, pitch=None):
        def _run():
            for t in texts:
                if not t:
                    continue
                for sent in split_sentences(t):
                    try:
                        self._edge_synth(sent, voice, rate, pitch)
                    except Exception:
                        pass

        threading.Thread(target=_run, daemon=True).start()

    def _say_edge(self, text, voice=None, rate=None, pitch=None, tail_wav=None):
        import miniaudio

        mp3 = self._edge_synth(text, voice, rate, pitch)
        if not mp3:
            raise RuntimeError("empty audio")
        d = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=24000)
        pcm = d.samples.tobytes()
        # 裁掉 Edge TTS 自带的首尾静音（尾部常达 1 秒多），让提示音紧跟应答语
        arr = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        idx = np.where(np.abs(arr) > 0.008)[0]
        if len(idx):
            sr = 24000
            start = max(0, int(idx[0]) - int(0.02 * sr))
            end = min(len(arr), int(idx[-1]) + int(0.06 * sr))
            arr = arr[start:end]
        if tail_wav:
            try:
                with wave.open(tail_wav, "rb") as tw:
                    if tw.getnchannels() == 1 and tw.getsampwidth() == 2 and tw.getframerate() == 24000:
                        tail = np.frombuffer(tw.readframes(tw.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
                        arr = np.concatenate([arr, np.zeros(int(0.03 * 24000), dtype=np.float32), tail])
            except Exception:
                pass
        pcm = np.clip(arr * 32768.0, -32768, 32767).astype("<i2").tobytes()
        with wave.open(self._tmp_wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(pcm)
        play_wav(self._tmp_wav, blocking=True, cancel_evt=self._cancel, proc_box=self._play_box)

    def _find_espeak(self):
        for name in ("espeak-ng", "espeak"):
            exe = shutil.which(name)
            if exe:
                return exe
        return None

    def _say_espeak(self, text):
        exe = self._espeak
        if not exe:
            raise RuntimeError("未安装 espeak-ng")
        wav = self._tmp_wav + ".offline.wav"
        subprocess.run(
            [exe, "-v", "cmn", "-s", "170", "-w", wav, text],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        play_wav(wav, blocking=True, cancel_evt=self._cancel, proc_box=self._play_box)

    def _init_sapi(self):
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            sapi = comtypes.client.CreateObject("SAPI.SpVoice")
            vs = sapi.GetVoices()
            for i in range(vs.Count):
                d = vs.Item(i).GetDescription()
                if self._sapi_voice.lower() in d.lower():
                    sapi.Voice = vs.Item(i)
                    break
            sapi.Volume = self._sapi_volume
            sapi.Rate = self._sapi_rate
            return sapi
        except Exception as e:
            self.log(f"SAPI 初始化失败: {e!r}")
            return None

    def _worker(self):
        sapi = self._init_sapi() if IS_WINDOWS else None
        self._espeak = None if IS_WINDOWS else self._find_espeak()
        if not IS_WINDOWS and not self._espeak and self.engine != "edge":
            self.log("未找到离线语音引擎 espeak-ng，请安装或改用 edge 引擎")
        while True:
            item = self.q.get()
            if item is None:
                break
            text, ev, voice, rate, pitch, tail_wav, gen = item
            if gen != self._gen:
                if ev is not None:
                    ev.set()
                continue
            self._cancel.clear()
            if gen != self._gen:
                if ev is not None:
                    ev.set()
                continue
            self.speaking = True
            sentences = split_sentences(text)
            for si, sent in enumerate(sentences):
                if self._cancel.is_set():
                    break
                tail = tail_wav if si == len(sentences) - 1 else None
                tail_played = False
                try:
                    if self.engine == "edge":
                        try:
                            self._edge_try(sent, voice, rate, pitch, tail_wav=tail)
                            tail_played = bool(tail)
                            continue
                        except Exception as e:
                            self.log(f"edge-tts 播放失败，回退离线语音: {e!r}")
                            fixed = re.sub(r"[^\u4e00-\u9fff\w，。！？、；：\s.%+\-]", "", sent).strip()
                            if fixed and fixed != sent:
                                try:
                                    self._edge_try(fixed, voice, rate, pitch, tail_wav=tail)
                                    tail_played = bool(tail)
                                    continue
                                except Exception:
                                    pass
                    if sapi is not None:
                        sapi.Speak(sent)
                    elif self._espeak:
                        self._say_espeak(sent)
                except Exception as e:
                    self.log(f"TTS 播放失败: {e!r}")
                if tail and not tail_played and not self._cancel.is_set():
                    try:
                        play_wav(tail, blocking=True, cancel_evt=self._cancel, proc_box=self._play_box)
                    except Exception:
                        pass
            time.sleep(0.05)
            self.speaking = False
            if ev is not None:
                ev.set()

    def say(self, text, wait=False, voice=None, rate=None, pitch=None, tail_wav=None):
        if not text:
            if wait:
                return
            return
        ev = threading.Event() if wait else None
        self._gen += 1
        gen = self._gen
        self.q.put((text, ev, voice, rate, pitch, tail_wav, gen))
        if ev is not None:
            ev.wait()


def llm_condense_task_speech(raw, cfg, log=print, max_chars=300):
    """用本地网关大模型把办事类回复改写成只含关键信息/交互问题/最终结果的语音播报。失败返回空串。"""
    key = (cfg.get("llm_api_key") or "").strip()
    if not key or not (raw or "").strip():
        return ""
    url = cfg.get("llm_url", "http://192.168.3.3:3065/v1").rstrip("/") + "/chat/completions"
    model = cfg.get("llm_model", "DeepSeek-V4.1-Flash")
    prompt = (
        "你是语音助手「小花」的播报整理器。下面是一条助手在电脑上办完事后的文字回复，"
        "请把它改写成适合语音朗读的口语播报：只保留关键信息、需要用户确认或回答的问题、最终结果；"
        "省略中间过程、步骤、改了哪些文件、测试细节、日志、命令、代码；不要 markdown 和表情符号；"
        "保留原回复里可爱的语气（如喵），不要加戏；纯口语自然流畅，不超过 %d 字；"
        "如果原回复是在向用户提问，问题要保留。只输出播报文本，不要任何解释。\n\n原文：\n%s"
        % (max_chars, raw[:6000])
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 600,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        with urllib.request.urlopen(req, timeout=float(cfg.get("llm_timeout_sec", 15))) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        content = (data["choices"][0]["message"]["content"] or "").strip()
        content = re.sub(r"^```[a-zA-Z]*\n?|```$", "", content).strip().strip('"“”')
        content = re.sub(r"\s+", " ", content)
        return content
    except Exception as e:
        log("LLM 精简失败，回退本地规则:", repr(e))
        return ""
