#!/usr/bin/env python3
"""Floating player card for Claude Code voice readouts.

Usage:
  voice-player.py <entry.json>   show an entry (autoplays if it has audio and auto-read is on)
  voice-player.py                show the latest entry (no autoplay)
  voice-player.py --toggle       play/pause the current readout
  voice-player.py --refresh      re-apply settings in an open card (no-op if closed)
  voice-player.py --settings     open the card on its Settings panel
Single instance: later calls are forwarded to the running window over D-Bus.
Settings live in ~/.config/claude-voice/settings.json (see DEFAULTS below).
"""
import base64
import glob
import json
import os
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import tts  # noqa: E402  (key storage + failover, next to this file)
import audio_out  # noqa: E402  (speaker / Bluetooth switching)

CFG = os.path.expanduser("~/.config/claude-voice")
HIST = os.path.join(CFG, "history")
SETTINGS = os.path.join(CFG, "settings.json")
HERE = os.path.dirname(os.path.realpath(__file__))
HOOK = os.path.join(HERE, "speak-done.sh")
LOG = os.path.join(CFG, "log")


def log(msg):
    try:
        with open(LOG, "a") as f:
            f.write(time.strftime("%H:%M:%S ") + "card: " + msg + "\n")
    except OSError:
        pass
WIDTH = 460
DEFAULTS = {"enabled": True, "autoplay": True, "speed": 1.15, "volume": 1.0,
            "output": "bluetooth", "autoconnect": True, "bt_device": "", "lead_ms": 400, "pin_bt": None}


VOICE_FILE = os.path.join(CFG, "voice_id")
VOICES = os.path.join(CFG, "voices.json")
SAMPLES = os.path.join(CFG, "samples")


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS) as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except Exception:
        pass
    try:
        with open(VOICE_FILE) as f:
            s["voice"] = f.read().strip()
    except Exception:
        s["voice"] = ""
    return s


def save_settings(s):
    os.makedirs(CFG, exist_ok=True)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w") as f:
        json.dump({k: s[k] for k in DEFAULTS}, f, indent=2)
    os.replace(tmp, SETTINGS)


def load_voices():
    try:
        with open(VOICES) as f:
            return json.load(f)
    except Exception:
        return []


def read_entry(path, with_audio=True):
    with open(path) as f:
        e = json.load(f)
    e.setdefault("id", os.path.splitext(os.path.basename(path))[0])
    a = e.get("audio")
    if with_audio and a and os.path.exists(a):
        with open(a, "rb") as f:
            e["audio_b64"] = base64.b64encode(f.read()).decode()
    return e


def entry_path(entry_id):
    return os.path.join(HIST, os.path.basename(str(entry_id)) + ".json")


def history(limit=20):
    out = []
    for p in sorted(glob.glob(os.path.join(HIST, "*.json")), reverse=True)[:limit]:
        try:
            e = read_entry(p, with_audio=False)
            out.append({k: e.get(k) for k in ("id", "time", "text", "error", "pending")})
        except Exception:
            pass
    return out


def dark_theme():
    try:
        s = Gio.Settings.new("org.gnome.desktop.interface")
        return s.get_string("color-scheme") == "prefer-dark" or "dark" in s.get_string("gtk-theme").lower()
    except Exception:
        return False


