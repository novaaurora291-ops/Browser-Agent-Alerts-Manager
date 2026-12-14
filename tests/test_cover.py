"""Project Cover test (isolated, mock bridge): own APPDATA/LOCALAPPDATA, own bridge port, in-memory secrets.

A mock bridge extension speaks the real protocol to the Manager's bridge over HTTP: tab/Hark state reports
(content.js shape incl. `cover`), verify_tab -> verify_result, send_text -> dispatch_result, fetch_file ->
file_result (real PNG bytes), and Hark's Get Cover reply appearing in the chat it was asked in (server-side: it
lands there even while the tab shows another chat). Live Multi-View tiles (no browser windows) show the strip.
Run:  python tests/test_cover.py run1   then   python tests/test_cover.py run2      (env COVER_OUT, COVER_SHOTS, COVER_PORT)
v1.0.33: no Current UI (prompt, storage, Full View); profile A answers in the OLD format (with a Current UI image),
which must still give a cover with that image ignored and never downloaded.
Never touches the live settings, live profiles, the live bridge port or Windows Credential Manager."""
import json, os, sys, time, urllib.request, base64
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.environ.get("COVER_OUT") or os.path.join(ROOT, "_cover_test")
SHOTS = os.environ.get("COVER_SHOTS") or os.path.join(OUT, "shots")
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "qsettings.ini")
PHASE = sys.argv[1] if len(sys.argv) > 1 else "run1"
CENT = sys.argv[2] if len(sys.argv) > 2 else r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
sys.path.insert(0, ROOT)
PORT = int(os.environ.get("COVER_PORT") or 47994)
if PHASE == "run1":
    import shutil
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(SHOTS, exist_ok=True)

from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bridge_mod
bridge_mod.BRIDGE_PORT = PORT
from hark_manager import core
core.Controller.refresh_windows = lambda self: None
from hark_manager import cover as cover_mod
cover_mod.CoverRequests.REPLY_STABLE = 1.2

res = []
def check(name, ok, evidence):
    res.append({"check": name, "result": "PASS" if ok else "FAIL", "evidence": str(evidence)[:1500]})
    print(("PASS " if ok else "FAIL ") + f"[{PHASE}] " + name + " :: " + str(evidence)[:300], flush=True)

