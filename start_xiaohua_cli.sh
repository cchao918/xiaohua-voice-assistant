#!/usr/bin/env bash
# 以 Qoder CLI 交互后端启动小花语音助手（使用项目内置 .venv）
set -e
BASE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PY="$BASE/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "还没构建，请先运行 ./build_deepin.sh" >&2
  exit 1
fi
exec env XIAOHUA_BACKEND=cli "$PY" "$BASE/xiaohua_tray.py" "$@"
