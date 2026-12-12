"""Real Windows E2E (v1.0.24): an OLDER bridge already running in open Cent profiles is upgraded by a NEW Manager
without any user action, and the voice note Restart goes back to the plain lime mic (real mouse input).
Two phases on COPIES of approved signed-in test profiles (D:\\hbm_ume\\fixed7 umb001 + D:\\hbm_refe\\run3 refe;
originals only read), isolated APPDATA / LOCALAPPDATA / HBM_QSETTINGS_INI, own bridge port 47992, CDP 9391/9392,
fake capture WAV (the PC has no microphone):
  python ext_upgrade_e2e.py old <old_code_root> <out>   fresh copies; the OLD Manager (e.g. v1.0.22 = bridge 1.0.25)
        launches both, opens Live Multi-View (mic shown), then quits like SYNC_FROM_GITHUB.bat does (run.py --quit):
        the Cent windows stay open on the desktop with the old bridge + old content script in the chat tab.
  python ext_upgrade_e2e.py new <code_root> <out> [--probe]   the NEW Manager starts against those running Cents:
        the bridge must end on the bundled version, the chat tab (NOT reloaded) must show the new voice UI (lock
        target), the old UI must be gone, and Restart (OS SendInput clicks on the docked tile + CDP mouse events)
        must reset to the idle lime mic. --probe: attach a long WAV to the composer (never sent), watch Hark's upload.
Nothing is sent to Hark by this script. Kills only the Cent processes of <out>\\profiles."""
import json, os, re, shutil, sys, time, base64, urllib.request, ctypes
sys.stdout.reconfigure(encoding="utf-8")
PHASE, ROOT, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
PROBE = "--probe" in sys.argv
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
A, B = "umb001", "refe01"
SRC = {A: r"D:\hbm_ume\fixed7\profiles\umb001", B: r"D:\hbm_refe\run3\profiles\ref-e2e_058fb6"}
NAMES = {A: "upgrade A (umb001)", B: "upgrade B (refe)"}
CDP = {A: 9391, B: 9392}
WAV = r"D:\hbm24_test\fake_mic.wav"
FAKE = ["--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={WAV}"]
PROF = os.path.join(OUT, "profiles")
PORT = 47992
if PHASE in ("old", "probe"):
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
sys.path.insert(0, ROOT)
import psutil, win32gui, websocket

LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:900]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:4000]}, ensure_ascii=False) + "\n")


def ours():
    out = []
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                out.append(" ".join(x.info["cmdline"] or []).lower())
        except Exception:
            pass
    return out


def kill_ours():
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass


def mic_site(tag):
    pth = os.path.join(PROF, tag, "Default", "Preferences")
    d = json.load(open(pth, encoding="utf-8"))
    ex = d.setdefault("profile", {}).setdefault("content_settings", {}).setdefault("exceptions", {})
    ex["media_stream_mic"] = {"https://hark.com:443,*": {"last_modified": str(int(time.time() * 1e6) + 11644473600000000), "setting": 1}}
    json.dump(d, open(pth, "w", encoding="utf-8"))


if PHASE in ("old", "probe"):
    busy = [v for v in SRC.values() if any(v.lower() in " ".join(x.info["cmdline"] or []).lower()
            for x in psutil.process_iter(["cmdline"]) if x.info.get("cmdline"))]
    if busy:
        print("NOT RUN: a source profile is open (not touched):", busy, flush=True)
        os._exit(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")
_mem = json.load(open(SECF)) if os.path.exists(SECF) else {}
def _setsec(n, v):
    _mem[n] = v
    json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
if PHASE in ("old", "probe"):
    skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker",
                                  "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
    for t, s in SRC.items():
        shutil.copytree(s, os.path.join(PROF, t), ignore=skip)
        mic_site(t)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
              low_usage_sound=False, auto_handoff=False, restore_last_view=False,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t in SRC])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import multiview
