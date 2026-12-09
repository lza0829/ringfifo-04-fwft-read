#!/usr/bin/env bash
# 启动环队观测服务（FastAPI + 构建后的 frontend/dist 静态托管）。
# 用法：bash verify/run_service.sh [端口]   默认 127.0.0.1:13020
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${1:-13020}"
HOST="${HOST:-127.0.0.1}"

if [ -d /home/node/rf-tools/bin ]; then
  export PATH="/home/node/rf-tools/bin:${PATH}"
  export LD_LIBRARY_PATH="/home/node/rf-tools/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
fi

# main.py 优先读中文名，其次读 RINGFIFO_ROOT；bash 不能导出中文标识符，用 ASCII 别名即可
export RINGFIFO_ROOT="$ROOT"
export SIM_MS_LIMIT="${SIM_MS_LIMIT:-15000}"
export SYNTH_MS_LIMIT="${SYNTH_MS_LIMIT:-30000}"

PY="${PYTHON:-/home/node/rf-tools/venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"

cd "$ROOT/backend"
echo "[run_service] http://${HOST}:${PORT}  root=${ROOT}  python=${PY}"
exec "$PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT"
