"""Real Windows E2E for v1.0.23 + v1.0.24 (Opus .ogg notes, size in MB, long note, busy agent) Live Multi-View voice notes: slide up to lock, the local draft preview and the
auto-saved draft, on COPIES of approved signed-in test profiles (D:\\hbm_ume\\fixed7 umb001 / uma001; when uma001's chat
is still usage-limit-locked, a copy of D:\\hbm_refe\\run3 ref-e2e (test account) is used instead). The originals are only
read. Isolated APPDATA / LOCALAPPDATA, bridge port 47991, Multi-View QSettings in an .ini (never the registry), Chrome's
fake capture device fed from a WAV (the tunnel PC has no microphone). Holds / drags / releases / clicks are real input
events in the docked pages (CDP Input.dispatchMouseEvent); chats are read over CDP. Approved Hark traffic only: exactly
ONE voice note into each test profile's own chat.
Per profile: hover; hold -> lock target "Slide up to lock"; normal release -> Paused, nothing sent; preview play then
Restart -> playback stops, 00:00; hold + drag up -> "Locked"; release -> still recording (timer + waveform), red Pause
instead of the mic; Pause -> Paused; preview play (time advances, icon Pause) / pause (icon Play), nothing sent; preview
then hold -> playback stops, resume continues the timer; drag into + out of the lock zone then release -> pause; reload ->
draft restored Paused (timer, audio), preview plays it, resume appends; other chat -> no draft; failed send (text in the
box) -> error, draft kept, reload restores it; Send -> exactly one playable note (duration ~ draft) in the captured chat,
none in the other profile, saved draft cleared (reload shows none).
usage: python voice_note_e2e.py <code_root> <out_dir>"""
import json, os, re, shutil, subprocess, sys, time, base64, datetime, urllib.request, hashlib
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
FIX = r"D:\hbm_ume\fixed7\profiles"
A, B0, B1 = "umb001", "uma001", "refe01"
SRC = {A: os.path.join(FIX, "umb001"), B0: os.path.join(FIX, "uma001"), B1: r"D:\hbm_refe\run3\profiles\ref-e2e_058fb6"}
NAMES = {A: "voice A (umb001)", B0: "voice B (uma001)", B1: "voice B (refe)"}
CDP = {A: 9394, B0: 9395, B1: 9396}
WAV = os.environ.get("HBM_FAKE_WAV") or r"D:\hbm24_test\fake_mic.wav"
FAKE = ["--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={WAV}"]
PROF = os.path.join(OUT, "profiles")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
sys.path.insert(0, ROOT)
PORT = 47993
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
for t in SRC:
    mic_site(t, True)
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





VN = r"""(()=>{const h=document.getElementById('hbm-vnote'); if(!h) return {host:false};
const sr=h.shadowRoot, q=s=>sr.querySelector(s), mic=q('.mic'), r=mic.getBoundingClientRect(), pill=q('.pill'), err=q('.err'), hint=q('.hint');
const lk=q('.lock'), pb=q('.pausebtn'), pv=q('.pill .pv'), cv=q('.pill canvas');
const a={}; for(const k of h.getAttributeNames()) if(k.startsWith('data-')) a[k.slice(5)]=h.getAttribute(k);
const box=e=>{if(!e) return null; const b=e.getBoundingClientRect(); return b.width? [b.left+b.width/2,b.top+b.height/2]:null;};
let wave=''; try{ wave=cv? cv.toDataURL().slice(-400):''; }catch(e){}
return {host:true, shown:h.style.display==='block', x:r.left+r.width/2, y:r.top+r.height/2, w:r.width, bg:getComputedStyle(mic).backgroundColor, rec:mic.classList.contains('rec'),
 title:mic.title, hint:hint.textContent, hintOp:getComputedStyle(hint).opacity, pill:!pill.hidden, mode:pill.getAttribute('data-mode'),
 pillText:pill.innerText, time:(q('.pill .time')||{}).textContent||'', sub:(q('.pill .sub')||{}).textContent||'', hasSend:!!q('.pill .send'),
 hasRestart:!!q('.pill .restart'), hasDot:!!q('.pill .dot'), hasWave:!!cv, hasPlay:!!q('.pill .play'), okMark:(q('.pill .ok')||{}).textContent||'',
 errShown:!err.hidden, errText:err.textContent, a, url:location.href.split('#')[0],
 lockShown:!lk.hidden, lockHint:q('.lockhint').textContent, lockArmed:lk.classList.contains('armed'), lockC:box(lk), micHidden:mic.hidden,
 pauseShown:!pb.hidden, pauseC:box(pb), pauseTitle:pb.title, pauseBg:getComputedStyle(pb).backgroundColor, pvC:box(pv), pvTitle:pv?pv.title:'',
 sendC:box(q('.pill .send')), restartC:box(q('.pill .restart')), wave, size:(q('.pill .size')||{}).textContent||''};})()"""
