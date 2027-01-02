#!/usr/bin/env bash
# 从源码启动小花语音助手命令行版（无界面；优先项目内 .venv，其次系统 python3）
set -e
BASE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
if [ -x "$BASE/.venv/bin/python" ]; then
  PY="$BASE/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "还没构建，请先安装 Python 3（或运行 ./build_deepin.sh 生成 .venv）" >&2
  exit 1
fi
exec "$PY" "$BASE/xiaohua_cli.py" "$@"
