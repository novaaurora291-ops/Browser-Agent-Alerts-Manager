"""Auto Handoff (v1.0.18, Settings > Live Usage Monitor > Auto Handoff, default OFF, saved across restarts).

When ON and a RUNNING profile's FRESH bridge reading shows Daily OR Monthly left STRICTLY below 15 %, the Manager sends
the handoff prompt (low_usage_prompt.PROMPT, the same text Copy Prompt puts on the clipboard) ONCE into that profile's
ACTIVE Hark chat, through the same Safe Dispatch path as Get Note:
  verify_tab (bridge live, same profile, exact tab, signed in, composer ready + empty; a busy agent does not hold it
  back: Hark queues it) -> send_prompt (its own dispatch ID, one-send guard) -> confirmed by the new user message ID.
Once per profile ID per low episode (state under "handoff" in low_usage.json, separate from the voice alert's flags):
  pending   the episode started; waiting for a ready active Hark chat (up to READY_MAX), nothing typed yet
  sending   handed to the bridge; the dispatch ID is saved BEFORE anything is typed
  sent      confirmed (new user message ID, or found as the chat's latest user message): final for the episode
  check     the send was not confirmed / the Manager restarted while sending: the chat is looked at, nothing is resent
  unclear   not confirmed and not found in the chat: final, NEVER resent
  failed    nothing was typed (chat not ready, blocked, expired): final for the episode
Before any send, a chat of this profile whose LATEST user message already is the prompt counts as sent (restart /
lost state: no duplicate). The episode is re-armed only by low_usage.LowUsageAlerts.handoff_evaluate (reset passed,
or a fresh reading with Daily and Monthly back at >= 15 %)."""
import re
import time

from PySide6.QtCore import QObject, QTimer, Signal

from . import frame_guard
from .config import log
from .low_usage_prompt import PROMPT
from .project_notes import chat_url

READY_MAX = 600.0          # s to wait for a ready active Hark chat before the episode's send fails (nothing typed)
BRIDGE_GAP = 75            # s without a bridge report = bridge disconnected (wait, never send blind)
UNCLEAR_WAIT = 45          # s to look in the chat for a prompt whose send was not confirmed
RESTART_WAIT = 20          # s a restarted Manager gives the chat to report its messages before judging
ACTIVE = ("pending", "check")


def letters(s):
    """Only the letters, lower case: the rendered chat message may lose list numbers, bullets, spaces, markdown."""
    return re.sub(r"[^a-z]", "", (s or "").lower())


PROMPT_KEY = letters(PROMPT)


def is_prompt(text):
    """A (possibly truncated) chat message text that is the handoff prompt."""
    t = letters(text)
    return len(t) >= 30 and PROMPT_KEY.startswith(t)


