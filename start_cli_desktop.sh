#!/usr/bin/env bash
# 启动 Qoder CLI 桌面版（托盘待命，访问本机 qoderclicn）
set -e
BASE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PY="$BASE/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "还没构建，请先运行 ./build_deepin.sh" >&2
  exit 1
fi
exec "$PY" "$BASE/cli_desktop.py" "$@"
