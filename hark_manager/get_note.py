"""Get Note: ask Hark, in a profile's active Hark chat, for the project's purpose and save its fresh reply.

Reuses the bridge's Safe Dispatch path (Controller.verify_tab -> send_prompt -> content.js hbmSend):
  1. request(tag)      the chat is fixed at the click: the profile's ACTIVE Hark tab (project or chat URL).
                       One open request per profile; a second click while it runs is refused (duplicate).
  2. verify            a fresh check of that exact tab right before sending: same profile (bridge token), same URL,
                       active, signed in, composer ready and empty. A BUSY agent (running / working / streaming) does
                       NOT hold it back (v1.0.14): Get Note does not interrupt the work, Hark queues it or answers
                       after, so it is sent at once (send_text allow_busy). Composer not empty / not ready -> checked
                       again (BUSY_RETRY) up to BUSY_MAX. Another chat now active / tab gone -> blocked, nothing sent.
  3. send              one send_text with its own dispatch ID (never re-sent; Unconfirmed is final).
  4. reply             only Hark's reply to OUR user message (lastReply.afterUser == the sent message id, or the exact
                       prompt) counts; an assistant message that already existed when we sent (the running task's
                       output) never counts. Read once Hark is idle and the text held still for REPLY_STABLE s.
                       Sent while busy -> "Note pending: Hark busy, reply ka intezar..." and up to REPLY_MAX_BUSY.
  5. save              ProjectNotes.save_purpose(tag, chat url, project title, Hark's exact one-line reply)."""
import time
import uuid

from PySide6.QtCore import QObject, QTimer, Signal

from . import frame_guard
from .config import log
from .project_notes import project_of, chat_url, clean_note

# the ONE prompt for the notepad icon and Bulk Get Notes (both go through NoteRequests.request)
PROMPT = ("Is chat ke current project ka maqsad exactly 5 English words mein likho. Pehle project ya topic, phir uska goal. "
          "Format `Project \u00b7 Goal` rakho. Sirf ek line do. Misal `Spanish History \u00b7 Monetize YouTube Channel`. "
          "`\u00b7` ko word count mein shamil na karo.")

ACTIVE = ("queued", "verifying", "waiting", "sending", "reading")


