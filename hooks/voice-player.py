#!/usr/bin/env python3
"""Floating player card for Claude Code voice readouts.

Usage:
  voice-player.py <entry.json>   show an entry (autoplays if it has audio and auto-read is on)
  voice-player.py                show the latest entry (no autoplay)
  voice-player.py --toggle       play/pause the current readout
  voice-player.py --refresh      re-apply settings in an open card (no-op if closed)
Single instance: later calls are forwarded to the running window over D-Bus.
Settings live in ~/.config/claude-voice/settings.json: enabled, autoplay, speed.
"""
import base64
import glob
import json
import os
import sys
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import tts  # noqa: E402  (key storage + failover, next to this file)

CFG = os.path.expanduser("~/.config/claude-voice")
HIST = os.path.join(CFG, "history")
SETTINGS = os.path.join(CFG, "settings.json")
HERE = os.path.dirname(os.path.realpath(__file__))
HOOK = os.path.join(HERE, "speak-done.sh")
WIDTH = 460
DEFAULTS = {"enabled": True, "autoplay": True, "speed": 1.15}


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
        self.win, self.view = win, view

    def on_press(self, _view, ev):
        # Drag the window by its header strip (not the keys/power/close buttons).
        if ev.button == 1 and ev.y < 50 and ev.x < WIDTH - 120:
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
        if t == "ready":
            self.ready = True
            if dark_theme():
                self._eval("document.documentElement.dataset.theme='dark'")
            self._eval("applySettings(%s)" % json.dumps(load_settings()))
            self._eval("setVoices(%s)" % json.dumps(load_voices()))
            self._eval("renderKeys(%s)" % json.dumps(tts.describe_keys()))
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
            elif key in ("enabled", "autoplay"):
                s[key] = bool(val)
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
