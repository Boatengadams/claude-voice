# claude-voice (task-voice plugin)

**Hear Claude Code when it finishes a task.** No more skimming long replies: when Claude stops, a natural [ElevenLabs](https://elevenlabs.io) voice reads you a short summary, and a small floating player card pops up.

- 🎧 **Natural voices**: 21 free ElevenLabs voices (female, male and neutral). No robot voice.
- ▶️ **Player card**: play/pause with a pulsing ring, live sound bars, seek bar, replay and transcript.
- ⏩ **Speed control**: 0.9× to 2× with natural pitch (default 1.15×), remembered between readouts.
- 🔁 **Auto-read on/off**: when off, the card waits for you to press play, and audio is only generated then, which saves credits.
- 🎙 **Voice picker**: tap a voice to hear it and switch to it.
- 🔑 **Multiple API keys with automatic failover**: add 3 or more ElevenLabs keys. When one runs out of credits, is rejected or is rate-limited, the next one takes over. Out-of-credit keys are retried after 6 hours.
- 🕘 **History**: replay your last 20 readouts.
- ⌨️ **`claude-voice` command** to control everything from the terminal.

If ElevenLabs is unreachable or out of credits, you hear a soft chime and see the text on the card instead.

## Requirements

- Linux desktop (built and tested on GNOME / Wayland)
- [Claude Code](https://claude.com/claude-code)
- `jq`, `curl`, `python3`, `mpg123` (or `ffplay`)
- For the player card: `python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-webkit2-4.1`
- An ElevenLabs account (the free plan works with the built-in voices)

```bash
sudo apt install jq curl mpg123 python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
```

## Install as a Claude Code plugin (recommended)

At the prompt of a Claude Code terminal session:

```
/plugin install task-voice --marketplace Boatengadams/claude-voice
```

Answer `y` to add the marketplace, then press Enter to install for your user. From a shell instead:

```bash
claude plugin install task-voice --marketplace Boatengadams/claude-voice
```

In the Claude desktop app, where `/plugin` doesn't run: click **+** next to the prompt box → **Plugins** → **Add marketplace** with `Boatengadams/claude-voice`, then **Add plugin**.

**Then add your ElevenLabs key(s):**

1. Go to elevenlabs.io → **Developers** → **API Keys** → **Create**. Enable **Text to Speech** and **Voices (read)**.
2. The easiest way: when the card pops up, click **🔑** at the top, paste the key (Ctrl+V) and click **Add**. Repeat for each key you have. Or, from a terminal:
   ```
   claude-voice add-key
   ```
   (The input is hidden. Run it once per key.)
3. Optional: download the voice list and preview samples for the voice picker (uses about 1,000 credits, once):
   ```
   /task-voice:voice setup
   ```

Start a new session, finish a task, and listen. You can also just ask Claude, for example "set up task-voice" or "switch to a male voice". The plugin includes a skill for that.

## Or install manually (no plugin)

```bash
git clone https://github.com/Boatengadams/claude-voice.git
cd claude-voice
./install.sh
```

The installer copies the files into `~/.claude/hooks` and `~/.local/bin`, adds a `Stop` hook to `~/.claude/settings.json` (it saves a backup first), and asks for your key.

> Use **one** method, not both. With both, every readout plays twice.

## Usage

On the card:

| Control | What it does |
|---|---|
| ▶ / ❚❚ or `Space` | Play / pause |
| `←` / `→` | Skip back / forward 5 s |
| 🎙 chip | Voice picker (tap to preview and switch) |
| ⏲ chip, `+` / `−` | Playback speed |
| ↺ | Replay |
| Earlier | Last 20 readouts |
| Auto-read switch | Read automatically, or wait for play |
| 🔑 | Add, check and remove ElevenLabs keys |
| ⏻ | Turn the voice off completely |
| `Esc` | Close |

Inside Claude Code, run `/task-voice:voice <args>`, for example `/task-voice:voice speed 1.3` or `/task-voice:voice voice Brian`.

From the terminal:

```bash
claude-voice                 # status
claude-voice on | off        # everything on / off
claude-voice auto on | off   # auto-read on / off
claude-voice speed 1.25      # 0.5 – 2.5
claude-voice faster | slower
claude-voice voices          # list voices
claude-voice voice Brian     # switch voice (plays a sample)
claude-voice keys            # list keys and their status
claude-voice add-key         # add a key (hidden input)
claude-voice remove-key 2    # remove key number 2
claude-voice setup           # download voice list + preview samples
claude-voice open            # open the card
```

You can also open the card any time from your app menu: search for **Claude Voice**.

## Notes on the ElevenLabs free plan

- Keys are tried in the order you added them. A key that runs out of credits is skipped for 6 hours, then tried again, so it comes back after its monthly reset.
- About 10,000 characters a month per key. Each readout is capped at 400 characters, so expect roughly 25–50 readouts a month. Turn Auto-read off to spend credits only on the readouts you actually play.
- **Voice Library (community) voices are blocked on the free plan through the API**: ElevenLabs answers *"You need to be on the creator tier or above to use this voice."* The 21 built-in voices work. To use a library voice on a paid plan, write its ID to `~/.config/claude-voice/voice_id`.

## How it works

```
Claude stops ──► Stop hook (hooks/speak-done.sh, runs detached so Claude is never blocked)
                   ├─ takes the last reply, strips code/tables/links, keeps ~400 chars
                   ├─ tts.py: ElevenLabs TTS, key 1 → key 2 → … on failure ──► history/<id>.mp3
                   └─ voice-player.py (GTK + WebKit, single instance over D-Bus)
                         └─ voice-player.html: the card UI
```

Everything is stored in `~/.config/claude-voice/`: `keys` (one per line, `chmod 600`), `keys-state.json`, `voice_id`, `settings.json`, `voices.json`, `samples/`, `history/` and `log`.

**Troubleshooting:** run `cat ~/.config/claude-voice/log` to see what was read and any ElevenLabs errors.

**Settings (⚙ on the card, or `claude-voice settings`):** voice on/off, auto-read, speed, volume, where the voice plays, auto-connect for your headphones, Bluetooth wake-up, and a Test sound button.

**Voice not coming out of your Bluetooth headphones?** By default the voice uses **Bluetooth first**: it plays on your connected headphones even when the computer's sound is fixed to the speakers. Only the voice moves; other apps stay where they are. Things to check:

- `claude-voice output` shows where the voice is playing right now, and every output it can see.
- Headphones paired but not connected? Press **Connect** in Settings, or run `claude-voice connect`. With **Auto-connect** on, the card connects your last headphones when a task finishes (if they're on and not connected to your phone).
- First words cut off? Raise **Bluetooth wake-up** (`claude-voice lead 0.8`). Headphones sleep when idle and take a moment to wake.
- Picked **Laptop speakers** while your headphones were off? That choice only lasts until headphones connect (or the ones you had reconnect); then the voice goes back to Bluetooth first by itself.
- Headphones keep disconnecting? Two common causes on Linux. (1) Cheap earbuds often drop the whole connection when the computer tries their Hands-Free (call) mode. Make PipeWire use them for music only: put `monitor.bluez.properties = { bluez5.roles = [ a2dp_sink a2dp_source bap_sink bap_source ] }` in `~/.config/wireplumber/wireplumber.conf.d/51-bluetooth-a2dp-only.conf`, run `wpctl settings --save bluetooth.autoswitch-to-headset-profile false`, then `systemctl --user restart wireplumber` (you lose the earbuds' mic). (2) Most earbuds connect to one device at a time, so a paired phone or other computer nearby can take them over. While the card is open it reconnects dropped headphones (after 5, 15 and 45 s).
- Want *every* app to follow Bluetooth too? Press **Use auto** under Computer sound, or run `wpctl clear-default`.

## Uninstall

Plugin: `/plugin uninstall task-voice`, then optionally `rm -rf ~/.config/claude-voice` to delete your keys and history.

Manual install:

```bash
./uninstall.sh           # keeps your key, settings and history
./uninstall.sh --purge   # removes everything
```

## License

MIT
