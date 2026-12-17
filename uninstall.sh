#!/usr/bin/env bash
# Removes claude-voice. Pass --purge to also delete your key, settings and history.
set -euo pipefail

SETTINGS="$HOME/.claude/settings.json"
HOOK_CMD='$HOME/.claude/hooks/speak-done.sh'

if [ -f "$SETTINGS" ]; then
  cp "$SETTINGS" "$SETTINGS.bak.$(date +%s)"
  tmp=$(mktemp)
  jq --arg c "$HOOK_CMD" '
    if .hooks.Stop then
      .hooks.Stop |= (map(.hooks |= map(select(.command != $c))) | map(select(.hooks | length > 0)))
      | if (.hooks.Stop | length) == 0 then del(.hooks.Stop) else . end
      | if (.hooks | length) == 0 then del(.hooks) else . end
    else . end' "$SETTINGS" >"$tmp" && mv "$tmp" "$SETTINGS"
fi

rm -f "$HOME/.claude/hooks/speak-done.sh" "$HOME/.claude/hooks/voice-player.py" \
      "$HOME/.claude/hooks/voice-player.html" "$HOME/.claude/hooks/tts.py" "$HOME/.claude/hooks/audio_out.py" "$HOME/.local/bin/claude-voice" \
      "$HOME/.local/share/applications/claude-voice.desktop"

if [ "${1:-}" = "--purge" ]; then
  rm -rf "$HOME/.config/claude-voice"
  echo "Removed claude-voice and its config, key and history."
else
  echo "Removed claude-voice. Your key/settings/history are kept in ~/.config/claude-voice (use --purge to delete)."
fi