class Player(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="ai.claude.VoicePlayer",
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        self.ready = False
        self.pending = []
        self.last_route = None   # (target, stream ids) last applied
        self.watching = False
        self.bt_seen = set()      # Bluetooth outputs connected at the last check
        self.reconnect = None     # {"mac", "tries", "next"} while headphones are being brought back

    # ---- window -------------------------------------------------------
    def build(self):
        win = Gtk.ApplicationWindow(application=self, title="Claude Voice")
        win.set_decorated(False)
        win.set_resizable(False)
        win.set_default_size(WIDTH, 250)
        win.set_keep_above(True)
        win.set_skip_taskbar_hint(True)
        win.set_app_paintable(True)
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)

        ucm = WebKit2.UserContentManager()
        ucm.register_script_message_handler("bridge")
        ucm.connect("script-message-received::bridge", self.on_message)
        view = WebKit2.WebView.new_with_user_content_manager(ucm)
        st = view.get_settings()
        st.set_media_playback_requires_user_gesture(False)
        st.set_enable_webaudio(True)
        st.set_enable_developer_extras(False)
        view.set_background_color(Gdk.RGBA(0, 0, 0, 0))
        view.connect("context-menu", lambda *a: True)
        view.connect("button-press-event", self.on_press)

        with open(os.path.join(HERE, "voice-player.html")) as f:
            view.load_html(f.read(), "file:///")
        win.add(view)
        win.connect("destroy", lambda *_: self.quit())
        GLib.timeout_add_seconds(3, self.watch)
        self.win, self.view = win, view

    def on_press(self, _view, ev):
        # Drag the window by its header strip (not the output/keys/power/close buttons).
        if ev.button == 1 and ev.y < 50 and ev.x < WIDTH - 156:
            self.win.begin_move_drag(ev.button, int(ev.x_root), int(ev.y_root), ev.time)
            return True
        return False

    def _eval(self, code):
        self.view.evaluate_javascript(code, -1, None, None, None, None, None)

    def js(self, code):
        if not self.ready:
            self.pending.append(code)
        else:
            self._eval(code)

    def on_message(self, _ucm, result):
        try:
            msg = json.loads(result.get_js_value().to_string())
        except Exception:
            return
        t = msg.get("t")
        if t in ("setOutput", "setSystem", "playing", "jslog"):
            log(f"{t} {msg.get('key') or msg.get('msg') or ''}".strip())
        if t == "ready":
            self.ready = True
            if dark_theme():
                self._eval("document.documentElement.dataset.theme='dark'")
            self._eval("applySettings(%s)" % json.dumps(load_settings()))
            self._eval("setVoices(%s)" % json.dumps(load_voices()))
            self._eval("renderKeys(%s)" % json.dumps(tts.describe_keys()))
            self.push_outputs()
            for c in self.pending:
                self._eval(c)
            self.pending.clear()
        elif t == "size":
            self.win.resize(WIDTH, max(120, int(msg.get("h", 250))))
        elif t == "close":
            self.win.destroy()
        elif t == "load":
            p = entry_path(msg.get("id"))
            if os.path.exists(p):
                e = read_entry(p)
                self.show(e, autoplay=bool(e.get("audio_b64")))
        elif t == "set":
            key, val = msg.get("key"), msg.get("value")
            s = load_settings()
            if key == "speed":
                try:
                    s["speed"] = min(2.5, max(0.5, round(float(val), 2)))
                except (TypeError, ValueError):
                    return
            elif key in ("enabled", "autoplay", "autoconnect"):
                s[key] = bool(val)
            elif key == "volume":
                try:
                    s["volume"] = min(1.0, max(0.05, round(float(val), 2)))
                except (TypeError, ValueError):
                    return
            elif key == "lead_ms":
                try:
                    s["lead_ms"] = int(min(2000, max(0, int(val))))
                except (TypeError, ValueError):
                    return
            elif key == "voice":
                if any(v.get("id") == val for v in load_voices()):
                    with open(VOICE_FILE, "w") as f:
                        f.write(str(val) + "\n")
                return
            else:
                return
            save_settings(s)
        elif t == "sample":
            p = os.path.join(SAMPLES, os.path.basename(str(msg.get("id"))) + ".mp3")
            b64 = ""
            if os.path.exists(p):
                with open(p, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode()
            self.js("voiceSample(%s, %s)" % (json.dumps(msg.get("id")), json.dumps(b64)))
        elif t == "render":
            self.render(msg.get("id"))
        elif t == "keys":
            self.push_keys()
        elif t == "outputs":
            self.push_outputs()
        elif t == "setOutput":
            self.set_output(str(msg.get("key", "")))
        elif t == "setSystem":
            self.set_system(str(msg.get("key", "")))
        elif t == "playing":
            self.route(done="routed()")
        elif t == "addKey":
            key = str(msg.get("key") or "")

            def work():
                ok, text = tts.add_key(key)

                def done():
                    self.js("keyResult(%s, %s)" % ("true" if ok else "false", json.dumps(text)))
                    self.push_keys()
                    return False
                GLib.idle_add(done)
            threading.Thread(target=work, daemon=True).start()
        elif t == "removeKey":
            try:
                tts.remove_key(int(msg.get("n")))
                self.js("toast('Key removed')")
            except (TypeError, ValueError):
                pass
            self.push_keys()

    # ---- sound output -------------------------------------------------
    def _bg(self, work, then):
        """Run work() off the UI thread, then then(result) on it."""
        def run():
            r = work()
            GLib.idle_add(lambda: then(r) and False)
        threading.Thread(target=run, daemon=True).start()

    def push_outputs(self):
        def work():
            if not audio_out.available():
                return None
            st = audio_out.state()
            st["voice_target"] = audio_out.voice_target(load_settings(), st)
            st["bt_powered"] = audio_out.bt_powered()
            return st
        self._bg(work, lambda st: st and self.js("renderOutputs(%s)" % json.dumps(st)))

    def route(self, force=True, done=None):
        """Send the voice to the chosen output. force=False: only act if something changed
        (headphones connected/disconnected, new stream). Calls JS routed() when finished."""
        def work():
            if not audio_out.available():
                return None
            s = load_settings()
            pinned = s.get("pin_bt") is not None
            target, streams, st = audio_out.plan_voice(s)
            if pinned and s.get("pin_bt") is None:
                log("headphones connected: speakers choice ended, voice back to Bluetooth first")
                GLib.idle_add(lambda: self.js("applySettings(%s)" % json.dumps(load_settings())) and False)
            self.watch_bt(s, st)
            key = (target, tuple(streams))
            if not force and key == self.last_route:
                return None
            moved = self.last_route is not None and self.last_route[0] != target
            r = audio_out.apply_voice(target, streams, st)
            self.last_route = key
            log(f"route -> {r.get('label')} (streams: {r.get('streams')}{', device change' if moved and not force else ''})")
            if r.get("mac") and r["mac"] != s.get("bt_device"):
                s["bt_device"] = r["mac"]  # remember headphones for auto-connect
                save_settings(s)
            r["moved"] = moved and not force
            return r

        def then(r):
            if r is not None:
                self.js("routeInfo(%s, %s)" % (json.dumps(r.get("label")), "true" if r.get("moved") else "false"))
                self.push_outputs()
            if done:
                self.js(done)
            self.watching = False
        self._bg(work, then)

    RETRY_AFTER = (5, 15, 45)  # seconds after a drop; then give up (headphones probably off)

    def watch_bt(self, s, st):
        """Headphones dropped on their own? Reconnect them a few times (runs on a worker thread)."""
        now = time.time()
        seen = {o["mac"] for o in st["outputs"] if o["kind"] == "bluetooth" and o["mac"]}
        mac = s.get("bt_device")
        wanted = s.get("autoconnect", True) and str(s.get("output", "bluetooth")) != "system" and mac
        if wanted and mac in self.bt_seen and mac not in seen and self.reconnect is None:
            log(f"headphones {mac} dropped; will reconnect")
            self.reconnect = {"mac": mac, "tries": 0, "next": now + self.RETRY_AFTER[0]}
        self.bt_seen = seen
        r = self.reconnect
        if not r:
            return
        if not wanted or r["mac"] in seen:
            if r["mac"] in seen:
                log("headphones back")
            self.reconnect = None
            return
        if now >= r["next"]:
            r["tries"] += 1
            ok, msg, _ = audio_out.connect_bt(r["mac"], timeout=10)
            log(f"reconnect try {r['tries']}: {msg}")
            if ok:
                self.bt_seen.add(r["mac"])
                self.reconnect = None
                GLib.idle_add(lambda: self.js("toast('Headphones reconnected')") and False)
            elif r["tries"] >= len(self.RETRY_AFTER):
                self.reconnect = None
            else:
                r["next"] = time.time() + self.RETRY_AFTER[r["tries"]]

    def watch(self):
        """Every 3 s: follow headphones that connect or disconnect while the card is open."""
        if self.win is None:
            return False
        if not self.watching:
            self.watching = True
            self.route(force=False)
        return True

    def set_output(self, key):
        """Voice output: bluetooth | system | node:<name> | bt:<MAC> (connect first)."""
        def work():
            s = load_settings()
            msg = None
            if key.startswith("bt:"):
                ok, msg, name = audio_out.connect_bt(key[3:])
                if not ok:
                    return False, msg
                s["bt_device"] = key[3:]
                if name and str(s.get("output")).startswith("node:"):
                    s["output"] = "node:" + name
                s["pin_bt"] = None
            elif key in ("bluetooth", "system") or key.startswith("node:"):
                s["output"] = key
                audio_out.speaker_pin(s, audio_out.state(with_bt=False))
                mac = audio_out._mac(key)
                if mac:
                    s["bt_device"] = mac
            else:
                return False, "Unknown output"
            save_settings(s)
            r = audio_out.route_voice(s)
            self.last_route = None
            log(f"route -> {r.get('label')} (streams: {r.get('streams')})")
            return True, msg or ("Voice → " + (r.get("label") or "system output"))

        def then(res):
            log(f"output result: {res[1]}")
            self.js("outputResult(%s, %s, %s)" % ("true" if res[0] else "false", json.dumps(res[1]),
                                                  json.dumps(load_settings())))
            self.push_outputs()
        self._bg(work, then)

    def set_system(self, key):
        def then(res):
            self.js("outputResult(%s, %s, null)" % ("true" if res[0] else "false", json.dumps(res[1])))
            self.route(done="routed()")
        self._bg(lambda: audio_out.set_system(key), then)

    def push_keys(self):
        self.js("renderKeys(%s)" % json.dumps(tts.describe_keys()))

    def render(self, entry_id):
        """Generate audio on demand for an entry saved while auto-read was off."""
        path = entry_path(entry_id)
        if not os.path.exists(path):
            return
        try:
            proc = Gio.Subprocess.new([HOOK, "--render", path], Gio.SubprocessFlags.NONE)
        except GLib.Error as err:
            self.js("renderFailed(%s)" % json.dumps(str(err.message)))
            return

        def done(p, res):
            try:
                p.wait_finish(res)
            except GLib.Error:
                pass
            e = read_entry(path)
            if e.get("audio_b64"):
                self.show(e, autoplay=True)
            else:
                self.js("renderFailed(%s)" % json.dumps(e.get("error") or "Couldn't get the voice"))

        proc.wait_async(None, done)

    def show(self, entry, autoplay):
        self.js("receive(%s, %s, %s, %s)" % (
            json.dumps(entry), json.dumps(history()),
            "true" if autoplay else "false", json.dumps(load_settings())))

    # ---- command line -------------------------------------------------
    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        if args and args[0] == "--refresh":
            if self.win is not None:
                self.js("applySettings(%s)" % json.dumps(load_settings()))
            return 0
        if self.win is None:
            self.build()
        if args and args[0] == "--toggle":
            self.js("toggle()")
        elif args and args[0] == "--settings":
            h = sorted(glob.glob(os.path.join(HIST, "*.json")))
            if h:
                self.show(read_entry(h[-1]), autoplay=False)
            self.js("openPanel('outs', true)")
        elif args and os.path.exists(args[0]):
            e = read_entry(args[0])
            self.show(e, autoplay=bool(e.get("audio_b64")) and load_settings()["autoplay"])
        else:
            h = sorted(glob.glob(os.path.join(HIST, "*.json")))
            if h:
                self.show(read_entry(h[-1]), autoplay=False)
            else:
                self.js("applySettings(%s)" % json.dumps(load_settings()))
        self.win.show_all()
        self.win.present_with_time(GLib.get_monotonic_time() // 1000)
        return 0


if __name__ == "__main__":
    sys.exit(Player().run(sys.argv))
