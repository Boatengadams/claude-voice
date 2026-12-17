#!/usr/bin/env bash
# SessionStart hook (plugin installs only): makes the `claude-voice` command and the
# "Claude Voice" app-menu entry point at this plugin's current folder. Quiet and fast.
ROOT="${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
CFG="$HOME/.config/claude-voice"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
mkdir -p "$CFG/history" "$CFG/samples" "$BIN" "$APPS" 2>/dev/null
chmod 700 "$CFG" 2>/dev/null
[ -f "$CFG/settings.json" ] || echo '{"enabled": true, "autoplay": true, "speed": 1.15}' >"$CFG/settings.json"

# Link the CLI unless the user has their own (non-symlink) copy from install.sh
if [ -L "$BIN/claude-voice" ] || [ ! -e "$BIN/claude-voice" ]; then
  ln -sfn "$ROOT/scripts/claude-voice" "$BIN/claude-voice"
fi

cat >"$APPS/claude-voice.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Claude Voice
Comment=Open the Claude Code voice player (voice on/off, speed, auto-read, voice picker)
Exec=python3 "$ROOT/hooks/voice-player.py"
Icon=audio-speakers
Terminal=false
Categories=Utility;AudioVideo;
DESKTOP
exit 0
