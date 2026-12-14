#!/bin/bash
# launchd 调用的包装脚本：自动探测 node（launchd 环境没有用户 PATH）。
# 可直接手动执行：bash collector/launchd/run.sh
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
LOG_DIR="$PROJECT/data/raw/self/logs"
mkdir -p "$LOG_DIR"

NODE_BIN="${NODE_BIN:-}"
if [ -z "$NODE_BIN" ]; then
  for c in /opt/homebrew/bin/node /usr/local/bin/node "$(command -v node 2>/dev/null || true)" \
           "$HOME"/.workbuddy/binaries/node/versions/*/bin/node; do
    if [ -n "$c" ] && [ -x "$c" ]; then NODE_BIN="$c"; break; fi
  done
fi

if [ -z "$NODE_BIN" ]; then
  echo "$(date -u +%FT%TZ) [FATAL] 未找到 node，请设置 NODE_BIN 环境变量" >> "$LOG_DIR/launchd.err.log"
  exit 127
fi

cd "$PROJECT" || exit 1
echo "$(date -u +%FT%TZ) [run.sh] node=$NODE_BIN" >> "$LOG_DIR/launchd.err.log"
exec "$NODE_BIN" "$PROJECT/collector/collect.mjs" --source all
