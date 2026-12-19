"""Per-profile project notes (Get Note).

Keyed by the stable managed profile ID (tag) and, inside it, by the exact Hark chat URL the note came from:
  current        <- automatic: the chat (url, project title) this profile's ACTIVE Hark tab is on
  chats[url]     <- {title, purpose, at, rid}: the purpose line Hark itself wrote in reply to Get Note
  pinned         <- the user's pin (Closed list: pinned rows first)
Saved to %APPDATA%\\HarkBrowserManager\\project_notes.json (atomic replace), so it survives the browser closing and a
Manager restart. Only the project title, the chat URL and Hark's one-line purpose are stored: no page text, no
secrets."""
import json
import os
import re
import time

from . import config

PATH = os.path.join(config.APPDATA, "project_notes.json")
CHAT_RE = re.compile(r"^https://hark\.com/(project/[0-9a-fA-F-]{8,}|chat)(/[A-Za-z0-9_-]+)?$")
_PID = re.compile(r"^https://hark\.com/project/([0-9a-fA-F-]{8,})")
SEP = " \u00b7 "


def project_of(url):
    m = _PID.match(url or "")
    return m.group(1).lower() if m else ""


def chat_url(url):
    """The Hark chat URL a note belongs to (no query, no hash), or '' for any other page."""
    u = (url or "").split("#")[0].split("?")[0].rstrip("/")
    return u if CHAT_RE.match(u) else ""


def clean_purpose(text):
    """Hark's reply as one short line: first non-empty line, quotes / markdown / a leading label removed."""
    for line in (text or "").splitlines():
        line = line.strip().strip("*_`>#-\u2022 ").strip()
        line = re.sub(r"^(purpose|maqsad|answer|jawab)\s*[:\-]\s*", "", line, flags=re.I)
        line = line.strip("\"'\u201c\u201d\u2018\u2019 ").strip()
        if line:
            return line[:160].rstrip()
    return ""


def clean_note(text):
    """Hark's EXACT reply to the Get Note prompt as one line: its first non-empty line, with only surrounding
    whitespace, backticks and quotes stripped. Nothing is rewritten or cut ('Project \u00b7 Goal' stays as is)."""
    for line in (text or "").splitlines():
        line = line.strip().strip("`\"'\u201c\u201d\u2018\u2019").strip()
        if line:
            return line
    return ""


PROMPT_START = "is project ka maqsad kya hai"
PROMPT_STARTS = (PROMPT_START, "is chat ke current project ka maqsad")


def valid_purpose(text):
    """A saved reply the UI may show: real words, not our own prompt echoed back, not an error / status text."""
    t = " ".join((text or "").split())
    if len([w for w in t.split() if w != "\u00b7"]) < 2:
        return False
    low = t.lower()
    if low.startswith(PROMPT_STARTS) or low.startswith("get note") or low in ("chat", "\u2014", "-"):
        return False
    return True


