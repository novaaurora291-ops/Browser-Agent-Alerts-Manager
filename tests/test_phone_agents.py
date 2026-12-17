"""Phone page v1.0.42: Live grid = running profiles only; Agents = Running | Offline switch with an Open button.

  A  backend (_snapshot / tiles on the real PhoneLink methods, fake Controller): Multi-View panes, profiles with a
     window and profiles whose own Cent process shows a window are RUNNING; Cent left in the background with no window,
     a bridge that checked in a moment ago with no window, and closed profiles are OFFLINE (never in the Live grid);
     counts {running, offline}; short names (C1…) passed through
  B  backend start_profile: control ON -> the Manager's Play path (Controller.launch) once, 'Starting…' until it is
     running (no second launch on a double tap), a running profile is not launched again, unknown id refused,
     control OFF -> control_off and nothing launched; once its window shows it moves to running and Starting clears
  C  server: POST /api/profile/start -> 200 + backend called (control ON), 403 control_off + backend NOT called (OFF),
     401 without the PIN session, 403 without X-HBM-Phone, 400 bad id; /api/tiles carries offline + counts
  D  page source: Live grid filter + empty text, Agents switch markup, remembered segment, Open -> /api/profile/start
  E  headless Chromium (Playwright) 390x844 against the real PhoneServer + a fake PC: Live grid shows only running
     tiles; Agents Running / Offline lists with live counts; the switch sits at the bottom above the nav; the chosen
     segment survives a reload; Open -> Starting… -> Running + in the Live grid; control OFF hides Open, shows
     'Phone control is off' and the server answers 403; empty Live grid text. Screenshots to <shots dir>.
usage: python tests/test_phone_agents.py [code_root] [shots_dir]"""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import types

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_phone_agents_ut_")
SHOTS = sys.argv[2] if len(sys.argv) > 2 else (os.environ.get("HBM_AGENTS_SHOTS") or os.path.join(TMP, "shots"))
os.makedirs(SHOTS, exist_ok=True)
# Playwright's browsers live under the REAL user's LocalAppData (the suite points LOCALAPPDATA at a test folder)
_pw = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"), os.path.join(os.path.expanduser("~"), "AppData", "Local", "ms-playwright")]
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", next((x for x in _pw if os.path.isdir(x)), _pw[-1]))
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, ROOT)
from hark_manager import phone_link as pl          # noqa: E402
from hark_manager import phone_backend as pb       # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:900]), flush=True)


# ---------- A: backend snapshot ----------
class Prof:
    def __init__(self, i):
        self.tag = f"ag{i:04d}"
        self.directory = "hbm:" + self.tag
        self.name = f"C{i}"
        self.data_dir = os.path.join(TMP, "p", self.tag)


P = {i: Prof(i) for i in range(1, 7)}


class Usage:
    def left(self, tag):
        return 40, 9

    def get(self, tag):
        return {"checked": 0}


class Ctl:
    def __init__(self):
        self.profiles = list(P.values())
        self.embedded = {}
        self.windows = {P[2].directory: [(222, "C2 - Hark", "", False)]}
        self.usage = Usage()
        self.settings = {"phone_control": True}
        self.launched = []
        self.seen = {P[4].directory, P[5].directory}          # bridge heartbeat a moment ago

    def profile(self, d):
        return next((p for p in self.profiles if p.directory == d), None)

    def bridge_seen(self, p, within=75):
        return p.directory in self.seen

    def launch(self, p):
        self.launched.append(p.tag)

    def cent_exe(self):
        return r"C:\Cent\chrome.exe"


class Pane:
    def __init__(self, d, h):
        self.dir, self.hwnd = d, h


class MV:
    panes = [Pane(P[1].directory, 111)]

    def isVisible(self):
        return True


