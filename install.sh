#!/usr/bin/env bash
# Installs claude-voice: reads Claude Code's finished-task replies aloud with ElevenLabs.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CFG="$HOME/.config/claude-voice"
HOOKS="$HOME/.claude/hooks"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
SETTINGS="$HOME/.claude/settings.json"
HOOK_CMD='$HOME/.claude/hooks/speak-done.sh'

say() { printf '\033[1;33m▸\033[0m %s\n' "$*"; }
warn() { printf '\033[1;31m!\033[0m %s\n' "$*"; }

# 1) Dependencies -------------------------------------------------------------
missing=()
for c in jq curl python3; do command -v "$c" >/dev/null || missing+=("$c"); done
command -v mpg123 >/dev/null || command -v ffplay >/dev/null || missing+=("mpg123")
if [ ${#missing[@]} -gt 0 ]; then
  warn "Missing: ${missing[*]}  (Debian/Ubuntu/Kali: sudo apt install ${missing[*]})"
  exit 1
fi
if ! python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_version("WebKit2","4.1")' 2>/dev/null; then
  warn "Player card needs GTK3 + WebKitGTK:  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1"
  warn "Continuing: audio will still play without the card."
fi

# 2) Files --------------------------------------------------------------------
say "Installing files"
mkdir -p "$HOOKS" "$BIN" "$APPS" "$CFG/history" "$CFG/samples"
install -m 755 "$SRC/hooks/speak-done.sh" "$HOOKS/speak-done.sh"
install -m 755 "$SRC/hooks/voice-player.py" "$HOOKS/voice-player.py"
install -m 644 "$SRC/hooks/tts.py" "$HOOKS/tts.py"
install -m 644 "$SRC/hooks/audio_out.py" "$HOOKS/audio_out.py"
install -m 644 "$SRC/hooks/voice-player.html" "$HOOKS/voice-player.html"
install -m 755 "$SRC/scripts/claude-voice" "$BIN/claude-voice"
cat >"$APPS/claude-voice.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Claude Voice
Comment=Claude Code voice player: voice on/off, speed, volume, voice picker, Bluetooth output
Exec=python3 $HOOKS/voice-player.py
Icon=audio-speakers
Terminal=false
Categories=Utility;AudioVideo;
Actions=settings;

[Desktop Action settings]
Name=Voice settings
Exec=python3 $HOOKS/voice-player.py --settings
EOF
[ -f "$CFG/settings.json" ] || echo '{"enabled": true, "autoplay": true, "speed": 1.15}' >"$CFG/settings.json"
chmod 700 "$CFG"

# 3) Claude Code Stop hook ------------------------------------------------------
mkdir -p "$(dirname "$SETTINGS")"
[ -f "$SETTINGS" ] || echo '{}' >"$SETTINGS"
if jq -e --arg c "$HOOK_CMD" '[.hooks.Stop[]?.hooks[]?.command] | index($c)' "$SETTINGS" >/dev/null; then
  say "Stop hook already present in $SETTINGS"
else
  cp "$SETTINGS" "$SETTINGS.bak.$(date +%s)"
  tmp=$(mktemp)
  jq --arg c "$HOOK_CMD" '.hooks.Stop = ((.hooks.Stop // []) + [{"hooks":[{"type":"command","command":$c,"timeout":10}]}])' \
    "$SETTINGS" >"$tmp" && mv "$tmp" "$SETTINGS"
  say "Added Stop hook to $SETTINGS (backup saved next to it)"
fi

# 4) ElevenLabs key -------------------------------------------------------------
if [ ! -s "$CFG/keys" ] && [ ! -s "$CFG/key" ]; then
  echo
  say "Paste your ElevenLabs API key (elevenlabs.io → Developers → API Keys)."
  say "Needs: Text to Speech + Voices (read). Leave empty to skip; add more later"
  say "from the 🔑 button on the card or with 'claude-voice add-key'."
  read -rsp "API key: " key || key=""; echo
  if [ -n "$key" ]; then
    printf '%s' "$key" | "$BIN/claude-voice" add-key || true
  fi
fi
if [ -s "$CFG/keys" ] || [ -s "$CFG/key" ]; then
  read -rp "Download voice list + preview samples now? Uses ~1,000 ElevenLabs credits once. [y/N] " yn || yn=""
  [[ "$yn" =~ ^[Yy] ]] && "$BIN/claude-voice" setup || say "Skipped. Run 'claude-voice setup' later."
fi

echo
say "Done. Start a new Claude Code session (or open /hooks once) and finish a task to hear it."
case ":$PATH:" in *":$BIN:"*) ;; *) warn "Add $BIN to your PATH to use the 'claude-voice' command." ;; esac
