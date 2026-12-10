"""Low Usage Sound (Settings > Live Usage Monitor): one short horn + a popup when a RUNNING profile's FRESH bridge
reading shows Daily left < 15 % (strictly below). The horn sounds ONCE per profile: the alerted state is saved per
stable profile ID (tag) in %APPDATA%\\HarkBrowserManager\\low_usage.json, so further usage checks and Manager restarts
do not repeat it. A profile is re-armed only by
  * a new daily reset period (the reset time saved with the alert has passed), or
  * a fresh reading back at >= 15 % left (the next drop below 15 % alerts again).
Idle / closed profiles, the toggle OFF, and stale / failed / partial readings never sound (and never mark anything)."""
import datetime
import json
import os
import re
import struct
import time
import wave

from . import config
from .usage import valid_reading

PATH = os.path.join(config.APPDATA, "low_usage.json")
THRESHOLD = 15            # Daily left STRICTLY below this sounds the horn (14 % yes, 15 % no)
FRESH_S = 180             # a reading counts as fresh only if it arrived within this many seconds of being taken

_RESET_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})\s*([AP]M)", re.I)


def reset_ts(s):
    """Epoch seconds of a daily reset time as the bridge gives it (ISO from Hark's API, or the
    'Thu 2026-12-10 3:12 PM PKT' form); None when it cannot be read."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except ValueError:
        pass
    m = _RESET_RE.search(s)
    if not m:
        return None
    y, mo, d, hh, mm, ap = m.groups()
    h = int(hh) % 12 + (12 if ap.upper() == "PM" else 0)
    tz = None
    z = re.search(r"UTC([+-])(\d{2}):?(\d{2})", s)
    if z:
        off = (int(z.group(2)) * 60 + int(z.group(3))) * (1 if z.group(1) == "+" else -1)
        tz = datetime.timezone(datetime.timedelta(minutes=off))
    dt = datetime.datetime(int(y), int(mo), int(d), h, int(mm), tzinfo=tz)
    return dt.timestamp()          # naive -> this PC's local time


def daily_left(reading):
    return 100 - int(reading["daily_used"])


def alert_text(name, left):
    """Popup line, e.g. 'ref 2 \u00b7 Daily 14% left'."""
    return f"{name} \u00b7 Daily {int(left)}% left"


class LowUsageAlerts:
    """Per profile ID: {"alerted": bool, "left": int, "at": epoch, "reset": str, "reset_ts": epoch|None}."""

    def __init__(self, path=None):
        self.path = path or PATH
        self.data = {}
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.data = d.get("profiles", {}) if isinstance(d, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "profiles": self.data}, f, indent=1)
        os.replace(tmp, self.path)

    def get(self, tag):
        return self.data.get(tag) or {}

    def alerted(self, tag):
        return bool(self.get(tag).get("alerted"))

    def forget(self, tag):
        if self.data.pop(tag, None) is not None:
            self.save()

    def _rearm(self, tag, why):
        r = dict(self.get(tag))
        r.update(alerted=False, rearmed=time.time(), rearm_why=why)
        self.data[tag] = r
        self.save()
        config.log(f"low usage {tag}: re-armed ({why})")

    def evaluate(self, tag, reading, running, enabled, fresh, now=None):
        """Decide for ONE reading. Returns (alert, why): alert is True only when the horn + popup must happen now
        (the state is then saved as alerted). `why` says what was decided (for the log / tests)."""
        now = now or time.time()
        if not tag:
            return False, "no profile id"
        if not fresh:
            return False, "stale reading"
        if not valid_reading(reading):
            return False, "failed / partial reading"
        left = daily_left(reading)
        st = self.get(tag)
        if st.get("alerted"):
            # a new daily period: the reset time saved with the alert has passed
            rts = st.get("reset_ts")
            if rts is None:
                old, new = st.get("reset") or "", reading.get("daily_reset") or ""
                new_period = bool(old and new and old != new)
            else:
                new_period = now >= rts
            if new_period:
                self._rearm(tag, "daily reset")
                st = self.get(tag)
            elif left >= THRESHOLD:
                self._rearm(tag, f"back to {left}% left")
                return False, f"re-armed at {left}% left"
        if left >= THRESHOLD:
            return False, f"{left}% left (not below {THRESHOLD}%)"
        if st.get("alerted"):
            return False, "already alerted"
        if not enabled:
            return False, "Low Usage Sound OFF"
        if not running:
            return False, "profile not Running"
        r = dict(st)
        rs = reading.get("daily_reset") or ""
        r.update(alerted=True, left=left, at=now, reset=rs, reset_ts=reset_ts(rs))
        self.data[tag] = r
        self.save()
        return True, f"alert at {left}% left"


# ---------- the horn ----------
HORN_PATH = os.path.join(config.LOCALDATA, "low_usage_horn.wav")
PLAYED = []               # test hook: (time, why) of every horn played (or muted) in this process


def make_horn(path=None):
    """A short (~0.6 s) two-tone car-horn style WAV, written once next to the Manager's local data."""
    path = path or HORN_PATH
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rate, dur = 22050, 0.6
    n = int(rate * dur)
    frames = bytearray()
    for i in range(n):
        t = i / rate
        env = min(1.0, t / 0.02, (dur - t) / 0.06)            # quick attack, short fade out
        x = 0.0
        for f, a in ((392.0, 1.0), (494.0, 0.8)):              # G4 + B4: a horn chord
            ph = (t * f) % 1.0
            x += a * (2 * ph - 1)                              # sawtooth: brassy
        x = max(-1.0, min(1.0, x * 0.35 * env))
        frames += struct.pack("<h", int(x * 32000))
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    os.replace(tmp, path)
    return path


def play_horn(why=""):
    """Play the horn once, asynchronously. Logged as 'low usage horn played (<why>)' and recorded in PLAYED.
    HBM_MUTE_SOUND=1 (tests) records + logs it without any audio. Returns True when it was played (or muted)."""
    muted = os.environ.get("HBM_MUTE_SOUND") == "1"
    ok = True
    if not muted:
        try:
            import winsound
            winsound.PlaySound(make_horn(), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception as e:
            ok = False
            config.log(f"low usage horn failed ({why}): {e}")
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                ok = True
            except Exception:
                pass
    if ok:
        PLAYED.append((time.time(), why))
        config.log(f"low usage horn played ({why}){' [muted]' if muted else ''}")
    return ok