QS_INI = os.environ["HBM_QSETTINGS_INI"]
multiview.QSettings = lambda *a, **k: QSettings(QS_INI, QSettings.IniFormat)
_q = QSettings(QS_INI, QSettings.IniFormat); _q.setValue("multiview/layout", "2 Columns (Portrait)"); _q.sync()
from hark_manager.ui import style
from hark_manager import core
EXT = core.EXT_VERSION
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
prof = {p.tag: p for p in ctl.profiles}
print(f"phase {PHASE}: code {ROOT}, bundled bridge {EXT}", flush=True)


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.02)


def wait(cond, s, step=0.2):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        pump(step)
    return False


class Tab:
    def __init__(self, tag):
        self.tag, self.ws, self.i, self.events = tag, None, 0, []

    def open(self):
        ts = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP[self.tag]}/json", timeout=5))
              if t.get("type") == "page" and re.match(r"https://hark\.com/(chat|project)", t.get("url", ""))]
        if not ts:
            return False
        self.close()
        self.ws = websocket.create_connection(ts[0]["webSocketDebuggerUrl"], timeout=60, suppress_origin=True)
        return True

    def close(self):
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        self.ws = None

    def call(self, m, p=None):
        import threading
        self.i += 1
        i, box = self.i, {}
        def run():
            try:
                self.ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
                while True:
                    r = json.loads(self.ws.recv())
                    if r.get("id") == i:
                        box["r"] = r
                        return
                    if r.get("method"):
                        self.events.append(r)
            except Exception as e:
                box["e"] = e
        th = threading.Thread(target=run, daemon=True)
        th.start()
        while th.is_alive():
            app.processEvents()
            th.join(0.01)
        if "e" in box:
            raise box["e"]
        return box["r"]

    def ev(self, e):
        r = self.call("Runtime.evaluate", {"expression": e, "returnByValue": True, "awaitPromise": True})
        rr = r.get("result") or {}
        if "exceptionDetails" in rr:
            return {"EXC": str(rr["exceptionDetails"])[:300]}
        return (rr.get("result") or {}).get("value")

    def mouse(self, kind, x, y, held=False):
        return self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left" if (kind != "mouseMoved" or held) else "none",
                                                      "buttons": 1 if (kind == "mousePressed" or held) else 0, "clickCount": 1 if kind != "mouseMoved" else 0})

    def shot(self, name):
        r = self.call("Page.captureScreenshot", {"format": "png"})
        open(os.path.join(OUT, name), "wb").write(base64.b64decode(r["result"]["data"]))


# the voice UI as the page shows it: every voice host in the DOM (old + new), the visible one's controls
VN = r"""(()=>{const hs=[...document.querySelectorAll('[id^=hbm-voice-note],[id^=hbm-vnote]')];
const vis=hs.filter(h=>h.style.display==='block' && h.shadowRoot && h.shadowRoot.querySelector('.mic'));
const h=document.getElementById('hbm-vnote')||document.getElementById('hbm-voice-note'); const all=hs.map(x=>({id:x.id, disp:x.style.display, kids:x.shadowRoot?x.shadowRoot.childElementCount:-1, st:x.getAttribute('data-state'), inst:x.getAttribute('data-inst')||'', ver:x.getAttribute('data-ver')||''}));
if(!h||!h.shadowRoot||!h.shadowRoot.querySelector('.mic')) return {host:false, all, nvis:vis.length};
const sr=h.shadowRoot, q=s=>sr.querySelector(s), mic=q('.mic'), r=mic.getBoundingClientRect(), pill=q('.pill'), hint=q('.hint'), lk=q('.lock'), pb=q('.pausebtn');
const a={}; for(const k of h.getAttributeNames()) if(k.startsWith('data-')) a[k.slice(5)]=h.getAttribute(k);
const box=e=>{if(!e) return null; const b=e.getBoundingClientRect(); return b.width? [b.left+b.width/2,b.top+b.height/2]:null;};
return {host:true, all, nvis:vis.length, shown:h.style.display==='block', x:r.left+r.width/2, y:r.top+r.height/2, bg:getComputedStyle(mic).backgroundColor,
 micHidden:mic.hidden, rec:mic.classList.contains('rec'), title:mic.title, hint:hint?hint.textContent:'', hintOp:hint?getComputedStyle(hint).opacity:'',
 pill:!pill.hidden, mode:pill.getAttribute('data-mode'), pillText:pill.innerText, time:(q('.pill .time')||{}).textContent||'',
 hasSend:!!q('.pill .send'), hasRestart:!!q('.pill .restart'), paused:/Paused/.test(pill.hidden?'':pill.innerText),
 hasLock:!!lk, lockShown:!!lk&&!lk.hidden, lockHint:lk?lk.querySelector('.lockhint').textContent:'', lockArmed:!!lk&&lk.classList.contains('armed'), lockC:box(lk),
 hasPauseBtn:!!pb, pauseShown:!!pb&&!pb.hidden, pauseC:box(pb), sendC:box(q('.pill .send')), restartC:box(q('.pill .restart')), pvC:box(q('.pill .pv')), a,
 dpr:window.devicePixelRatio, url:location.href.split('#')[0], nav:performance.getEntriesByType('navigation').map(n=>n.type).join(','), tOrigin:performance.timeOrigin};})()"""