class ProjectNotes:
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
            json.dump({"v": 1, "profiles": self.data}, f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)

    def rec(self, tag):
        return self.data.get(tag) or {}

    # ---- automatic: which chat the profile is on (bridge) ----
    def set_current(self, tag, url, title):
        """The profile's active Hark chat. Returns True when it changed."""
        url = chat_url(url)
        if not url:
            return False
        r = self.data.setdefault(tag, {})
        title = (title or "").strip()
        old = r.get("current") or {}
        fallback = not title or title.startswith("Project ")      # content.js could not read the real title
        if fallback and old.get("url") == url and old.get("title") and not old["title"].startswith("Project "):
            title = old["title"]
        if not title:
            title = (r.get("chats", {}).get(url) or {}).get("title") or ("Chat" if url.endswith("/chat") else "")
        cur = {"url": url, "title": title}
        if cur == old:
            return False
        r["current"] = cur
        r["seen"] = time.time()
        if title and url in r.get("chats", {}):
            r["chats"][url]["title"] = title
        self.save()
        return True

    # ---- Get Note result ----
    def save_purpose(self, tag, url, title, purpose, rid):
        url = chat_url(url)
        r = self.data.setdefault(tag, {})
        chats = r.setdefault("chats", {})
        old = chats.get(url) or {}
        chats[url] = {"title": title or old.get("title", ""), "purpose": purpose, "at": time.time(), "rid": rid}
        r["last"] = url               # the chat whose note the Closed list shows
        self.save()

    def set_pinned(self, tag, on):
        self.data.setdefault(tag, {})["pinned"] = bool(on)
        self.save()

    def pinned(self, tag):
        return bool(self.rec(tag).get("pinned"))

    def note(self, tag, url):
        return (self.rec(tag).get("chats") or {}).get(chat_url(url)) or {}

    # ---- text for the UI ----
    def live_parts(self, tag):
        """(project title, purpose) for the chat the profile is on now (Multi-View header)."""
        r = self.rec(tag)
        cur = r.get("current") or {}
        n = (r.get("chats") or {}).get(cur.get("url", "")) or {}
        return cur.get("title") or n.get("title", ""), n.get("purpose", "")

    def latest(self, tag):
        """The newest VALID Get Note result saved for this profile (any chat, also notes saved by older builds):
        {"purpose", "title", "url", "at"}; {} when there is none. Looked up by the profile ID alone, so it needs no
        open browser or active tab (Closed list, Multi-View header, after a restart)."""
        r = self.rec(tag)
        best = {}
        cands = [(u, c) for u, c in (r.get("chats") or {}).items() if isinstance(c, dict)]
        if isinstance(r.get("purpose"), str):                  # very old flat record {purpose, title, url, at}
            cands.append((r.get("url") or "", r))
        for u, c in cands:
            text = (c.get("purpose") or "").strip()
            if not valid_purpose(text):
                continue
            at = float(c.get("at") or 0)
            if not best or at >= best["at"]:
                best = {"purpose": text, "title": c.get("title") or "", "url": u, "at": at}
        return best

    def latest_reply(self, tag):
        """The newest valid Get Note reply saved for this profile (any chat), exactly as saved; '' when none."""
        return self.latest(tag).get("purpose", "")

    def last_parts(self, tag):
        """(project title, purpose) of the last chat a note was taken from, else the last chat seen (Closed list)."""
        r = self.rec(tag)
        chats = r.get("chats") or {}
        url = r.get("last") or (r.get("current") or {}).get("url", "")
        n = chats.get(url) or {}
        title = n.get("title") or ((r.get("current") or {}).get("title") if (r.get("current") or {}).get("url") == url else "")
        return title or "", n.get("purpose", "")

    def line(self, name, tag, live=True):
        """'ref 2 · Clipro · Downloads videos in batches and generates AI captions automatically.'"""
        title, purpose = self.live_parts(tag) if live else self.last_parts(tag)
        return SEP.join(x for x in (name, title, purpose) if x)

    # ---- Last Used: when the profile's browser was last closed (saved by profile ID) ----
    def set_closed(self, tag, ts, src="seen"):
        """src 'seen' = the Manager saw the last window go; 'snapshot' = the Manager was not running then, the time
        is the bridge's last report before it (from the previous run's bridge_state.json)."""
        r = self.data.setdefault(tag, {})
        if (r.get("closed_at") or 0) >= ts:
            return False
        r["closed_at"], r["closed_src"] = round(ts, 1), src
        self.save()
        return True

    def closed(self, tag):
        r = self.rec(tag)
        return r.get("closed_at") or 0, r.get("closed_src") or ""

    # ---- v1.0.46 last start: when + from where (pc / phone) the profile was last started (Filter: Last used) ----
    def set_started(self, tag, ts, src="pc"):
        if not tag:
            return False
        r = self.data.setdefault(tag, {})
        r["started_at"], r["started_src"] = round(ts, 1), src
        self.save()
        return True

    def started(self, tag):
        r = self.rec(tag)
        return r.get("started_at") or 0, r.get("started_src") or ""

    def updated(self, tag):
        r = self.rec(tag)
        return max([r.get("seen") or 0] + [c.get("at") or 0 for c in (r.get("chats") or {}).values()])


_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def last_used_text(ts):
    """'4:42 PM · 10 Dec' in Windows local time (fixed English month, no leading zeros); '—' when unknown."""
    if not ts:
        return "\u2014"
    t = time.localtime(ts)
    h = t.tm_hour % 12 or 12
    return f"{h}:{t.tm_min:02d} {'AM' if t.tm_hour < 12 else 'PM'} \u00b7 {t.tm_mday} {_MON[t.tm_mon - 1]}"