class Link:
    def __init__(self):
        self.ctl = Ctl()
        self.mv_getter = lambda: MV()
        self.lock = threading.Lock()
        self.frames = {}
        self.snap = {"tiles": [], "mv_open": False, "t": 0}
        self._procs = {P[3].directory: "open", P[4].directory: "background", P[5].directory: "", P[6].directory: ""}
        self._procs_t = time.time() + 1e6        # never start the background process read in this test

    def ui(self, fn, timeout=8.0):
        return fn()

    def _update_brief(self):
        return None


for _n in ("_snapshot", "_proc_state", "_proc_running", "_off_rec", "_tile_rec", "_tile", "tiles", "start_profile",
           "_control_off", "control_allowed", "_mv"):
    setattr(Link, _n, getattr(pb.PhoneLink, _n))
L = Link()
L._snapshot()
t = L.tiles()
run_ids = [x["id"] for x in t["tiles"]]
off = {x["id"]: x for x in t["offline"]}
check("A1 running = Multi-View pane (C1) + own window (C2) + own Cent process with a window (C3)",
      run_ids == [P[1].tag, P[2].tag, P[3].tag], run_ids)
check("A2 offline = Cent in the background without a window (C4), bridge heartbeat but no window (C5), closed (C6); none of them in the Live grid",
      sorted(off) == sorted([P[4].tag, P[5].tag, P[6].tag]) and not set(off) & set(run_ids), (run_ids, list(off)))
check("A3 offline state: C4 'background', C5 + C6 'closed', none starting",
      off[P[4].tag]["state"] == "background" and off[P[5].tag]["state"] == "closed" and off[P[6].tag]["state"] == "closed"
      and not any(o["starting"] for o in off.values()), off)
check("A4 counts {running: 3, offline: 3}", t.get("counts") == {"running": 3, "offline": 3}, t.get("counts"))
check("A5 short names (C1…) and usage pills on both lists",
      [x["name"] for x in t["tiles"]] == ["C1", "C2", "C3"] and sorted(o["name"] for o in off.values()) == ["C4", "C5", "C6"]
      and all("text" in o["usage"] for o in off.values()), t)
check("A6 the Multi-View tile is marked mv, the others not", [x["mv"] for x in t["tiles"]] == [True, False, False])
check("A7 _proc_running: only 'open' counts as running (background = no)", L._proc_running(P[3]) is True and L._proc_running(P[4]) is False)

# ---------- B: start_profile ----------
r1 = L.start_profile(P[5].tag)
check("B1 Open on C5 (control ON): Controller.launch (the Play path) called once, answer 'Starting C5…'",
      L.ctl.launched == [P[5].tag] and r1.get("ok") and r1.get("starting") and "C5" in r1.get("msg", ""), (L.ctl.launched, r1))
r2 = L.start_profile(P[5].tag)
check("B2 a double tap does not launch a second window", L.ctl.launched == [P[5].tag] and r2.get("starting"), (L.ctl.launched, r2))
L._snapshot()
o5 = next(o for o in L.tiles()["offline"] if o["id"] == P[5].tag)
check("B3 C5 shows starting=true in the Offline list until it runs", o5["starting"] is True, o5)
r3 = L.start_profile(P[1].tag)
check("B4 a running profile is not launched again ('already running')", r3.get("running") and L.ctl.launched == [P[5].tag], r3)
r4 = L.start_profile("nosuch1")
check("B5 an unknown profile is refused", r4.get("ok") is False and L.ctl.launched == [P[5].tag], r4)
L.ctl.settings["phone_control"] = False
r5 = L.start_profile(P[6].tag)
check("B6 control OFF: control_off, nothing launched", r5.get("error") == "control_off" and L.ctl.launched == [P[5].tag], r5)
L.ctl.settings["phone_control"] = True
L.ctl.windows[P[5].directory] = [(555, "C5 - Hark", "", False)]
L._snapshot()
t2 = L.tiles()
check("B7 once its window shows, C5 is running (Live grid) and no longer offline / starting",
      P[5].tag in [x["id"] for x in t2["tiles"]] and P[5].tag not in [o["id"] for o in t2["offline"]] and P[5].tag not in L.starting
      and t2["counts"] == {"running": 4, "offline": 2}, t2["counts"])
