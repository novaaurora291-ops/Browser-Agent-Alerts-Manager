"""Real Windows E2E for v1.0.22 Live Multi-View voice notes, on COPIES of the two approved signed-in test profiles
(D:\\hbm_ume\\fixed7 uma001 + umb001; the originals are only read). Isolated APPDATA / LOCALAPPDATA, bridge port 47990,
Multi-View QSettings in an .ini (never the registry). The tunnel PC has no microphone: A (umb001) gets Chrome's fake
capture device fed from a WAV (--use-fake-device-for-media-stream --use-file-for-fake-audio-capture); the mic permission
for hark.com is the copy's own Cent site setting (Allow / Block written into its Preferences before launch; CDP permission
overrides have no effect in Cent). Holds / releases / hovers are real input events in the
docked page (CDP Input.dispatchMouseEvent at the mic's position). The chats are read over CDP (the Manager never uses
CDP). Approved Hark traffic only: exactly ONE voice note into A's chat; B (uma001, monthly limit reached) gets none.
  A: hover "Hold to record"; hold -> recording UI; release -> Paused, nothing sent; Restart -> 00:00 + audio gone;
     hold / release / hold (resume) / release -> one draft, time = sum of parts; Send after the chat URL changed ->
     error on A only, draft kept, nothing sent; back to the chat -> Send -> exactly one playable note in A's captured
     chat (audio duration ~ draft), none in B.
  B: permission denied -> error on B only; draft + Send into the limit-locked chat -> error, draft kept, nothing sent;
     relaunched WITHOUT a fake device -> "No microphone found" (the PC's real state).
usage: python voice_note_e2e.py <code_root> <out_dir>"""
import json, os, re, shutil, subprocess, sys, time, base64, datetime, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
FIX = r"D:\hbm_ume\fixed7\profiles"
A, B = "umb001", "uma001"
SRC = {A: os.path.join(FIX, "umb001"), B: os.path.join(FIX, "uma001")}
NAMES = {A: "voice A (umb001)", B: "voice B (uma001)"}
CDP = {A: 9371, B: 9372}
WAV = r"D:\hbm22_test\fake_mic.wav"
FAKE = ["--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={WAV}"]
PROF = os.path.join(OUT, "profiles")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
sys.path.insert(0, ROOT)
PORT = 47990
import psutil, win32gui, websocket
from PIL import ImageGrab, Image

LOGF = os.path.join(OUT, "checks.jsonl")
res = []
def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:4000]}, ensure_ascii=False) + "\n")


def ours():
    out = []
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                out.append(x)
        except Exception:
            pass
    return out


def kill_ours(sub=None):
    for x in ours():
        try:
            if sub is None or sub.lower() in " ".join(x.cmdline()).lower():
                x.kill()
        except Exception:
            pass


def mic_site(tag, allow):
    """Cent's own per-site microphone setting for hark.com in the (closed) test copy: 1 = Allow, 2 = Block."""
    pth = os.path.join(PROF, tag, "Default", "Preferences")
    d = json.load(open(pth, encoding="utf-8"))
    ex = d.setdefault("profile", {}).setdefault("content_settings", {}).setdefault("exceptions", {})
    ex["media_stream_mic"] = {"https://hark.com:443,*": {"last_modified": str(int(time.time() * 1e6) + 11644473600000000), "setting": 1 if allow else 2}}
    json.dump(d, open(pth, "w", encoding="utf-8"))


busy = [v for v in SRC.values() if any(v.lower() in " ".join(x.info["cmdline"] or []).lower()
        for x in psutil.process_iter(["cmdline"]) if x.info.get("cmdline"))]
