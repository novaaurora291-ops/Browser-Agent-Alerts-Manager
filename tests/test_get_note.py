"""Get Note test (isolated): own APPDATA/LOCALAPPDATA, own bridge port, in-memory secrets, two temp Cent profiles.

A mock bridge extension (MockBridge) speaks the real protocol to the Manager's bridge over HTTP: tab/Hark state
reports (content.js shape incl. lastReply), verify_tab -> verify_result, send_text -> dispatch_result, and Hark's
reply appearing afterwards. Run:  python tests/test_get_note.py run1 <cent chrome.exe>   then   run2 <cent exe>
Never touches the live settings, live profiles, the live bridge port or Windows Credential Manager."""
import json, os, sys, time, urllib.request
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.environ.get("GN_OUT") or os.path.join(ROOT, "_gn_test")
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
PHASE = sys.argv[1] if len(sys.argv) > 1 else "run1"
CENT = sys.argv[2] if len(sys.argv) > 2 else ""
sys.path.insert(0, ROOT)
PORT = 47992

from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bridge_mod
bridge_mod.BRIDGE_PORT = PORT
from hark_manager import core
core.Controller.refresh_windows = lambda self: None          # windows are faked below (mock profiles)
from hark_manager import get_note
get_note.NoteRequests.REPLY_STABLE = 1.2

res = []
def check(name, ok, evidence):
    res.append({"check": name, "result": "PASS" if ok else "FAIL", "evidence": evidence})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(evidence)[:260], flush=True)