tab = {}
def V(t):
    try:
        return tab[t].ev(VN) or {}
    except Exception as e:
        return {"err": str(e)}


def S(t):
    return (V(t).get("a") or {}).get("state")


# ---------- real OS mouse input (SendInput) on the docked Cent tile ----------
u32 = ctypes.windll.user32
class MI(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]
class INP(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("mi", MI)]
def _send(flags, x=0, y=0):
    vx, vy, vw, vh = (u32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    ax = int((x - vx) * 65535 / max(1, vw - 1)); ay = int((y - vy) * 65535 / max(1, vh - 1))
    i = INP(0, MI(ax, ay, 0, flags | 0x8000 | 0x4000, 0, None))     # ABSOLUTE | VIRTUALDESK
    return u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INP))


def render_rect(t):
    """Screen rect (physical px) of the Cent page view inside the docked tile."""
    pane = win.mv.pane_for(prof[t].directory)
    best = []
    def cb(h, _):
        if win32gui.GetClassName(h) == "Chrome_RenderWidgetHostHWND" and win32gui.IsWindowVisible(h):
            l, tp, r, b = win32gui.GetWindowRect(h)
            best.append(((r - l) * (b - tp), (l, tp, r, b)))
        return True
    win32gui.EnumChildWindows(pane.hwnd, cb, None)
    best.sort(reverse=True)
    return best[0][1] if best else None


class OS:
    """Real mouse: SendInput at the screen point of a page (CSS px) coordinate in tile t. The Manager window is made
    top-most for the test (other apps' windows on this shared PC must not take the clicks) and every point is checked
    with WindowFromPoint to belong to this tile's Cent window."""
    misses = []

    def __init__(self, t):
        self.t = t
        for w in (win, win.mv):                       # the Manager and its Live Multi-View window (a top-level of its own)
            win32gui.SetWindowPos(win32gui.GetAncestor(int(w.winId()), 2), -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)   # HWND_TOPMOST
        pump(0.3)

    def pt(self, x, y):
        l, tp, r, b = render_rect(self.t)
        k = V(self.t).get("dpr") or 1
        X, Y = int(l + x * k), int(tp + y * k)
        h = win32gui.WindowFromPoint((X, Y))
        pane = win.mv.pane_for(prof[self.t].directory)
        a = h
        while a and a != pane.hwnd:
            a = win32gui.GetParent(a)
        if not a:
            OS.misses.append((self.t, X, Y, win32gui.GetClassName(h), win32gui.GetWindowText(win32gui.GetAncestor(h, 2))[:40]))
        return X, Y

    def move(self, x, y, held=False):
        X, Y = self.pt(x, y); _send(0x0001, X, Y); pump(0.05)

    def down(self, x, y):
        X, Y = self.pt(x, y); _send(0x0001, X, Y); pump(0.08); _send(0x0002, X, Y); pump(0.05)

    def up(self, x, y):
        X, Y = self.pt(x, y); _send(0x0001, X, Y); pump(0.03); _send(0x0004, X, Y); pump(0.05)


class CDPM:
    def __init__(self, t):
        self.t = t
    def move(self, x, y, held=False):
        tab[self.t].mouse("mouseMoved", x, y, held)
    def down(self, x, y):
        tab[self.t].mouse("mousePressed", x, y)
    def up(self, x, y):
        tab[self.t].mouse("mouseReleased", x, y)


