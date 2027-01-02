"""麦克风输入抽象：优先 sounddevice(PortAudio)，没有时回退 ALSA arecord。

OpenWrt/iStoreOS 这类 musl 精简系统装不了 sounddevice，只要有 alsa-utils
（arecord）就能收音；桌面上仍走 sounddevice，保持原行为。
"""
import shutil
import subprocess
import tempfile
import time

import numpy as np

BLOCKSIZE = 1600


class AudioInputError(RuntimeError):
    pass


class _SdStream:
    def __init__(self, device=None, samplerate=16000):
        import sounddevice as sd

        self._st = sd.InputStream(
            device=device,
            samplerate=samplerate,
            channels=1,
            dtype="float32",
            blocksize=BLOCKSIZE,
        )
        self._st.start()

    def read(self, frames):
        data, _ = self._st.read(frames)
        return data.reshape(-1).astype(np.float32), False

    def close(self):
        try:
            self._st.stop()
            self._st.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _ArecordStream:
    def __init__(self, device=None, samplerate=16000):
        exe = shutil.which("arecord")
        if not exe:
            raise AudioInputError("未找到 arecord，请先安装 alsa-utils")
        args = [exe, "-q", "-t", "raw", "-f", "S16_LE", "-r", str(samplerate), "-c", "1"]
        if device not in (None, "") and not isinstance(device, int):
            args += ["-D", str(device)]
        self._err = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=self._err)
        time.sleep(0.2)
        if self._proc.poll() is not None:
            msg = self._read_err() or f"arecord 启动失败（返回码 {self._proc.returncode}）"
            self.close()
            raise AudioInputError(msg)

    def _read_err(self):
        try:
            self._err.seek(0)
            return self._err.read().decode("utf-8", "ignore").strip()
        except Exception:
            return ""

    def read(self, frames):
        need = frames * 2
        buf = bytearray()
        while len(buf) < need:
            chunk = self._proc.stdout.read(need - len(buf))
            if not chunk:
                msg = self._read_err()
                raise AudioInputError("arecord 已退出: " + (msg or f"返回码 {self._proc.poll()}"))
            buf.extend(chunk)
        data = np.frombuffer(bytes(buf), dtype="<i2").astype(np.float32) / 32768.0
        return data, False

    def close(self):
        try:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=2)
                except Exception:
                    self._proc.kill()
        except Exception:
            pass
        try:
            self._err.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def open_input_stream(cfg, samplerate=16000):
    """按配置打开麦克风输入流。cfg["audio_backend"]: auto / sounddevice / arecord。"""
    mode = (cfg.get("audio_backend") or "auto").strip().lower()
    device = cfg.get("input_device")
    if mode in ("auto", "sounddevice"):
        try:
            return _SdStream(device=device, samplerate=samplerate)
        except Exception:
            if mode == "sounddevice":
                raise
    return _ArecordStream(device=device, samplerate=samplerate)
