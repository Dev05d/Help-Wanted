#!/bin/zsh
# Install (or reinstall) the daily launchd job. Undo with ops/uninstall_schedule.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UV="$(command -v uv)"
DEST="$HOME/Library/LaunchAgents/com.jobagent.daily.plist"

mkdir -p "$ROOT/data" "$HOME/Library/LaunchAgents"
sed -e "s|__ROOT__|$ROOT|g" -e "s|__UV__|$UV|g" "$ROOT/ops/com.jobagent.daily.plist" > "$DEST"
launchctl bootout "gui/$(id -u)/com.jobagent.daily" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "Installed: jobagent daily runs at 9:00 every day as a dry run. It never submits, but it opens employer pages,"
echo "uploads your resume and types your answers there."
echo "Log: $ROOT/data/launchd.log"