PROF = os.path.join(OUT, "profiles")
A_ID, B_ID, C_ID = "gna001", "gnb002", "gnc003"
if PHASE == "run1":
    import shutil
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(config.APPDATA, exist_ok=True)
os.makedirs(config.LOCALDATA, exist_ok=True)
if PHASE == "run1":
    s = dict(config.DEFAULTS)
    s.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, keep_docked=False, show_previews=False,
             managed_profiles=[{"id": A_ID, "name": "ref 2", "exe": CENT, "data_dir": os.path.join(PROF, "A"), "created": time.time(), "tagged": True},
                               {"id": B_ID, "name": "profile test", "exe": CENT, "data_dir": os.path.join(PROF, "B"), "created": time.time(), "tagged": True},
                               {"id": C_ID, "name": "not selected", "exe": CENT, "data_dir": os.path.join(PROF, "C"), "created": time.time(), "tagged": True}])
    json.dump(s, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
from hark_manager.ui import style
style.apply_theme("light")
ctl = core.Controller()
pa, pb, pc = ctl.profile("hbm:" + A_ID), ctl.profile("hbm:" + B_ID), ctl.profile("hbm:" + C_ID)
PROMPT = get_note.PROMPT
P1, P2, P3 = ("https://hark.com/project/" + x for x in ("11111111-aaaa-4bbb-8ccc-000000000001",
                                                       "22222222-aaaa-4bbb-8ccc-000000000002",
                                                       "33333333-aaaa-4bbb-8ccc-000000000003"))
TITLES = {P1: "Clipro", P2: "Creator Manager Pro", P3: "Imperios Cotidianos", "https://hark.com/chat": "Chat"}


class MockBridge:
    """One Cent profile's bridge extension (sw.js + content.js), driven by the test."""
    def __init__(self, tag):
        self.tag, self.n, self.tabs, self.cmds, self.sent = tag, 0, {}, [], []
        self.reply_for = {}                       # url -> purpose text Hark will write

    def tab(self, tid, url, active, working=False):
        old = self.tabs.get(tid) or {"msgs": []}
        self.tabs[tid] = {"id": tid, "url": url, "active": active, "working": working, "msgs": old["msgs"],
                          "composer": old.get("composer", "")}
        if active:
            for k, t in self.tabs.items():
                if k != tid:
                    t["active"] = False

    def add(self, tid, role, text, quote=None):
        self.n += 1
        mid = f"{self.tag}-{role[0]}{self.n}"
        self.tabs[tid]["msgs"].append({"id": mid, "role": role, "text": text, "quote": quote})
        return mid

    def state(self, t):          # content.js __harkDetect (the fields the Manager reads)
        ms = t["msgs"]
        ui = max([i for i, m in enumerate(ms) if m["role"] == "user"], default=-1)
        lr = None
        if ui >= 0:
            after = ms[ui + 1:]
            r = after[-1] if after else None
            lr = {"afterUser": ms[ui]["id"], "afterUserText": ms[ui]["text"], "id": r["id"] if r else "", "text": r["text"] if r else ""}
        last_user = bool(ms) and ms[-1]["role"] == "user"
        return {"tabId": t["id"], "windowId": 1, "url": t["url"], "convTitle": TITLES.get(t["url"], ""), "hasList": True,
                "working": t["working"] or last_user, "workWhy": ["stop-button"] if t["working"] else [], "pending": False,
                "projects": [], "running": [], "lastReply": lr, "lastId": ms[-1]["id"] if ms else "",
                "quoted": [{"id": m["id"], "quote": m["quote"], "text": m["text"]} for m in ms if m.get("quote")]}

    def post(self, body):
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/report", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-HBM-Tag": self.tag,
                                              "X-HBM-Auth": ctl.bridge.tokens.get(self.tag, "")})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read() or b"{}")

    def base(self):
        return {"email": "", "tag": self.tag, "ver": core.EXT_VERSION, "build": config.extension_build(),
                "windows": [{"id": 1, "focused": True}], "hark": None,
                "tabs": [{"id": t["id"], "windowId": 1, "active": t["active"], "url": t["url"], "title": "Chat - Hark"} for t in self.tabs.values()],
                "vpn": {"state": "on", "country": "US", "lvl": "controlled_by_other_extensions", "mode": "pac_script"}}

    def report(self, tid=None):
        b = self.base()
        if tid is not None and tid in self.tabs:
            b["hark"] = self.state(self.tabs[tid])
        self.run(self.post(b).get("commands") or [])

    def run(self, cmds):
        for c in cmds:
            self.cmds.append(c["type"])
            if c["type"] == "verify_tab":
                out = []
                for t in self.tabs.values():
                    if t["url"] == c["url"]:
                        out.append({"id": t["id"], "windowId": 1, "active": t["active"], "url": t["url"], "status": "complete",
                                    "probe": {"url": t["url"], "composer": True, "ready": True, "empty": not t["composer"],
                                              "running": t["working"], "signin": False, "list": True}})
                b = self.base(); b["verify_result"] = {"vid": c["vid"], "url": c["url"], "tabs": out}
                self.run(self.post(b).get("commands") or [])
            elif c["type"] == "send_text":
                t = self.tabs.get(c["tab_id"])
                dr = {"dispatch_id": c["dispatch_id"], "tab_id": c["tab_id"], "url": c["url"]}
                if not t or t["url"] != c["url"] or not t["active"]:
                    dr.update(status="blocked", reason="Tab changed")
                else:
                    mid = self.add(t["id"], "user", c["text"])
                    self.sent.append((t["id"], c["text"], mid))
                    dr.update(status="sent", reason="new user message confirmed", via="button", msgId=mid)
                b = self.base(); b["dispatch_result"] = dr
                self.run(self.post(b).get("commands") or [])

    def hark_replies(self):
        """Hark answers every user message still waiting, in its own tab (streams once, then the full line)."""
        for t in self.tabs.values():
            ms = t["msgs"]
            if ms and ms[-1]["role"] == "user" and not t["working"]:
                full = self.reply_for.get(t["url"], "OK.")
                mid = self.add(t["id"], "assistant", full[: len(full) // 2])
                t["working"] = True
                self.report(t["id"])
                t["_finish"] = (mid, full)
            elif t.get("_finish"):
                mid, full = t.pop("_finish")
                for m in ms:
                    if m["id"] == mid:
                        m["text"] = full
                t["working"] = False
                self.report(t["id"])


A, B, C = MockBridge(A_ID), MockBridge(B_ID), MockBridge(C_ID)

def pump(sec, bridges=(), replies=True):
    end = time.time() + sec
    while time.time() < end:
        for m in bridges:
            for tid in list(m.tabs):
                m.report(tid)
            if replies:
                m.hark_replies()
        for _ in range(5):
            app.processEvents(); time.sleep(0.04)
        ctl.drain_bridge()

def wait_status(tag, statuses, sec, bridges, replies=True):
    end = time.time() + sec
    while time.time() < end:
        r = ctl.getnote.last_for(tag)
        if r and r["status"] in statuses:
            return r
        pump(0.4, bridges, replies)
    return ctl.getnote.last_for(tag)

if PHASE == "run1":
    check("isolated bridge on its own port", ctl.bridge_ok and ctl.bridge.server.server_address[1] == PORT, ctl.bridge.server.server_address)
    for p in (pa, pb, pc):
        ctl.windows[p.directory] = [(1, "Hark", "", False)]       # mock: all browsers open
    check("prompt is exactly the v1.0.14 text (one constant for notepad icon + Get Notes)", PROMPT ==
          "Is chat ke current project ka maqsad exactly 5 English words mein likho. Pehle project ya topic, phir uska goal. "
          "Format `Project \u00b7 Goal` rakho. Sirf ek line do. Misal `Spanish History \u00b7 Monetize YouTube Channel`. "
          "`\u00b7` ko word count mein shamil na karo.", PROMPT)
    A.reply_for = {P1: "Clipro Videos \u00b7 Batch AI Captions",
                   P3: "`Imperios Cotidianos \u00b7 Daily Studio Routine`"}
    B.reply_for = {P2: "Creator Manager \u00b7 Sync Channel Assets",
                   "https://hark.com/chat": "\"General Hark Chat \u00b7 Everyday Quick Tasks\""}
    C.tab(31, "https://hark.com/chat", True)
    # A: active project P1, background project P3 (mixed tabs). B: project P2 with an OLD answered question.
    A.tab(11, P1, True); A.tab(12, P3, False)
    B.tab(21, P2, True); B.add(21, "user", PROMPT); B.add(21, "assistant", "OLD reply that must never be saved.")
    pump(1.0, (A, B, C), replies=False)
    check("bridge gives project name for active chat", ctl.notes.live_parts(A_ID)[0] == "Clipro" and ctl.notes.live_parts(B_ID)[0] == "Creator Manager Pro",
          [ctl.notes.live_parts(A_ID), ctl.notes.live_parts(B_ID)])

    # ---- single Get Note + duplicate click ----
    r1, e1 = ctl.getnote.request(pa)
    r2, e2 = ctl.getnote.request(pa)
    check("duplicate click refused (same open request)", e2 == "duplicate" and r2["id"] == r1["id"], [e1, e2])
    r = wait_status(A_ID, ("saved", "failed"), 25, (A, B))
    sends_a = [s for s in A.sent if s[1] == PROMPT]
    check("single Get Note: exact prompt sent once, to the ACTIVE tab only", len(sends_a) == 1 and sends_a[0][0] == 11, A.sent)
    check("single Get Note saved Hark's fresh full reply", r and r["status"] == "saved" and ctl.notes.note(A_ID, P1).get("purpose") == A.reply_for[P1],
          [r and r["status"], r and r["reason"], ctl.notes.note(A_ID, P1)])
    check("streaming reply: half text never saved", ctl.notes.note(A_ID, P1).get("purpose") != A.reply_for[P1][: len(A.reply_for[P1]) // 2], ctl.notes.note(A_ID, P1).get("purpose"))
    check("saved reply is Hark's exact 'Project \u00b7 Goal' line (not cut, \u00b7 kept)", ctl.notes.latest_reply(A_ID) == "Clipro Videos \u00b7 Batch AI Captions",
          ctl.notes.latest_reply(A_ID))
    check("background tab (P3) got nothing", not any(s[0] == 12 for s in A.sent) and not ctl.notes.note(A_ID, P3), A.sent)

    # ---- busy agent: B is working -> sent AT ONCE (no interrupt), reply = Hark's answer to OUR prompt ----
    B.tabs[21]["working"] = True
    pre_task = B.add(21, "assistant", "Task step 1 output")          # the running task's streaming message
    rb, eb = ctl.getnote.request(pb)
    r = wait_status(B_ID, ("reading", "saved", "failed"), 10, (A, B), replies=False)
    sent_b = [x for x in B.sent if x[1] == PROMPT]
    check("busy agent: Get Note sent at once (not held until idle), exactly once", r["status"] == "reading" and len(sent_b) == 1,
          [r["status"], r["reason"], len(sent_b)])
    check("busy agent: status 'Note pending: Hark busy, reply ka intezar…'", ctl.getnote.status_text(B_ID).startswith("Note pending: Hark busy"),
          ctl.getnote.status_text(B_ID))
    # Hark goes on with the task first: its (multi-line) output lands after our queued prompt -> never the note
    B.add(21, "assistant", "Task finished: uploaded 12 files\nRenamed the folder\nUpdated the sheet with all rows")
    B.tabs[21]["working"] = False
    pump(4, (A, B), replies=False)
    check("busy agent: running task's output after our prompt is NOT saved as the note",
          ctl.getnote.last_for(B_ID)["status"] == "reading" and not ctl.notes.note(B_ID, P2).get("purpose"), ctl.notes.note(B_ID, P2))
    B.add(21, "assistant", B.reply_for[P2])                          # then Hark answers our prompt
    r = wait_status(B_ID, ("saved", "failed"), 30, (A, B), replies=False)
    check("busy agent: Hark's reply to OUR prompt saved, nothing re-sent", r["status"] == "saved" and len([x for x in B.sent if x[1] == PROMPT]) == 1
          and ctl.notes.note(B_ID, P2).get("purpose") == B.reply_for[P2], [r["status"], r["reason"], ctl.notes.note(B_ID, P2)])
    check("fresh reply matching: old reply ignored, new reply saved", ctl.notes.note(B_ID, P2).get("purpose") == B.reply_for[P2], ctl.notes.note(B_ID, P2))

    # ---- chat changed while queued: nothing sent ----
    A.tabs[11]["composer"] = "user is typing"     # a half-typed draft is never overwritten: Get Note waits
    ra, _ = ctl.getnote.request(pa)
    wait_status(A_ID, ("waiting",), 10, (A, B), replies=False)
    A.tab(12, P3, True)                    # user switches A to another project before the agent is free
    r = wait_status(A_ID, ("failed", "saved"), 15, (A, B), replies=False)
    check("chat switched while queued: blocked, nothing sent", r["status"] == "failed" and ("chat" in r["reason"] or "not active" in r["reason"]) and len([s for s in A.sent if s[1] == PROMPT]) == 1,
          [r["status"], r["reason"], len(A.sent)])
    A.tabs[11]["composer"] = ""

    # ---- bulk: A (now on P3) + B (switched to main chat) ----
    B.tab(22, "https://hark.com/chat", True, working=True)     # B is BUSY: bulk still sends to it at once
    B.add(22, "assistant", "running task text")
    pump(1.0, (A, B, C), replies=False)
    out = ctl.getnote.request_many([pa, pb])
    pump(3, (A, B, C), replies=False)
    check("bulk: busy profile B got its prompt at once too", any(x[0] == 22 and x[1] == PROMPT for x in B.sent)
          and ctl.getnote.last_for(B_ID)["status"] == "reading", [ctl.getnote.last_for(B_ID)["status"], ctl.getnote.last_for(B_ID)["reason"]])
    B.tabs[22]["working"] = False
    end = time.time() + 40
    while time.time() < end and not all(ctl.getnote.last_for(t)["status"] in ("saved", "failed") for t in (A_ID, B_ID)):
        pump(0.4, (A, B, C))
    ra, rb = ctl.getnote.last_for(A_ID), ctl.getnote.last_for(B_ID)
    check("bulk Get Notes: both selected profiles saved their own chat's reply",
          ra["status"] == rb["status"] == "saved" and ctl.notes.note(A_ID, P3).get("purpose")
          and ctl.notes.note(B_ID, "https://hark.com/chat").get("purpose"),
          [ra["status"], ra["reason"], rb["status"], rb["reason"]])
    check("mixed chat: main Hark chat note titled 'Chat', project notes kept per chat",
          ctl.notes.live_parts(B_ID) == ("Chat", "General Hark Chat \u00b7 Everyday Quick Tasks") and ctl.notes.note(B_ID, P2).get("purpose") == B.reply_for[P2],
          [ctl.notes.live_parts(B_ID), ctl.notes.note(B_ID, P2).get("purpose")])
    check("bulk only sent to selected profiles, once each; unselected profile got nothing",
          len([s for s in A.sent if s[1] == PROMPT]) == 2 and len([s for s in B.sent if s[1] == PROMPT]) == 2 and not C.sent,
          [len(A.sent), len(B.sent), len(C.sent)])
    check("reply cleaning: only surrounding backticks / quotes stripped, \u00b7 kept, nothing cut",
          ctl.notes.note(A_ID, P3).get("purpose") == "Imperios Cotidianos \u00b7 Daily Studio Routine"
          and ctl.notes.note(B_ID, "https://hark.com/chat").get("purpose") == "General Hark Chat \u00b7 Everyday Quick Tasks",
          [ctl.notes.note(A_ID, P3).get("purpose"), ctl.notes.note(B_ID, "https://hark.com/chat").get("purpose")])

    # ---- busy agent, Hark answers OUR queued prompt in a reply that QUOTES it, while its task is still running ----
    C.tabs[31]["working"] = True
    C.add(31, "assistant", "Task step output")
    rc, _ = ctl.getnote.request(pc)
    wait_status(C_ID, ("reading",), 10, (A, B, C), replies=False)
    C.add(31, "assistant", "The History of the Printing Press\n1. Before Gutenberg\n2. Movable type")   # task output after it
    C.add(31, "assistant", "Printing Press \u00b7 Write Detailed Essay", quote=PROMPT)                # our answer, quoted
    C.add(31, "assistant", "more task text")                                                           # task goes on
    r = wait_status(C_ID, ("saved", "failed"), 20, (A, B, C), replies=False)
    check("busy agent: quoted answer to OUR prompt saved while the task still runs (task output never saved)",
          r["status"] == "saved" and ctl.notes.latest_reply(C_ID) == "Printing Press \u00b7 Write Detailed Essay"
          and len([x for x in C.sent if x[1] == PROMPT]) == 1, [r["status"], r["reason"], ctl.notes.latest_reply(C_ID)])
    # a second Get Note in the same busy chat: the OLDER quoted answer (same prompt) is never taken for the new one
    rc2, _ = ctl.getnote.request(pc)
    wait_status(C_ID, ("reading",), 10, (A, B, C), replies=False)
    pump(4, (A, B, C), replies=False)
    still = ctl.getnote.last_for(C_ID)["status"]
    C.add(31, "assistant", "Printing Press \u00b7 Second Fresh Answer", quote=PROMPT)
    r = wait_status(C_ID, ("saved", "failed"), 20, (A, B, C), replies=False)
    check("busy agent: an older quoted answer to the same prompt is ignored; the new one is saved",
          still == "reading" and r["status"] == "saved" and ctl.notes.latest_reply(C_ID) == "Printing Press \u00b7 Second Fresh Answer",
          [still, r["status"], ctl.notes.latest_reply(C_ID)])
    C.tabs[31]["working"] = False

    # ---- Team Dispatch regression: same prompt without request id is still sent only once ----
    k1 = ctl.send_prompt(A_ID, 11, P1, "team prompt x", "w1")
    k2 = ctl.send_prompt(A_ID, 11, P1, "team prompt x", "w1")
    check("Team Dispatch dedup unchanged (same prompt refused 2nd time)", k1 is not None and k2 is None, [bool(k1), bool(k2)])
    check("Team Dispatch still refuses non-project URL", ctl.send_prompt(A_ID, 22, "https://hark.com/chat", "t", "w1") is None, "chat url refused without allow_chat")

    # ---- screenshot: Live Multi-View (header line + Get Note, top bar Get Notes…) ----
    ctl.notes.set_pinned(B_ID, True)
    from hark_manager.ui import multiview
    class _Dock:                                   # no real window docking in this test
        released = set()
        def window_of(self, *a): return None
        def has(self, *a): return False
        def forget(self, *a): pass
        def __getattr__(self, k): return lambda *a, **kw: None
    mv = multiview.MultiView(ctl, dock=_Dock())
    mv.resize(1500, 300)
    mv.build([pa.directory, pb.directory])
    for p in mv.panes:
        p.refresh()
    pump(0.5, ())
    mv.grab().save(os.path.join(OUT, "multiview.png"))
    from PySide6.QtWidgets import QFrame
    mv.findChild(QFrame, "mvBar").grab().save(os.path.join(OUT, "mv_bar.png"))
    for i, p in enumerate(mv.panes):                # one tile header at a real tile width (3 columns on 1700 px)
        p.setParent(None); p.resize(565, 46); p.head.resize(565, 46); p.refresh()
        p.head.grab().save(os.path.join(OUT, f"mv_pane{i}.png"))
    hdr = {p.dir: p.proj.text() for p in mv.panes}
    check("Multi-View header shows Hark's exact 'Project \u00b7 Goal' reply",
          hdr.get(pa.directory) == "|  Imperios Cotidianos \u00b7 Daily Studio Routine", hdr)
    dlg = multiview.GetNotesDialog(mv)
    dlg.boxes[0].setChecked(True)
    check("Get Notes… checklist lists open profiles, returns only ticked", [b.text().split("  ")[0] for b in dlg.boxes] == ["ref 2", "profile test"] and dlg.selected() == [pa.directory],
          [b.text() for b in dlg.boxes])
    dlg.resize(480, 220)
    dlg.grab().save(os.path.join(OUT, "get_notes_dialog.png"))

    # ---- browser close: bridge reports no tabs, then silence ----
    A.tabs.clear(); A.report()
    pump(0.5, ())
    check("browser close keeps the note", ctl.notes.last_parts(A_ID) == ("Imperios Cotidianos", "Imperios Cotidianos \u00b7 Daily Studio Routine"), ctl.notes.last_parts(A_ID))
    on_disk = json.load(open(os.path.join(config.APPDATA, "project_notes.json"), encoding="utf-8"))
    check("saved locally per profile ID + chat URL", sorted(x for x in on_disk["profiles"] if on_disk["profiles"][x].get("chats")) == [A_ID, B_ID, C_ID] and P1 in on_disk["profiles"][A_ID]["chats"], {k: list(v.get("chats", {})) for k, v in on_disk["profiles"].items()})
else:
    check("Manager restart: notes restored", ctl.notes.last_parts(A_ID)[0] == "Imperios Cotidianos" and ctl.notes.last_parts(B_ID)[0] == "Chat",
          [ctl.notes.last_parts(A_ID), ctl.notes.last_parts(B_ID)])
    check("Manager restart: pin restored", ctl.notes.pinned(B_ID) and not ctl.notes.pinned(A_ID), [ctl.notes.pinned(A_ID), ctl.notes.pinned(B_ID)])
    from hark_manager.ui.pages import ProfilesPage, ClosedRow
    page = ProfilesPage(ctl)
    page.resize(1250, 430)
    page.set_tab("closed"); page.rebuild(); pump(0.3, ())
    order = [ctl.profile(d).tag for d in page.items]
    check("Closed list: pinned profile first", order[0] == B_ID and A_ID in order, order)
    rows = {r.p.tag: r.proj.text() for r in page.items.values() if isinstance(r, ClosedRow)}
    check("Closed \u2192 Last Project shows the same exact 'Project \u00b7 Goal' note", rows.get(A_ID) == "Imperios Cotidianos \u00b7 Daily Studio Routine", rows)
    page.grab().save(os.path.join(OUT, "closed_list.png"))
    import hark_manager.chrome as ch
    launched, real = [], ch.launch_managed
    def spy(p, exe, url=None, new_window=False, ext_dir=None, extra=None, minimized=False):
        launched.append({"tag": p.tag, "data_dir": p.data_dir})
        if CENT and os.environ.get("REAL_LAUNCH") == "1":
            return real(p, exe, url, new_window, ext_dir, extra, minimized)
    ch.launch_managed = spy
    row = page.items[pa.directory]
    row.launch(); pump(0.3, ())
    check("Closed row Launch opens that profile only (existing button + behaviour)", launched == [{"tag": A_ID, "data_dir": pa.data_dir}] and not row.action.isEnabled() and row.action.accessibleName().startswith("Opening"), launched)

ctl.getnote.t.stop()
ctl.bridge.stop(); ctl.bridge.server.server_close()
json.dump(res, open(os.path.join(OUT, f"results_{PHASE}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print("DONE", PHASE, sum(r["result"] == "PASS" for r in res), "/", len(res), flush=True)
os._exit(0 if all(r["result"] == "PASS" for r in res) else 1)