def click(m, c):
    if not c:
        raise RuntimeError("no target to click (button not on the page)")
    m.move(c[0], c[1]); pump(0.15); m.down(c[0], c[1]); pump(0.1); m.up(c[0], c[1])


def idle_ok(v):
    a = v.get("a") or {}
    return (a.get("state") == "idle" and a.get("timer") == "00:00" and not v.get("pill") and not v.get("paused") and not v.get("hasRestart")
            and not v.get("hasSend") and v.get("bg") == "rgb(155, 225, 93)" and not v.get("micHidden") and not v.get("rec") and v.get("nvis") == 1)


def idle_ev(v):
    return {k: v.get(k) for k in ("pill", "mode", "pillText", "paused", "hasRestart", "hasSend", "bg", "micHidden", "nvis", "all")} | \
           {k: (v.get("a") or {}).get(k) for k in ("state", "timer", "samples", "saved")}


def restart_flow(t, m, P):
    """hold -> release (Paused) -> Restart -> idle lime mic; hold -> lock -> Pause -> Restart -> idle; real input m."""
    v = V(t)
    if not v.get("host"):
        check(f"{P} voice UI present", False, v); return
    if isinstance(m, OS):
        pane = win.mv.pane_for(prof[t].directory)
        X, Y = m.pt(v["x"], v["y"])
        h = win32gui.WindowFromPoint((X, Y))
        check(f"{P} geometry", True, {"render": render_rect(t), "pane": win32gui.GetWindowRect(pane.hwnd), "main": win32gui.GetWindowRect(int(win.winId())),
              "mic_screen": (X, Y), "dpr": v.get("dpr"), "at_point": (win32gui.GetClassName(h), win32gui.GetWindowText(win32gui.GetAncestor(h, 2))[:50]),
              "screen": (u32.GetSystemMetrics(78), u32.GetSystemMetrics(79))})
    mx, my = v["x"], v["y"]
    m.move(mx - 30, my - 30); pump(0.3); m.move(mx - 3, my); pump(0.2); m.move(mx, my); pump(0.8)     # enter the tile, then hover
    h = V(t)
    check(f"{P} hover: 'Hold to record'", h.get("title") == "Hold to record" and float(h.get("hintOp") or 0) > 0.9, {k: h.get(k) for k in ("title", "hint", "hintOp")})
    m.down(mx, my)
    rec = wait(lambda: S(t) == "recording", 10, 0.1)
    r = V(t)
    check(f"{P} hold: recording + lock target 'Slide up to lock' visible", rec and r.get("lockShown") and r.get("lockHint") == "Slide up to lock",
          {"state": (r.get("a") or {}).get("state"), "hasLock": r.get("hasLock"), "lockShown": r.get("lockShown"), "hint": r.get("lockHint")})
    pump(2.2)
    m.up(mx, my)
    wait(lambda: S(t) == "paused", 6, 0.2); pump(1.2)
    p = V(t)
    check(f"{P} release -> Paused draft with Restart + Send", (p.get("a") or {}).get("state") == "paused" and p.get("hasRestart") and p.get("hasSend") and p.get("paused"),
          {"state": (p.get("a") or {}).get("state"), "time": p.get("time"), "pill": p.get("pillText")})
    tab[t].shot(f"{P[0]}_{m.__class__.__name__}_1_paused.png")
    click(m, p["restartC"]); pump(1.5)
    wait(lambda: (V(t).get("a") or {}).get("saved") in ("none", ""), 5, 0.3)
    i = V(t)
    m.move(i["x"], i["y"]); pump(0.8)
    i2 = V(t)
    check(f"{P} Restart (from Paused) -> plain idle lime mic: no pill / Paused / Restart / Send, timer 00:00, draft deleted, hover 'Hold to record'",
          idle_ok(i) and (i.get("a") or {}).get("samples") == "0" and (i.get("a") or {}).get("saved") in ("none", "") and i2.get("title") == "Hold to record"
          and float(i2.get("hintOp") or 0) > 0.9, idle_ev(i) | {"hover": i2.get("title"), "btn_events": (i.get("a") or {}).get("btn-ev")})
    tab[t].shot(f"{P[0]}_{m.__class__.__name__}_2_after_restart.png")
    # lock -> Pause -> Restart
    m.down(mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1); pump(1.0)
    if not V(t).get("lockC"):
        m.up(mx, my); pump(1.5)
        check(f"{P} lock target to drag into", False, "no lock target in this voice UI: lock / Pause steps skipped")
        return
    lx, ly = V(t)["lockC"]
    for k in range(1, 7):
        m.move(mx + (lx - mx) * k / 6, my + (ly - my) * k / 6, True); pump(0.08)
    pump(0.5)
    k1 = V(t)
    check(f"{P} drag up (button held) -> 'Locked'", (k1.get("a") or {}).get("locked") == "true" and k1.get("lockHint") == "Locked", {"locked": (k1.get("a") or {}).get("locked"), "hint": k1.get("lockHint")})
    m.up(lx, ly); pump(2.0)
    k2 = V(t)
    check(f"{P} release in lock -> still recording, red Pause instead of the mic", (k2.get("a") or {}).get("state") == "recording" and k2.get("pauseShown") and k2.get("micHidden"),
          {"state": (k2.get("a") or {}).get("state"), "pause": k2.get("pauseShown"), "restart_visible_in_locked": k2.get("hasRestart")})
    tab[t].shot(f"{P[0]}_{m.__class__.__name__}_3_locked.png")
    if k2.get("hasRestart"):
        click(m, k2["restartC"]); pump(1.5)
        check(f"{P} Restart from Locked -> idle", idle_ok(V(t)), idle_ev(V(t)))
    else:
        check(f"{P} Restart in Locked state", True, "not shown in Locked (only Send + Pause): Restart is reached after Pause", status="NOT RUN")
    click(m, k2["pauseC"]); wait(lambda: S(t) == "paused", 6, 0.2); pump(1.0)
    p2 = V(t)
    click(m, p2["restartC"]); pump(1.5)
    wait(lambda: (V(t).get("a") or {}).get("saved") in ("none", ""), 5, 0.3)
    j = V(t)
    check(f"{P} Locked -> Pause -> Restart -> plain idle lime mic", (p2.get("a") or {}).get("state") == "paused" and idle_ok(j) and (j.get("a") or {}).get("saved") in ("none", ""),
          idle_ev(j) | {"before": (p2.get("a") or {}).get("state")})
    tab[t].shot(f"{P[0]}_{m.__class__.__name__}_4_after_restart2.png")


