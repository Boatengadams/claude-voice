---
description: Control voice readouts — on/off, auto-read, speed, voice, setup
argument-hint: "[on | off | auto on|off | speed 1.25 | faster | slower | voices | voice <Name> | setup | open]"
allowed-tools: Bash(~/.local/bin/claude-voice:*), Bash($HOME/.local/bin/claude-voice:*)
---

The user ran the claude-voice control command with arguments: `$ARGUMENTS`

Output of `claude-voice $ARGUMENTS`:

!`"$HOME/.local/bin/claude-voice" $ARGUMENTS 2>&1 || echo "(claude-voice not found yet: start a new Claude Code session so the plugin can finish setting up)"`

Tell the user, in one or two short sentences, what changed or what the current state is.
If it says there is no API key, explain how to add one: create a key at elevenlabs.io → Developers → API Keys (enable Text to Speech + Voices read), then run
`! cat > ~/.config/claude-voice/key && chmod 600 ~/.config/claude-voice/key`, paste the key, press Enter, then Ctrl+D. Never ask them to paste the key into the chat.
