"""Low Usage Alert (Settings > Live Usage Monitor > Low Usage Voice Alert): the calm voice line "Some profiles are nearing
their usage limits." (v1.0.21; a short horn in v1.0.17 - v1.0.20) + the Low Usage Alert popup when a
RUNNING profile's FRESH bridge reading shows Daily left OR Monthly left at 15 % or below (v1.0.18; v1.0.17 was Daily
only and strictly below 15 %). The voice plays ONCE per profile and metric: the alerted state is saved per stable
profile ID (tag) in %APPDATA%\\HarkBrowserManager\\low_usage.json (Daily at the top level as in v1.0.17, Monthly under
"monthly"), so further usage checks and Manager restarts do not repeat it. A metric is re-armed only by
  * a new period of THAT metric (the daily / monthly reset time saved with its alert has passed), or
  * a fresh reading of that metric back above 15 % (the next drop to 15 % or below alerts again).
Idle / closed profiles, the toggle OFF, and stale / failed / partial readings never sound (and never mark anything).

Auto Handoff (v1.0.18, its own toggle) keeps its own state under "handoff" in the same file: once per profile ID per
low episode (Daily OR Monthly left STRICTLY below 15 %), re-armed only by the reset of the metric(s) that started the
episode or a fresh reading with both back at >= 15 %. See auto_handoff.py for the sending."""
import datetime
import json
import os
import re
import time

from . import config
from .usage import valid_reading

PATH = os.path.join(config.APPDATA, "low_usage.json")
THRESHOLD = 15            # popup + voice: Daily OR Monthly left AT OR BELOW this (15 % yes, 16 % no)
HANDOFF_BELOW = 15        # Auto Handoff: Daily OR Monthly left STRICTLY below this (14 % yes, 15 % no)
FRESH_S = 180             # a reading counts as fresh only if it arrived within this many seconds of being taken
METRICS = ("daily", "monthly")

_RESET_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})\s*([AP]M)", re.I)


def reset_ts(s):
    """Epoch seconds of a reset time as the bridge gives it (ISO from Hark's API, or the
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


def monthly_left(reading):
    return 100 - int(reading["monthly_used"])


def metric_left(reading, m):
    return daily_left(reading) if m == "daily" else monthly_left(reading)


def alert_text(name, left, monthly=None, metrics=("daily",)):
    """Popup / log line for the metric(s) that triggered: 'ref 2 \u00b7 Daily 14% left', 'ref 2 \u00b7 Monthly 9% left',
    'ref 2 \u00b7 Daily 14% \u00b7 Monthly 9% left'."""
    parts = []
    if "daily" in metrics:
        parts.append(f"Daily {int(left)}%")
    if "monthly" in metrics and monthly is not None:
        parts.append(f"Monthly {int(monthly)}%")
    return f"{name} \u00b7 " + " \u00b7 ".join(parts or [f"Daily {int(left)}%"]) + " left"


def local_time_text(s):
    """A reset time as the bridge gives it -> this PC's local time 'Fri 11 Dec, 3:00 PM'; '\u2014' when unknown."""
    ts = reset_ts(s)
    if ts is None:
        return "\u2014"
    lt = time.localtime(ts)
    return time.strftime("%a %d %b, ", lt) + time.strftime("%I:%M %p", lt).lstrip("0")


