#!/bin/bash
# 生成并加载 launchd 定时任务（每天 03:00 跑一次采集）。
#
# 为什么要有这个脚本：launchd 不认环境变量、不认 ~ 和相对路径，plist 里的路径必须
# 是展开后的绝对路径。所以模板（com.pickstack.collector.plist）里写的是 __PROJECT__
# 占位符，由本脚本换成本仓库的真实路径后再落到 ~/Library/LaunchAgents/。
#
# 用法：
#   bash collector/launchd/install.sh           # 生成 + 加载
#   bash collector/launchd/install.sh --check   # 只生成并校验，不加载
#   bash collector/launchd/install.sh --unload  # 卸载并删除
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$HERE/../.." && pwd)"
TEMPLATE="$HERE/com.pickstack.collector.plist"
LABEL="com.pickstack.collector"
TARGET="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG_DIR="$PROJECT/data/raw/self/logs"

if [ "${1:-}" = "--unload" ]; then
  launchctl unload -w "$TARGET" 2>/dev/null
  rm -f "$TARGET"
  echo "已卸载并删除 $TARGET"
  exit 0
fi

if [ ! -f "$TEMPLATE" ]; then
  echo "找不到模板：$TEMPLATE" >&2
  exit 1
fi

# 1) 生成。sed 的替换串里 & 和 \ 有特殊含义，路径里理论上不会有，但用 | 作分隔符更稳。
mkdir -p "$(dirname "$TARGET")"
sed "s|__PROJECT__|$PROJECT|g" "$TEMPLATE" > "$TARGET"

# 2) 校验。占位符没替换干净的话 plutil 仍然可能通过（它只查 XML 结构），
#    所以额外确认生成的文件里已经没有 __PROJECT__。
if grep -q "__PROJECT__" "$TARGET"; then
  echo "生成的 plist 里还留着 __PROJECT__，已中止" >&2
  rm -f "$TARGET"
  exit 1
fi
if ! plutil -lint "$TARGET" >/dev/null 2>&1; then
  echo "plist 校验失败：" >&2
  plutil -lint "$TARGET" >&2
  exit 1
fi
echo "已生成并通过校验：$TARGET"

# 3) launchd 在启动进程前就要打开 StandardOutPath / StandardErrorPath，
#    目录不存在会让任务直接失败。run.sh 里也会 mkdir，但那是进程启动之后的事。
mkdir -p "$LOG_DIR"

if [ "${1:-}" = "--check" ]; then
  echo "（--check：未加载）"
  exit 0
fi

# 4) 加载。已加载过就先卸载，否则 launchctl load 会报「service already loaded」。
launchctl unload -w "$TARGET" 2>/dev/null
launchctl load -w "$TARGET" || { echo "launchctl load 失败" >&2; exit 1; }

echo "已加载：$LABEL（每天 03:00 自动跑）"
echo
echo "  查看状态： launchctl list | grep pickstack"
echo "  立即跑一次： launchctl start $LABEL"
echo "  卸载：     bash collector/launchd/install.sh --unload"
