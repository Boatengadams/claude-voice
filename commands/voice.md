---
description: Control voice readouts — on/off, auto-read, speed, voice, setup
argument-hint: "[on | off | auto on|off | speed 1.25 | voices | voice <Name> | keys | remove-key <n> | setup | open]"
allowed-tools: Bash(~/.local/bin/claude-voice:*), Bash($HOME/.local/bin/claude-voice:*)
---

The user ran the claude-voice control command with arguments: `$ARGUMENTS`

Output of `claude-voice $ARGUMENTS`:

!`"$HOME/.local/bin/claude-voice" $ARGUMENTS 2>&1 || echo "(claude-voice not found yet: start a new Claude Code session so the plugin can finish setting up)"`

Tell the user, in one or two short sentences, what changed or what the current state is.
If there is no API key (or they want to add more), explain: create a key at elevenlabs.io → Developers → API Keys (enable Text to Speech + Voices read), then either click 🔑 on the player card and paste it, or run `! ~/.local/bin/claude-voice add-key` (hidden input). Several keys can be added; when one runs out the next takes over. Never ask them to paste a key into the chat, and don't run `add-key` yourself with a key as an argument.