CHAT = r"""(()=>{const l=document.querySelector('[data-testid=message-list]'); if(!l) return null;
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
const ta=document.querySelector('textarea[data-testid=chat-input]');
return {url:location.href.split('#')[0], n:es.length, ids:es.map(e=>e.getAttribute('data-message-id')||''),
 voice:es.map(e=>{const c=e.querySelector('[data-attachment-file]'); return c?{id:e.getAttribute('data-message-id')||'', name:c.getAttribute('aria-label').replace('Open preview for ','')}:null}).filter(x=>x&&/^voice-note-/.test(x.name)),
 composer:(ta||{}).value||'', locked:!!ta&&(ta.disabled||ta.readOnly||!!ta.closest('[inert],[aria-disabled=true],fieldset[disabled]')),
 limit:/reached your (daily |weekly |monthly |usage )*limit/i.test(document.body.innerText||''),
 chips:[...document.querySelectorAll('[data-testid=carousel] [aria-label^="Open preview for "]')].map(x=>x.getAttribute('aria-label'))};})()"""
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




def secs(t):
    try:
        m, s = t.split(":"); return int(m) * 60 + int(s)
    except Exception:
        return -1


def sz_fmt(b):
    mb = (b or 0) / 1048576
    return "0.00 MB" if mb <= 0 else (f"{mb:.2f}" if mb < 1 else f"{mb:.1f}" if mb < 10 else str(round(mb))) + " MB"


def fmt(x):
    x = int(x); return f"{x // 60:02d}:{x % 60:02d}"


tab = {}
prof_used = {}


def drag(self, x, y):
    return self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "left", "buttons": 1})
Tab.drag = drag


def V(t):
    try:
        return tab[t].ev(VN) or {}
    except Exception:
        return {}


def S(t):
    return (V(t).get("a") or {}).get("state")


def C(t):
    try:
        return tab[t].ev(CHAT)
    except Exception:
        return None


def click_at(t, c):
    tab[t].mouse("mousePressed", c[0], c[1]); tab[t].mouse("mouseReleased", c[0], c[1])


def grabs(name, t):
    """win.grab() of the Manager window + the Multi-View, the screen pixels of the tile, and the page itself."""
    try:
        win.grab().save(os.path.join(OUT, name + "_wingrab.png"))
        if win.mv:
            win.mv.grab().save(os.path.join(OUT, name + "_mvgrab.png"))
    except Exception as e:
        print("grab", e, flush=True)
    try:
        screen_shot(name + "_screen.png", win.mv.pane_for(prof[t].directory))
    except Exception as e:
        print("screen", e, flush=True)
    try:
        tab[t].shot(name + "_page.png")
    except Exception as e:
        print("page shot", e, flush=True)


def reload_tab(t, url=None):
    try:
        if url:
            tab[t].call("Page.navigate", {"url": url})
        else:
            tab[t].call("Page.reload", {"ignoreCache": False})
    except Exception as e:
        print("reload", e, flush=True)
    pump(3)
    wait(lambda: tab[t].open(), 40, 1)
    ok = wait(lambda: V(t).get("shown") and C(t) is not None, 90, 0.5)
    pump(2.5)                                  # the bridge's who + restore
    return ok


def launch(t):
    ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"] + FAKE)


def clear_composer(t):
    tab[t].ev("(()=>{const t=document.querySelector('textarea[data-testid=chat-input]'); if(t){t.focus(); t.select();} return !!t})()")
    for _ in range(3):
        tab[t].call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
        tab[t].call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
        pump(0.2)
        if not (C(t) or {}).get("composer"):
            return True
        tab[t].ev("(()=>{const t=document.querySelector('textarea[data-testid=chat-input]'); t.focus(); t.select(); return 1})()")
    return not (C(t) or {}).get("composer")


OBS = None          # uma001: a DIFFERENT Hark account (limit-locked), kept open as an observer that must never get a note
USERS = {}          # tag -> Hark user id (from the /api/files/<user>/<file> path of its own note)


