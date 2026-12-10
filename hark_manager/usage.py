"""Live Usage Monitor: each profile's Hark usage (daily + monthly), read by its own bridge.

The bridge reads the same numbers Hark's Settings > Usage and plan screen (https://hark.com/settings/billing) shows,
from Hark's /api/billing/summary (meters.harkTokens), without opening or switching any tab. Hark's screen shows
'<used>% of daily limit used' with used = floor(dailyUsed / dailyLimit * 100); here Left = 100 - used.

Readings are saved per managed profile ID (tag) in %APPDATA%\\HarkBrowserManager\\usage.json, so a profile shows its
last reading (with its Last checked time) when the browser is closed, after a Manager restart, or when a check fails.
Only the numbers and reset times are stored: no page text, no account data."""
import datetime
import json
import math
import os
import re
import time

from . import config

PATH = os.path.join(config.APPDATA, "usage.json")
INTERVAL = 60            # s between background checks while the monitor is ON

_RESET_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})\s*([AP]M)", re.I)


def used_pct(used, limit):
    """Hark's own rounding: floor(used / limit * 100), 0..100. None when unknown."""
    try:
        used, limit = float(used), float(limit)
    except (TypeError, ValueError):
        return None
    if limit <= 0:
        return None
    return max(0, min(100, int(math.floor(used / limit * 100 + 1e-9))))


def reset_text(s, now=None):
    """'Thu 2026-12-10 3:12 PM PKT (UTC+05:00)' -> 'Today at 3:12 PM' / 'Tomorrow at 3:12 PM' / 'Dec 23, 2026 at
    11:02 AM' (the wording of Hark's screen). The time stays as Hark gives it (the account's own time zone)."""
    m = _RESET_RE.search(s or "")
    if m:
        y, mo, d, hh, mm, ap = m.groups()
        day = datetime.date(int(y), int(mo), int(d))
    else:
        # ISO time from Hark's usage API ('2026-12-10T01:44:14Z'): show it in this PC's local time,
        # the same way hark.com/settings/billing shows it in the browser.
        try:
            dt = datetime.datetime.fromisoformat((s or "").strip().replace("Z", "+00:00"))
        except ValueError:
            return (s or "").strip()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        dt = dt.astimezone()
        day, hh, mm, ap = dt.date(), dt.strftime("%I"), dt.strftime("%M"), dt.strftime("%p")
    today = (now or datetime.date.today())
    t = f"{int(hh)}:{mm} {ap.upper()}"
    if day == today:
        return f"Today at {t}"
    if day == today + datetime.timedelta(days=1):
        return f"Tomorrow at {t}"
    return f"{day.strftime('%b')} {day.day}, {day.year} at {t}"


def reading_from(u):
    """Bridge usage dict -> saved reading, or None when the numbers are missing."""
    if not isinstance(u, dict):
        return None
    if u.get("unlimited"):
        return {"daily_used": 0, "monthly_used": 0, "daily_reset": u.get("dailyResetsAt") or "",
                "monthly_reset": u.get("poolResetsAt") or "", "plan": u.get("plan") or "", "unlimited": True}
    d = used_pct(u.get("dailyUsed"), u.get("dailyLimit"))
    mo = used_pct(u.get("poolUsed"), u.get("poolLimit"))
    if d is None or mo is None:
        return None
    return {"daily_used": d, "monthly_used": mo, "daily_reset": u.get("dailyResetsAt") or "",
            "monthly_reset": u.get("poolResetsAt") or "", "plan": u.get("plan") or ""}


def valid_reading(r):
    """A complete reading: both used % present as numbers 0..100. A failed / partial check is never saved over a good one."""
    if not isinstance(r, dict):
        return False
    for k in ("daily_used", "monthly_used"):
        v = r.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
            return False
    return True


