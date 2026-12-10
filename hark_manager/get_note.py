"""Get Note: ask Hark, in a profile's active Hark chat, for the project's purpose and save its fresh reply.

Reuses the bridge's Safe Dispatch path (Controller.verify_tab -> send_prompt -> content.js hbmSend):
  1. request(tag)      the chat is fixed at the click: the profile's ACTIVE Hark tab (project or chat URL).
                       One open request per profile; a second click while it runs is refused (duplicate).
  2. verify            a fresh check of that exact tab right before sending: same profile (bridge token), same URL,
                       active, signed in, composer ready and empty, agent not running.
                       Agent running / composer not empty -> stays queued and is checked again (BUSY_RETRY) up to
                       BUSY_MAX. Another chat now active / tab gone -> blocked, nothing sent.
  3. send              one send_text with its own dispatch ID (never re-sent; Unconfirmed is final).
  4. reply             only Hark's reply to OUR user message (lastReply.afterUser == the sent message id) counts,
                       read once Hark is idle and the text has stayed the same for REPLY_STABLE seconds.
  5. save              ProjectNotes.save_purpose(tag, chat url, project title, one-line purpose)."""
import time
import uuid

from PySide6.QtCore import QObject, QTimer, Signal

from .config import log
from .project_notes import project_of, chat_url, clean_purpose

PROMPT = "Is project ka maqsad kya hai? English mein 9 ya 10 words ki ek line mein jawab do."

ACTIVE = ("queued", "verifying", "waiting", "sending", "reading")


