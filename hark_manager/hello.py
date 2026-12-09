"""Referral signup: after a new profile signed in through a referral link, send 'Hi' ONCE in its Hark Chat.

The setup stays pending until the bridge confirms the 'Hi' as a new user message in that same chat (Safe Dispatch:
verify_tab -> send_prompt -> content.js hbmSend, status "sent"). Then the profile's setup is complete.

State per managed profile ID in %APPDATA%\\HarkBrowserManager\\hello_state.json, so a Retry or a Manager restart
first looks at what was already done and at the chat itself, and never sends a second 'Hi':
  pending   signed in, 'Hi' not sent yet (resumes by itself when the profile's bridge and Hark Chat are ready)
  sending   handed to the bridge (dispatch id saved before anything is typed)
  sent      confirmed in the chat (final: never sent again)
  failed    not sent / not confirmed; reason shown with Retry
Before any (re)send: a saved 'sent' ends it, and a chat of this profile whose latest user message already is 'Hi'
is taken as sent (no second message)."""
import json
import os
import re
import time

from PySide6.QtCore import QObject, QTimer, Signal

from . import config
from .config import log
from .project_notes import chat_url

PATH = os.path.join(config.APPDATA, "hello_state.json")
TEXT = "Hi"
READY_MAX = 300.0          # s to wait for a signed-in, ready Hark Chat before the try fails (Retry then)


def _canon(s):
    return re.sub(r"[\s*_`#>\[\]\\|~.!-]", "", (s or "").lower())