def run_profile(t, other, P):
    """The whole v1.0.23 flow on one profile's tile; P is the check-name prefix."""
    c0 = C(t); o0 = C(other)
    url0 = c0["url"]
    v = V(t); mx, my = v["x"], v["y"]
    # ---- hover + normal hold / release (pauses, nothing sent) ----
    tab[t].mouse("mouseMoved", mx, my); pump(0.6)
    h = V(t)
    check(f"{P} hover: 'Hold to record'", h["title"] == "Hold to record" and float(h["hintOp"]) > 0.9, {k: h[k] for k in ("title", "hint", "hintOp")})
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1)
    r = V(t)
    check(f"{P} hold: recording + lock target 🔒 above the mic with 'Slide up to lock'", r["a"]["state"] == "recording" and r["lockShown"] and r["lockHint"] == "Slide up to lock"
          and r["a"].get("lock-ui") == "shown" and r["lockC"] and r["lockC"][1] < my - 30 and abs(r["lockC"][0] - mx) < 5 and r["rec"] and r["sub"] == "Release to pause",
          {"lockC": r["lockC"], "mic": [mx, my], "hint": r["lockHint"], "sub": r["sub"]})
    if P.startswith("A"):
        grabs("v24_01_hold_slide_up_to_lock_" + P[0], t)
    pump(2.2)
    tab[t].mouse("mouseReleased", mx, my)
    wait(lambda: S(t) == "paused", 6, 0.2); pump(1.5)
    p = V(t); c = C(t)
    check(f"{P} normal release -> Paused draft, lock target gone, NOTHING sent", p["a"]["state"] == "paused" and not p["lockShown"] and p["hasSend"] and p["hasRestart"]
          and float(p["a"]["dur"]) > 1.5 and not [x for x in c["voice"] if x["id"] not in c0["ids"]] and not c["chips"] and not c["composer"],
          {"dur": p["a"]["dur"], "time": p["time"], "new_msgs": len(set(c["ids"]) - set(c0["ids"]))})
    # preview + Restart: Restart stops playback and resets to 00:00
    click_at(t, p["pvC"]); pump(0.8)
    pp = V(t)
    click_at(t, V(t)["restartC"]); pump(0.8)
    rr = V(t)
    check(f"{P} Restart while the preview plays -> playback stops, draft 00:00 (idle, no audio, saved draft deleted)",
          pp["a"].get("preview") == "playing" and rr["a"].get("preview") == "stopped" and rr["a"]["state"] == "idle" and rr["a"]["timer"] == "00:00" and rr["a"]["samples"] == "0"
          and not rr["pill"] and rr["a"].get("saved") in ("none", ""), {"before": pp["a"].get("preview"), "after": rr["a"].get("preview"), "state": rr["a"]["state"], "timer": rr["a"]["timer"], "saved": rr["a"].get("saved")})
    # ---- slide up to lock ----
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1)
    z = V(t)
    check(f"{P} after Restart the next hold starts at 00:00", z["time"] == "00:00" and z["a"]["dur"] == "0", z["time"])
    pump(1.0)
    lx, ly = V(t)["lockC"]
    for i in range(1, 6):
        tab[t].drag(mx + (lx - mx) * i / 5, my + (ly - my) * i / 5); pump(0.08)
    pump(0.4)
    k = V(t)
    check(f"{P} drag up into the lock (button held) -> 'Locked'", k["a"].get("locked") == "true" and k["lockArmed"] and k["lockHint"] == "Locked" and k["a"].get("lock-ui") == "armed",
          {"locked": k["a"].get("locked"), "hint": k["lockHint"], "ui": k["a"].get("lock-ui"), "at": [lx, ly]})
    grabs(f"v24_02_locked_armed_{P[0]}", t)
    tab[t].mouse("mouseReleased", lx, ly); pump(0.6)
    k1 = V(t)
    pump(2.5)
    k2 = V(t)
    check(f"{P} release in locked mode -> still recording: timer keeps advancing, waveform live, red Pause instead of the mic",
          k1["a"]["state"] == "recording" and k2["a"]["state"] == "recording" and k2["a"].get("locked") == "true" and k2["micHidden"] and k2["pauseShown"]
          and k2["pauseTitle"] == "Pause" and k2["pauseBg"] in ("rgb(239, 68, 68)", "rgb(240, 90, 90)") and "Locked" in k2["pillText"] and not k2["lockShown"]
          and secs(k2["time"]) >= secs(k1["time"]) + 2 and k1["wave"] != k2["wave"] and k2["hasDot"],
          {"t1": k1["time"], "t2": k2["time"], "wave_changed": k1["wave"] != k2["wave"], "pause": [k2["pauseShown"], k2["pauseBg"]], "mic_hidden": k2["micHidden"], "pill": k2["pillText"]})
    grabs(f"v24_03_locked_recording_{P[0]}", t)
    click_at(t, k2["pauseC"])
    wait(lambda: S(t) == "paused", 6, 0.2); pump(1.0)
    q1 = V(t); d1 = float(q1["a"]["dur"]); c = C(t)
    check(f"{P} v1.0.24 size in the Paused pill next to the timer ('≈0.0x MB', Opus estimate)", bool(re.match(r"^≈\d+\.\d+ MB$", q1.get("size") or "")) and q1["a"].get("opus") == "true",
          {"size": q1.get("size"), "bytes": q1["a"].get("bytes"), "opus": q1["a"].get("opus"), "dur": q1["a"].get("dur")})
    check(f"{P} red Pause -> Paused draft (mic back), nothing sent", q1["a"]["state"] == "paused" and not q1["micHidden"] and not q1["pauseShown"] and 3.0 < d1 < 20.0
          and not [x for x in c["voice"] if x["id"] not in c0["ids"]] and not c["chips"], {"dur": d1, "time": q1["time"]})
    grabs(f"v24_04_paused_after_lock_{P[0]}", t)
    # ---- preview play / pause ----
    click_at(t, q1["pvC"]); pump(1.3)
    pl = V(t)
    grabs(f"v24_05_preview_playing_{P[0]}", t)
    click_at(t, pl["pvC"]); pump(0.5)
    pa = V(t); pump(0.6); pa2 = V(t); c = C(t)
    check(f"{P} preview Play -> local audio of the draft plays (time advances), icon shows Pause",
          pl["a"].get("preview") == "playing" and pl["pvTitle"] == "Pause" and float(pl["a"].get("prev-cur", 0)) > 0.4 and abs(float(pl["a"].get("prev-dur", 0)) - d1) < 0.15,
          {"cur": pl["a"].get("prev-cur"), "dur": pl["a"].get("prev-dur"), "draft": d1, "title": pl["pvTitle"]})
    check(f"{P} preview Pause -> playback paused, icon back to Play; preview sent nothing", pa["a"].get("preview") == "stopped" and pa["pvTitle"] == "Play"
          and pa["a"].get("prev-cur") == pa2["a"].get("prev-cur") and not [x for x in c["voice"] if x["id"] not in c0["ids"]] and not c["chips"] and not c["composer"],
          {"title": pa["pvTitle"], "cur": [pa["a"].get("prev-cur"), pa2["a"].get("prev-cur")], "new_msgs": len(set(c["ids"]) - set(c0["ids"]))})
    # ---- preview then hold = resume: playback stops; drag into + out of the lock zone, release = pause ----
    click_at(t, V(t)["pvC"]); pump(0.6)
    pr = V(t)
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1)
    rs = V(t)
    check(f"{P} hold to resume -> preview playback stops; timer continues from the paused time; lock offered again",
          pr["a"].get("preview") == "playing" and rs["a"].get("preview") == "stopped" and rs["time"] == q1["time"] and rs["lockShown"],
          {"before": pr["a"].get("preview"), "after": rs["a"].get("preview"), "paused_at": q1["time"], "resumed_at": rs["time"]})
    pump(1.0)
    lx, ly = V(t)["lockC"]
    for i in range(1, 6):
        tab[t].drag(mx + (lx - mx) * i / 5, my + (ly - my) * i / 5); pump(0.06)
    pump(0.3); inz = V(t)["a"].get("locked")
    for i in range(1, 6):
        tab[t].drag(lx + (mx - lx) * i / 5, ly + (my - ly) * i / 5); pump(0.06)
    pump(0.3); outz = V(t)
    pump(0.6)
    tab[t].mouse("mouseReleased", mx, my)
    wait(lambda: S(t) == "paused", 6, 0.2); pump(1.0)
    q2 = V(t); dur2 = float(q2["a"]["dur"]); smp = int(q2["a"]["samples"])
    check(f"{P} drag into the lock then out again before release -> unlocked, release pauses (normal release)",
          inz == "true" and outz["a"].get("locked") == "false" and outz["lockHint"] == "Slide up to lock" and q2["a"]["state"] == "paused",
          {"in_zone": inz, "after_leaving": outz["a"].get("locked"), "state": q2["a"]["state"]})
    check(f"{P} resume appended: 2 parts, draft time = WAV samples / 16000", q2["a"]["segs"] == "2" and abs(dur2 - smp / 16000) < 0.01 and dur2 - d1 > 1.0,
          {"part1": d1, "total": dur2, "samples": smp, "timer": q2["time"]})
    # ---- auto-save + reload ----
    wait(lambda: V(t)["a"].get("saved") == f"2/{smp}", 10, 0.3)
    sv = V(t)["a"].get("saved")
    reload_tab(t)
    wait(lambda: S(t) == "paused", 15, 0.3)
    rl = V(t)
    check(f"{P} auto-saved (profile + chat) -> tab reload restores the draft as Paused with the same timer + audio",
          sv == f"2/{smp}" and rl["a"]["state"] == "paused" and rl["a"].get("restored") == "1" and rl["time"] == q2["time"] and rl["a"]["samples"] == str(smp)
          and rl["a"]["segs"] == "2" and rl["a"]["url"] == url0 and rl["a"]["tag"] == t,
          {"saved": sv, "state": rl["a"]["state"], "time": [q2["time"], rl["time"]], "samples": rl["a"]["samples"], "tag": rl["a"]["tag"], "url": rl["a"]["url"]})
    grabs(f"v24_06_restored_after_reload_{P[0]}", t)
    v = V(t); mx, my = v["x"], v["y"]
    click_at(t, rl["pvC"]); pump(1.3)
    rp = V(t)
    click_at(t, rp["pvC"]); pump(0.4)
    check(f"{P} preview plays the RESTORED audio (whole draft)", rp["a"].get("preview") == "playing" and float(rp["a"].get("prev-cur", 0)) > 0.4
          and abs(float(rp["a"].get("prev-dur", 0)) - dur2) < 0.15 and V(t)["a"].get("preview") == "stopped",
          {"cur": rp["a"].get("prev-cur"), "dur": rp["a"].get("prev-dur"), "draft": dur2})
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1)
    rr2 = V(t)
    pump(1.6)
    tab[t].mouse("mouseReleased", mx, my)
    wait(lambda: S(t) == "paused", 6, 0.2); pump(1.0)
    q3 = V(t); dur3 = float(q3["a"]["dur"]); smp3 = int(q3["a"]["samples"])
    check(f"{P} resume after reload: timer continues from the restored time; audio = old parts + new part",
          rr2["time"] == rl["time"] and q3["a"]["segs"] == "3" and smp3 > smp + 16000 and abs(dur3 - smp3 / 16000) < 0.01,
          {"restored_at": rl["time"], "resumed_at": rr2["time"], "samples": [smp, smp3], "dur": dur3})
    # ---- another chat shows no draft ----
    tab[t].ev("history.pushState({}, '', '/chat?hbm-e2e=other-chat')")
    wait(lambda: S(t) == "idle", 5, 0.2)
    oc = V(t)
    reload_tab(t)
    oc2 = V(t); ocu = oc2.get("url")
    check(f"{P} another chat (in-page switch and a reload of that URL) shows no draft",
          oc["a"]["state"] == "idle" and not oc["pill"] and oc2["a"]["state"] == "idle" and not oc2["pill"] and ocu != url0,
          {"in_page": oc["a"]["state"], "after_reload": oc2["a"]["state"], "url": ocu})
    reload_tab(t, url0)
    wait(lambda: S(t) == "paused", 15, 0.3)
    back = V(t)
    check(f"{P} back in the recorded chat -> its draft is there again", back["a"]["state"] == "paused" and back["a"]["samples"] == str(smp3), {"samples": back["a"]["samples"], "url": back["url"]})
    # the other profile never shows this draft
    if OBS and OBS not in (t, other):
        obv = V(OBS)
        check(f"{P} the observer {OBS} shows no draft", obv["a"]["state"] == "idle" and not obv["a"].get("restored") and obv["a"].get("samples") == "0", obv["a"])
    ov = V(other)
    check(f"{P} the other profile shows no draft", ov["a"]["state"] in ("idle", "sent") and not ov["a"].get("restored") and ov["a"].get("samples") == "0",
          {"state": ov["a"]["state"], "saved": ov["a"].get("saved"), "samples": ov["a"].get("samples")})
    # ---- v1.0.25: text in the box -> Send only ADDS the note (not posted); ✕ takes it out again -> Paused, draft kept ----
    tab[t].ev("(()=>{const t=document.querySelector('textarea[data-testid=chat-input]'); t.focus(); return 1})()")
    tab[t].call("Input.insertText", {"text": "hbm e2e text"}); pump(0.5)
    cf0 = C(t)
    click_at(t, V(t)["sendC"])
    wait(lambda: S(t) in ("attached", "paused") and V(t)["a"].get("sending", "") == "", 60, 0.3); pump(0.5)
    fa = V(t); cfa = C(t)
    dc = tab[t].ev("(()=>{const h=document.getElementById('hbm-vnote'); const b=h&&h.shadowRoot.querySelector('.pill .detach'); if(!b) return null; const r=b.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]})()")
    if dc:
        click_at(t, dc)
    wait(lambda: S(t) == "paused", 10, 0.3); pump(0.8)
    fe = V(t); cf = C(t)
    check(f"{P} text in the box + Send -> note ATTACHED (not posted); ✕ -> Paused, draft kept, nothing sent",
          cf0["composer"] == "hbm e2e text" and fa["a"]["state"] == "attached" and len(cfa["chips"]) == 1 and cfa["composer"] == "hbm e2e text"
          and fe["a"]["state"] == "paused" and fe["a"]["samples"] == str(smp3) and not cf["chips"]
          and not [x for x in cf["voice"] if x["id"] not in c0["ids"]] and not V(other)["errShown"], {"attached": fa["a"].get("attached"), "chips": cfa["chips"], "after": fe["a"]["state"], "err": fe["errText"]})
    grabs(f"v24_07_send_failed_{P[0]}", t)
    cleared = clear_composer(t)
    reload_tab(t)
    wait(lambda: S(t) == "paused", 15, 0.3)
    fr = V(t)
    if (C(t) or {}).get("composer"):
        cleared = clear_composer(t)
    check(f"{P} reload after the failed send -> draft still restored", fr["a"]["state"] == "paused" and fr["a"]["samples"] == str(smp3) and fr["a"]["segs"] == "3",
          {"state": fr["a"]["state"], "samples": fr["a"]["samples"], "composer_cleared": cleared})
    # ---- Send: exactly one playable note in the captured chat ----
    cs0 = C(t); os0 = C(other); ob0 = C(OBS) if OBS and OBS not in (t, other) else None
    vl0 = len(ctl.voice_log)
    sc = V(t)["sendC"]
    click_at(t, sc); click_at(t, sc)                          # a double click
    pump(0.3)
    sending = S(t)
    wait(lambda: S(t) in ("sent", "paused"), 90, 0.5)
    sv2 = V(t)
    grabs(f"v24_08_sent_{P[0]}", t)
    pump(4)
    cs = C(t); osb = C(other)
    newv = [x for x in cs["voice"] if x["id"] not in cs0["ids"]]
    check(f"{P} Send -> 'Sending…' then sent ✓", sending == "sending" and sv2["a"]["state"] == "sent" and sv2["okMark"] == "✓", {"state": sv2["a"]["state"], "err": sv2["errText"]})
    vr = [r for tg, r in ctl.voice_log[vl0:] if r.get("ok")]
    vr = vr[-1] if vr else {}
    check(f"{P} v1.0.24 sent as ONE compressed Opus .ogg; the sent pill shows its real size; much smaller than the WAV",
          bool(newv) and newv[0]["name"].endswith(".ogg") and sv2.get("size") == sz_fmt(vr.get("bytes", 0)) and 0 < vr.get("bytes", 0) < vr.get("wav_bytes", 0) / 4,
          {"name": newv[0]["name"] if newv else None, "pill": sv2.get("size"), "bytes": vr.get("bytes"), "wav_bytes": vr.get("wav_bytes"), "enc_err": vr.get("enc_err")})
    check(f"{P} exactly ONE voice note in the captured chat (message id + file), double click sent nothing extra",
          len(newv) == 1 and newv[0]["id"] == sv2["a"]["sent-msg"] and cs["url"] == url0 and not cs["chips"] and len(set(cs["ids"]) - set(cs0["ids"])) >= 1,
          {"new_voice": newv, "sent_msg": sv2["a"].get("sent-msg"), "chat": cs["url"]})
    onew = [x for x in osb["voice"] if x["id"] not in os0["ids"]]
    check(f"{P} the other test profile ({other}) did not send anything: no voice note of its own appeared; it can only show THIS note when it is the same Hark account",
          all(x["name"] == (newv[0]["name"] if newv else "") for x in onew) and not any(tg == other for tg, _ in ctl.voice_log[vl0:]),
          {"other_new_voice": onew, "same_note_visible_there": bool(onew)})
    if onew:
        SHARED.add(t)
    if ob0 is not None:
        ob = C(OBS)
        check(f"{P} the observer {OBS} (a different Hark account) got nothing and shows no draft", ob["ids"] == ob0["ids"] and V(OBS)["a"]["state"] == "idle",
              {"observer_new": list(set(ob["ids"]) - set(ob0["ids"])), "state": V(OBS)["a"]["state"]})
    mine = [r for tg, r in ctl.voice_log[vl0:] if r.get("ok")]
    check(f"{P} Manager got exactly ONE ok voice_result for this send, from {t} (same msg id + chat)",
          len(mine) == 1 and [tg for tg, r in ctl.voice_log[vl0:] if r.get("ok")] == [t] and mine[0].get("msgId") == sv2["a"]["sent-msg"] and mine[0].get("url") == url0,
          [(tg, {k: r.get(k) for k in ("ok", "msgId", "url", "dur", "segs", "err")}) for tg, r in ctl.voice_log[vl0:]])
    if newv:
        pl = tab[t].ev(PLAY + f"({json.dumps(newv[0]['name'])})")
        m_ = re.match(r"/api/files/([^/]+)/", (pl or {}).get("src", "") if isinstance(pl, dict) else "")
        USERS[t] = m_.group(1) if m_ else ""
        check(f"{P} the note is playable in Hark: <audio> duration ~ the whole draft ({dur3:.2f} s), play() runs",
              isinstance(pl, dict) and pl.get("dur", 0) > 0 and abs(pl.get("dur", 0) - dur3) < 0.4 and pl.get("played") and pl.get("cur", 0) > 0.3 and not pl.get("err"),
              {"draft_s": dur3, **(pl or {})})
    wait(lambda: V(t)["a"].get("saved") == "none", 10, 0.3)
    sd = V(t)["a"].get("saved")
    reload_tab(t)
    pump(2)
    nd = V(t)
    check(f"{P} confirmed send cleared the saved draft: reload shows no draft", sd == "none" and nd["a"]["state"] == "idle" and not nd["pill"] and nd["a"].get("samples") == "0",
          {"saved": sd, "after_reload": nd["a"]["state"]})
    return newv