if busy:
    print("NOT RUN: a source profile is open (not touched):", busy, flush=True)
    os._exit(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")
_mem = {}
def _setsec(n, v):
    _mem[n] = v
    json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
for t, s in SRC.items():
    shutil.copytree(s, os.path.join(PROF, t), ignore=skip)
mic_site(A, True)
mic_site(B, False)          # B starts with hark.com's mic BLOCKED (permission denied test), allowed later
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
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
prof = {p.tag: p for p in ctl.profiles}


import time as _t
def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); _t.sleep(0.02)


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
    """One CDP session on a profile's Hark chat tab (kept open: Input events + evaluate)."""
    def __init__(self, tag):
        self.tag = tag
        self.ws = None
        self.i = 0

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
        """The CDP round trip runs in a worker thread while this (Qt) thread keeps pumping events: a docked Cent
        window is a native child of the Manager, so a press in it (focus / capture) sends synchronous window
        messages to this thread; blocking here in recv() would deadlock both processes."""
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

    def mouse(self, kind, x, y):
        return self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left" if kind != "mouseMoved" else "none",
                                                      "buttons": 1 if kind == "mousePressed" else 0, "clickCount": 1 if kind != "mouseMoved" else 0})

    def shot(self, name):
        r = self.call("Page.captureScreenshot", {"format": "png"})
        open(os.path.join(OUT, name), "wb").write(base64.b64decode(r["result"]["data"]))


def browser_call(tag, m, p):
    v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP[tag]}/json/version", timeout=5))
    ws = websocket.create_connection(v["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": m, "params": p}))
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == 1:
                return r
    finally:
        ws.close()




VN = r"""(()=>{const h=document.getElementById('hbm-voice-note'); if(!h) return {host:false};
const sr=h.shadowRoot, q=s=>sr.querySelector(s), mic=q('.mic'), r=mic.getBoundingClientRect(), pill=q('.pill'), err=q('.err'), hint=q('.hint');
const a={}; for(const k of h.getAttributeNames()) if(k.startsWith('data-')) a[k.slice(5)]=h.getAttribute(k);
const bg=getComputedStyle(mic).backgroundColor;
return {host:true, shown:h.style.display==='block', x:r.left+r.width/2, y:r.top+r.height/2, w:r.width, bg, rec:mic.classList.contains('rec'),
 title:mic.title, hint:hint.textContent, hintOp:getComputedStyle(hint).opacity, hintDisp:getComputedStyle(hint).display, pill:!pill.hidden, mode:pill.getAttribute('data-mode'),
 pillText:pill.innerText, time:(q('.pill .time')||{}).textContent||'', sub:(q('.pill .sub')||{}).textContent||'', hasSend:!!q('.pill .send'),
 hasRestart:!!q('.pill .restart'), hasDot:!!q('.pill .dot'), hasWave:!!q('.pill canvas'), hasPlay:!!q('.pill .play'), okMark:(q('.pill .ok')||{}).textContent||'',
 errShown:!err.hidden, errText:err.textContent, a, url:location.href.split('#')[0]};})()"""
CHAT = r"""(()=>{const l=document.querySelector('[data-testid=message-list]'); if(!l) return null;
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
return {url:location.href.split('#')[0], n:es.length, ids:es.map(e=>e.getAttribute('data-message-id')||''),
 voice:es.map(e=>{const c=e.querySelector('[data-attachment-file]'); return c?{id:e.getAttribute('data-message-id')||'', name:c.getAttribute('aria-label').replace('Open preview for ','')}:null}).filter(x=>x&&/^voice-note-/.test(x.name)),
 composer:(document.querySelector('textarea[data-testid=chat-input]')||{}).value||'', chips:[...document.querySelectorAll('[data-testid=carousel] [aria-label^="Open preview for "]')].map(x=>x.getAttribute('aria-label'))};})()"""