WORLD_JS = r"""(()=>({inst:window.__hbmInst||'', loaded:window.__hbmLoaded||'', alive:typeof window.__hbmAlive==='function'?window.__hbmAlive():null,
 voice:typeof window.__hbmVoice==='function'?window.__hbmVoice():null, bot:typeof window.__hbmBot, retire:typeof window.__hbmRetireHosts, ogg:typeof window.__hbmOggOpus,
 stopped:document.documentElement.getAttribute('data-hbm-stopped')||''}))()"""


def worlds(t):
    """Every extension (isolated) world in the chat tab and what the bridge content script in it reports."""
    ctxs = []
    try:
        tab[t].events = []
        tab[t].call("Runtime.enable"); pump(1.0); tab[t].call("Runtime.evaluate", {"expression": "1"})
        for m in tab[t].events:
            if m.get("method") == "Runtime.executionContextCreated":
                c = m["params"]["context"]
                if (c.get("auxData") or {}).get("type") == "isolated":
                    ctxs.append((c["id"], c.get("name"), c.get("origin")))
        tab[t].call("Runtime.disable")
    except Exception as e:
        return {"err": str(e)}
    out = []
    for cid, name, origin in ctxs:
        r = tab[t].call("Runtime.evaluate", {"expression": WORLD_JS, "contextId": cid, "returnByValue": True})
        out.append({"name": name, "origin": origin, "v": ((r.get("result") or {}).get("result") or {}).get("value"), "exc": str((r.get("result") or {}).get("exceptionDetails", ""))[:200]})
    return out