LONG_S = int(os.environ.get("HBM_LONG_S") or 200)


def long_note(t, other):
    """v1.0.24: a ~3:20 locked recording -> size shown live, Send -> ONE playable Opus note of the whole length (the user's
    3:12 note failed as a 6 MB WAV). Then the busy-agent case: Hark answers that note (its agent runs), a short second
    draft is sent while the Stop button shows -> the clear 'Hark is busy' error, draft kept (only when it really is busy)."""
    P = "LONG " + t
    c0 = C(t)
    v = V(t); mx, my = v["x"], v["y"]
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1); pump(1.0)
    lx, ly = V(t)["lockC"]
    for i in range(1, 6):
        tab[t].drag(mx + (lx - mx) * i / 5, my + (ly - my) * i / 5); pump(0.06)
    pump(0.3)
    tab[t].mouse("mouseReleased", lx, ly)
    sizes = []
    t0 = time.time()
    while time.time() - t0 < LONG_S:
        pump(10)
        q = V(t); sizes.append((q.get("time"), q.get("size")))
    grabs("v24_10_long_locked_" + t, t)
    click_at(t, V(t)["pauseC"])
    wait(lambda: S(t) == "paused", 10, 0.2); pump(1.5)
    q = V(t); dur = float(q["a"]["dur"])
    check(f"{P} {fmt(dur)} locked recording: size grows live while recording ('≈x.xx MB'), Paused pill shows the estimate (WAV would be {sz_fmt(44 + dur * 32000)})",
          dur >= LONG_S - 5 and len({x[1] for x in sizes}) > 3 and all(re.match(r"^≈\d+\.\d+ MB$", x[1] or "") for x in sizes) and re.match(r"^≈0\.[6-9]\d MB$|^≈1\.\d MB$", q.get("size") or ""),
          {"dur": dur, "paused_size": q.get("size"), "live": sizes[::4]})
    vl0 = len(ctl.voice_log)
    ts = time.time()
    click_at(t, q["sendC"])
    subs = set()
    while S(t) == "sending" and time.time() - ts < 400:
        subs.add(V(t)["a"].get("sending")); pump(0.5)
    took = time.time() - ts
    sv = V(t); pump(3)
    cs = C(t)
    newv = [x for x in cs["voice"] if x["id"] not in c0["ids"]]
    vr = [r for tg, r in ctl.voice_log[vl0:] if r.get("ok")]
    vr = vr[-1] if vr else {}
    grabs("v24_11_long_sent_" + t, t)
    check(f"{P} Send -> exactly ONE note, sent in {took:.0f} s, real size in the sent pill",
          sv["a"]["state"] == "sent" and len(newv) == 1 and newv[0]["name"].endswith(".ogg") and sv.get("size") == sz_fmt(vr.get("bytes", 0)),
          {"state": sv["a"]["state"], "err": sv.get("errText"), "new": newv, "pill": sv.get("size"), "phases": sorted(x for x in subs if x)[:12]})
    check(f"{P} size: {fmt(dur)} note = {sz_fmt(vr.get('bytes', 0))} Opus vs {sz_fmt(vr.get('wav_bytes', 0))} WAV",
          0 < vr.get("bytes", 0) < 1.3 * 1048576 and vr.get("wav_bytes", 0) > 5 * 1048576, {"bytes": vr.get("bytes"), "wav_bytes": vr.get("wav_bytes"), "ratio": round(vr.get("wav_bytes", 1) / max(1, vr.get("bytes", 1)), 1)})
    if newv:
        pl = tab[t].ev(PLAY + f"({json.dumps(newv[0]['name'])})")
        check(f"{P} playable in Hark's preview: <audio> duration ~ {dur:.1f} s, play() runs",
              isinstance(pl, dict) and abs(pl.get("dur", 0) - dur) < 1.0 and pl.get("played") and pl.get("cur", 0) > 0.3 and not pl.get("err"), pl)
    # ---- busy agent: Hark is now answering that note ----
    busy0 = tab[t].ev("!![...document.querySelectorAll('button[aria-label]')].find(b=>/^stop( generating| run| task)?$/i.test(b.getAttribute('aria-label')))")
    wait(lambda: S(t) == "idle", 15, 0.3)
    v = V(t); mx, my = v["x"], v["y"]
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1); pump(1.6)
    tab[t].mouse("mouseReleased", mx, my)
    wait(lambda: S(t) == "paused", 6, 0.2); pump(0.4)
    stop = tab[t].ev("(()=>{const s=[...document.querySelectorAll('button[aria-label]')].find(b=>/^stop( generating| run| task)?$/i.test(b.getAttribute('aria-label'))); const p=document.querySelector('[data-composer-pill]'); return {stop:!!s, btns:p?[...p.querySelectorAll('button')].map(b=>b.getAttribute('aria-label')||''):[]}})()")
    if stop and stop.get("stop"):
        cb0 = C(t)
        click_at(t, V(t)["sendC"])
        wait(lambda: S(t) != "sending", 120, 0.5); pump(1)
        b = V(t); cb = C(t)
        grabs("v24_12_busy_" + t, t)
        nb = [x for x in cb["voice"] if x["id"] not in cb0["ids"]]
        check(f"{P} Send while Hark's agent runs (Stop button) -> clear 'Hark is busy … wait …, then press Send', draft kept, nothing posted",
              b["a"]["state"] == "paused" and "Hark is busy" in (b.get("errText") or "") and not nb, {"err": b.get("errText"), "composer_btns": stop.get("btns"), "new_notes": nb})
    else:
        check(f"{P} busy-agent case", True, {"stop_seen_after_send": busy0, "at_second_draft": stop}, status="NOT RUN")
    # leave no draft behind
    if S(t) == "paused":
        click_at(t, V(t)["restartC"]); pump(1)


