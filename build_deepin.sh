#!/usr/bin/env bash
# 构建小花语音助手 deepin/Linux 版本：
#   1. 系统依赖检查  2. 虚拟环境与 Python 依赖  3. 下载离线语音模型
#   4. 生成图标      5. PyInstaller 打包        6. 生成 .deb
set -euo pipefail

BASE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$BASE"
VERSION="${VERSION:-1.0.0}"
PY="$BASE/.venv/bin/python"
MODELS="$BASE/models"
DL="$BASE/build/model-download"
OUT="$BASE/release"
APP_NAME="xiaohua-voice-assistant"

KWS_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01.tar.bz2"
SENSE_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
VAD_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"

echo "==> [1/6] 检查系统依赖"
missing=()
for bin in xdotool xclip wmctrl xprop xwininfo dpkg-deb curl tar; do
  command -v "$bin" >/dev/null 2>&1 || missing+=("$bin")
done
for lib in libportaudio2; do
  dpkg -s "$lib" >/dev/null 2>&1 || missing+=("$lib")
done
if [ "${#missing[@]}" -gt 0 ]; then
  echo "缺少系统依赖：${missing[*]}，尝试用 apt 安装…"
  sudo apt-get update -qq
  apt_pkgs=()
  for m in "${missing[@]}"; do
    case "$m" in
      xclip) apt_pkgs+=(xclip) ;;
      xdotool) apt_pkgs+=(xdotool) ;;
      wmctrl) apt_pkgs+=(wmctrl) ;;
      xprop|xwininfo) apt_pkgs+=(x11-utils) ;;
      dpkg-deb) apt_pkgs+=(dpkg) ;;
      curl) apt_pkgs+=(curl) ;;
      tar) apt_pkgs+=(tar) ;;
      libportaudio2) apt_pkgs+=(libportaudio2) ;;
      *) apt_pkgs+=("$m") ;;
    esac
  done
  # 离线朗读回退引擎（可选）
  dpkg -s espeak-ng >/dev/null 2>&1 || apt_pkgs+=(espeak-ng)
  sudo apt-get install -y "${apt_pkgs[@]}"
fi

echo "==> [2/6] 准备虚拟环境与 Python 依赖"
PIP_MIRROR="${PIP_MIRROR:-https://mirrors.aliyun.com/pypi/simple}"
if [ ! -x "$PY" ]; then
  python3 -m venv .venv
fi
"$PY" -m pip install -q -i "$PIP_MIRROR" --trusted-host "$(echo "$PIP_MIRROR" | awk -F/ '{print $3}')" -r requirements.txt pyinstaller

echo "==> [3/6] 准备离线语音模型"
mkdir -p "$MODELS"
if [ ! -f "$MODELS/kws/tokens.txt" ]; then
  mkdir -p "$DL"
  echo "  下载唤醒词模型…"
  curl -fL --retry 3 -o "$DL/kws.tar.bz2" "$KWS_URL"
  tar -xjf "$DL/kws.tar.bz2" -C "$DL"
  rm -rf "$MODELS/kws"
  mv "$DL/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01" "$MODELS/kws"
fi
if [ ! -f "$MODELS/sense-voice/model.int8.onnx" ]; then
  mkdir -p "$DL"
  echo "  下载语音识别模型…"
  curl -fL --retry 3 -o "$DL/sense.tar.bz2" "$SENSE_URL"
  tar -xjf "$DL/sense.tar.bz2" -C "$DL"
  rm -rf "$MODELS/sense-voice"
  mv "$DL/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17" "$MODELS/sense-voice"
fi
if [ ! -f "$MODELS/silero_vad.onnx" ]; then
  mkdir -p "$DL"
  echo "  下载 VAD 模型…"
  curl -fL --retry 3 -o "$MODELS/silero_vad.onnx" "$VAD_URL"
fi
rm -rf "$DL"

echo "==> [4/6] 生成图标"
QT_QPA_PLATFORM=offscreen "$PY" - <<'PYEOF'
import os, sys
sys.path.insert(0, os.getcwd())
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QPainter
from PySide6.QtWidgets import QApplication
import xiaohua_tray

app = QApplication([])
pix = QPixmap(256, 256)
pix.fill(Qt.transparent)
p = QPainter(pix)
xiaohua_tray._draw_cat(p, 256)
p.end()
out = os.path.join(os.getcwd(), "assets", "xiaohua.png")
pix.save(out)
print("icon ->", out)
PYEOF

echo "==> [5/6] PyInstaller 打包"
rm -rf build/pyinstaller dist
"$PY" -m PyInstaller --noconfirm --clean --windowed --onedir \
  --name XiaohuaVoiceAssistant \
  --distpath "$BASE/dist" --workpath "$BASE/build/pyinstaller" --specpath "$BASE/build" \
  --collect-all sherpa_onnx --collect-all edge_tts \
  --exclude-module qoder_ui_win \
  --add-data "$MODELS:models" \
  --add-data "$BASE/keywords.txt:." \
  --add-data "$BASE/assets/xiaohua.png:assets" \
  "$BASE/xiaohua_tray.py"

echo "==> [6/6] 生成 .deb"
PKG="$BASE/build/deb/${APP_NAME}_${VERSION}_amd64"
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" \
  "$PKG/opt/xiaohua-voice-assistant" \
  "$PKG/usr/bin" \
  "$PKG/usr/share/applications" \
  "$PKG/usr/share/icons/hicolor/256x256/apps"
cp -a dist/XiaohuaVoiceAssistant/. "$PKG/opt/xiaohua-voice-assistant/"
ln -sf /opt/xiaohua-voice-assistant/XiaohuaVoiceAssistant "$PKG/usr/bin/xiaohua-voice-assistant"
cp assets/xiaohua.png "$PKG/usr/share/icons/hicolor/256x256/apps/${APP_NAME}.png"
cat > "$PKG/usr/share/applications/${APP_NAME}.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=小花语音助手
Comment=语音唤醒并对话 Qoder CLI / Qoder CN
Exec=/opt/xiaohua-voice-assistant/XiaohuaVoiceAssistant
Icon=xiaohua-voice-assistant
Terminal=false
Categories=Utility;Accessibility;
DESKTOP
INSTALLED_SIZE=$(du -sk "$PKG/opt" | awk '{print $1}')
cat > "$PKG/DEBIAN/control" <<CONTROL
Package: ${APP_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: amd64
Installed-Size: ${INSTALLED_SIZE}
Depends: libportaudio2, xdotool, xclip, wmctrl, libxcb-cursor0, libegl1, libgl1, libxkbcommon-x11-0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0, libxcb-xinerama0
Recommends: espeak-ng
Maintainer: chenchao <chenchao@localhost>
Description: 小花语音助手：喊一声「小花宝宝」唤醒，默认语音对话本机 Qoder CLI（可切换桌面端注入）并朗读回复。
CONTROL
mkdir -p "$OUT"
DEB="$OUT/${APP_NAME}_${VERSION}_amd64.deb"
dpkg-deb --build --root-owner-group "$PKG" "$DEB" >/dev/null
echo "完成："
echo "  免安装目录：$BASE/dist/XiaohuaVoiceAssistant/"
echo "  安装包    ：$DEB"