class NoteRequests(QObject):
    changed = Signal(str)          # profile tag whose request / note changed
    PROMPT = PROMPT                # v1.0.32: Get Cover (cover.CoverRequests) reuses this flow with its own prompt
    ALIAS = "get-note"
    ACTIVE = ACTIVE

    BUSY_RETRY = 4.0               # s between checks while the agent is busy
    BUSY_MAX = 600.0               # s a request may wait for a busy agent, then it expires (nothing sent)
    REPLY_MAX = 240.0              # s to wait for Hark's reply after the prompt was confirmed in the page
    REPLY_MAX_BUSY = 600.0         # s when it was sent while Hark was busy (it answers after the running work)
    REPLY_STABLE = 2.5             # s the reply text must stay unchanged (Hark idle) before it is saved
    STUCK_MAX = 610.0              # s one step may last at most (the 10-min wait), then the request fails (spinner off)
    BRIDGE_GAP = 120               # s without a bridge report while a request runs = bridge disconnected -> failed

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.reqs = {}             # request id -> record
        self.by_vid = {}           # verify id -> request id
        self.by_did = {}           # dispatch id -> request id
        ctl.verify_done.connect(self.on_verify)
        ctl.dispatch_update.connect(self.on_dispatch)
        self.t = QTimer(self, interval=1000, timeout=frame_guard.later(self.tick, "get_note"))
        self.t.start()

    # ---------- public ----------
    def active_for(self, tag):
        for r in self.reqs.values():
            if r["tag"] == tag and r["status"] in self.ACTIVE:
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
            log(f"{self.ALIAS.replace('-', ' ')} {p.tag}: duplicate click ignored (request {cur['id'][:8]} is {cur['status']})")
            return cur, "duplicate"
        url, title, send_url = self.active_chat(p)
        if not url:
            why = "Bridge live nahi" if not self.ctl.bridge_seen(p, 75) else "Active tab Hark chat nahi"
            rec = self._new(p, "", "", "failed", why)
            return rec, why
        rec = self._new(p, url, title, "queued", "")
        rec["send_url"] = send_url
        log(f"{self.ALIAS.replace('-', ' ')} {rec['id'][:8]} {p.tag} queued for {url}")
        self.tick()
        return rec, ""

    def cancel_for(self, tag, why="profile band"):
        """End this profile's running request (spinner off). Nothing is sent after this."""
        r = self.active_for(tag)
        if r:
            self._set(r, "failed", why)
        return r

    def request_many(self, profiles):
        return [self.request(p) for p in profiles]

    def status_text(self, tag):
        r = self.last_for(tag)
        if not r:
            return ""
        return {"queued": "Get Note: queued", "verifying": "Get Note: chat check\u2026",
                "waiting": f"Get Note: waiting ({r['reason']})", "sending": "Get Note: sending\u2026",
                "reading": ("Note pending: Hark busy, reply ka intezar\u2026" if r.get("busy") else "Get Note: Hark ka jawab\u2026"),
                "saved": "", "failed": f"Get Note: {r['reason']}",
                }.get(r["status"], "")

    # ---------- internals ----------
    def _new(self, p, url, title, status, reason):
        rid = uuid.uuid4().hex
        now = time.time()
        rec = {"id": rid, "tag": p.tag, "dir": p.directory, "url": url, "title": title, "status": status,
               "reason": reason, "t": now, "next": now, "vid": "", "did": "", "msg_id": "", "tab_id": None,
               "sent_at": 0, "cand": None, "cand_t": 0, "send_url": url, "st_t": now}
        self.reqs[rid] = rec
        self.changed.emit(p.tag)
        return rec

    def _set(self, r, status, reason=""):
        if (r["status"], r["reason"]) != (status, reason):
            if r["status"] != status:
                r["st_t"] = time.time()
            r["status"], r["reason"] = status, reason
            log(f"{self.ALIAS.replace('-', ' ')} {r['id'][:8]} {r['tag']}: {status} {reason}".rstrip())
            self.changed.emit(r["tag"])

    def tick(self):
        now = time.time()
        for r in list(self.reqs.values()):
            # never stuck (v1.0.18 spinner): a closed browser, a silent bridge or a step over the 10-min wait ends it
            if r["status"] in self.ACTIVE:
                p = self.ctl.by_tag.get(r["tag"])
                if p is not None and not (self.ctl.windows.get(p.directory) or p.directory in self.ctl.embedded):
                    self._set(r, "failed", "browser band ho gaya" + (" (bheja ja chuka, jawab nahi padha)" if r.get("did") else ", kuch nahi bheja"))
                    continue
                if p is not None and now - r["t"] > 5 and not self.ctl.bridge_seen(p, self.BRIDGE_GAP):
                    self._set(r, "failed", "bridge disconnected")
                    continue
                if now - r.get("st_t", r["t"]) > self.STUCK_MAX:
                    self._set(r, "failed", "timeout (10 min), Get Note band")
                    continue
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
            elif r["status"] == "reading" and now - r["sent_at"] > (self.REPLY_MAX_BUSY if r.get("busy") else self.REPLY_MAX):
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
        busy = not res.get("ok") and res.get("reason") == "Agent running" and res.get("tab_id") is not None
        if res.get("ok") or busy:
            # a busy agent is no reason to wait: everything else about the tab was verified (Agent running is the
            # last check), so send now; the running task's messages that exist now are never taken as the reply
            r["busy"] = bool(busy) or self._busy_now(r, res["tab_id"])
            r["pre_ids"] = self._reply_ids(r, res["tab_id"])
            rec = self.ctl.send_prompt(r["tag"], res["tab_id"], r["send_url"], self.PROMPT, alias=self.ALIAS,
                                       key_extra=r["id"], allow_chat=True, allow_busy=True)
            if not rec:
                return self._set(r, "failed", "send refused")
            r["did"], r["tab_id"] = rec["id"], res["tab_id"]
            self.by_did[rec["id"]] = r["id"]
            if r["busy"]:
                log(f"{self.ALIAS.replace('-', ' ')} {r['id'][:8]} {r['tag']}: Hark busy, sending anyway (no interrupt), "
                    f"existing reply ids ignored: {sorted(r['pre_ids'])}")
            return self._set(r, "sending", "Hark busy" if r["busy"] else "")
        why = res.get("reason") or "not ready"
        if why in ("Agent running", "Composer not empty", "Composer not ready", "Bridge did not answer"):
            r["next"] = time.time() + self.BUSY_RETRY
            return self._set(r, "waiting", why)
        self._set(r, "failed", why + ", kuch nahi bheja")

    def _hstate(self, r, tab_id):
        st = self.ctl.state.get(r["dir"]) or {}
        return (st.get("hark") or {}).get(tab_id) or {}

    def _busy_now(self, r, tab_id):
        h = self._hstate(r, tab_id)
        return bool(h.get("working") or h.get("pending"))

    def _reply_ids(self, r, tab_id):
        """Assistant message ids already in the chat before our prompt (incl. a reply still streaming)."""
        h = self._hstate(r, tab_id)
        ids = {x for x in [h.get("lastId"), (h.get("lastReply") or {}).get("id")] if x}
        # earlier answers that quote the same prompt (an older Get Note in this chat) are never this request's reply
        ids |= {q.get("id") for q in h.get("quoted") or [] if q.get("id")}
        return ids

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
            log(f"{self.ALIAS.replace('-', ' ')} {r['id'][:8]} {r['tag']}: send unconfirmed, reading the reply anyway (nothing re-sent)")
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
                log(f"{self.ALIAS.replace('-', ' ')} {r['id'][:8]} {r['tag']}: chat got its own URL {cur}")
        # Hark answered OUR prompt in a reply that quotes it (it was queued while Hark was busy): that answer is ours,
        # wherever it sits in the chat and even while other work is still running
        canon = lambda x: " ".join((x or "").split())
        for q in h.get("quoted") or []:
            if canon(q.get("quote")) == canon(PROMPT) and q.get("id") and q["id"] not in (r.get("pre_ids") or ()):
                text = clean_note(q.get("text") or "")
                if text:
                    cand = (q["id"], text)
                    if cand != r["cand"]:
                        r["cand"], r["cand_t"] = cand, time.time()
                    return
        lr = h.get("lastReply") or {}
        mine = (r["msg_id"] and lr.get("afterUser") == r["msg_id"]) or \
               (not r["msg_id"] and " ".join((lr.get("afterUserText") or "").split()) == " ".join(PROMPT.split()))
        text = clean_note(lr.get("text") or "")
        raw_lines = [x for x in (lr.get("text") or "").splitlines() if x.strip()]
        if r.get("busy") and (len(raw_lines) > 2 or len(lr.get("text") or "") > 300):
            mine = False        # sent while busy: a long multi-line message is the task's output, not our one line
        if lr.get("id") and lr.get("id") in (r.get("pre_ids") or ()):
            mine = False        # the running task's own output (it existed before our prompt), never our note
        if (h.get("working") or h.get("pending")) and not r.get("busy") and r["status"] == "reading":
            r["busy"] = True
            self.changed.emit(r["tag"])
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
        log(f"{self.ALIAS.replace('-', ' ')} {r['id'][:8]} {r['tag']}: saved for {url}: {r['cand'][1]!r}")
        r["purpose"] = r["cand"][1]
        self._set(r, "saved", "")