PROF = os.path.join(OUT, "profiles")
A_ID, B_ID = "cva001", "cvb002"
os.makedirs(config.APPDATA, exist_ok=True)
os.makedirs(config.LOCALDATA, exist_ok=True)
if PHASE == "run1":
    s = dict(config.DEFAULTS)
    s.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, keep_docked=False, show_previews=False,
             usage_monitor=False,
             managed_profiles=[{"id": A_ID, "name": "reedthea.jeffrey", "exe": CENT, "data_dir": os.path.join(PROF, "A"), "created": time.time(), "tagged": True},
                               {"id": B_ID, "name": "ellisblakem11", "exe": CENT, "data_dir": os.path.join(PROF, "B"), "created": time.time(), "tagged": True}])
    json.dump(s, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QPainter, QColor, QLinearGradient, QFont
from PySide6.QtCore import Qt, QBuffer, QByteArray, QIODevice, QRect
app = QApplication(sys.argv)
from hark_manager.ui import style
style.apply_theme("light")
ctl = core.Controller()
pa, pb = ctl.profile("hbm:" + A_ID), ctl.profile("hbm:" + B_ID)
P1, P2 = ("https://hark.com/project/" + x for x in ("11111111-aaaa-4bbb-8ccc-000000000001", "22222222-aaaa-4bbb-8ccc-000000000002"))
CHAT = "https://hark.com/chat"
TITLES = {P1: "YouTube Workflow", P2: "Hark Phone Link", CHAT: "Chat"}


def png(w, h, c1, c2, label, ui=False):
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor(c1)); g.setColorAt(1, QColor(c2))
    p.fillRect(0, 0, w, h, g)
    p.setRenderHint(QPainter.Antialiasing)
    if ui:
        p.fillRect(0, 0, w, 60, QColor("#FFFFFF")); p.fillRect(0, 60, 220, h - 60, QColor("#F2F4F7"))
        for i in range(4):
            p.fillRect(260 + i * 250, 110, 220, 110, QColor("#FFFFFF"))
            p.fillRect(260 + i * 250, 260, 220, 130, QColor(["#E9573F", "#3B7DDD", "#F6BB42", "#37BC9B"][i]))
    else:
        p.setBrush(QColor("#E62117")); p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRect(w // 2 - 90, h // 2 - 55, 180, 110), 26, 26)
        p.setBrush(QColor("#FFFFFF"))
        from PySide6.QtGui import QPolygon
        from PySide6.QtCore import QPoint
        p.drawPolygon(QPolygon([QPoint(w // 2 - 25, h // 2 - 32), QPoint(w // 2 - 25, h // 2 + 32), QPoint(w // 2 + 35, h // 2)]))
    p.setPen(QColor("#1D2733" if ui else "#FFFFFF"))
    f = QFont(); f.setPixelSize(30 if ui else 20); f.setBold(True); p.setFont(f)
    p.drawText(QRect(20, 10, w - 40, 50), Qt.AlignLeft | Qt.AlignVCenter, label)
    p.end()
    ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly); img.save(buf, "PNG")
    return bytes(ba)


FILES = {}            # src -> (bytes, mime)
def add_file(name, data):
    src = f"https://hark.com/api/files/c0ffee00-0000-4000-8000-000000000001/{len(FILES):08d}-aaaa-4bbb-8ccc-{abs(hash(name)) % 10**12:012d}"
    FILES[src] = (data, "image/png")
    return src


class MockBridge:
    """One profile's bridge (sw.js + content.js). Chats live per URL (Hark's server side); a tab shows one chat."""
    def __init__(self, tag):
        self.tag, self.n, self.tabs, self.cmds, self.sent = tag, 0, {}, [], []
        self.chats = {}               # url -> [msg]
        self.reply_for = {}           # url -> (text, [(name, w, h, src)])
        self.pending = []             # [(url, user msg id, t_ready)]
        self.fetch_fail = None        # simulated bridge error for fetch_file
        self.hold = False             # Hark keeps working (no reply yet)

    def tab(self, tid, url, active=True):
        self.tabs[tid] = {"id": tid, "url": url, "active": active}
        self.chats.setdefault(url, [])
        if active:
            for k, t in self.tabs.items():
                if k != tid:
                    t["active"] = False

    def add(self, url, role, text, images=None):
        self.n += 1
        mid = f"{self.tag}-{role[0]}{self.n}"
        self.chats.setdefault(url, []).append({"id": mid, "role": role, "text": text, "images": images or []})
        return mid

    def state(self, t):
        ms = self.chats.get(t["url"], [])
        working = bool(ms) and ms[-1]["role"] == "user"
        cover = None
        for i in range(len(ms) - 1, -1, -1):
            if ms[i]["role"] == "user" and ms[i]["text"].lower().startswith(cover_mod.PROMPT_START):
                reps = []
                for m in ms[i + 1:]:
                    if m["role"] == "user":
                        break
                    reps.append(m)
                cover = {"afterUser": ms[i]["id"], "quoted": False, "ids": [m["id"] for m in reps],
                         "lastId": reps[-1]["id"] if reps else "", "text": "\n\n".join(m["text"] for m in reps if m["text"]),
                         "images": [img for m in reps for img in m["images"]]}
                break
        st = {"tabId": t["id"], "windowId": 1, "url": t["url"], "convTitle": TITLES.get(t["url"], ""), "hasList": True,
              "working": working, "workWhy": ["user-last"] if working else [], "pending": False, "projects": [],
              "running": [], "lastId": ms[-1]["id"] if ms else "", "quoted": []}
        if cover:
            st["cover"] = cover
        return st

    def post(self, body):
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/report", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-HBM-Tag": self.tag,
                                              "X-HBM-Auth": ctl.bridge.tokens.get(self.tag, "")})
        with urllib.request.urlopen(req, timeout=10) as r:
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
                out = [{"id": t["id"], "windowId": 1, "active": t["active"], "url": t["url"], "status": "complete",
                        "probe": {"url": t["url"], "composer": True, "ready": True, "empty": True, "running": False,
                                  "signin": False, "list": True}} for t in self.tabs.values() if t["url"] == c["url"]]
                b = self.base(); b["verify_result"] = {"vid": c["vid"], "url": c["url"], "tabs": out}
                self.run(self.post(b).get("commands") or [])
            elif c["type"] == "send_text":
                t = self.tabs.get(c["tab_id"])
                dr = {"dispatch_id": c["dispatch_id"], "tab_id": c["tab_id"], "url": c["url"]}
                if not t or t["url"] != c["url"] or not t["active"]:
                    dr.update(status="blocked", reason="Tab changed")
                else:
                    mid = self.add(t["url"], "user", c["text"])
                    self.sent.append((t["url"], c["text"], mid))
                    self.pending.append((t["url"], mid, time.time() + 2.5))
                    dr.update(status="sent", reason="new user message confirmed", via="button", msgId=mid)
                b = self.base(); b["dispatch_result"] = dr
                self.run(self.post(b).get("commands") or [])
            elif c["type"] == "fetch_file":
                fr = {"id": c["id"], "url": c["url"]}
                if self.fetch_fail:
                    fr.update(ok=False, status=0, err=self.fetch_fail)
                elif c["url"] in FILES:
                    d, m = FILES[c["url"]]
                    fr.update(ok=True, status=200, mime=m, bytes=len(d), b64=base64.b64encode(d).decode(), via="sw")
                else:
                    fr.update(ok=False, status=404, err="HTTP 404")
                b = self.base(); b["file_result"] = fr
                self.run(self.post(b).get("commands") or [])

    def hark_replies(self):
        """Hark answers each Get Cover in ITS chat (server side), whether or not a tab shows that chat now."""
        if self.hold:
            return
        for item in list(self.pending):
            url, mid, t_ready = item
            if time.time() < t_ready:
                continue
            self.pending.remove(item)
            text, imgs = self.reply_for.get(url, ("OK.", []))
            self.add(url, "assistant", text)
            if imgs:
                self.add(url, "assistant", "", [{"name": n, "src": s, "w": w, "h": h} for n, w, h, s in imgs])


A, B = MockBridge(A_ID), MockBridge(B_ID)

def pump(sec, bridges=(A, B)):
    end = time.time() + sec
    while time.time() < end:
        for m in bridges:
            for tid in list(m.tabs):
                m.report(tid)
            m.hark_replies()
        for _ in range(5):
            app.processEvents(); time.sleep(0.03)
        ctl.drain_bridge()

def wait_status(tag, statuses, sec, rid=None):
    end = time.time() + sec
    while time.time() < end:
        r = ctl.cover.last_for(tag)
        if r and r["status"] in statuses and (rid is None or r["id"] == rid):
            return r
        pump(0.3)
    return ctl.cover.last_for(tag)

def grab(widget, name):
    path = os.path.join(SHOTS, name)
    app.processEvents()
    ok = widget.grab().save(path, "PNG")
    print(f"SHOT {path} saved={ok}", flush=True)
    return path

for p in (pa, pb):
    ctl.windows[p.directory] = [(1, "Hark", "", False)]

from hark_manager.ui.main_window import MainWindow
from hark_manager.ui.multiview import MultiView
from hark_manager.ui import cover_ui as cover_mod_ui
win = MainWindow(ctl)
mv = MultiView(ctl, lambda d: None, win.dock)
mv.resize(1700, 900)
mv.show()
mv.build([pa.directory, pb.directory])
pump(0.5, ())
pane = {mv.ctl.profile(x.dir).tag: x for x in mv.panes}

if PHASE == "run1":
    check("prompt is exactly the v1.0.33 text (no Current UI, keep it quick)", cover_mod.PROMPT ==
          "Isi chat ke current project ka short title do. `Cover` ke naam se ek wide image attach karo jo project ka main idea ek nazar mein samjha de. Main visual center mein rakho taake image 6:1 strip mein fit ho. Roman Urdu mein do short lines likho. Pehli mein project ka maqsad aur doosri mein abhi kya kaam chal raha hai. Jaldi karo: sirf yeh cover image, title aur do lines. Koi extra research nahi aur koi screenshot nahi.",
          cover_mod.PROMPT[-120:])
    # ---- parsing (pure) ----
    cases = [
        ("**Title:** YouTube Workflow\n\nPehli line: Videos ki production, review aur uploads ek jagah manage hote hain.\nDoosri line: Tabs chal rahe hain. Agla faisla channels jorne ka hai.",
         "YouTube Workflow", "Videos ki production, review aur uploads ek jagah manage hote hain.", "Tabs chal rahe hain. Agla faisla channels jorne ka hai.", False),
        ("Yeh raha cover:\n\n# Hark Phone Link\n\nPhone se PC ke Hark profiles control karna.\nAbhi QR pairing aur live view par kaam chal raha hai.\n\n`Current UI unavailable`",
         "Hark Phone Link", "Phone se PC ke Hark profiles control karna.", "Abhi QR pairing aur live view par kaam chal raha hai.", True),
        ("Short title: The Listening Line\n1. Maqsad: Radio show ke episodes record aur publish karna.\n2. Abhi: Episode 4 ki editing chal rahi hai.\nCover\ncover.png\nCurrent UI unavailable.",
         "The Listening Line", "Radio show ke episodes record aur publish karna.", "Episode 4 ki editing chal rahi hai.", True),
    ]
    for i, (t, ti, l1, l2, un) in enumerate(cases):
        r = cover_mod.parse_cover_text(t)
        check(f"parse reply format {i + 1}: title + two lines (old Current UI part ignored)", r == {"title": ti, "lines": [l1, l2]}, r)
    pk = cover_mod.pick_images([{"name": "Current UI.png", "src": "https://hark.com/api/files/a/1", "w": 1280, "h": 800},
                                {"name": "Cover.png", "src": "https://hark.com/api/files/a/2", "w": 1536, "h": 256},
                                {"name": "avatar", "src": "https://auth.hark.com/api/avatars/x", "w": 40, "h": 40}])
    check("pick images: Cover by label, Current UI ignored, foreign hosts ignored", pk["cover"]["src"].endswith("/2") and set(pk) == {"cover"}, pk)
    pk = cover_mod.pick_images([{"name": "image.png", "src": "https://hark.com/api/files/a/1", "w": 1280, "h": 800},
                                {"name": "image (1).png", "src": "https://hark.com/api/files/a/2", "w": 1800, "h": 300}])
    check("unnamed images: the wide (>= 2:1) one is the cover", pk["cover"]["src"].endswith("/2") and set(pk) == {"cover"}, pk)

    # ---- tabs: A on P1 (active) + P2 (background); B on main Chat ----
    A.tab(11, P1, True); A.tab(12, P2, False)
    B.tab(21, CHAT, True)
    pump(1.5)
    check("bridges live + active chats captured", ctl.notes.rec(A_ID).get("current", {}).get("url") == P1 and ctl.notes.rec(B_ID).get("current", {}).get("url") == CHAT,
          {A_ID: ctl.notes.rec(A_ID).get("current"), B_ID: ctl.notes.rec(B_ID).get("current")})
    check("empty strip before any cover: 'Get Cover' enabled, Full View disabled", pane[A_ID].cover.b_get.isEnabled() and not pane[A_ID].cover.b_full.isEnabled()
          and pane[A_ID].cover.b_get.text() == "Get Cover", pane[A_ID].cover.msg_full)
    sA1 = add_file("Cover.png", png(1536, 256, "#0E2A4D", "#1C4E86", "")); uA1 = add_file("Current UI.png", png(1280, 800, "#FFFFFF", "#EEF1F5", "YouTube Workflow  -  Dashboard", ui=True))
    A.reply_for[P1] = ("**Title:** YouTube Workflow\n\nVideos ki production, review aur uploads ek jagah manage hote hain.\nTabs chal rahe hain. Agla faisla channels jorne ya design polish ka hai.",
                       [("Cover.png", 1536, 256, sA1), ("Current UI.png", 1280, 800, uA1)])
    sB = add_file("Cover.png", png(1536, 256, "#3B1E0E", "#C0571B", ""))
    B.reply_for[CHAT] = ("The Listening Line\n\nPehli line: Radio show ke episodes record aur publish karna.\nDoosri line: Episode 4 ki editing chal rahi hai.",
                         [("Cover.png", 1536, 256, sB)])
    # ---- 1. Get Cover on two profiles ----
    pane[A_ID].cover.b_get.click()
    pane[B_ID].cover.b_get.click()
    rA, rB = ctl.cover.last_for(A_ID), ctl.cover.last_for(B_ID)
    dup, err = ctl.cover.request(pa)
    check("second click while pending is refused (duplicate), one request per profile", err == "duplicate" and dup["id"] == rA["id"], err)
    busy_seen = {}
    end = time.time() + 15
    while time.time() < end and not all(busy_seen.get(t) for t in (A_ID, B_ID)):
        pump(0.3)
        for t in (A_ID, B_ID):
            r = ctl.cover.last_for(t)
            if r["status"] == "reading" and not pane[t].cover.b_get.isEnabled() and pane[t].cover.msg_full.startswith("Generating cover"):
                busy_seen[t] = pane[t].cover.b_get.text()
                if t == A_ID:
                    grab(pane[A_ID], "mock_tile_generating.png")
    check("pending: button loading ('Generating…', disabled) + 'Generating cover…' in the tile", all(busy_seen.get(t) == "Generating\u2026" for t in (A_ID, B_ID)), busy_seen)
    rA = wait_status(A_ID, ("saved", "failed"), 30); rB = wait_status(B_ID, ("saved", "failed"), 30)
    recA, recB = ctl.cover.cover_for(A_ID, P1), ctl.cover.cover_for(B_ID, CHAT)
    check("profile A (old-format reply with a Current UI image): cover + title + 2 lines saved, no Current UI stored",
          rA["status"] == "saved" and recA.get("title") == "YouTube Workflow"
          and recA.get("lines") == ["Videos ki production, review aur uploads ek jagah manage hote hain.", "Tabs chal rahe hain. Agla faisla channels jorne ya design polish ka hai."]
          and os.path.getsize(ctl.cover.store.file(A_ID, recA["cover"])) == len(FILES[sA1][0])
          and not any(k in recA for k in ("ui", "ui_at", "ui_unavailable")) and not any("_ui" in f for f in os.listdir(os.path.dirname(ctl.cover.store.file(A_ID, recA["cover"])))),
          (rA["status"], rA["reason"], recA))
    check("profile B (new-format reply): cover + title + 2 lines saved", rB["status"] == "saved" and recB.get("title") == "The Listening Line"
          and recB.get("lines") == ["Radio show ke episodes record aur publish karna.", "Episode 4 ki editing chal rahi hai."] and not any(k in recB for k in ("ui", "ui_at", "ui_unavailable")), (rB["status"], rB["reason"], recB))
    check("exactly one Get Cover send per click (A, B)", len(A.sent) == 1 and len(B.sent) == 1 and A.sent[0][1] == cover_mod.PROMPT, (A.sent, B.sent))
    check("only the Cover image is fetched (never Current UI), by the profile's own bridge", A.cmds.count("fetch_file") == 1 and B.cmds.count("fetch_file") == 1, (A.cmds.count("fetch_file"), B.cmds.count("fetch_file")))
    idx = json.load(open(os.path.join(config.LOCALDATA, "covers", "index.json"), encoding="utf-8"))
    check("storage keyed by profile ID + chat URL (Manager local data dir)", set(idx["profiles"]) == {A_ID, B_ID} and list(idx["profiles"][A_ID]) == [P1] and list(idx["profiles"][B_ID]) == [CHAT], {k: list(v) for k, v in idx["profiles"].items()})
    mv.refresh_status(); pump(0.3, ())
    check("tile strip shows the cover + title; Full View enabled", pane[A_ID].cover.title == "YouTube Workflow" and not pane[A_ID].cover.pix.isNull()
          and pane[A_ID].cover.b_full.isEnabled() and pane[A_ID].cover.b_get.text() == "Get Cover" and not pane[A_ID].cover.msg.isVisible(),
          (pane[A_ID].cover.title, pane[A_ID].cover.pix.size().toTuple()))
    hgt = pane[A_ID].cover.height(); wid = pane[A_ID].cover.width()
    check("strip is ~6:1 of the tile width (clamped 54-150 px)", abs(hgt - max(54, min(150, round(wid / 6)))) <= 1, (wid, hgt))
    grab(mv, "mock_tiles_cover.png")
    # ---- 2. second project chat in the same profile + project switch mid-generation ----
    sA2 = add_file("Cover.png", png(1536, 256, "#0A3D2E", "#14805E", "")); uA2 = add_file("current_ui.png", png(900, 1600, "#FFFFFF", "#E8F5EE", "Phone Link", ui=True))
    A.reply_for[P2] = ("Title: Hark Phone Link\nPhone se PC ke Hark profiles control karna.\nAbhi QR pairing aur live view par kaam chal raha hai.",
                       [("cover.png", 1536, 256, sA2), ("current_ui.png", 900, 1600, uA2)])
    A.tab(12, P2, True); pump(1.0)
    check("profile A switched to its 2nd project chat: tile shows that chat (no cover yet)", pane[A_ID].cover_chat() == P2 and pane[A_ID].cover.pix.isNull(), pane[A_ID].cover_chat())
    A.hold = True
    pane[A_ID].cover.b_get.click()
    r2 = wait_status(A_ID, ("reading",), 10)
    A.tab(12, P1, True)                  # the user switches the tile's tab to project 1 while Hark works on project 2
    pump(1.0)
    A.hold = False
    pump(4.0)                            # Hark finished project 2's cover, but no tab shows that chat now
    away = ctl.cover.last_for(A_ID)
    check("switch mid-generation: request stays bound to the clicked chat (pending, 'project badla' status), tile shows the other chat",
          away["status"] == "reading" and away.get("away") and pane[A_ID].cover_chat() == P1 and pane[A_ID].cover.title == "YouTube Workflow"
          and "pichli chat" in pane[A_ID].cover.msg_full, (away["status"], away.get("away"), pane[A_ID].cover.msg_full))
    check("project 1's cover untouched while project 2's reply is pending", ctl.cover.cover_for(A_ID, P1).get("rid") == rA["id"], ctl.cover.cover_for(A_ID, P1).get("rid"))
    A.tab(12, P2, True)                  # back on project 2: its reply is read and saved THERE
    r2 = wait_status(A_ID, ("saved", "failed"), 30)
    rec2, rec1 = ctl.cover.cover_for(A_ID, P2), ctl.cover.cover_for(A_ID, P1)
    check("result saved to the chat captured at click (project 2), project 1 unchanged", r2["status"] == "saved" and rec2.get("title") == "Hark Phone Link"
          and rec2.get("rid") == r2["id"] and rec1.get("rid") == rA["id"] and rec1.get("title") == "YouTube Workflow", (r2["status"], r2["reason"], rec2.get("title"), rec1.get("title")))
    check("2 project chats in one profile have separate covers", set(json.load(open(os.path.join(config.LOCALDATA, "covers", "index.json"), encoding="utf-8"))["profiles"][A_ID]) == {P1, P2}, "")
    # ---- 3. failed generation keeps the old cover + Retry ----
    A.tab(11, P1, True); pump(1.0)
    old = ctl.cover.cover_for(A_ID, P1)
    old_file = ctl.cover.store.file(A_ID, old["cover"])
    A.fetch_fail = "simulated bridge error"
    sA3 = add_file("Cover.png", png(1536, 256, "#3D0A2E", "#80145E", ""))
    A.reply_for[P1] = ("Title: YouTube Workflow v2\nNaya maqsad line.\nNaya kaam line.", [("Cover.png", 1536, 256, sA3)])
    pane[A_ID].cover.b_get.click()
    rf = wait_status(A_ID, ("saved", "failed"), 30)
    mv.refresh_status(); pump(0.3, ())
    st = pane[A_ID].cover
    check("failed generation: reason + Retry in the tile, old cover kept (file + index)", rf["status"] == "failed" and "simulated bridge error" in rf["reason"]
          and st.b_get.text() == "Retry" and st.msg.isVisible() and "simulated bridge error" in st.msg_full and st.title == "YouTube Workflow"
          and not st.pix.isNull() and os.path.exists(old_file) and ctl.cover.cover_for(A_ID, P1).get("rid") == old["rid"], (rf["status"], rf["reason"], st.msg_full, st.b_get.text()))
    grab(pane[A_ID], "mock_tile_failed_retry.png")
    A.reply_for[P1] = ("Sure!", [])                       # Hark answers without any image
    A.fetch_fail = None
    st.b_get.click()
    rn = wait_status(A_ID, ("saved", "failed"), 30)
    check("reply without a Cover image fails with its reason, old cover kept", rn["status"] == "failed" and "Cover image nahi mili" in rn["reason"]
          and ctl.cover.cover_for(A_ID, P1).get("rid") == old["rid"], (rn["status"], rn["reason"]))
    A.reply_for[P1] = ("Title: YouTube Workflow v2\nNaya maqsad: videos ka pura workflow ek jagah.\nAbhi: review queue ka design.", [("Cover.png", 1536, 256, sA3)])
    pane[A_ID].cover.b_get.click()                       # Retry
    rr = wait_status(A_ID, ("saved", "failed"), 30)
    new = ctl.cover.cover_for(A_ID, P1)
    check("Retry: new cover saved for the same chat, old file removed only after", rr["status"] == "saved" and new.get("title") == "YouTube Workflow v2"
          and "ui" not in new and not os.path.exists(old_file) and os.path.exists(ctl.cover.store.file(A_ID, new["cover"])), (rr["status"], new.get("title")))
    # put project 1's original-style cover back for the Full View screenshot / run2
    A.reply_for[P1] = ("**Title:** YouTube Workflow\n\nVideos ki production, review aur uploads ek jagah manage hote hain.\nTabs chal rahe hain. Agla faisla channels jorne ya design polish ka hai.",
                       [("Cover.png", 1536, 256, sA1), ("Current UI.png", 1280, 800, uA1)])
    pane[A_ID].cover.b_get.click()
    rr2 = wait_status(A_ID, ("saved", "failed"), 30)
    check("Get Cover again updates the same chat's cover", rr2["status"] == "saved" and ctl.cover.cover_for(A_ID, P1).get("title") == "YouTube Workflow", rr2["status"])
    total_sends = len(A.sent) + len(B.sent)
    check("sends == clicks that passed verify (no double send)", total_sends == 7, (len(A.sent), len(B.sent)))
    # ---- 4. Full View ----
    mv.refresh_status(); pump(0.3, ())
    dlg = pane[A_ID].full_view()
    pump(0.6, ())
    from PySide6.QtWidgets import QLabel as _QL
    texts = [w.text() for w in dlg.findChildren(_QL)]
    check("Full View: cover + title + x on top, 'Project ka khulasa' 2 lines full width, no Current UI panel / capture time",
          dlg.isVisible() and dlg.banner.title == "YouTube Workflow" and dlg.b_close.isVisible() and [l.text() for l in dlg.sum_labels] == ctl.cover.cover_for(A_ID, P1)["lines"]
          and "Project ka khulasa" in texts and not any("Current UI" in t or t.startswith("Captured") for t in texts)
          and not hasattr(dlg, "ui_view") and dlg.summary.width() >= dlg.width() - 60 and dlg.summary.width() >= dlg.banner.width() - 20,
          {"title": dlg.banner.title, "lines": [l.text() for l in dlg.sum_labels], "texts": texts, "w": (dlg.width(), dlg.banner.width(), dlg.summary.width())})
    shot = grab(dlg, "mock_full_view.png")
    if os.environ.get("COVER_FULLVIEW_COPY"):
        import shutil
        os.makedirs(os.path.dirname(os.environ["COVER_FULLVIEW_COPY"]), exist_ok=True)
        shutil.copyfile(shot, os.environ["COVER_FULLVIEW_COPY"])
        print(f"SHOT copy {os.environ['COVER_FULLVIEW_COPY']}", flush=True)
    gone = []
    dlg.destroyed.connect(lambda *_: gone.append(1))
    dlg.b_close.click(); pump(0.6, ())
    try:
        vis = dlg.isVisible()
    except RuntimeError:
        vis = False
    check("Full View × closes it", not vis, {"visible": vis, "deleted": bool(gone)})
    dB = pane[B_ID].full_view(); pump(0.5, ())
    check("Full View of profile B: its title + 2 lines, no Current UI text", dB.banner.title == "The Listening Line" and [l.text() for l in dB.sum_labels] == recB["lines"]
          and not any("Current UI" in w.text() for w in dB.findChildren(_QL)), [w.text() for w in dB.findChildren(_QL)])
    grab(dB, "mock_full_view_b.png")
    # a v1.0.32 record (with a Current UI file) still opens, and the old ui file goes with the next save of that chat
    st2 = cover_mod.CoverStore(os.path.join(OUT, "legacy_store"))
    os.makedirs(os.path.join(st2.root, "t"), exist_ok=True)
    open(os.path.join(st2.root, "t", "old_cover.png"), "wb").write(FILES[sA1][0]); open(os.path.join(st2.root, "t", "old_ui.png"), "wb").write(FILES[uA1][0])
    st2.data = {"t": {P1: {"title": "Old", "lines": ["a b", "c d"], "cover": "old_cover.png", "ui": "old_ui.png", "ui_unavailable": False, "at": 1, "ui_at": 1, "rid": "r0", "chat_title": ""}}}
    st2._write()
    dL = cover_mod_ui.CoverFullView(mv, "legacy", st2.get("t", P1), st2.file("t", "old_cover.png")); pump(0.3, ())
    lt = [w.text() for w in dL.findChildren(_QL)]
    lt_title = dL.banner.title
    dL.close()
    st2.save("t", P1, "r1aaaaaaaa", {"title": "New", "lines": ["e f", "g h"]}, FILES[sA1][0], "image/png")
    check("v1.0.32 record: Full View shows no Current UI; the next save removes the old ui + cover files",
          not any("Current UI" in t for t in lt) and lt_title == "Old" and not os.path.exists(os.path.join(st2.root, "t", "old_ui.png"))
          and not os.path.exists(os.path.join(st2.root, "t", "old_cover.png")) and set(st2.get("t", P1)) == {"title", "lines", "cover", "at", "rid", "chat_title"},
          (lt, os.listdir(os.path.join(st2.root, "t")), st2.get("t", P1)))
    dB.close()
    json.dump({"A_P1": ctl.cover.cover_for(A_ID, P1), "A_P2": ctl.cover.cover_for(A_ID, P2), "B": ctl.cover.cover_for(B_ID, CHAT)},
              open(os.path.join(OUT, "expect.json"), "w", encoding="utf-8"), indent=1)

if PHASE == "run2":
    exp = json.load(open(os.path.join(OUT, "expect.json"), encoding="utf-8"))
    pump(0.5, ())
    check("reopen (new Manager run): covers restored from storage for both profiles + both chats",
          ctl.cover.cover_for(A_ID, P1) == exp["A_P1"] and ctl.cover.cover_for(A_ID, P2) == exp["A_P2"] and ctl.cover.cover_for(B_ID, CHAT) == exp["B"], "")
    check("reopen: tile strips show the saved covers before any bridge report (saved active chat)",
          pane[A_ID].cover.title == exp["A_P1"]["title"] and not pane[A_ID].cover.pix.isNull() and pane[B_ID].cover.title == exp["B"]["title"] and pane[A_ID].cover.b_full.isEnabled(),
          (pane[A_ID].cover.title, pane[B_ID].cover.title))
    A.tab(12, P2, True); B.tab(21, CHAT, True)
    pump(1.5)
    mv.refresh_all() if hasattr(mv, "refresh_all") else None
    pump(1.0)
    check("refresh: tile follows the active chat and shows that chat's saved cover", pane[A_ID].cover.title == "Hark Phone Link" and not pane[A_ID].cover.pix.isNull(), pane[A_ID].cover.title)
    grab(mv, "mock_tiles_after_reopen.png")
    d = pane[A_ID].full_view(); pump(0.5, ())
    check("reopen: Full View of project 2 (title + its 2 lines, no Current UI)", d.banner.title == "Hark Phone Link" and [l.text() for l in d.sum_labels] == exp["A_P2"]["lines"]
          and not hasattr(d, "ui_view"), (d.banner.title, [l.text() for l in d.sum_labels]))
    d.close()

json.dump(res, open(os.path.join(OUT, f"results_{PHASE}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print(f"SUMMARY {PHASE} PASS={sum(r['result'] == 'PASS' for r in res)} FAIL={sum(r['result'] == 'FAIL' for r in res)}", flush=True)
os._exit(0 if all(r["result"] == "PASS" for r in res) else 1)