class NoteRequests(QObject):
    changed = Signal(str)          # profile tag whose request / note changed

    BUSY_RETRY = 4.0               # s between checks while the agent is busy
    BUSY_MAX = 600.0               # s a request may wait for a busy agent, then it expires (nothing sent)
    REPLY_MAX = 240.0              # s to wait for Hark's reply after the prompt was confirmed in the page
    REPLY_STABLE = 2.5             # s the reply text must stay unchanged (Hark idle) before it is saved

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.reqs = {}             # request id -> record
        self.by_vid = {}           # verify id -> request id
        self.by_did = {}           # dispatch id -> request id
        ctl.verify_done.connect(self.on_verify)
        ctl.dispatch_update.connect(self.on_dispatch)
        self.t = QTimer(self, interval=1000, timeout=self.tick)
        self.t.start()

    # ---------- public ----------
    def active_for(self, tag):
        for r in self.reqs.values():
            if r["tag"] == tag and r["status"] in ACTIVE:
                return r
        return None

    def last_for(self, tag):
        rs = [r for r in self.reqs.values() if r["tag"] == tag]
        return max(rs, key=lambda r: r["t"]) if rs else None

    def active_chat(self, p):
        """(chat url, title, exact tab url) of the profile's active Hark chat tab right now, from its live bridge
        state; ('', '', '') when there is none."""
        st = self.ctl.state.get(p.directory) or {}
        # the bridge reports at least every 30 s (heartbeat): a quiet idle profile is still connected, so its last
        # tab report counts for 75 s (bridge_live's 20 s refused Get Note on idle profiles: "Bridge live nahi")
        if not self.ctl.bridge_seen(p, 75):
            return "", "", ""
        hark = st.get("hark") or {}
        cands = [t for t in st.get("tabs") or [] if t.get("active") and chat_url(t.get("url"))]
        if not cands:
            return "", "", ""
        # several windows: the one whose Hark tab reported last
        cands.sort(key=lambda t: (hark.get(t.get("id")) or {}).get("_t", 0), reverse=True)
        t = cands[0]
        return chat_url(t["url"]), self.ctl.chat_title(p, t["url"], hark.get(t.get("id")) or {}), t["url"].split("#")[0]

    def request(self, p):
        """Queue one Get Note for this profile. Returns (record, error text)."""
        cur = self.active_for(p.tag)
        if cur:
            log(f"get note {p.tag}: duplicate click ignored (request {cur['id'][:8]} is {cur['status']})")
            return cur, "duplicate"
        url, title, send_url = self.active_chat(p)
        if not url:
            why = "Bridge live nahi" if not self.ctl.bridge_seen(p, 75) else "Active tab Hark chat nahi"
            rec = self._new(p, "", "", "failed", why)
            return rec, why
        rec = self._new(p, url, title, "queued", "")
        rec["send_url"] = send_url
        log(f"get note {rec['id'][:8]} {p.tag} queued for {url}")
        self.tick()
        return rec, ""

    def request_many(self, profiles):
        return [self.request(p) for p in profiles]

    def status_text(self, tag):
        r = self.last_for(tag)
        if not r:
            return ""
        return {"queued": "Get Note: queued", "verifying": "Get Note: chat check\u2026",
                "waiting": f"Get Note: waiting ({r['reason']})", "sending": "Get Note: sending\u2026",
                "reading": "Get Note: Hark ka jawab\u2026", "saved": "", "failed": f"Get Note: {r['reason']}",
                }.get(r["status"], "")

    # ---------- internals ----------
    def _new(self, p, url, title, status, reason):
        rid = uuid.uuid4().hex
        now = time.time()
        rec = {"id": rid, "tag": p.tag, "dir": p.directory, "url": url, "title": title, "status": status,
               "reason": reason, "t": now, "next": now, "vid": "", "did": "", "msg_id": "", "tab_id": None,
               "sent_at": 0, "cand": None, "cand_t": 0, "send_url": url}
        self.reqs[rid] = rec
        self.changed.emit(p.tag)
        return rec

    def _set(self, r, status, reason=""):
        if (r["status"], r["reason"]) != (status, reason):
            r["status"], r["reason"] = status, reason
            log(f"get note {r['id'][:8]} {r['tag']}: {status} {reason}".rstrip())
            self.changed.emit(r["tag"])

    def tick(self):
        now = time.time()
        for r in list(self.reqs.values()):
            if r["status"] in ("queued", "waiting") and now >= r["next"]:
                if now - r["t"] > self.BUSY_MAX:
                    self._set(r, "failed", "agent busy raha, kuch nahi bheja")
                    continue
                p = self.ctl.by_tag.get(r["tag"])
                if not p:
                    self._set(r, "failed", "profile nahi mila")
                    continue
                cur, _, _ = self.active_chat(p)
                if cur and cur != r["url"]:
                    self._set(r, "failed", "chat badal gayi, kuch nahi bheja")
                    continue
                r["vid"] = self.ctl.verify_tab(r["tag"], r["send_url"])
                self.by_vid[r["vid"]] = r["id"]
                self._set(r, "verifying", "")
            elif r["status"] == "reading" and now - r["sent_at"] > self.REPLY_MAX:
                self._set(r, "failed", "unconfirmed, Hark ka jawab nahi mila (dobara nahi bheja)" if r.get("unconfirmed")
                          else "Hark ka jawab nahi aaya")
            elif r["status"] == "reading" and r["cand"] and now - r["cand_t"] >= self.REPLY_STABLE:
                self._save(r)

    def on_verify(self, vid, res):
        rid = self.by_vid.pop(vid, None)
        r = self.reqs.get(rid) if rid else None
        if not r or r["status"] != "verifying":
            return
        if res.get("tag") != r["tag"] or res.get("url") != r["send_url"]:
            return self._set(r, "failed", "verify mismatch")
        if res.get("ok"):
            rec = self.ctl.send_prompt(r["tag"], res["tab_id"], r["send_url"], PROMPT, alias="get-note",
                                       key_extra=r["id"], allow_chat=True)
            if not rec:
                return self._set(r, "failed", "send refused")
            r["did"], r["tab_id"] = rec["id"], res["tab_id"]
            self.by_did[rec["id"]] = r["id"]
            return self._set(r, "sending", "")
        why = res.get("reason") or "not ready"
        if why in ("Agent running", "Composer not empty", "Composer not ready", "Bridge did not answer"):
            r["next"] = time.time() + self.BUSY_RETRY
            return self._set(r, "waiting", "agent busy" if why == "Agent running" else why)
        self._set(r, "failed", why + ", kuch nahi bheja")

    def on_dispatch(self, did, rec):
        rid = self.by_did.get(did)
        r = self.reqs.get(rid) if rid else None
        if not r or r["status"] != "sending":
            return
        st = rec.get("status")
        if st == "sent":
            r["msg_id"], r["sent_at"] = rec.get("msg_id") or "", time.time()
            self._set(r, "reading", "")
            self.check_reply(r)
        elif st in ("blocked", "expired", "duplicate"):
            self._set(r, "failed", f"{st}: {rec.get('reason') or ''}".strip(": "))
        elif st == "unconfirmed":
            # the prompt was typed and Send pressed, but the confirm step did not see it (long/virtualised chat, the
            # page moved to a new chat URL). Never send again; keep reading the same tab for Hark's reply to OUR
            # prompt (matched by its exact text) and save it if it comes, else fail after REPLY_MAX.
            r["msg_id"], r["sent_at"], r["unconfirmed"] = "", time.time(), True
            log(f"get note {r['id'][:8]} {r['tag']}: send unconfirmed, reading the reply anyway (nothing re-sent)")
            self._set(r, "reading", "")
            self.check_reply(r)

    def on_hark_state(self, p, h):
        """Every Hark tab state of a profile (Controller.handle_report)."""
        for r in self.reqs.values():
            if r["tag"] == p.tag and r["status"] == "reading" and h.get("tabId") == r["tab_id"]:
                self.check_reply(r, h)

    def check_reply(self, r, h=None):
        if h is None:
            st = self.ctl.state.get(r["dir"]) or {}
            h = (st.get("hark") or {}).get(r["tab_id"]) or {}
        cur = chat_url(h.get("url"))
        if cur != r["url"]:
            # a fresh main Chat (hark.com/chat) gets its own URL once our message is sent (hark.com/chat/<id>):
            # the same tab, so it is still OUR chat; the note is saved under the chat's real URL
            # same for a project's start page (hark.com/project/<id>) that opens a new chat (/project/<id>/<chat>)
            if not (h.get("tabId") == r["tab_id"] and cur and (
                    (r["url"] == "https://hark.com/chat" and cur.startswith("https://hark.com/chat/")) or
                    (project_of(r["url"]) and r["url"].count("/") == 4 and cur.startswith(r["url"] + "/")))):
                return
            if r.get("url_final") != cur:
                r["url_final"] = cur
                log(f"get note {r['id'][:8]} {r['tag']}: chat got its own URL {cur}")
        lr = h.get("lastReply") or {}
        mine = (r["msg_id"] and lr.get("afterUser") == r["msg_id"]) or \
               (not r["msg_id"] and " ".join((lr.get("afterUserText") or "").split()) == " ".join(PROMPT.split()))
        text = clean_purpose(lr.get("text") or "")
        if not mine or not text or h.get("working") or h.get("pending"):
            r["cand"] = None
            return
        cand = (lr.get("id") or "", text)
        if cand != r["cand"]:
            r["cand"], r["cand_t"] = cand, time.time()       # new / still growing: wait until it holds still

    def _save(self, r):
        p = self.ctl.by_tag.get(r["tag"])
        title = r["title"]
        if p:
            st = self.ctl.state.get(p.directory) or {}
            title = self.ctl.chat_title(p, r["url"], (st.get("hark") or {}).get(r["tab_id"]) or {}) or title
        url = r.get("url_final") or r["url"]
        if p and r.get("url_final"):
            st = self.ctl.state.get(p.directory) or {}
            title = self.ctl.chat_title(p, url, (st.get("hark") or {}).get(r["tab_id"]) or {}) or title
        self.ctl.notes.save_purpose(r["tag"], url, title, r["cand"][1], r["id"])
        log(f"get note {r['id'][:8]} {r['tag']}: saved for {url}: {r['cand'][1]!r}")
        r["purpose"] = r["cand"][1]
        self._set(r, "saved", "")