L2 = Link()
L2.ctl.cent_exe = lambda: ""
r6 = L2.start_profile(P[6].tag)
check("B8 no Cent path set on the PC: a clear error, nothing launched", r6.get("ok") is False and "Cent" in r6.get("err", "") and not L2.ctl.launched, r6)


# ---------- C: server ----------
def usage():
    return pl.usage_pill(40, 9)


class FB:
    """a fake PC for the server: running / offline lists that change when a profile is opened."""

    def __init__(self):
        self.calls = []
        self.control = True
        self.run = [("ag0001", "C1", True), ("ag0002", "C2", False)]
        self.off = [("ag0003", "C3", "closed"), ("ag0004", "C4", "background"), ("ag0005", "C5", "closed")]
        self.start_at = {}
        self.delay = 2.0

    def control_allowed(self):
        return self.control

    def _tick(self):
        now = time.time()
        for tid, t0 in list(self.start_at.items()):
            if now - t0 >= self.delay:
                o = next((x for x in self.off if x[0] == tid), None)
                if o:
                    self.off.remove(o)
                    self.run.append((o[0], o[1], False))
                self.start_at.pop(tid, None)

    def tiles(self):
        self._tick()
        tl = [{"id": i, "name": n, "usage": usage(), "hidden": "", "online": True, "checked": 0, "bridge": True, "mv": mv}
              for i, n, mv in self.run]
        of = [{"id": i, "name": n, "usage": usage(), "state": s, "starting": i in self.start_at} for i, n, s in self.off]
        return {"ok": True, "mv_open": True, "version": pb._version(), "tiles": tl, "offline": of,
                "counts": {"running": len(tl), "offline": len(of)}}

    def start_profile(self, t):
        self.calls.append(("start", t))
        if not any(x[0] == t for x in self.off):
            return {"ok": True, "running": True, "msg": "already running"}
        self.start_at.setdefault(t, time.time())
        n = next(x[1] for x in self.off if x[0] == t)
        return {"ok": True, "starting": True, "msg": f"Starting {n}\u2026"}

    def _jpeg(self, tid):
        try:
            from PIL import Image, ImageDraw
            import io
            n = next((x[1] for x in self.run if x[0] == tid), tid)
            im = Image.new("RGB", (480, 300), (246, 247, 249))
            d = ImageDraw.Draw(im)
            d.rectangle([0, 0, 480, 34], fill=(255, 255, 255))
            d.text((12, 10), f"hark.com/chat  ·  {n}", fill=(17, 20, 24))
            d.rectangle([20, 60, 300, 90], fill=(234, 251, 191))
            d.rectangle([180, 120, 460, 150], fill=(255, 255, 255))
            d.rectangle([20, 180, 330, 210], fill=(234, 251, 191))
            d.text((30, 68), f"{n}: working on the task…", fill=(17, 20, 24))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=70)
            return b.getvalue()
        except Exception:
            return b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9"

    def frame(self, t):
        return {"jpeg": self._jpeg(t), "at": time.time()}

    def thumbs(self, wait=1.5):
        return [{"id": i, "jpeg": self._jpeg(i)} for i, _n, _m in self.run]

    def screens(self):
        return {"ok": True, "screens": [], "rtc": False}

    def data_info(self):
        return {"ok": True, "data": {}}

    def usage(self, t):
        return {"ok": True, "msg": "Usage check sent"}

    def count(self, n, kind="jpeg"):
        pass


fb = FB()
srv = pl.PhoneServer(fb, pl.PhoneStore(os.path.join(TMP, "srv.json")), os.path.join(ROOT, "hark_manager", "phone_web"), log=lambda *a: None)
srv.store.set_pin("482913")
srv.tokens.rotate(srv.store.secret)
port = srv.start(0)


def req(method, path, body=None, headers=None):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hd = dict(headers or {})
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        hd.setdefault("Content-Type", "application/json")
    h.request(method, path, body=body, headers=hd)
    r = h.getresponse()
    data = r.read()
    h.close()
    return r.status, (json.loads(data) if data[:1] == b"{" else data)


