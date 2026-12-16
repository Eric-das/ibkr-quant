#!/bin/bash
# 安装/重装模拟盘每日流程的 launchd 任务（会自动在模拟账户下单）。卸载：bash scripts/launchd/install_paper.sh uninstall
set -e
LABEL=com.ibkr-quant.paper-daily
SRC="$(cd "$(dirname "$0")" && pwd)/$LABEL.plist"
DST=~/Library/LaunchAgents/$LABEL.plist
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [ "$1" = "uninstall" ]; then rm -f "$DST"; echo "已卸载 $LABEL"; exit 0; fi
cp "$SRC" "$DST"
launchctl bootstrap "gui/$(id -u)" "$DST"
launchctl list | grep "$LABEL" && echo "已安装：周一到周五 08:30 伦敦时间运行 scripts/run_daily.py --submit（只连模拟盘）"
echo "暂停下单：在项目根目录 touch HALT；恢复：rm HALT"
