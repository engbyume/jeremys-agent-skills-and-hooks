#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OS_NAME="$(uname -s)"

if [[ "$OS_NAME" == "Darwin" ]]; then
  PLIST_DIR="$HOME/Library/LaunchAgents"
  PLIST_PATH="$PLIST_DIR/com.jeremys-agent-skills.autoupdate.plist"
  mkdir -p "$PLIST_DIR"
  cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.jeremys-agent-skills.autoupdate</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/git</string>
        <string>-C</string>
        <string>$REPO_DIR</string>
        <string>pull</string>
        <string>--ff-only</string>
        <string>origin</string>
        <string>main</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>9</integer>
        <key>Minute</key>
        <integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/tmp/jeremys-agent-skills-autoupdate.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/jeremys-agent-skills-autoupdate.err</string>
</dict>
</plist>
EOF
  launchctl bootout "gui/$(id -u)/com.jeremys-agent-skills.autoupdate" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST_PATH"
  echo "Installed macOS LaunchAgent auto-updater: $PLIST_PATH (daily at 09:00)"
else
  CRON_LINE="0 9 * * * cd \"$REPO_DIR\" && git pull --ff-only origin main >/dev/null 2>&1"
  (crontab -l 2>/dev/null | grep -v -F "$REPO_DIR"; echo "$CRON_LINE") | crontab -
  echo "Installed daily cron auto-updater for $REPO_DIR"
fi