s, _ = req("POST", "/api/login", {"pin": "482913"}, {"X-HBM-Phone": "1"})
h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
h.request("POST", "/api/login", body=b'{"pin":"482913"}', headers={"X-HBM-Phone": "1", "Content-Type": "application/json"})
rr = h.getresponse(); rr.read(); ck = rr.getheader("Set-Cookie"); h.close()
C = {"Cookie": ck.split(";")[0], "X-HBM-Phone": "1"}
check("C0 /api/profile/start is a control route (Allow phone control applies)", "/api/profile/start" in pl.CONTROL_ROUTES)
s, j = req("GET", "/api/tiles", None, C)
check("C1 /api/tiles carries running tiles, the offline list and counts", s == 200 and len(j["tiles"]) == 2 and len(j["offline"]) == 3
      and j["counts"] == {"running": 2, "offline": 3}, j)
fb.delay = 3600
fb.calls.clear()
s, j = req("POST", "/api/profile/start", {"tile": "ag0003"}, C)
check("C2 control ON: Open -> 200, the PC backend is asked to start that profile", s == 200 and j.get("starting") and fb.calls == [("start", "ag0003")], (s, j, fb.calls))
fb.control = False
fb.calls.clear()
s, j = req("POST", "/api/profile/start", {"tile": "ag0005"}, C)
check("C3 control OFF: 403 control_off 'Control is turned off on the PC', backend NOT called",
      s == 403 and j.get("error") == "control_off" and j.get("err") == pl.CONTROL_OFF_MSG and fb.calls == [], (s, j, fb.calls))
fb.control = True
s, _ = req("POST", "/api/profile/start", {"tile": "ag0005"}, {"X-HBM-Phone": "1"})
check("C4 without the PIN session: 401", s == 401, s)
s, _ = req("POST", "/api/profile/start", {"tile": "ag0005"}, {"Cookie": C["Cookie"]})
check("C5 without the X-HBM-Phone header: 403 forbidden (no cross-site posting)", s == 403, s)
fb.calls.clear()
s, j = req("POST", "/api/profile/start", {"tile": "../etc"}, C)
check("C6 a bad profile id: 400, backend not called", s == 400 and fb.calls == [], (s, j))
fb.start_at.clear()
fb.delay = 2.0

# ---------- D: page source ----------
page = open(os.path.join(ROOT, "hark_manager", "phone_web", "index.html"), encoding="utf-8").read()
need = ["No running profiles. Open one from Agents.", 'S.tiles = (j.tiles || []).filter(t => t.online !== false)', "S.offline = j.offline || []",
        'id="aseg"', 'data-seg="running"', 'data-seg="offline"', 'id="segRunN"', 'id="segOffN"', 'localStorage.setItem("hbm_aseg"',
        'localStorage.getItem("hbm_aseg")', '"/api/profile/start"', "Phone control is off", "Starting…", "▶ Open"]
check("D1 page: Live grid filter + empty text, Running | Offline switch with counts, remembered segment, Open -> /api/profile/start",
      all(n in page for n in need), [n for n in need if n not in page])
check("D2 old Live grid hint that suggested offline tiles is gone", "Start a profile (or Live Multi-View) on your PC to see it here." not in page)

# ---------- E: headless Chromium ----------
try:
    from playwright.sync_api import sync_playwright
    have_pw = True
except Exception as e:
    have_pw = False
    print(f"NOT RUN E (Playwright missing: {e!r})", flush=True)

