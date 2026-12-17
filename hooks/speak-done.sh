#!/usr/bin/env bash
# Claude Code Stop hook: reads a short summary of Claude's last reply aloud
# with ElevenLabs and shows it in a floating player card.
#
#   speak-done.sh                    (hook mode, JSON on stdin)
#   speak-done.sh --render <entry>   generate audio for a saved entry (used by the card)
#
# Config dir: ~/.config/claude-voice/
#   keys           ElevenLabs API keys, one per line (chmod 600); failover in order
#   voice_id       voice to use
#   settings.json  enabled, autoplay, speed, volume, output, autoconnect, lead_ms  (use `claude-voice`
#                  or the ⚙ Settings button on the card)
#   no-popup       create this file to only play audio (no player card)

CFG="$HOME/.config/claude-voice"
HIST="$CFG/history"
LOG="$CFG/log"
HOOKS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_VOICE="pFZP5JQG7iQjIQuC4Bku"  # Lily (free built-in voice)
MAX_CHARS=400
KEEP=20
mkdir -p "$HIST"

setting() { # setting <key> <default>
  jq -r --arg k "$1" --arg d "$2" 'if has($k) then .[$k] | tostring else $d end' \
    "$CFG/settings.json" 2>/dev/null || echo "$2"
}

# ---- ElevenLabs: reads $text, writes $mp3, sets $err on failure ----------
tts() { # tries every key in ~/.config/claude-voice/keys until one works
  err=""
  local VOICE_ID result
  VOICE_ID=$(tr -d '[:space:]' <"$CFG/voice_id" 2>/dev/null)
  VOICE_ID=${VOICE_ID:-$DEFAULT_VOICE}
  result=$(printf '%s' "$text" | python3 "$HOOKS/tts.py" speak --voice "$VOICE_ID" --out "$mp3")
  echo "tts: $result"
  if [ "$(jq -r '.ok' <<<"$result" 2>/dev/null)" != "true" ]; then
    err=$(jq -r '.error // "ElevenLabs error"' <<<"$result" 2>/dev/null)
    [ -n "$err" ] || err="ElevenLabs error"
    [ -n "${mp3:-}" ] && rm -f "${mp3:?}"
  fi
}

# ---- --render: called by the card when you press play on an unplayed entry
if [ "$1" = "--render" ]; then
  exec >>"$LOG" 2>&1
  entry="$2"; [ -f "$entry" ] || exit 1
  echo "--- $(date '+%F %T') render $entry"
  text=$(jq -r '.text' "$entry")
  mp3="${entry%.json}.mp3"
  tts
  audio_path=""; [ -s "$mp3" ] && audio_path="$mp3"
  tmp="$entry.tmp"
  jq --arg audio "$audio_path" --arg error "$err" \
    '.audio = (if $audio=="" then null else $audio end)
     | .error = (if $error=="" then null else $error end)
     | .pending = false' "$entry" >"$tmp" && mv "$tmp" "$entry"
  exit 0
fi

# ---- hook mode ------------------------------------------------------------
[ -f "$CFG/disabled" ] && exit 0
[ "$(setting enabled true)" = "false" ] && exit 0

input=$(cat)

# Detach so Claude Code is never blocked.
if [ -z "$SPEAK_DONE_CHILD" ]; then
  printf '%s' "$input" | SPEAK_DONE_CHILD=1 setsid "$0" >/dev/null 2>&1 &
  exit 0
fi

exec >>"$LOG" 2>&1
echo "--- $(date '+%F %T')"

# 1) Last assistant message
msg=$(printf '%s' "$input" | jq -r '.last_assistant_message // empty' 2>/dev/null)
if [ -z "$msg" ]; then
  tp=$(printf '%s' "$input" | jq -r '.transcript_path // empty' 2>/dev/null)
  if [ -f "$tp" ]; then
    msg=$(tac "$tp" | jq -r 'select(.type=="assistant") | [.message.content[]? | select(.type=="text") | .text] | join(" ") | select(length>0)' 2>/dev/null | head -n1)
  fi
fi
[ -z "$msg" ] && msg="Task done. Come and check."
cwd=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null)
project=$(basename "${cwd:-$PWD}")

# 2) Short speakable summary
text=$(MAX="$MAX_CHARS" python3 -I -c '
import os, re, sys
t = sys.stdin.read()
t = re.sub(r"```.*?```", " ", t, flags=re.S)
t = re.sub(r"^\s*\|.*\|\s*$", " ", t, flags=re.M)
t = re.sub(r"`([^`]*)`", r"\1", t)
t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
t = re.sub(r"https?://\S+", "a link", t)
t = re.sub(r"(/[\w.\-]+){2,}", lambda m: m.group(0).rsplit("/",1)[-1], t)
t = re.sub(r"[#*_>~]+", " ", t)
t = re.sub(r"^\s*[-+]\s+", "", t, flags=re.M)
t = re.sub(r"\s+", " ", t).strip()
mx = int(os.environ["MAX"])
if len(t) > mx:
    cut = t[:mx]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    t = cut[:end+1] if end > 80 else cut.rsplit(" ",1)[0] + "."
print(t or "Task done. Come and check.")
' <<<"$msg")
echo "text: $text"

id=$(date '+%Y%m%d-%H%M%S')
mp3="$HIST/$id.mp3"
err=""
pending=false

# 3) Wake the saved Bluetooth headphones while the voice is being made
python3 "$HOOKS/audio_out.py" --autoconnect &
btpid=$!

# 4) Audio now (auto-read on) or later when you press play (saves credits)
if [ "$(setting autoplay true)" = "true" ]; then
  tts
  [ -n "$err" ] && echo "error: $err"
else
  pending=true
  echo "auto-read off: audio deferred"
fi

wait "$btpid" 2>/dev/null

# 5) Save history entry
audio_path=""; [ -s "$mp3" ] && audio_path="$mp3"
jq -n --arg id "$id" --arg text "$text" --arg project "$project" \
      --arg time "$(date '+%H:%M')" --arg audio "$audio_path" --arg error "$err" \
      --argjson pending "$pending" \
  '{id:$id, text:$text, project:$project, time:$time,
    audio:(if $audio=="" then null else $audio end),
    error:(if $error=="" then null else $error end),
    pending:$pending}' >"$HIST/$id.json"

# prune old history
ls -1t "$HIST"/*.json 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r f; do
  rm -f "${f:?}" "${f%.json}.mp3"
done

# 6) Show the player card (falls back to plain audio if no desktop)
if [ ! -f "$CFG/no-popup" ] && { [ -n "$WAYLAND_DISPLAY" ] || [ -n "$DISPLAY" ]; } &&
   python3 "$HOOKS/voice-player.py" "$HIST/$id.json"; then
  exit 0
fi
if [ -n "$audio_path" ]; then
  sink=$(python3 "$HOOKS/audio_out.py" --target 2>/dev/null)
  env ${sink:+PULSE_SINK="$sink"} ffplay -nodisp -autoexit -loglevel quiet \
    -af "adelay=$(setting lead_ms 400):all=1,atempo=$(setting speed 1.15),volume=$(setting volume 1)" "$audio_path"
fi
