#!/usr/bin/env python3
"""ElevenLabs text-to-speech with automatic failover across several API keys.

Keys live in ~/.config/claude-voice/keys, one per line (chmod 600). When a key
is out of credits, rejected or rate-limited, the next key is tried. A key that
ran out of credits is skipped for COOLDOWN seconds, then tried again (so it is
picked up again after its monthly reset).

CLI (used by speak-done.sh):
  tts.py speak --voice <id> --out <file.mp3>     text on stdin; prints JSON result
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

CFG = os.path.expanduser("~/.config/claude-voice")
KEYS = os.path.join(CFG, "keys")
LEGACY = os.path.join(CFG, "key")
STATE = os.path.join(CFG, "keys-state.json")
API = "https://api.elevenlabs.io/v1"
MODEL = "eleven_flash_v2_5"
COOLDOWN = 6 * 3600


# ---- key storage ------------------------------------------------------------
def _write_private(path, text):
    os.makedirs(CFG, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def _read_lines(path):
    try:
        with open(path) as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    except OSError:
        return []


def load_keys():
    """All keys in order. Migrates the old single-key file into the keys file."""
    keys = _read_lines(KEYS)
    legacy = _read_lines(LEGACY)
    if legacy:
        merged = keys + [k for k in legacy if k not in keys]
        _write_private(KEYS, "\n".join(merged) + "\n")
        os.remove(LEGACY)
        keys = merged
    seen, out = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def save_keys(keys):
    _write_private(KEYS, "".join(k + "\n" for k in keys))


def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def mask(key):
    return (key[:3] + "…" + key[-4:]) if len(key) > 10 else "…" + key[-2:]


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    _write_private(STATE, json.dumps(state, indent=2))


def mark(key, status, message=""):
    state = load_state()
    state[fingerprint(key)] = {"status": status, "at": int(time.time()), "message": message}
    save_state(state)


def key_status(key, state=None):
    """'ok' | 'unknown' | 'exhausted' | 'invalid' | 'resting' (exhausted, cooldown over)."""
    st = (state if state is not None else load_state()).get(fingerprint(key))
    if not st:
        return "unknown", None
    if st["status"] == "exhausted" and time.time() - st["at"] > COOLDOWN:
        return "resting", st
    return st["status"], st


def describe_keys():
    state = load_state()
    out = []
    for i, k in enumerate(load_keys(), 1):
        status, st = key_status(k, state)
        out.append({
            "n": i, "mask": mask(k), "fp": fingerprint(k), "status": status,
            "at": (st or {}).get("at"), "message": (st or {}).get("message", ""),
        })
    return out


def remove_key(n):
    keys = load_keys()
    if not 1 <= n <= len(keys):
        raise ValueError(f"no key number {n}")
    removed = keys.pop(n - 1)
    save_keys(keys)
    state = load_state()
    state.pop(fingerprint(removed), None)
    save_state(state)
    return removed


# ---- HTTP -------------------------------------------------------------------
def _request(key, path, body=None, timeout=25):
    req = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"xi-api-key": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _classify(code, raw):
    """-> (kind, message). kind: exhausted | invalid | busy | voice | other"""
    detail = {}
    try:
        detail = json.loads(raw).get("detail") or {}
        if isinstance(detail, str):
            detail = {"message": detail}
    except Exception:
        pass
    status = str(detail.get("status", "")).lower()
    msg = detail.get("message") or f"HTTP {code}"
    if status in ("quota_exceeded", "insufficient_credits") or code == 402 or "quota" in msg.lower() or "credits" in msg.lower():
        return "exhausted", "out of credits"
    if status in ("invalid_api_key", "missing_permissions", "unauthorized") or code == 401:
        return "invalid", msg
    if code == 429:
        return "busy", "rate limited"
    if status == "free_users_not_allowed":
        return "voice", "this voice needs a paid ElevenLabs plan"
    return "other", msg


def add_key(key):
    """Validate and append a key. Returns (ok, message)."""
    key = key.strip()
    if not key or any(c.isspace() for c in key):
        return False, "That doesn't look like an API key"
    keys = load_keys()
    if key in keys:
        return False, f"Already added as key {keys.index(key) + 1}"
    try:
        _request(key, "/voices", timeout=15)
    except urllib.error.HTTPError as e:
        kind, msg = _classify(e.code, e.read())
        if kind == "invalid" and "permission" not in msg.lower():
            return False, "ElevenLabs rejected this key"
        # Missing 'voices' permission etc. is fine: TTS may still work.
    except Exception:
        return False, "Couldn't reach ElevenLabs to check the key (offline?)"
    keys.append(key)
    save_keys(keys)
    return True, f"Added as key {len(keys)}"


def _ordered_keys():
    """Usable keys first (ok/unknown/resting), then recently failed ones as a last resort."""
    state = load_state()
    good, later = [], []
    for k in load_keys():
        status, _ = key_status(k, state)
        (later if status in ("exhausted", "invalid") else good).append(k)
    return good + later


def speak(text, voice_id, out_path):
    """-> dict(ok, error, key). Tries each key until one works."""
    keys = _ordered_keys()
    if not keys:
        return {"ok": False, "error": "No ElevenLabs key yet. Add one with the 🔑 Keys button"}
    body = {"text": text, "model_id": MODEL}
    problems = []
    all_keys = load_keys()
    for key in keys:
        n = all_keys.index(key) + 1
        try:
            audio = _request(key, f"/text-to-speech/{voice_id}?output_format=mp3_44100_128", body)
        except urllib.error.HTTPError as e:
            kind, msg = _classify(e.code, e.read())
            print(f"key {n} ({mask(key)}): {kind}: {msg}", file=sys.stderr)
            if kind in ("exhausted", "invalid"):
                mark(key, kind, msg)
            problems.append(kind)
            continue
        except Exception as e:
            print(f"network error: {e}", file=sys.stderr)
            return {"ok": False, "error": "Offline: couldn't reach ElevenLabs"}
        with open(out_path, "wb") as f:
            f.write(audio)
        mark(key, "ok")
        return {"ok": True, "error": None, "key": n}
    if problems and all(p == "exhausted" for p in problems):
        err = f"All {len(keys)} ElevenLabs key{'s are' if len(keys) > 1 else ' is'} out of credits"
    elif problems and all(p == "voice" for p in problems):
        err = "This voice needs a paid ElevenLabs plan; pick a built-in voice"
    elif problems and all(p in ("exhausted", "invalid") for p in problems):
        err = "No working ElevenLabs key (out of credits or rejected)"
    else:
        err = "ElevenLabs didn't accept any key (" + ", ".join(sorted(set(problems))) + ")"
    return {"ok": False, "error": err}


def get_json(path):
    """GET with failover across keys (used by `claude-voice setup`)."""
    last = None
    for key in _ordered_keys():
        try:
            return json.loads(_request(key, path))
        except urllib.error.HTTPError as e:
            last = _classify(e.code, e.read())[1]
    raise RuntimeError(last or "no ElevenLabs key")


if __name__ == "__main__":
    if len(sys.argv) >= 6 and sys.argv[1] == "speak" and sys.argv[2] == "--voice" and sys.argv[4] == "--out":
        print(json.dumps(speak(sys.stdin.read().strip(), sys.argv[3], sys.argv[5])))
    else:
        sys.exit(__doc__)