def usage_colors(d, m):
    """(background, text colour) of a usage pill: the same rule for the Open card badge, the Multi-View badge and the
    Closed tab 'Usage left' pill. grey = no reading, amber = daily or monthly left <= 15 %, green otherwise."""
    if d is None or m is None:
        return "#F0F2F4", "#2B3036"
    if min(d, m) <= LOW_LEFT:
        return "#FFF1E0", "#8A4B00"
    return "#F4FCE8", "#1F2A12"


LOW_LEFT = 15            # % left at or below which a usage pill turns amber


def ago_text(ts, now=None):
    if not ts:
        return "never"
    s = max(0, int((now or time.time()) - ts))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


class UsageStore:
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

    def put(self, tag, reading, at=None):
        """Save a fresh, COMPLETE reading under the stable profile ID (replaces the last one, atomic file replace).
        The 'left' values the Open card shows are stored too (daily_left / monthly_left / checked_at), so the Closed
        tab reads them with no bridge and no Refresh. A partial / invalid reading is ignored (returns False)."""
        if not tag or not valid_reading(reading):
            return False
        r = dict(reading)
        r["checked"] = r["checked_at"] = at or time.time()
        r["daily_left"] = 100 - int(r["daily_used"])
        r["monthly_left"] = 100 - int(r["monthly_used"])
        self.data[tag] = r
        self.save()
        return True                     # the numbers or at least 'Last checked' changed

    def fail(self, tag, why, at=None):
        """A check that got no numbers: keep the last reading (shown with its Last checked), note the failure."""
        r = dict(self.data.get(tag) or {})
        r["failed"] = at or time.time()
        r["fail_why"] = why
        self.data[tag] = r
        self.save()

    # ---- text for the UI ----
    def has(self, tag):
        r = self.get(tag)
        return r.get("daily_used") is not None and r.get("monthly_used") is not None

    def left(self, tag):
        r = self.get(tag)
        if not self.has(tag):
            return None, None
        return 100 - int(r["daily_used"]), 100 - int(r["monthly_used"])

    def card_text(self, tag):
        d, m = self.left(tag)
        return "Usage \u2014" if d is None else f"Daily {d}% \u2022 Monthly {m}% left"

    def closed_text(self, tag):
        """Closed tab 'Usage left' pill: 'Daily 71% \u00b7 Monthly 68%'; '\u2014' without a saved reading."""
        d, m = self.left(tag)
        return "\u2014" if d is None else f"Daily {d}% \u00b7 Monthly {m}%"

    def checked_text(self, tag):
        """'Checked 11:52 PM \u00b7 10 Dec' (Windows local time, the Last Used format); '' without a reading."""
        if not self.has(tag):
            return ""
        from .project_notes import last_used_text
        ts = self.get(tag).get("checked")
        return ("Checked " + last_used_text(ts)) if ts else ""

    def compact_text(self, tag):
        d, m = self.left(tag)
        # 'left' is part of the label: Hark's billing screen shows USED, so a bare 'D 71%' next to '29% used' looked wrong
        return "Usage \u2014" if d is None else f"D {d}% \u2022 M {m}% left"

    def details(self, tag, now=None):
        """Lines for the click popup: remaining + reset times + Last checked (+ why the last check failed)."""
        r = self.get(tag)
        d, m = self.left(tag)
        out = []
        if d is None:
            out.append(("Usage \u2014", "Abhi tak koi reading nahi"))
        else:
            out.append((f"Daily {d}% left ({100 - d}% used)", "Resets " + (reset_text(r.get("daily_reset")) or "\u2014")))
            out.append((f"Monthly {m}% left ({100 - m}% used)", "Resets " + (reset_text(r.get("monthly_reset")) or "\u2014")))
        out.append(("Last checked", ago_text(r.get("checked"), now) +
                    (f"  ({time.strftime('%Y-%m-%d %H:%M', time.localtime(r['checked']))})" if r.get("checked") else "")))
        if r.get("failed") and r.get("failed", 0) > (r.get("checked") or 0):
            out.append(("Last check failed", r.get("fail_why") or "unknown"))
        return out
