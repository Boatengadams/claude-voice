#!/usr/bin/env python3
"""Sound output for claude-voice (PipeWire + WirePlumber + BlueZ).

Voice routing (settings.json "output"), affects ONLY the voice, not other apps:
  bluetooth     Bluetooth headphones when connected, else the system output (default)
  system        whatever the computer's sound settings use
  node:<name>   always this output (when present), else the system output
                Picking the speakers is temporary: "pin_bt" holds the Bluetooth outputs connected
                at that moment, and when headphones connect (or one of those reconnects) the
                voice goes back to "bluetooth" by itself.

System output (whole computer, like GNOME's sound settings):
  auto          un-pin: Bluetooth when connected (higher priority), else speakers
  <sink id>     pin that output as the system default (wpctl set-default)
  bt:<MAC>      connect a paired Bluetooth device

CLI:  audio_out.py                     print state
      audio_out.py --autoconnect       connect the saved headphones if nothing is connected
      audio_out.py --target            print the output the voice should use now
      audio_out.py --system auto|<id>  change the system output
"""
import json
import os
import re
import shutil
import subprocess
import time

CFG = os.path.expanduser("~/.config/claude-voice")
SETTINGS = os.path.join(CFG, "settings.json")
APP_NAME = "voice-player.py"  # application.name of the player's audio stream
MAC_RE = re.compile(r"([0-9A-F]{2}[:_]){5}[0-9A-F]{2}")


def _run(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def available():
    return bool(shutil.which("wpctl") and shutil.which("pw-dump"))


def _dump():
    try:
        return json.loads(_run(["pw-dump"], timeout=8) or "[]")
    except ValueError:
        return []


def _props(o):
    return (o.get("info") or {}).get("props") or {}


def _mac(name):
    m = MAC_RE.search(name or "")
    return m.group(0).replace("_", ":") if m else None


def bt_devices():
    """Paired Bluetooth audio devices: {mac: {name, connected}}."""
    if not shutil.which("bluetoothctl"):
        return {}
    out = {}
    for line in _run(["bluetoothctl", "devices", "Paired"]).splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.+)", line.strip())
        if not m:
            continue
        mac, name = m.groups()
        info = _run(["bluetoothctl", "info", mac], timeout=5)
        icon = re.search(r"Icon: (\S+)", info)
        if icon and not icon.group(1).startswith("audio"):
            continue  # mice, keyboards, phones...
        out[mac] = {"name": name, "connected": "Connected: yes" in info}
    return out


def bt_powered():
    return "Powered: yes" in _run(["bluetoothctl", "show"], timeout=5)


def state(d=None, with_bt=True):
    """-> {mode, current, current_kind, outputs: [{key, name, label, kind, connected, active, pinned, mac}]}"""
    d = d if d is not None else _dump()
    sinks, default, configured = [], None, None
    for o in d:
        if o.get("type") == "PipeWire:Interface:Metadata" and (o.get("props") or {}).get("metadata.name") == "default":
            for m in o.get("metadata", []):
                val = m.get("value")
                name = val.get("name") if isinstance(val, dict) else None
                if m.get("key") == "default.audio.sink":
                    default = name
                elif m.get("key") == "default.configured.audio.sink":
                    configured = name
        p = _props(o)
        if p.get("media.class") == "Audio/Sink":
            sinks.append({"id": o["id"], "name": p.get("node.name"),
                          "label": p.get("node.description") or p.get("node.name"),
                          "bluetooth": p.get("device.api") == "bluez5"})
    outputs, connected_macs = [], set()
    for s in sinks:
        kind = "bluetooth" if s["bluetooth"] else "speaker"
        label = s["label"]
        if kind == "speaker" and "Built-in" in label:
            label = "Laptop speakers"
        mac = _mac(s["name"]) if s["bluetooth"] else None
        if mac:
            connected_macs.add(mac)
        outputs.append({"key": str(s["id"]), "name": s["name"], "label": label, "kind": kind,
                        "connected": True, "mac": mac,
                        "active": s["name"] == default, "pinned": s["name"] == configured})
    if with_bt:
        for mac, dev in bt_devices().items():
            if mac not in connected_macs:
                outputs.append({"key": "bt:" + mac, "name": None, "label": dev["name"], "kind": "bluetooth",
                                "connected": False, "mac": mac, "active": False, "pinned": False})
    outputs.sort(key=lambda o: (o["kind"] != "speaker", not o["connected"], o["label"].lower()))
    current = next((o for o in outputs if o["active"]), None)
    return {"mode": "pinned" if configured else "auto",
            "current": current["label"] if current else None,
            "current_kind": current["kind"] if current else None,
            "outputs": outputs}


# ---- voice-only routing ---------------------------------------------------
def voice_target(settings, st):
    """Sink node.name the voice should use, or None to follow the system output."""
    pref = str(settings.get("output") or "bluetooth")
    live = [o for o in st["outputs"] if o["connected"]]
    if pref.startswith("node:"):
        name = pref[5:]
        if any(o["name"] == name for o in live):
            return name
        # the chosen headphones may come back under a new node name; match by MAC
        mac = _mac(name)
        hit = next((o for o in live if mac and o["mac"] == mac), None)
        return hit["name"] if hit else None
    if pref == "bluetooth":
        bts = [o for o in live if o["kind"] == "bluetooth"]
        if not bts:
            return None
        saved = settings.get("bt_device")
        hit = next((o for o in bts if o["mac"] == saved), None)
        return (hit or bts[0])["name"]
    return None


