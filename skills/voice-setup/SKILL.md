---
name: voice-setup
description: Set up, control or troubleshoot claude-voice spoken readouts. Use when the user wants to add, remove or check ElevenLabs API keys (one or several, with automatic failover), change the voice (female/male/British/American, Lily, Brian, etc.), make the voice faster or slower, turn readouts or auto-read on or off, hear voice samples, open the player card, or asks why they can't hear Claude's voice.
---

# claude-voice: setup and control

claude-voice speaks a short summary of Claude's last reply when a task finishes (a Stop hook), using ElevenLabs, and shows a floating player card. Everything is controlled with the `claude-voice` command at `~/.local/bin/claude-voice` (linked by the plugin at session start). State lives in `~/.config/claude-voice/`.

## Commands (run with Bash)

| Want | Run |
|---|---|
| Status | `~/.local/bin/claude-voice` |
| Everything on / off | `~/.local/bin/claude-voice on` / `off` |
| Auto-read on / off (off = card waits for play; saves credits) | `~/.local/bin/claude-voice auto on` / `auto off` |
| Speed (0.5–2.5, default 1.15) | `~/.local/bin/claude-voice speed 1.25`, `faster`, `slower` |
| List voices | `~/.local/bin/claude-voice voices` |
| Switch voice (plays a sample) | `~/.local/bin/claude-voice voice Brian` |
| Download voice list + preview samples (one-time, ~1,000 credits) | `~/.local/bin/claude-voice setup` |
| Open the player card | `~/.local/bin/claude-voice open` |

## API keys (one or more, automatic failover)

Never ask the user to paste a key into the chat. Keys are stored one per line in `~/.config/claude-voice/keys` and tried in order; when one is out of credits, rejected or rate-limited, the next is used (out-of-credit keys are retried after 6 hours).

1. elevenlabs.io → Developers → API Keys → Create. Enable **Text to Speech** and **Voices (read)**.
2. Easiest: click **🔑** on the player card (open it with `~/.local/bin/claude-voice open`), paste with Ctrl+V, click Add. Repeat per key.
   Or tell them to run `! ~/.local/bin/claude-voice add-key` (hidden input), once per key.
3. Check keys: `~/.local/bin/claude-voice keys`. Remove: `~/.local/bin/claude-voice remove-key <n>`.
4. Then run `~/.local/bin/claude-voice setup` (with their OK, since it spends credits) so the voice picker has samples.

## Troubleshooting

- Read `~/.config/claude-voice/log`: it shows the text spoken and any ElevenLabs error.
- `ElevenLabs error 400 … free_users_not_allowed`: Voice Library voices need a paid (Creator) plan; pick one of the built-in voices from `claude-voice voices`.
- 401: key rejected or missing permissions. 402/429: out of credits or rate limited.
- No sound but no error: check the output device (`wpctl status`; the `*` marks the default sink).
- Voice should follow Bluetooth when connected but stays on the speakers: a manually picked default is pinned. `wpctl clear-default` lets priority decide (Bluetooth 1010 > built-in 1009). This is system-wide; ask the user first.
- No card: needs a desktop session plus `python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1`; audio still plays via `ffplay`/`mpg123` without it.
- Readouts playing twice: the user has both the plugin and a manual `install.sh` hook. Suggest removing the manual one with `./uninstall.sh` from the repo (keeps their key and settings).