class AutoHandoff(QObject):
    changed = Signal(str)      # profile tag

    def __init__(self, ctl, store):
        super().__init__()
        self.ctl = ctl
        self.store = store                 # low_usage.LowUsageAlerts (low_usage.json)
        self.live = {}                     # tag -> {"vid", "t0", "next", "url"} of this session
        for tag, r in list(store.data.items()):
            h = (r or {}).get("handoff") or {}
            if h.get("status") == "sending":
                # the Manager stopped while the prompt was with the bridge: look in the chat, never send it again
                store.set_handoff(tag, status="check", reason="Manager restart: pehle chat check", restarted=True)
        ctl.verify_done.connect(self.on_verify)
        ctl.dispatch_update.connect(self.on_dispatch)
        self.t = QTimer(self, interval=1500, timeout=frame_guard.later(self.tick, "auto_handoff"))
        self.t.start()

    # ---------- state ----------
    def get(self, tag):
        return self.store.handoff(tag)

    def _set(self, tag, status, reason="", **kw):
        h = self.get(tag)
        if (h.get("status"), h.get("reason")) == (status, reason) and not kw:
            return
        self.store.set_handoff(tag, status=status, reason=reason, at=time.time(), **kw)
        log(f"auto handoff {tag}: {status} {reason}".rstrip())
        self.changed.emit(tag)

    def start(self, p):
        """A new low episode was saved as 'pending' (handoff_evaluate): try to send now."""
        self.live[p.tag] = {"t0": time.time(), "next": 0}
        log(f"auto handoff {p.tag}: episode started ({self.get(p.tag).get('metrics')}), sending once")
        self.changed.emit(p.tag)
        self.tick()

    def status_text(self, tag, enabled):
        """Popup Usage tab line: 'Auto Handoff sent 6:41 PM' / 'Auto Handoff OFF' / ..."""
        h = self.get(tag)
        st = h.get("status") if h.get("episode") else ""
        if st == "sent":
            t = h.get("sent_at") or h.get("at") or time.time()
            return "Auto Handoff sent " + time.strftime("%I:%M %p", time.localtime(t)).lstrip("0")
        if not enabled:
            return "Auto Handoff OFF"
        if st in ("pending", "sending", "check"):
            return "Auto Handoff sending\u2026"
        if st == "unclear":
            return "Auto Handoff: send unclear (not resent)"
        if st == "failed":
            return "Auto Handoff not sent: " + (h.get("reason") or "")
        return "Auto Handoff ON"

    # ---------- the chat ----------
    def _is_open(self, p):
        return bool(self.ctl.windows.get(p.directory)) or p.directory in self.ctl.embedded

    def _chat_tab(self, p):
        """(tab id, exact url, hark state) of the profile's ACTIVE Hark chat tab (the one that reported last)."""
        st = self.ctl.state.get(p.directory) or {}
        hark = st.get("hark") or {}
        cands = [t for t in st.get("tabs") or [] if t.get("active") and chat_url(t.get("url"))]
        if not cands:
            return None, "", {}
        cands.sort(key=lambda t: (hark.get(t.get("id")) or {}).get("_t", 0), reverse=True)
        t = cands[0]
        return t.get("id"), t["url"].split("#")[0], hark.get(t.get("id")) or {}

    def prompt_in_chat(self, p):
        """The chat url when a Hark chat of this profile shows the prompt as its LATEST user message (already sent:
        never sent again). An older handoff further up the chat (an earlier episode) does not count."""
        st = self.ctl.state.get(p.directory) or {}
        for h in (st.get("hark") or {}).values():
            last = (h.get("lastReply") or {}).get("afterUserText")
            ut = h.get("userTexts") or []
            if (last and is_prompt(last)) or (not last and ut and is_prompt(ut[-1])):
                return chat_url(h.get("url")) or h.get("url", "")
        return ""

    def _chat_read(self, p):
        st = self.ctl.state.get(p.directory) or {}
        return any(chat_url(h.get("url")) and h.get("hasList") for h in (st.get("hark") or {}).values())

    # ---------- the loop ----------
    def tick(self):
        now = time.time()
        for tag, r in list(self.store.data.items()):
            h = (r or {}).get("handoff") or {}
            st = h.get("status")
            if not h.get("episode") or st not in ACTIVE:
                continue
            lv = self.live.setdefault(tag, {"t0": now, "next": 0})
            if lv.get("vid") or now < lv.get("next", 0):
                continue
            p = self.ctl.by_tag.get(tag)
            if not p:
                continue
            if not self._is_open(p):
                if st == "pending" and now - lv["t0"] > READY_MAX:
                    self._set(tag, "failed", "browser band, kuch nahi bheja")
                lv["next"] = now + 2
                continue
            if not self.ctl.bridge_seen(p, BRIDGE_GAP):
                if not lv.get("bridge_down"):
                    lv["bridge_down"] = now
                    log(f"auto handoff {tag}: bridge disconnected, waiting (nothing sent)")
                if st == "pending" and now - lv["t0"] > READY_MAX:
                    self._set(tag, "failed", "bridge disconnected, kuch nahi bheja")
                lv["next"] = now + 2
                continue
            lv.pop("bridge_down", None)
            seen = self.prompt_in_chat(p)
            if seen and (st == "check" or self._chat_read(p)):
                self._set(tag, "sent", "chat mein handoff prompt pehle se maujood (dobara nahi bheja)",
                          chat=seen, confirmed_by="chat check", sent_at=h.get("sent_at") or now)
                continue
            if st == "check":
                read = self._chat_read(p)
                if now - lv["t0"] > UNCLEAR_WAIT and (read or now - lv["t0"] > UNCLEAR_WAIT * 2):
                    self._set(tag, "unclear", "send confirm nahi hua aur chat mein prompt nahi mila (dobara nahi bheja)")
                lv["next"] = now + 2
                continue
            # pending: never send before this profile's chat was read (it may already hold the prompt)
            if h.get("restarted") and now - lv["t0"] < RESTART_WAIT:
                lv["next"] = now + 2
                continue
            tab_id, url, hs = self._chat_tab(p)
            if tab_id is None or not hs.get("hasList"):
                if now - lv["t0"] > READY_MAX:
                    self._set(tag, "failed", "active Hark chat ready nahi hui, kuch nahi bheja")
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
        h = self.get(tag)
        if h.get("status") != "pending" or not h.get("episode"):
            return
        now = time.time()
        busy = not res.get("ok") and res.get("reason") == "Agent running" and res.get("tab_id") is not None
        own_left = res.get("reason") == "Composer not empty" and is_prompt(res.get("draft")) and res.get("tab_id") is not None
        if not (res.get("ok") or busy or own_left):
            why = res.get("reason") or "not ready"
            if now - lv["t0"] > READY_MAX:
                return self._set(tag, "failed", why + ", kuch nahi bheja")
            lv["next"] = now + 4
            return
        p = self.ctl.by_tag.get(tag)
        if p and self.prompt_in_chat(p):
            return self._set(tag, "sent", "chat mein handoff prompt pehle se maujood (dobara nahi bheja)",
                             confirmed_by="chat check", sent_at=now)
        tries = int(h.get("tries") or 0) + 1
        rec = self.ctl.send_prompt(tag, res["tab_id"], lv["url"], PROMPT, alias="auto-handoff",
                                   key_extra=f"handoff{int(h.get('started') or 0)}", allow_chat=True, allow_busy=True)
        if not rec:
            return self._set(tag, "failed", "send refused (one-send guard)")
        # saved BEFORE anything is typed: a restart sees 'sending' -> 'check' and never sends again
        self._set(tag, "sending", "", did=rec["id"], tries=tries, chat=lv["url"], tab_id=res["tab_id"])

    def on_dispatch(self, did, rec):
        tag = next((t for t, r in self.store.data.items() if ((r or {}).get("handoff") or {}).get("did") == did), None)
        if not tag:
            return
        h = self.get(tag)
        if h.get("status") not in ("sending", "check"):
            return
        st = rec.get("status")
        if st == "sent":
            self._set(tag, "sent", "", msg_id=rec.get("msg_id") or "", sent_at=time.time(),
                      confirmed_by="bridge (new user message id)")
        elif st in ("blocked", "expired", "duplicate") and h.get("status") == "sending":
            self._set(tag, "failed", f"{st}: {rec.get('reason') or ''}".strip(": "))
        elif st == "unconfirmed" and h.get("status") == "sending":
            self._set(tag, "check", "send unclear: chat mein confirmation check")
            self.live[tag] = {"t0": time.time(), "next": 0}