def bt_connected(st):
    return {o["mac"] for o in st["outputs"] if o["kind"] == "bluetooth" and o["mac"] and o["connected"]}


def speaker_pin(settings, st):
    """Remember which headphones were connected when the speakers were picked (pin_bt)."""
    pref = str(settings.get("output") or "")
    name = pref[5:] if pref.startswith("node:") else None
    if name and not _mac(name):
        settings["pin_bt"] = sorted(bt_connected(st))
    else:
        settings["pin_bt"] = None


def release_pin(settings, st):
    """Speakers were picked until headphones come back: have they? -> True if settings changed.
    Headphones that disconnect leave pin_bt, so reconnecting them also ends the pin."""
    pin = settings.get("pin_bt")
    pref = str(settings.get("output") or "")
    if pin is None or not pref.startswith("node:") or _mac(pref):
        return False
    now = bt_connected(st)
    if now - set(pin):
        settings["output"] = "bluetooth"
        settings["pin_bt"] = None
    elif set(pin) - now:
        settings["pin_bt"] = sorted(set(pin) & now)
    else:
        return False
    _save(settings)
    return True


def _save(settings):
    try:
        with open(SETTINGS) as f:
            cur = json.load(f)
    except Exception:
        cur = {}
    cur.update({k: settings[k] for k in ("output", "pin_bt") if k in settings})
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cur, f, indent=2)
    os.replace(tmp, SETTINGS)


def plan_voice(settings):
    """-> (target sink name|None, [player stream ids], state) from one pw-dump."""
    d = _dump()
    st = state(d, with_bt=False)
    release_pin(settings, st)
    streams = sorted(o["id"] for o in d
                     if _props(o).get("media.class") == "Stream/Output/Audio"
                     and _props(o).get("application.name") == APP_NAME)
    return voice_target(settings, st), streams, st


def apply_voice(target, streams, st):
    for sid in streams:
        if target:
            _run(["pw-metadata", "-n", "default", str(sid), "target.object", target], timeout=5)
        else:
            _run(["pw-metadata", "-n", "default", "-d", str(sid), "target.object"], timeout=5)
    label = next((o["label"] for o in st["outputs"] if o["name"] == target), None) if target else st["current"]
    return {"routed": bool(streams), "target": target, "label": label, "streams": len(streams),
            "mac": _mac(target) if target else None}


def route_voice(settings):
    """Point the player's audio stream(s) at the right output. -> {routed, target, label, streams, mac}"""
    if not available():
        return {"routed": False, "target": None, "label": None, "streams": 0, "mac": None}
    return apply_voice(*plan_voice(settings))


# ---- Bluetooth --------------------------------------------------------------
def connect_bt(mac, timeout=20):
    """-> (ok, message, sink_name|None)"""
    if not re.fullmatch(r"[0-9A-F:]{17}", mac or ""):
        return False, "Bad Bluetooth address", None
    if not bt_powered():
        _run(["bluetoothctl", "power", "on"], timeout=5)
    out = _run(["bluetoothctl", "connect", mac], timeout=timeout)
    if "successful" not in out.lower() and "Connected: yes" not in _run(["bluetoothctl", "info", mac], timeout=5):
        return False, "Couldn't connect. Is it switched on, in range, and not connected to your phone?", None
    for _ in range(20):  # wait for its output to appear in PipeWire
        time.sleep(0.5)
        for o in state(with_bt=False)["outputs"]:
            if o["kind"] == "bluetooth" and o["mac"] == mac:
                return True, f"Connected: {o['label']}", o["name"]
    return True, "Connected (sound output not ready yet)", None


def autoconnect(settings, timeout=8):
    """If voice prefers Bluetooth but none is connected, connect the saved headphones."""
    if not settings.get("autoconnect", True) or str(settings.get("output", "bluetooth")) == "system":
        return None
    mac = settings.get("bt_device")
    pref = str(settings.get("output") or "")
    if pref.startswith("node:") and _mac(pref):
        mac = _mac(pref)
    if not mac or not available():
        return None
    if any(o["kind"] == "bluetooth" for o in state(with_bt=False)["outputs"]):
        return None  # something Bluetooth is already playing
    ok, msg, _ = connect_bt(mac, timeout=timeout)
    return msg


# ---- system default (whole computer) -------------------------------------
def set_system(choice):
    """-> (ok, message)"""
    if not available():
        return False, "PipeWire tools (wpctl) not found"
    if choice == "auto":
        _run(["wpctl", "clear-default"])
        time.sleep(0.6)
        return True, f"Computer sound: auto (now {state(with_bt=False)['current'] or 'default output'})"
    if not str(choice).isdigit():
        return False, "Unknown output"
    _run(["wpctl", "set-default", str(choice)])
    time.sleep(0.4)
    return True, f"Computer sound: {state(with_bt=False)['current']}"


def load_settings():
    try:
        with open(SETTINGS) as f:
            return json.load(f)
    except Exception:
        return {}


if __name__ == "__main__":
    import sys
    a = sys.argv[1:]
    if a[:1] == ["--autoconnect"]:
        r = autoconnect(load_settings())
        if r:
            print("autoconnect:", r)
        sys.exit(0)
    if a[:1] == ["--target"]:  # sink the voice should use right now (empty = system output)
        s, st = load_settings(), state(with_bt=False)
        release_pin(s, st)
        print(voice_target(s, st) or "")
        sys.exit(0)
    if a[:1] == ["--system"] and len(a) == 2:
        print(set_system(a[1]))
    print(json.dumps(state(), indent=2))