PLAY = r"""(async(name)=>{const l=document.querySelector('[data-testid=message-list]');
const c=[...l.querySelectorAll('[data-attachment-file]')].find(x=>x.getAttribute('aria-label')==='Open preview for '+name); if(!c) return {err:'chip not found'};
c.click(); let a=null; for(let i=0;i<40&&!a;i++){await new Promise(r=>setTimeout(r,250)); a=document.querySelector('[role=dialog] audio');}
if(!a) return {err:'no audio element in the preview'};
for(let i=0;i<40&&!(a.readyState>=1&&isFinite(a.duration)&&a.duration>0);i++) await new Promise(r=>setTimeout(r,250));
const out={src:a.currentSrc.replace(/^https:\/\/hark\.com/,''), dur:a.duration, rs:a.readyState, controls:a.controls, err:a.error&&a.error.code};
a.muted=true; try{await a.play(); out.played=true;}catch(e){out.played=false; out.playErr=String(e);}
await new Promise(r=>setTimeout(r,1500)); out.cur=a.currentTime; a.pause();
document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})); await new Promise(r=>setTimeout(r,500));
out.closed=!document.querySelector('[role=dialog] audio'); return out;})"""


def screen_shot(name, pane=None):
    """The Multi-View (or one tile) as on screen: docked Cent windows are native, so grab the screen pixels."""
    pump(0.3)
    mv = win.mv
    w = pane or mv
    tl = w.mapToGlobal(w.rect().topLeft()); br = w.mapToGlobal(w.rect().bottomRight())
    k = mv.devicePixelRatioF()
    box = (int(tl.x() * k), int(tl.y() * k), int(br.x() * k), int(br.y() * k))
    ImageGrab.grab(bbox=box, all_screens=True).convert("RGB").save(os.path.join(OUT, name))
    return box


def ready(tag):
    return ctl.bridge_live(prof[tag]) and bool(ctl.getnote.active_chat(prof[tag])[0])


tab = {A: Tab(A), B: Tab(B)}


def relaunch_b(extra, allow):
    """End ONLY B's test Cent (its own copy's processes), set its hark.com mic setting, start it again docked."""
    tab[B].close()
    kill_ours(os.path.join(PROF, B))
    wait(lambda: not any(os.path.join(PROF, B).lower() in " ".join(x.cmdline()).lower() for x in ours()), 30, 0.5)
    pump(3)
    mic_site(B, allow)
    ctl.open_in(prof[B], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[B]}"] + list(extra))
    ok = wait(lambda: ready(B), 150)
    wait(lambda: tab[B].open(), 60, 1)
    ok = ok and wait(lambda: (tab[B].ev(VN) or {}).get("shown"), 120, 0.5)
    print("relaunch B", extra, allow, ok, flush=True)
    return ok