def ready(t):
    return ctl.bridge_live(prof[t]) and bool(ctl.getnote.active_chat(prof[t])[0])


def mv_open():
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in (A, B)), 120)
    pump(4)
    return ok


code = 0
try:
    if PHASE == "old":
        for t in (A, B):
            ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"] + FAKE)
        ok = wait(lambda: ready(A) and ready(B), 180)
        check(f"old Manager: both copies launched, bridge {EXT} live", ok, {t: ctl.bridge_ver(prof[t]) for t in (A, B)})
        ok = mv_open()
        check("old Manager: Live Multi-View docked A + B", ok)
        for t in (A, B):
            tab[t] = Tab(t); wait(lambda: tab[t].open(), 60, 1)
        ok = wait(lambda: all(V(t).get("shown") for t in (A, B)), 60, 0.5)
        v = {t: V(t) for t in (A, B)}
        check("old Manager: old voice mic shown in both tiles (no lock target in the old script)", ok,
              {t: {k: v[t].get(k) for k in ("shown", "hasLock", "hasPauseBtn", "bg", "nav", "tOrigin")} for t in (A, B)})
        json.dump({t: {"tOrigin": v[t].get("tOrigin"), "ver": ctl.bridge_ver(prof[t])} for t in (A, B)}, open(os.path.join(OUT, "old_state.json"), "w"))
        for t in (A, B):
            tab[t].shot(f"old_{t}_page.png")
            tab[t].close()
        win.quit()          # as run.py --quit: Multi-View closes, every docked Cent window back to the desktop
        pump(3)
        check("old Manager quit; both Cent copies keep running", all(any(prof[t].data_dir.lower() in x for x in ours()) for t in (A, B)),
              len(ours()))
    elif PHASE == "mid":
        # an intermediate Manager (e.g. v1.0.23 = bridge 1.0.26) takes over the running Cents first, exactly like the
        # user's PC before this fix: it upgrades the bridge, the tile shows whatever UI that version ends up with
        ok = wait(lambda: all(ctl.bridge_ver(prof[t]) == EXT for t in (A, B)), 150)
        check(f"mid Manager: bridges upgraded to {EXT}", ok, {t: ctl.bridge_ver(prof[t]) for t in (A, B)})
        check("mid Manager: Live Multi-View docked A + B", mv_open())
        for t in (A, B):
            tab[t] = Tab(t); wait(lambda: tab[t].open(), 60, 1)
        wait(lambda: all(V(t).get("shown") for t in (A, B)), 60, 0.5); pump(3)
        v = {t: V(t) for t in (A, B)}
        check(f"mid Manager ({EXT}): voice UI in the tiles (evidence: lock target present?)", True,
              {t: {k: v[t].get(k) for k in ("shown", "hasLock", "hasPauseBtn", "nvis", "all")} for t in (A, B)})
        for t in (A, B):
            tab[t].shot(f"mid_{t}_page.png"); tab[t].close()
        win.quit(); pump(3)
        check("mid Manager quit; both Cent copies keep running", all(any(prof[t].data_dir.lower() in x for x in ours()) for t in (A, B)), len(ours()))
    elif PHASE == "probe":
        ctl.open_in(prof[B], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[B]}"] + FAKE)
        wait(lambda: ready(B), 180)
        tab[B] = Tab(B); wait(lambda: tab[B].open(), 60, 1); pump(8)
        enc = tab[B].ev(r"""(async()=>{const o={ua:navigator.userAgent, ae:typeof AudioEncoder, accept:(document.querySelector('input[type=file]')||{}).accept};
 const cfgs=[{codec:'opus',sampleRate:16000,numberOfChannels:1,bitrate:32000,opus:{application:'voip',signal:'voice',frameDuration:20000}},{codec:'opus',sampleRate:48000,numberOfChannels:1,bitrate:32000},{codec:'mp4a.40.2',sampleRate:16000,numberOfChannels:1,bitrate:48000}];
 o.sup=[]; if(o.ae==='function') for(const c of cfgs){try{const r=await AudioEncoder.isConfigSupported(c); o.sup.push([c.codec,c.sampleRate,r.supported, JSON.stringify(r.config.opus||{})]);}catch(e){o.sup.push([c.codec,c.sampleRate,'ERR '+e]);}}
 o.mr=['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].map(t=>[t,typeof MediaRecorder!=='undefined'&&MediaRecorder.isTypeSupported(t)]);
 o.play=['audio/ogg; codecs=opus','audio/webm; codecs=opus','audio/mp4; codecs=mp4a.40.2'].map(t=>[t,document.createElement('audio').canPlayType(t)]); return o;})()""")
        check("probe: Cent audio encoder support", True, enc)
        exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "upload_probe.py"), encoding="utf-8").read())
    else:
        old = json.load(open(os.path.join(OUT, "old_state.json")))
        seen = {A: [], B: []}
        def track():
            for t in (A, B):
                vv = ctl.bridge_ver(prof[t])
                if vv and (not seen[t] or seen[t][-1] != vv):
                    seen[t].append(vv)
            return all(seen[t] and seen[t][-1] == EXT for t in (A, B))
        t0 = time.time()
        ok = wait(track, 150, 0.2)
        check(f"new Manager: running old bridges upgraded to {EXT} by themselves (versions seen per profile)", ok and all(seen[t][0] != EXT for t in (A, B)),
              {"seen": seen, "secs": round(time.time() - t0, 1), "old": old})
        ok = mv_open()
        check("new Manager: Live Multi-View re-docked A + B (the same running Cents)", ok)
        for t in (A, B):
            tab[t] = Tab(t); wait(lambda: tab[t].open(), 60, 1)
        ok = wait(lambda: all(V(t).get("shown") and V(t).get("hasLock") is not None for t in (A, B)), 60, 0.5)
        v = {t: V(t) for t in (A, B)}
        check("the chat tabs were NOT reloaded (same page as under the old Manager)", all(v[t].get("tOrigin") == old[t]["tOrigin"] for t in (A, B)),
              {t: (v[t].get("tOrigin"), old[t]["tOrigin"]) for t in (A, B)})
        check(f"voice UI in both tiles is the new script after the upgrade: lock target + Pause button present, exactly one visible voice host, old host gone",
              all(v[t].get("hasLock") and v[t].get("hasPauseBtn") and v[t].get("nvis") == 1 and v[t].get("shown") for t in (A, B)),
              {t: {k: v[t].get(k) for k in ("shown", "hasLock", "hasPauseBtn", "nvis", "all")} for t in (A, B)})
        for t in (A, B):
            tab[t].shot(f"new_{t}_after_upgrade.png")
            check(f"debug {t}: bridge content-script worlds in the chat tab", True, worlds(t))
        restart_flow(A, OS(A), "A os-mouse")
        restart_flow(B, OS(B), "B os-mouse")
        restart_flow(A, CDPM(A), "A cdp-mouse")
        check("OS clicks all landed on the tile's own Cent window (WindowFromPoint)", not OS.misses, OS.misses[:6])
        for w in (win, win.mv):
            win32gui.SetWindowPos(win32gui.GetAncestor(int(w.winId()), 2), -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        check("real microphone hardware", True, "the PC has no microphone: fake capture WAV", status="NOT RUN")
        if PROBE:
            exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "upload_probe.py"), encoding="utf-8").read())
except Exception:
    import traceback
    tb = traceback.format_exc()
    print(tb, flush=True)
    check("harness ran to the end", False, tb[-1500:] + " | OS misses: " + str(OS.misses[:6]))
finally:
    n_pass = sum(1 for _, s in res if s == "PASS"); n_fail = sum(1 for _, s in res if s == "FAIL")
    print(f"SUMMARY {PHASE} {n_pass} PASS / {n_fail} FAIL / {len(res) - n_pass - n_fail} NOT RUN", flush=True)
    for t in tab.values():
        t.close()
    if PHASE not in ("old", "mid"):
        try:
            win.quit()
        except Exception:
            pass
        kill_ours()
    from ctypes import wintypes
    sys.stdout.flush(); sys.stderr.flush()
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.TerminateProcess(k.GetCurrentProcess(), 1 if n_fail else 0)