class HelloSender(QObject):
    changed = Signal(str)  # profile tag

    def __init__(self, ctl, path=None):
        super().__init__()
        self.ctl = ctl
        self.path = path or PATH
        self.data = {}
        self.live = {}         # tag -> {"vid", "did", "t0", "next"} of the try running in this session
        self.load()
        ctl.verify_done.connect(self.on_verify)
        ctl.dispatch_update.connect(self.on_dispatch)
        self.t = QTimer(self, interval=1500, timeout=self.tick)
        self.t.start()

    # ---------- state ----------
    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.data = d.get("profiles", {}) if isinstance(d, dict) else {}
        except (OSError, ValueError):
            self.data = {}
        # a try that was running when the Manager closed: re-checked (saved state + chat) before anything is sent
        for tag, r in self.data.items():
            if r.get("status") == "sending":
                r["status"], r["reason"] = "check", "Manager restart: pehle chat check"

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "profiles": self.data}, f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)

    def get(self, tag):
        return self.data.get(tag) or {}

    def status(self, tag):
        return self.get(tag).get("status", "")

    def _set(self, tag, status, reason="", **extra):
        r = self.data.setdefault(tag, {})
        r.update(extra)
        if (r.get("status"), r.get("reason")) != (status, reason) or extra:
            r["status"], r["reason"], r["at"] = status, reason, time.time()
            log(f"hello {tag}: {status} {reason}".rstrip())
            self.save()
            self.changed.emit(tag)

    # ---------- public ----------
    def start(self, p, referral=""):
        """A referral signup finished signing in: send 'Hi' once (or resume what was saved)."""
        r = self.get(p.tag)
        if r.get("status") == "sent":
            self.changed.emit(p.tag)
            return
        self.data.setdefault(p.tag, {})["referral"] = referral or r.get("referral", "")
        self._set(p.tag, "check" if r.get("status") in ("sending", "check", "failed") or r.get("did") else "pending",
                  "Hark Chat ready ka intezar")
        self.live[p.tag] = {"t0": time.time(), "next": 0}

    def retry(self, tag):
        """Retry button: the saved state and the chat are checked first; 'Hi' only goes out if it is not there."""
        r = self.get(tag)
        if not r or r.get("status") == "sent":
            return
        self._set(tag, "check", "Retry: pehle saved state aur chat check")
        self.live[tag] = {"t0": time.time(), "next": 0}

    def text(self, tag):
        r = self.get(tag)
        st = r.get("status", "")
        return {"pending": "Setup pending: 'Hi' bhejna baqi", "check": "Setup pending: chat check",
                "sending": "Setup pending: 'Hi' bhej raha hoon", "sent": "Setup mukammal",
                "failed": f"'Hi' nahi gaya: {r.get('reason', '')}"}.get(st, "")

    # ---------- the chat ----------
    def _chat_tab(self, p):
        """(tab id, exact url, hark state) of this profile's active signed-in Hark chat tab, or (None, '', {})."""
        st = self.ctl.state.get(p.directory) or {}
        if not self.ctl.bridge_seen(p, 75):
            return None, "", {}
        hark = st.get("hark") or {}
        for t in st.get("tabs") or []:
            if t.get("active") and chat_url(t.get("url")):
                return t.get("id"), t["url"].split("#")[0], hark.get(t.get("id")) or {}
        return None, "", {}

    def _hi_in_chat(self, p):
        """True when a Hark tab of this profile shows 'Hi' as the user's latest message (already sent)."""
        st = self.ctl.state.get(p.directory) or {}
        for h in (st.get("hark") or {}).values():
            if _canon((h.get("lastReply") or {}).get("afterUserText")) == _canon(TEXT):
                return chat_url(h.get("url")) or h.get("url", "")
        return ""

    def tick(self):
        now = time.time()
        for tag, r in list(self.data.items()):
            st = r.get("status")
            if st not in ("pending", "check"):
                continue
            lv = self.live.setdefault(tag, {"t0": now, "next": 0})
            if lv.get("vid") or now < lv.get("next", 0):
                continue
            p = self.ctl.by_tag.get(tag)
            if not p:
                continue
            if not (self.ctl.windows.get(p.directory) or p.directory in self.ctl.embedded):
                lv["t0"] = now          # browser closed: wait for it (nothing to send to)
                continue
            seen = self._hi_in_chat(p)
            if seen:
                self._set(tag, "sent", "chat mein 'Hi' pehle se maujood (dobara nahi bheja)", chat=seen, confirmed_by="chat check")
                continue
            if st == "check" and r.get("did") and now - lv["t0"] < 20:
                lv["next"] = now + 2     # give the reopened chat a moment to report its messages first
                continue
            tab_id, url, h = self._chat_tab(p)
            if tab_id is None:
                if now - lv["t0"] > 15 and not lv.get("opened") and self.ctl.bridge_seen(p, 75):
                    # signed in, but no Hark Chat tab in front (e.g. Hark landed on Home): open the Chat
                    lv["opened"] = True
                    self.ctl.bridge.queue_command(self.ctl.bridge_key(p), {"type": "open_task", "url": "https://hark.com/chat"})
                    log(f"hello {tag}: Hark Chat opened for the 'Hi'")
                if now - lv["t0"] > READY_MAX:
                    self._set(tag, "failed", "Hark Chat ready nahi hui (signed in chat tab nahi mila)")
                lv["next"] = now + 2
                continue
            lv["vid"] = self.ctl.verify_tab(tag, url)
            lv["url"] = url
            lv["next"] = now + 3

    def on_verify(self, vid, res):
        tag = next((t for t, lv in self.live.items() if lv.get("vid") == vid), None)
        if not tag:
            return
        lv = self.live[tag]
        lv["vid"] = ""
        if self.status(tag) not in ("pending", "check"):
            return
        now = time.time()
        if not res.get("ok"):
            why = res.get("reason") or "not ready"
            if now - lv["t0"] > READY_MAX:
                return self._set(tag, "failed", why)
            lv["next"] = now + 3
            return
        p = self.ctl.by_tag.get(tag)
        if p and self._hi_in_chat(p):
            return self._set(tag, "sent", "chat mein 'Hi' pehle se maujood (dobara nahi bheja)", confirmed_by="chat check")
        r = self.get(tag)
        tries = int(r.get("tries") or 0) + 1
        rec = self.ctl.send_prompt(tag, res["tab_id"], lv["url"], TEXT, alias="setup-hi", key_extra=f"hello{tries}", allow_chat=True)
        if not rec:
            return self._set(tag, "failed", "send refused")
        # saved BEFORE anything is typed: a restart sees 'sending' and checks the chat instead of sending again
        self._set(tag, "sending", "", did=rec["id"], tries=tries, chat=lv["url"])

    def on_dispatch(self, did, rec):
        tag = next((t for t, r in self.data.items() if r.get("did") == did), None)
        if not tag or self.status(tag) != "sending":
            return
        st = rec.get("status")
        if st == "sent":
            p = self.ctl.by_tag.get(tag)
            final = ""
            if p:
                ps = self.ctl.state.get(p.directory) or {}
                final = next((t.get("url", "") for t in ps.get("tabs") or [] if t.get("id") == rec.get("tab_id")), "")
            self._set(tag, "sent", "", msg_id=rec.get("msg_id") or "", chat=chat_url(final) or self.get(tag).get("chat", ""),
                      confirmed_by="bridge (new user message in the chat)")
        elif st in ("blocked", "expired", "duplicate"):
            self._set(tag, "failed", f"{st}: {rec.get('reason') or ''}".strip(": "))
        elif st == "unconfirmed":
            # it may have gone out: never resent blindly. Retry checks the chat first.
            self._set(tag, "failed", "unconfirmed (Retry pehle chat check karega)")