class LowUsageAlerts:
    """Per profile ID: Daily {"alerted", "left", "at", "reset", "reset_ts"} at the top level (the v1.0.17 record),
    "monthly": {same keys}, "handoff": Auto Handoff state (auto_handoff.py)."""

    def __init__(self, path=None):
        self.path = path or PATH
        self.data = {}
        self.fired = ()            # the metric(s) that triggered the last True evaluate()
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
            json.dump({"v": 2, "profiles": self.data}, f, indent=1)
        os.replace(tmp, self.path)

    def get(self, tag):
        return self.data.get(tag) or {}

    def metric(self, tag, m):
        r = self.get(tag)
        return r if m == "daily" else (r.get("monthly") or {})

    def _put_metric(self, tag, m, rec):
        r = dict(self.get(tag))
        if m == "daily":
            r.update(rec)
        else:
            r["monthly"] = dict(r.get("monthly") or {}, **rec)
        self.data[tag] = r

    def alerted(self, tag, m=None):
        if m:
            return bool(self.metric(tag, m).get("alerted"))
        return any(self.metric(tag, x).get("alerted") for x in METRICS)

    def forget(self, tag):
        if self.data.pop(tag, None) is not None:
            self.save()

    def _rearm(self, tag, m, why):
        self._put_metric(tag, m, {"alerted": False, "rearmed": time.time(), "rearm_why": why})
        self.save()
        config.log(f"low usage {tag}: {m} re-armed ({why})")

    @staticmethod
    def _new_period(st, reading, m, now):
        rts = st.get("reset_ts")
        if rts is None:
            old, new = st.get("reset") or "", reading.get(f"{m}_reset") or ""
            return bool(old and new and old != new)
        return now >= rts

    def evaluate(self, tag, reading, running, enabled, fresh, now=None):
        """Decide for ONE reading. Returns (alert, why): alert is True only when the voice + popup must happen now
        (the triggering metrics are then saved as alerted and listed in self.fired). `why` says what was decided."""
        now = now or time.time()
        self.fired = ()
        if not tag:
            return False, "no profile id"
        if not fresh:
            return False, "stale reading"
        if not valid_reading(reading):
            return False, "failed / partial reading"
        whys, fire = [], []
        for m in METRICS:
            left = metric_left(reading, m)
            st = self.metric(tag, m)
            if st.get("alerted"):
                if self._new_period(st, reading, m, now):
                    self._rearm(tag, m, f"{m} reset")
                    st = self.metric(tag, m)
                elif left > THRESHOLD:
                    self._rearm(tag, m, f"back to {left}% left")
                    whys.append(f"{m} re-armed at {left}% left")
                    continue
            if left > THRESHOLD:
                whys.append(f"{m} {left}% left (above {THRESHOLD}%)")
                continue
            if st.get("alerted"):
                whys.append(f"{m} already alerted")
                continue
            fire.append((m, left))
        if not fire:
            return False, "; ".join(whys) or "nothing low"
        if not enabled:
            return False, "Low Usage Voice Alert OFF"
        if not running:
            return False, "profile not Running"
        for m, left in fire:
            rs = reading.get(f"{m}_reset") or ""
            self._put_metric(tag, m, {"alerted": True, "left": left, "at": now, "reset": rs, "reset_ts": reset_ts(rs)})
        self.save()
        self.fired = tuple(m for m, _ in fire)
        return True, "alert at " + ", ".join(f"{m} {left}% left" for m, left in fire)

    # ---------- Auto Handoff episode state (sending: auto_handoff.py) ----------
    def handoff(self, tag):
        return self.get(tag).get("handoff") or {}

    def set_handoff(self, tag, **kw):
        r = dict(self.get(tag))
        h = dict(r.get("handoff") or {})
        h.update(kw)
        r["handoff"] = h
        self.data[tag] = r
        self.save()
        return h

    def handoff_evaluate(self, tag, reading, running, enabled, fresh, now=None):
        """Auto Handoff decision for ONE reading. Returns (start, why): start is True when a NEW low episode begins
        and the prompt must be sent now (the episode is then saved as 'pending'; the sender takes it from there).
        Daily OR Monthly left strictly below HANDOFF_BELOW. Once per episode; re-armed only by the reset time of the
        metric(s) that started it, or a fresh reading with both metrics back at >= HANDOFF_BELOW."""
        now = now or time.time()
        if not tag:
            return False, "no profile id"
        if not fresh:
            return False, "stale reading"
        if not valid_reading(reading):
            return False, "failed / partial reading"
        d, mo = daily_left(reading), monthly_left(reading)
        low = [m for m, v in (("daily", d), ("monthly", mo)) if v < HANDOFF_BELOW]
        h = self.handoff(tag)
        if h.get("episode"):
            resets = h.get("resets") or {}
            passed = [m for m, ts in resets.items() if ts is not None and now >= ts]
            if not low:
                self.set_handoff(tag, episode=False, rearmed=now, rearm_why=f"back to D {d}% / M {mo}%")
                config.log(f"auto handoff {tag}: re-armed (back to D {d}% / M {mo}% left)")
                return False, "re-armed (back to >= 15%)"
            if passed:
                self.set_handoff(tag, episode=False, rearmed=now, rearm_why=f"{'/'.join(passed)} reset")
                config.log(f"auto handoff {tag}: re-armed ({'/'.join(passed)} reset passed)")
                h = self.handoff(tag)
            else:
                return False, f"already handled this episode ({h.get('status')})"
        if not low:
            return False, f"D {d}% / M {mo}% left (not below {HANDOFF_BELOW}%)"
        if not enabled:
            return False, "Auto Handoff OFF"
        if not running:
            return False, "profile not Running"
        self.set_handoff(tag, episode=True, status="pending", reason="", started=now, metrics=low,
                         left={"daily": d, "monthly": mo},
                         resets={m: reset_ts(reading.get(f"{m}_reset") or "") for m in low},
                         did="", msg_id="", sent_at=0, tries=0)
        return True, "episode start: " + ", ".join(f"{m} {d if m == 'daily' else mo}% left" for m in low)


# ---------- the voice (v1.0.21; replaces the v1.0.17 horn) ----------
VOICE_TEXT = "Some profiles are nearing their usage limits."
# a calm English voice line, generated offline with Windows SAPI (Microsoft Zira Desktop, rate -1, volume 100,
# 22.05 kHz 16-bit mono) and bundled by build.bat's hark_manager\ui\assets --add-data
VOICE_PATH = config.resource_path("hark_manager", "ui", "assets", "low_usage_voice.wav")
PLAYED = []               # test hook: (time, why) of every voice line played (or muted) in this process


def play_voice(why=""):
    """Speak the Low Usage line ONCE, asynchronously (no loop). Logged as 'low usage voice played (<why>)' and recorded
    in PLAYED. HBM_MUTE_SOUND=1 (tests) records + logs it without any audio. Returns True when it was played (or
    muted). A missing / unplayable WAV falls back to a system beep (logged 'low usage voice failed')."""
    muted = os.environ.get("HBM_MUTE_SOUND") == "1"
    ok = True
    if not muted:
        try:
            import winsound
            if not os.path.isfile(VOICE_PATH):
                raise FileNotFoundError(VOICE_PATH)
            winsound.PlaySound(VOICE_PATH, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception as e:
            ok = False
            config.log(f"low usage voice failed ({why}): {e}")
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                ok = True
            except Exception:
                pass
    if ok:
        PLAYED.append((time.time(), why))
        config.log(f"low usage voice played ({why}){' [muted]' if muted else ''}")
    return ok