pump(3)
try:
    # ---------------- launch + Multi-View ----------------
    for t in SRC:
        ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"] + FAKE)
    ok = wait(lambda: all(ready(t) for t in SRC), 180)
    check("A + B signed-in Cent copies launched (fake capture WAV), bridge 1.0.25 live, a Hark chat tab each", ok,
          {t: (ctl.bridge_live(prof[t]), (ctl.state.get(prof[t].directory) or {}).get("ver"), ctl.getnote.active_chat(prof[t])) for t in SRC})
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in SRC), 90)
    mv = win.mv
    pump(4)
    check("Live Multi-View: A + B docked tiles", ok, [(p.dir, p.hwnd) for p in mv.panes])
    pane = {t: mv.pane_for(prof[t].directory) for t in SRC}
    for t in SRC:
        wait(lambda: tab[t].open(), 30, 1)
    ok = wait(lambda: all((tab[t].ev(VN) or {}).get("shown") for t in SRC), 60, 0.5)
    vs = {t: tab[t].ev(VN) for t in SRC}
    check("mic shown in both tiles (Multi-View tile = bridge 'bot' ON), lime, right above the composer", ok and all(v.get("bg") == "rgb(155, 225, 93)" for v in vs.values()),
          {t: {k: vs[t].get(k) for k in ("shown", "bg", "x", "y", "w")} for t in SRC})
    c0 = {t: tab[t].ev(CHAT) for t in SRC}
    print("chats before", {t: (c0[t] or {}).get("url") for t in SRC}, {t: len((c0[t] or {}).get("voice") or []) for t in SRC}, flush=True)
    screen_shot("v22_01_multiview_mics.png")
    # ---------------- hover ----------------
    v = vs[A]
    tab[A].mouse("mouseMoved", v["x"], v["y"]); pump(0.6)
    h = tab[A].ev(VN)
    check("hover A's mic: 'Hold to record' label visible + tooltip", h["title"] == "Hold to record" and h["hint"] == "Hold to record" and float(h["hintOp"]) > 0.9,
          {k: h[k] for k in ("title", "hint", "hintOp")})
    screen_shot("v22_02_hover_hold_to_record.png", pane[A]); tab[A].shot("v22_02_hover_page_A.png")
    # ---------------- hold -> recording, release -> paused (nothing sent) ----------------
    t0 = time.time(); tab[A].mouse("mousePressed", v["x"], v["y"])
    wait(lambda: tab[A].ev(VN)["a"].get("state") == "recording", 8, 0.2)
    pump(2.2)
    r1 = tab[A].ev(VN)
    screen_shot("v22_03_recording_A.png", pane[A]); tab[A].shot("v22_03_recording_page_A.png")
    r1b = tab[A].ev(VN)
    check("hold: recording = red mic, red dot, live waveform, timer running, 'Release to pause'",
          r1["a"]["state"] == "recording" and r1["rec"] and r1["hasDot"] and r1["hasWave"] and r1["sub"] == "Release to pause" and r1b["time"] >= "00:02" and r1["bg"] == "rgb(239, 68, 68)",
          {k: r1[k] for k in ("rec", "bg", "time", "sub", "hasDot", "hasWave")} | {"later": r1b["time"]})
    check("first hold captured A's profile ID + the chat URL", r1["a"].get("tag") == A and r1["a"].get("url") == (c0[A] or {}).get("url"), {"tag": r1["a"].get("tag"), "url": r1["a"].get("url")})
    tab[A].mouse("mouseReleased", v["x"], v["y"]); held1 = time.time() - t0
    wait(lambda: tab[A].ev(VN)["a"].get("state") == "paused", 5, 0.2)
    pump(3)
    p1 = tab[A].ev(VN); ca = tab[A].ev(CHAT)
    check("release: Paused draft ('Paused' + timer, Restart + green Send), NOTHING sent (chat unchanged, composer empty)",
          p1["a"]["state"] == "paused" and "Paused" in p1["pillText"] and p1["hasSend"] and p1["hasRestart"] and ca["ids"] == c0[A]["ids"] and not ca["chips"] and not ca["composer"],
          {"dur": p1["a"].get("dur"), "time": p1["time"], "held_s": round(held1, 2), "new_msgs": len(set(ca["ids"]) - set(c0[A]["ids"]))})
    tab[A].mouse("mouseMoved", v["x"], v["y"]); pump(0.6)
    ph = tab[A].ev(VN)
    check("paused + hover: tooltip 'Hold to resume', hover label hidden (never covers Restart / Send)", ph["title"] == "Hold to resume" and ph["hintDisp"] == "none"
          and ph["sub"] == "Hold mic to resume", {k: ph[k] for k in ("title", "hintDisp", "sub")})
    screen_shot("v22_04_paused_A.png", pane[A]); tab[A].shot("v22_04_paused_page_A.png")
    # ---------------- Restart ----------------
    sx = tab[A].ev("(()=>{const b=document.getElementById('hbm-voice-note').shadowRoot.querySelector('.pill .restart').getBoundingClientRect(); return [b.left+b.width/2,b.top+b.height/2]})()")
    tab[A].mouse("mousePressed", *sx); tab[A].mouse("mouseReleased", *sx); pump(0.5)
    rr = tab[A].ev(VN)
    check("Restart: draft cleared (state idle, 0 samples, capture cleared, no pill)", rr["a"]["state"] == "idle" and rr["a"]["samples"] == "0" and not rr["pill"] and rr["a"]["tag"] == "",
          rr["a"])
    tab[A].mouse("mousePressed", v["x"], v["y"]); wait(lambda: tab[A].ev(VN)["a"].get("state") == "recording", 8, 0.1)
    rz = tab[A].ev(VN)
    check("after Restart the next hold starts at 00:00", rz["time"] == "00:00" and rz["a"]["dur"] == "0", rz["time"])
    pump(3.0)
    tab[A].mouse("mouseReleased", v["x"], v["y"]); wait(lambda: tab[A].ev(VN)["a"].get("state") == "paused", 5, 0.2)
    s1 = tab[A].ev(VN); d1 = float(s1["a"]["dur"])
    # ---------------- resume ----------------
    tab[A].mouse("mousePressed", v["x"], v["y"]); wait(lambda: tab[A].ev(VN)["a"].get("state") == "recording", 8, 0.1)
    rs = tab[A].ev(VN)
    check("hold again = resume: timer continues from the paused time (same capture)", rs["time"] == s1["time"] and rs["a"]["tag"] == A and rs["a"]["url"] == s1["a"]["url"],
          {"paused": s1["time"], "resumed_at": rs["time"]})
    pump(2.0)
    tab[A].mouse("mouseReleased", v["x"], v["y"]); wait(lambda: tab[A].ev(VN)["a"].get("state") == "paused", 5, 0.2)
    s2 = tab[A].ev(VN); d2 = float(s2["a"]["dur"]) - d1
    samples = int(s2["a"]["samples"])
    check("resume appended: 2 parts, draft time = part1 + part2 = WAV samples / 16000", s2["a"]["segs"] == "2" and abs(float(s2["a"]["dur"]) - samples / 16000) < 0.01
          and 2.5 < d1 < 4.0 and 1.5 < d2 < 3.0, {"part1": d1, "part2": round(d2, 3), "total": s2["a"]["dur"], "samples": samples, "timer": s2["time"]})
    total = float(s2["a"]["dur"])
    # ---------------- send failure: chat changed (A only), draft kept ----------------
    url_a = c0[A]["url"]
    tab[A].ev("history.pushState({}, '', '/chat?hbm-e2e=elsewhere')")
    sb = tab[A].ev("(()=>{const b=document.getElementById('hbm-voice-note').shadowRoot.querySelector('.pill .send').getBoundingClientRect(); return [b.left+b.width/2,b.top+b.height/2]})()")
    tab[A].mouse("mousePressed", *sb); tab[A].mouse("mouseReleased", *sb)
    wait(lambda: tab[A].ev(VN)["errShown"], 10, 0.2)
    fe = tab[A].ev(VN); ca = tab[A].ev(CHAT); fb = tab[B].ev(VN)
    check("Send after A's chat changed: red error on A's tile only, draft kept, nothing attached or sent",
          fe["a"]["state"] == "paused" and fe["errShown"] and "Chat changed" in fe["errText"] and fe["a"]["dur"] == s2["a"]["dur"] and fe["a"]["samples"] == str(samples)
          and ca["ids"] == c0[A]["ids"] and not ca["chips"] and not fb["errShown"], {"err": fe["errText"], "B_err": fb["errText"]})
    screen_shot("v22_05_send_error_A.png", pane[A]); tab[A].shot("v22_05_send_error_page_A.png")
    tab[A].ev(f"history.replaceState({{}}, '', {json.dumps(url_a.replace('https://hark.com', ''))})")
    pump(0.5)
    # ---------------- Send (exactly once) ----------------
    cb = tab[B].ev(CHAT)
    tab[A].mouse("mousePressed", *sb); tab[A].mouse("mouseReleased", *sb)
    tab[A].mouse("mousePressed", *sb); tab[A].mouse("mouseReleased", *sb)      # a double click
    pump(0.3)
    sending = tab[A].ev(VN)["a"]["state"]
    ok = wait(lambda: tab[A].ev(VN)["a"].get("state") in ("sent", "paused") and tab[A].ev(VN)["a"].get("state") != "sending", 90, 0.5)
    sv = tab[A].ev(VN)
    screen_shot("v22_06_sent_A.png", pane[A]); tab[A].shot("v22_06_sent_page_A.png")
    pump(5)
    ca = tab[A].ev(CHAT); cbb = tab[B].ev(CHAT)
    newv = [x for x in ca["voice"] if x["id"] not in c0[A]["ids"]]
    check("Send: 'Sending…' then sent pill (play button, waveform, duration, ✓)", sending == "sending" and sv["a"]["state"] == "sent" and sv["hasPlay"] and sv["hasWave"] and sv["okMark"] == "✓",
          {"state": sv["a"]["state"], "time": sv["time"], "err": sv["errText"]})
    check("exactly ONE voice note posted in A's captured chat (its message id + file name), double click sent nothing extra",
          len(newv) == 1 and newv[0]["id"] == sv["a"]["sent-msg"] and newv[0]["name"] == sv["a"]["sent-name"] and ca["url"] == url_a and not ca["chips"],
          {"new_voice": newv, "sent_msg": sv["a"].get("sent-msg"), "chat": ca["url"]})
    check("B's chat got none of A's note (no new messages at all in B)", cbb["ids"] == cb["ids"] and not any(x["name"] == sv["a"]["sent-name"] for x in cbb["voice"]),
          {"B_new": list(set(cbb["ids"]) - set(cb["ids"]))})
    vl = [r for tg, r in ctl.voice_log if tg == A and r.get("ok")]
    check("Manager got the bridge report for A (voice_result ok, same msg id + chat)", len(vl) == 1 and vl[0].get("msgId") == sv["a"]["sent-msg"] and vl[0].get("url") == url_a,
          [(tg, {k: r.get(k) for k in ("ok", "msgId", "url", "dur", "segs", "err")}) for tg, r in ctl.voice_log])
    if newv:
        pl = tab[A].ev(PLAY + f"({json.dumps(newv[0]['name'])})")
        check("the note is playable in Hark: preview <audio controls>, duration ~ draft time, play() runs",
              isinstance(pl, dict) and pl.get("controls") and pl.get("dur", 0) > 0 and abs(pl.get("dur", 0) - total) < 0.4 and pl.get("played") and pl.get("cur", 0) > 0.3 and not pl.get("err"),
              {"draft_s": total, **(pl or {})})
    tab[A].shot("v22_07_after_play_page_A.png")
    # ---------------- B: permission denied ----------------
    vb = tab[B].ev(VN)
    tab[B].mouse("mousePressed", vb["x"], vb["y"]); pump(1.5); tab[B].mouse("mouseReleased", vb["x"], vb["y"])
    wait(lambda: tab[B].ev(VN)["errShown"], 10, 0.2)
    be = tab[B].ev(VN); ae = tab[A].ev(VN)
    check("B: mic permission denied -> red error on B's tile only, nothing recorded", be["errShown"] and "permission denied" in be["errText"].lower() and be["a"]["state"] == "idle"
          and not ae["errShown"], {"B": be["errText"], "A_err": ae["errText"]})
    screen_shot("v22_08_permission_denied_B.png", pane[B]); tab[B].shot("v22_08_permission_denied_page_B.png")
    # ---------------- B: send into the limit-locked chat ----------------
    relaunch_b(FAKE, True)                 # hark.com mic allowed now, fake capture WAV
    vb = tab[B].ev(VN)
    wait(lambda: tab[B].ev(CHAT) is not None and len(tab[B].ev(CHAT)["ids"]) > 0, 60, 1)    # B's chat list rendered
    pump(3)
    cb0 = tab[B].ev(CHAT)
    tab[B].mouse("mousePressed", vb["x"], vb["y"]); wait(lambda: tab[B].ev(VN)["a"].get("state") == "recording", 8, 0.1); pump(1.5)
    tab[B].mouse("mouseReleased", vb["x"], vb["y"]); wait(lambda: tab[B].ev(VN)["a"].get("state") == "paused", 5, 0.2)
    pb = tab[B].ev(VN)
    sbb = tab[B].ev("(()=>{const b=document.getElementById('hbm-voice-note').shadowRoot.querySelector('.pill .send').getBoundingClientRect(); return [b.left+b.width/2,b.top+b.height/2]})()")
    tab[B].mouse("mousePressed", *sbb); tab[B].mouse("mouseReleased", *sbb)
    wait(lambda: tab[B].ev(VN)["a"].get("state") == "paused" and tab[B].ev(VN)["errShown"], 30, 0.3)
    pump(3)
    bl = tab[B].ev(VN); cb1 = tab[B].ev(CHAT) or {"voice": None, "ids": [], "chips": [], "composer": ""}
    cb0 = cb0 or {"voice": "B chat list not rendered", "ids": []}
    check("B: Send into the limit-locked chat -> error on B, draft kept, nothing sent", bl["a"]["state"] == "paused" and bl["errShown"] and "limit" in bl["errText"]
          and bl["a"]["dur"] == pb["a"]["dur"] and float(pb["a"]["dur"]) > 1 and cb1["voice"] == cb0["voice"] and not cb1["chips"] and not cb1["composer"],
          {"err": bl["errText"], "dur": bl["a"]["dur"], "captured": bl["a"]["tag"], "voice_notes_in_B": len(cb1["voice"]),
           "list_ids_added": [x for x in cb1["ids"] if x not in cb0["ids"]], "list_ids_gone": [x for x in cb0["ids"] if x not in cb1["ids"]]})
    screen_shot("v22_09_limit_error_B.png", mv.pane_for(prof[B].directory)); tab[B].shot("v22_09_limit_error_page_B.png")
    ca2 = tab[A].ev(CHAT)
    check("A's chat still has exactly the one note (B's tries did not touch A)", [x for x in ca2["voice"] if x["id"] not in c0[A]["ids"]] == newv, len(ca2["voice"]))
    screen_shot("v22_10_multiview_end.png")
    try:
        mv.grab().save(os.path.join(OUT, "v22_10_multiview_wingrab.png"))
    except Exception as e:
        print("win.grab", e)
    # ---------------- B relaunched without a fake device: the PC's real 'no microphone' ----------------
    relaunch_b([], True)
    vb = tab[B].ev(VN)
    if vb.get("shown"):
        tab[B].mouse("mousePressed", vb["x"], vb["y"]); pump(1.5); tab[B].mouse("mouseReleased", vb["x"], vb["y"])
        wait(lambda: tab[B].ev(VN)["errShown"], 10, 0.2)
        bn = tab[B].ev(VN)
        check("B without a capture device (this PC has no mic): 'No microphone found' on B's tile, nothing recorded",
              bn["errShown"] and "No microphone" in bn["errText"] and bn["a"]["state"] == "idle", bn["errText"])
        screen_shot("v22_11_no_mic_B.png", mv.pane_for(prof[B].directory)); tab[B].shot("v22_11_no_mic_page_B.png")
    else:
        check("B without a capture device: 'No microphone found'", False, "mic not shown after relaunch", )
    check("real microphone hardware", True, "the tunnel PC has no microphone (no dshow audio device): real-mic recording NOT RUN", status="NOT RUN")
except Exception:
    import traceback
    tb = traceback.format_exc()
    print(tb, flush=True)
    check("harness ran to the end", False, tb[-1500:])
finally:
    n_pass = sum(1 for _, s in res if s == "PASS"); n_fail = sum(1 for _, s in res if s == "FAIL")
    print(f"SUMMARY {n_pass} PASS / {n_fail} FAIL / {len(res) - n_pass - n_fail} NOT RUN", flush=True)
    for t in tab.values():
        t.close()
    try:
        win.quit() if hasattr(win, "quit") else None
    except Exception:
        pass
    kill_ours()
    import ctypes
    from ctypes import wintypes
    sys.stdout.flush(); sys.stderr.flush()
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.TerminateProcess(k.GetCurrentProcess(), 1 if n_fail else 0)
    os._exit(1 if n_fail else 0)