SHARED = set()
pump(3)
try:
    # B = the approved refe copy (uma001's test chat is usage-limit-locked: checked below); uma001 stays open as an
    # observer on a DIFFERENT Hark account that must never receive a note or show a draft
    for t in (A, B1, B0):
        launch(t)
    ok = wait(lambda: ready(A) and ready(B1), 180)
    B = B1
    for t in (A, B1, B0):
        tab[t] = Tab(t); wait(lambda: tab[t].open(), 60, 1)
    wait(lambda: C(B0) is not None and len(C(B0)["ids"]) > 0, 120, 1); pump(3)
    cb = C(B0) or {}
    if cb.get("ids") is not None:
        OBS = B0
        check("uma001 (observer, different account): chat readable (its lock state in the evidence); the approved refe copy is profile B",
              True, {k: cb.get(k) for k in ("locked", "limit", "url")} | {"msgs": len(cb.get("ids") or [])})
    else:
        check("uma001 observer chat readable", True, "uma001's chat did not render: observer checks NOT RUN", status="NOT RUN")
    cr = C(B1) or {}
    if cr.get("locked") or cr.get("limit"):
        check("profile B (refe copy) chat is usable", False, cr)
    check(f"A ({A}) + B ({B}) signed-in Cent copies launched (fake capture WAV), bridge {core.EXT_VERSION} live, a Hark chat tab each",
          ready(A) and ready(B), {t: (ctl.bridge_live(prof[t]), (ctl.state.get(prof[t].directory) or {}).get("ver"), ctl.getnote.active_chat(prof[t])) for t in (A, B)})
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in (A, B)), 90)
    pump(4)
    check("Live Multi-View: A + B docked tiles", ok, [(p.dir, p.hwnd) for p in win.mv.panes])
    for t in tab:
        wait(lambda: tab[t].open(), 30, 1)
    ok = wait(lambda: all(V(t).get("shown") for t in (A, B)), 60, 0.5)
    check("mic shown in both tiles, lime, above the composer", ok and all(V(t).get("bg") == "rgb(155, 225, 93)" for t in (A, B)),
          {t: {k: V(t).get(k) for k in ("shown", "bg", "x", "y")} for t in (A, B)})
    screen_shot("v24_00_multiview.png")
    nA = run_profile(A, B, "A")
    nB = run_profile(B, A, "B")
    if os.environ.get("HBM_LONG", "1") == "1":
        long_note(A, B)
    cA = C(A); cB = C(B)
    same = bool(USERS.get(A)) and USERS.get(A) == USERS.get(B)
    names = {nA[0]["name"], nB[0]["name"]} if nA and nB else set()
    va = {x["name"] for x in cA["voice"]} & names; vb = {x["name"] for x in cB["voice"]} & names
    if same:
        check("end: A and B are the SAME Hark account (same /api/files user id) sharing one /chat: it holds exactly the two notes, one sent by each profile, no duplicates",
              len(nA) == 1 and len(nB) == 1 and va == names and vb == names and sum(1 for x in cA["voice"] if x["name"] in names) == 2,
              {"user_A": USERS.get(A), "user_B": USERS.get(B), "A": nA, "B": nB})
    else:
        check("end: A's chat holds only A's note, B's only B's (different Hark accounts, no cross-posting)",
              len(nA) == 1 and len(nB) == 1 and va == {nA[0]["name"]} and vb == {nB[0]["name"]}, {"user_A": USERS.get(A), "user_B": USERS.get(B), "A": nA, "B": nB})
    if OBS:
        co = C(OBS)
        check(f"end: observer {OBS} (different account) has none of the notes", not ({x["name"] for x in co["voice"]} & names), {"obs_voice_notes": len(co["voice"])})
    screen_shot("v24_09_multiview_end.png")
    try:
        win.grab().save(os.path.join(OUT, "v24_09_end_wingrab.png"))
    except Exception as e:
        print("win.grab", e)
    check("real microphone hardware", True, "the tunnel PC has no microphone: fake capture WAV used, real-mic recording NOT RUN", status="NOT RUN")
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
