#!/bin/zsh
set -euo pipefail

LABEL="jp.komakikosuke.shirokuma-membership-sync"
SERVICE="$LABEL"
ACCOUNT="ROOM_MEMBERSHIP_SYNC_TOKEN"
SOURCE_DIR="${0:A:h}"
APP_DIR="$HOME/Library/Application Support/ShirokumaMembershipSync"
STATE_DIR="$APP_DIR/state"
LOG_DIR="$APP_DIR/log"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

umask 077
mkdir -p "$APP_DIR" "$STATE_DIR" "$LOG_DIR" "$HOME/Library/LaunchAgents"
chmod 700 "$APP_DIR" "$STATE_DIR" "$LOG_DIR"

for file in membership_sync_macos.py membership_sync_state.py note_membership_roster.js; do
  if [[ ! -f "$SOURCE_DIR/$file" ]]; then
    print -u2 "必要なファイルがありません: $file"
    exit 66
  fi
  /usr/bin/install -m 600 "$SOURCE_DIR/$file" "$APP_DIR/$file"
done

if [[ -t 0 ]]; then
  read -r -s "SYNC_TOKEN?部室の名簿更新用トークン: "
  print
else
  IFS= read -r SYNC_TOKEN
fi
if [[ ${#SYNC_TOKEN} -lt 32 || ${#SYNC_TOKEN} -gt 249 ]]; then
  unset SYNC_TOKEN
  print -u2 "名簿更新用トークンを確認してください。"
  exit 64
fi

/usr/bin/security add-generic-password -U -s "$SERVICE" -a "$ACCOUNT" -w "$SYNC_TOKEN" >/dev/null
unset SYNC_TOKEN

# A previous registration must not race the mandatory first verified import.
/bin/launchctl bootout "gui/$UID" "$PLIST" >/dev/null 2>&1 || true

set +e
INITIAL_RESULT=$(/usr/bin/python3 "$APP_DIR/membership_sync_macos.py" \
  --state-dir "$STATE_DIR" --collector "$APP_DIR/note_membership_roster.js" --force)
INITIAL_STATUS=$?
set -e
if [[ $INITIAL_STATUS -ne 0 || "$INITIAL_RESULT" != *'"status":"verified"'* ]]; then
  [[ -n "$INITIAL_RESULT" ]] && print -r -- "$INITIAL_RESULT"
  print -u2 "初回の取得・保存・読戻し照合が完了していないため、日次実行は有効化していません。"
  exit 75
fi
print -r -- "$INITIAL_RESULT"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string>
    <string>$APP_DIR/membership_sync_macos.py</string>
    <string>--state-dir</string><string>$STATE_DIR</string>
    <string>--collector</string><string>$APP_DIR/note_membership_roster.js</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>1800</integer>
  <key>ProcessType</key><string>Background</string>
  <key>LowPriorityIO</key><true/>
  <key>StandardOutPath</key><string>$LOG_DIR/stdout.log</string>
  <key>StandardErrorPath</key><string>$LOG_DIR/stderr.log</string>
</dict></plist>
PLIST
chmod 600 "$PLIST"
/usr/bin/plutil -lint "$PLIST" >/dev/null
/bin/launchctl bootstrap "gui/$UID" "$PLIST"
/bin/launchctl enable "gui/$UID/$LABEL"
print "初回照合に成功し、日次自動更新を有効化しました。"
