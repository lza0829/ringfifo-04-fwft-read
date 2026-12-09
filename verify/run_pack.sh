#!/usr/bin/env bash
# 整包编排入口：自动补齐本机用户态工具链前缀，运行 verify/pack.py。
# 用法：bash verify/run_pack.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# 无 root 安装的 iverilog/yosys/abc 前缀（存在才加；标准容器里工具在 /usr/bin）
if [ -d /home/node/rf-tools/bin ]; then
  export PATH="/home/node/rf-tools/bin:${PATH}"
  export LD_LIBRARY_PATH="/home/node/rf-tools/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
fi

# 预算与 backend/app/main.py 默认口径对齐（可被环境覆盖）
export SIM_MS_LIMIT="${SIM_MS_LIMIT:-15000}"
export SYNTH_MS_LIMIT="${SYNTH_MS_LIMIT:-30000}"

PY="${PYTHON:-/home/node/rf-tools/venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"

cd "$ROOT"
exec "$PY" verify/pack.py "$@"