if have_pw:
    from hark_manager.version import APP_VERSION   # noqa: E402
    U = f"http://localhost:{port}/"
    STATE_JS = """() => ({tiles: [...document.querySelectorAll('#tiles .tile')].map(b => b.dataset.id),
      empty: !document.querySelector('#empty').hidden, emptyT: document.querySelector('#empty').textContent,
      tab: [...document.querySelectorAll('main .tab')].filter(s => !s.hidden).map(s => s.id),
      seg: document.querySelector('#aseg button.on') && document.querySelector('#aseg button.on').dataset.seg,
      runN: document.querySelector('#segRunN').textContent, offN: document.querySelector('#segOffN').textContent,
      rows: [...document.querySelectorAll('#agents .agent')].map(r => ({id: r.dataset.id, txt: r.innerText.replace(/\\s+/g, ' '),
        open: r.querySelector('[data-act=start]') ? {hidden: r.querySelector('[data-act=start]').hidden, dis: r.querySelector('[data-act=start]').disabled,
        t: r.querySelector('[data-act=start]').textContent} : null})),
      note: (document.querySelector('#agents .anote') || {}).textContent || '', amsg: document.querySelector('#amsg').textContent,
      ls: localStorage.getItem('hbm_aseg')})"""

    def wait_for(page, fn, secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            st = page.evaluate(STATE_JS)
            if fn(st):
                return st
            time.sleep(0.2)
        return page.evaluate(STATE_JS)

    try:
        with sync_playwright() as p:
            br = p.chromium.launch(headless=True)
            ctx = br.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="en-US")
            pg = ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(U, wait_until="domcontentloaded")
            pg.wait_for_selector("#login:not([hidden])", timeout=15000)
            pg.evaluate("() => { localStorage.setItem('hbm_tab', 'grid'); localStorage.removeItem('hbm_aseg'); localStorage.setItem('hbm_cfg', JSON.stringify({video:'jpeg', fps:2, q:'medium', thumb:3})); }")
            pg.fill("#pin", "482913")
            if pg.is_visible("#loginB") if pg.query_selector("#loginB") else False:
                pg.click("#loginB")
            pg.wait_for_selector("#app:not([hidden])", timeout=15000)
            st = wait_for(pg, lambda s: len(s["tiles"]) == 2, 8)
            time.sleep(2.5)                                   # thumbnails in
            pg.screenshot(path=os.path.join(SHOTS, "phone_live_grid_running_only.png"))
            check("E1 Live grid: only the 2 running profiles (C1, C2); none of the 3 offline ones",
                  st["tiles"] == ["ag0001", "ag0002"] and not st["empty"], st)
            pg.click("#tabs button[data-tab=agents]")
            st = wait_for(pg, lambda s: s["rows"], 5)
            pg.screenshot(path=os.path.join(SHOTS, "phone_agents_running.png"))
            check("E2 Agents opens on Running (default): rows C1, C2 with Check usage + View; counts Running 2 · Offline 3",
                  st["seg"] == "running" and [r["id"] for r in st["rows"]] == ["ag0001", "ag0002"] and st["runN"] == "2" and st["offN"] == "3"
                  and all("Check usage" in r["txt"] and "View" in r["txt"] for r in st["rows"]), st)
            box = pg.evaluate("() => { const a = document.querySelector('#aseg').getBoundingClientRect(), n = document.querySelector('#bnav').getBoundingClientRect();"
                              " return {aTop: a.top, aBot: a.bottom, nTop: n.top, h: innerHeight, aw: a.width}; }")
            check("E3 the switch sits at the bottom of the Agents tab, just above the bottom nav (thumb reach), full width",
                  box["aBot"] <= box["nTop"] + 1 and box["aBot"] >= box["h"] - 140 and box["aw"] > 300, box)
            pg.click("#segOff")
            st = wait_for(pg, lambda s: s["seg"] == "offline" and s["rows"], 5)
            pg.screenshot(path=os.path.join(SHOTS, "phone_agents_offline.png"))
            check("E4 Offline: C3, C4, C5 each with '▶ Open' (enabled); C4 says Cent in background",
                  [r["id"] for r in st["rows"]] == ["ag0003", "ag0004", "ag0005"] and all(r["open"] and not r["open"]["hidden"] and not r["open"]["dis"]
                  and "Open" in r["open"]["t"] for r in st["rows"]) and "background" in st["rows"][1]["txt"], st)
            check("E5 the chosen segment is saved (localStorage hbm_aseg = offline)", st["ls"] == "offline", st["ls"])
            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_selector("#app:not([hidden])", timeout=15000)
            st = wait_for(pg, lambda s: s["rows"], 6)
            check("E6 after a reload the Agents tab comes back on Offline (segment remembered)",
                  st["seg"] == "offline" and "tab-agents" in st["tab"] and [r["id"] for r in st["rows"]][:1] == ["ag0003"], st)
            fb.calls.clear()
            pg.click('#agents .agent[data-id=ag0003] [data-act=start]')
            st = wait_for(pg, lambda s: any(r["id"] == "ag0003" and "Starting" in r["txt"] for r in s["rows"]), 3)
            pg.screenshot(path=os.path.join(SHOTS, "phone_agents_offline_starting.png"))
            check("E7 Open C3: the PC is asked once, the row shows Starting… (button disabled)",
                  fb.calls == [("start", "ag0003")] and any(r["id"] == "ag0003" and "Starting" in r["txt"] and r["open"]["dis"] for r in st["rows"]), (fb.calls, st))
            st = wait_for(pg, lambda s: s["runN"] == "3" and "ag0003" not in [r["id"] for r in s["rows"]], 10)
            check("E8 C3 comes up: it leaves Offline, Running 3 · Offline 2, 'C3 is running ✓ · now in the Live grid'",
                  st["runN"] == "3" and st["offN"] == "2" and "C3 is running" in st["amsg"], st)
            pg.click("#segRun")
            st = wait_for(pg, lambda s: s["seg"] == "running", 3)
            check("E9 Running list now has C3", "ag0003" in [r["id"] for r in st["rows"]], st)
            pg.click("#tabs button[data-tab=grid]")
            st = wait_for(pg, lambda s: "ag0003" in s["tiles"], 5)
            check("E10 C3 is in the Live grid", st["tiles"] == ["ag0001", "ag0002", "ag0003"], st)
            # control OFF
            fb.control = False
            pg.click("#tabs button[data-tab=agents]")
            pg.click("#segOff")
            st = wait_for(pg, lambda s: s["note"] and all(r["open"] and r["open"]["hidden"] for r in s["rows"]), 6)
            pg.screenshot(path=os.path.join(SHOTS, "phone_agents_offline_control_off.png"))
            check("E11 Allow phone control OFF: Open hidden on every offline row, 'Phone control is off' note",
                  "Phone control is off" in st["note"] and st["rows"] and all(r["open"]["hidden"] for r in st["rows"]), st)
            res = pg.evaluate("""async () => { const r = await fetch('/api/profile/start', {method: 'POST', credentials: 'same-origin',
                headers: {'Content-Type': 'application/json', 'X-HBM-Phone': '1'}, body: JSON.stringify({tile: 'ag0004'})});
                return {s: r.status, j: await r.json()}; }""")
            check("E12 control OFF: a forced POST from the page gets 403 control_off", res["s"] == 403 and res["j"].get("error") == "control_off", res)
            fb.control = True
            # empty Live grid
            fb.off += [(i, n, "closed") for i, n, _m in fb.run]
            fb.run = []
            pg.click("#tabs button[data-tab=grid]")
            st = wait_for(pg, lambda s: s["empty"], 6)
            pg.screenshot(path=os.path.join(SHOTS, "phone_live_grid_empty.png"))
            check("E13 nothing running: Live grid says 'No running profiles. Open one from Agents.' (no tiles)",
                  st["empty"] and not st["tiles"] and "No running profiles. Open one from Agents." in st["emptyT"], st)
            pg.click("#goAgents")
            st = wait_for(pg, lambda s: "tab-agents" in s["tab"], 3)
            check("E14 'Go to Agents' opens Agents on Offline", st["seg"] == "offline" and st["offN"] == "5", st)
            check("E15 no page errors", not errs, errs)
            br.close()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check("E headless Chromium run", False, repr(e))

srv.stop()
print(f"shots: {SHOTS}", flush=True)
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
