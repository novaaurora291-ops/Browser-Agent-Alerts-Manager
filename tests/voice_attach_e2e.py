"""Real Windows E2E for v1.0.25: the voice note's Send when Hark's message box is NOT empty.
On COPIES of the approved test profiles (D:\\hbm_ume\\fixed7 umb001 + D:\\hbm_refe\\run3 ref-e2e, ONE shared Hark account),
isolated APPDATA / LOCALAPPDATA, bridge port 47993, CDP 9397 / 9398, Multi-View QSettings in an .ini, a fake capture WAV.
(b) text typed, no attachment: Send ADDS the note, nothing posted, text kept; ✕ takes it out (Paused, draft kept).
(c) empty box: Send still auto-sends ONCE, confirmed by the new message id.
(a) an image attached first (CDP DOM.setFileInputFiles, like a user's pick), then the note's Send pressed TWICE (d):
    image + ONE voice chip, upload finished, nothing posted; the user's own Hark Send (real CDP mouse click) posts ONE
    message carrying both files; the tile turns Sent with that message id, the saved draft is deleted.
usage: python voice_attach_e2e.py <code_root> <out_dir>"""
import json, os, re, shutil, subprocess, sys, time, base64, datetime, urllib.request, hashlib
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
FIX = r"D:\hbm_ume\fixed7\profiles"
A, B = "umb001", "refe01"
SRC = {A: os.path.join(FIX, "umb001"), B: r"D:\hbm_refe\run3\profiles\ref-e2e_058fb6"}
NAMES = {A: "voice A (umb001)", B: "voice B (refe)"}
CDP = {A: 9397, B: 9398}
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




BOX = r"""(()=>{const ta=document.querySelector('textarea[data-testid=chat-input]'); const pill=ta&&ta.closest('[data-composer-pill]'); const sc=(pill&&pill.parentElement)||document;
const chips=[...sc.querySelectorAll('[data-testid=carousel] [aria-label^="Open preview for "]')].filter(x=>!x.closest('[data-testid=message-list]')).map(x=>x.getAttribute('aria-label').replace('Open preview for ',''));
const sb=pill?[...pill.querySelectorAll('button[aria-label]')].find(b=>/^send message$/i.test(b.getAttribute('aria-label'))):null;
const stop=[...document.querySelectorAll('button[aria-label]')].some(b=>/^stop( generating| run| task)?$/i.test(b.getAttribute('aria-label'))&&b.offsetParent);
let sc2=null; if(sb){const r=sb.getBoundingClientRect(); sc2=[r.left+r.width/2,r.top+r.height/2];}
return {chips, text:(ta||{}).value||'', send:!!sb, sendEnabled:!!sb&&!sb.disabled, sendC:sc2, stop};})()"""
NEW = r"""((ids)=>{const l=document.querySelector('[data-testid=message-list]'); if(!l) return null;
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
return es.filter(e=>!ids.includes(e.getAttribute('data-message-id')||'')).map(e=>({id:e.getAttribute('data-message-id')||'', role:e.getAttribute('data-role')||'',
 files:[...e.querySelectorAll('[data-attachment-file]')].map(c=>(c.getAttribute('aria-label')||'').replace('Open preview for ','')),
 labels:[...new Set([...e.querySelectorAll('[aria-label]')].map(c=>c.getAttribute('aria-label')).filter(x=>/preview|hbm25|voice-note|image|photo/i.test(x)))].slice(0,12),
 imgs:[...e.querySelectorAll('img')].map(i=>((i.alt||'')+' | '+(i.currentSrc||i.src||'').replace(/^https:\/\/hark\.com/,'').slice(0,90)+' | '+i.naturalWidth+'x'+i.naturalHeight)).slice(0,6),
 text:(e.innerText||'').slice(0,160)}));})"""


IMGBASE = "hbm25_photo_" + time.strftime("%H%M%S")     # unique per run: Hark's virtualised list can re-show older entries as "new"
CUR = {"p": "voice-note-"}                                # the current draft's file prefix once known


def ours_in(es):
    """new entries that carry this run's test image or the current draft's note (Hark's agent replies on the shared
    account, and older entries the virtualised list renders again, are not ours)"""
    p = CUR["p"]
    return [e for e in es if any(f.startswith(p) or f.startswith(IMGBASE) for f in e["files"]) or any(IMGBASE in x for x in e.get("labels", []) + e.get("imgs", []))]


def BX(t):
    try:
        return tab[t].ev(BOX) or {}
    except Exception:
        return {}


def new_entries(t, ids0):
    try:
        return tab[t].ev(NEW + f"({json.dumps(ids0)})") or []
    except Exception:
        return []


def attach_file(t, path):
    r = tab[t].call("Runtime.evaluate", {"expression": "document.querySelector('textarea[data-testid=chat-input]').closest('[data-composer-pill]').querySelector('input[type=file]')"})
    oid = ((r.get("result") or {}).get("result") or {}).get("objectId")
    if not oid:
        return {"err": "no file input", "r": str(r)[:300]}
    return tab[t].call("DOM.setFileInputFiles", {"files": [path], "objectId": oid})


def record(t, s):
    v = V(t); mx, my = v["x"], v["y"]
    tab[t].mouse("mousePressed", mx, my)
    wait(lambda: S(t) == "recording", 10, 0.1)
    pump(s)
    tab[t].mouse("mouseReleased", mx, my)
    wait(lambda: S(t) == "paused", 8, 0.2); pump(1.2)
    return V(t)


def pill_btn(t, cls):
    return tab[t].ev("(()=>{const h=document.getElementById('hbm-vnote'); const b=h&&h.shadowRoot.querySelector('.pill ." + cls + "'); if(!b) return null; const r=b.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]})()")


def idle_agent(t, s):
    return wait(lambda: not BX(t).get("stop"), s, 1)


def clean_box(t):
    b = BX(t)
    for n in b.get("chips") or []:
        tab[t].ev("(()=>{const b=[...document.querySelectorAll('button[aria-label]')].find(x=>x.getAttribute('aria-label')==='Remove '+" + json.dumps(n) + "); if(b) b.click(); return !!b})()")
        pump(0.5)
    if BX(t).get("text"):
        clear_composer(t)
    return BX(t)


def set_cur(t):
    n = V(t)["a"].get("attached") or V(t)["a"].get("sent-name") or ""
    CUR["p"] = n.rsplit("-", 1)[0] + "-" if n else "voice-note-none-yet"
    return CUR["p"]


def vlog(i0):
    return [(tg, r) for tg, r in ctl.voice_log[i0:]] if hasattr(ctl, "voice_log") else []


pump(3)
try:
    from PIL import Image as _I, ImageDraw as _D
    IMG = os.path.join(OUT, IMGBASE + ".png")
    im = _I.new("RGB", (320, 200), (40, 90, 160)); _D.Draw(im).text((20, 90), "HBM v1.0.25 e2e test image", fill=(255, 255, 255)); im.save(IMG)
    for t in (A, B):
        launch(t)
    ok = wait(lambda: ready(A) and ready(B), 180)
    for t in (A, B):
        tab[t] = Tab(t); wait(lambda: tab[t].open(), 60, 1)
    check(f"A ({A}) + B ({B}) signed-in Cent copies launched (fake capture WAV), bridge {core.EXT_VERSION} live, a Hark chat tab each",
          ready(A) and ready(B), {t: (ctl.bridge_live(prof[t]), (ctl.state.get(prof[t].directory) or {}).get("ver"), ctl.getnote.active_chat(prof[t])) for t in (A, B)})
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in (A, B)), 90)
    pump(4)
    for t in tab:
        wait(lambda: tab[t].open(), 30, 1)
    ok = wait(lambda: all(V(t).get("shown") for t in (A, B)), 60, 0.5)
    check("Live Multi-View: A + B docked tiles, mic shown in both", ok, {t: {k: V(t).get(k) for k in ("shown", "bg")} for t in (A, B)})
    for t in (A, B):
        wait(lambda: C(t) is not None, 60, 1)
        cb = C(t) or {}
        if cb.get("locked") or cb.get("limit"):
            check(f"{t} chat usable (not limit-locked)", False, {k: cb.get(k) for k in ("locked", "limit", "url")})
        clean_box(t)
    screen_shot("v25_00_multiview.png")

    # ===== (b) B: text typed, no attachment -> the note is ADDED, not sent; ✕ takes it out =====
    t = B
    idle_agent(t, 120)
    ids0 = C(t)["ids"]
    tab[t].ev("(()=>{const t=document.querySelector('textarea[data-testid=chat-input]'); t.focus(); return 1})()")
    tab[t].call("Input.insertText", {"text": "hbm25 e2e: text + voice note"}); pump(0.6)
    b0 = BX(t)
    CUR["p"] = "voice-note-" + "none-yet"
    record(t, 2.5)
    i0 = len(ctl.voice_log) if hasattr(ctl, "voice_log") else 0
    click_at(t, V(t)["sendC"])
    wait(lambda: S(t) in ("attached", "paused", "sent"), 90, 0.4); pump(1.5)
    set_cur(t)
    v = V(t); bx = BX(t); ne = ours_in(new_entries(t, ids0))
    vr = [r for tg, r in vlog(i0) if tg == t]
    grabs("v25_b1_text_attached", t)
    check("(b) text typed, no attachment: Send -> note ATTACHED next to the text (one .ogg chip), text kept, NOTHING posted, Hark's Send not pressed",
          b0.get("text") == "hbm25 e2e: text + voice note" and not b0.get("chips") and v["a"]["state"] == "attached" and len(bx.get("chips") or []) == 1
          and re.match(r"^voice-note-.+\.ogg$", bx["chips"][0]) and bx.get("text") == b0.get("text") and not ne and vr and vr[-1].get("attached") and vr[-1].get("text"),
          {"state": v["a"]["state"], "err": v["errText"], "chips": bx.get("chips"), "text": bx.get("text"), "new": ne, "voice_result": vr[-1:] })
    check("(b) tile: '📎 Attached' + 'Press Send in Hark to post it' (✕ to take it out), real size, draft kept",
          "Attached" in v["pillText"] and v["sub"] == "Press Send in Hark to post it" and not v["hasSend"] and not re.match("^≈", v.get("size") or "") and v["a"].get("saved") not in ("none", ""),
          {"pill": v["pillText"], "sub": v["sub"], "size": v.get("size"), "saved": v["a"].get("saved")})
    pump(8)
    ne2 = ours_in(new_entries(t, ids0)); bx2 = BX(t)
    check("(b) 8 s later: still attached, nothing posted, no second chip", S(t) == "attached" and not ne2 and bx2.get("chips") == bx.get("chips"), {"new": ne2, "chips": bx2.get("chips")})
    dc = pill_btn(t, "detach")
    if dc:
        click_at(t, dc)
    wait(lambda: S(t) == "paused", 10, 0.3); pump(1.5)
    v = V(t); bx3 = BX(t)
    check("(b) ✕ -> note taken out of the box (text stays), tile back to Paused with the same draft",
          v["a"]["state"] == "paused" and not bx3.get("chips") and bx3.get("text") == b0.get("text") and float(v["a"]["dur"]) > 1.5 and not ours_in(new_entries(t, ids0)),
          {"state": v["a"]["state"], "chips": bx3.get("chips"), "dur": v["a"]["dur"]})
    clear_composer(t)
    rc = pill_btn(t, "restart")
    if rc:
        click_at(t, rc)
    wait(lambda: S(t) == "idle", 10, 0.3)

    # ===== (c) B: empty box -> auto-send once (unchanged) =====
    idle_agent(t, 120)
    bxc = clean_box(t)
    ids0 = C(t)["ids"]
    record(t, 2.5)
    i0 = len(ctl.voice_log)
    sc = V(t)["sendC"]
    click_at(t, sc); click_at(t, sc)
    pump(0.3); sending = S(t)
    wait(lambda: S(t) in ("sent", "paused"), 120, 0.5); pump(4)
    v = V(t); ne = new_entries(t, ids0); bx = BX(t)
    vr = [r for tg, r in vlog(i0) if tg == t]
    # Hark's list is virtualised: older entries that were not rendered at the start can show up as "new"; count only
    # entries carrying a note of THIS draft
    sn = v["a"].get("sent-name") or ""
    dpre = sn.rsplit("-", 1)[0] + "-" if sn else "voice-note-?"
    notes = [e for e in ne if any(f.startswith(dpre) for f in e["files"])]
    grabs("v25_c_empty_autosent", t)
    check("(c) empty box: Send -> auto-sent ONCE (exactly one new message with one .ogg note), confirmed by its message id, box empty",
          not bxc.get("chips") and not bxc.get("text") and sending == "sending" and v["a"]["state"] == "sent" and len(notes) == 1 and len(notes[0]["files"]) == 1
          and notes[0]["files"][0].endswith(".ogg") and v["a"].get("sent-msg") == notes[0]["id"] and not bx.get("chips") and vr and vr[-1].get("ok") and not vr[-1].get("attached"),
          {"state": v["a"]["state"], "err": v["errText"], "msg": v["a"].get("sent-msg"), "notes": notes, "box": bx.get("chips")})
    pump(5)
    ne_c = new_entries(t, ids0)
    check("(c) no second copy later (entries carrying this draft's note)", len([e for e in ne_c if any(f.startswith(dpre) for f in e["files"])]) == 1, [e["files"] for e in ne_c if any(f.startswith(dpre) for f in e["files"])])

    # ===== (a) + (d) A: image attached first, then voice Send pressed twice =====
    t = A
    idle_agent(t, 240)
    clean_box(t)
    ids0 = C(t)["ids"]
    CUR["p"] = "voice-note-none-yet"
    ar = attach_file(t, IMG)
    wait(lambda: any(c.startswith(IMGBASE) for c in (BX(t).get("chips") or [])), 30, 0.5)
    wait(lambda: BX(t).get("sendEnabled"), 30, 0.5); pump(3)
    ba = BX(t)
    IMGCHIP = ((ba.get("chips") or [""])[0])
    check(f"(a) setup: the user's image is in Hark's box as '{IMGCHIP}' (uploaded, Send enabled), nothing posted", len(ba.get("chips") or []) == 1 and IMGCHIP.startswith(IMGBASE) and ba.get("sendEnabled") and not ours_in(new_entries(t, ids0)),
          {"chips": ba.get("chips"), "send": ba.get("sendEnabled"), "cdp": str(ar)[:200]})
    record(t, 3.0)
    i0 = len(ctl.voice_log)
    sc = V(t)["sendC"]
    click_at(t, sc); click_at(t, sc)                     # (d) double press
    pump(0.4)
    s1 = S(t)
    wait(lambda: S(t) in ("attached", "paused", "sent"), 90, 0.4); pump(2)
    set_cur(t)
    v = V(t); bx = BX(t); ne = ours_in(new_entries(t, ids0))
    vr = [r for tg, r in vlog(i0) if tg == t]
    grabs("v25_a1_image_plus_voice_attached", t)
    vn = [c for c in (bx.get("chips") or []) if c.startswith("voice-note-")]
    check("(a) image first + voice Send -> BOTH chips (image + the .ogg note) in Hark's box, NOTHING posted",
          v["a"]["state"] == "attached" and (bx.get("chips") or [])[:1] == [IMGCHIP] and len(vn) == 1 and vn[0].endswith(".ogg") and v["a"].get("attached") == vn[0] and not ne,
          {"state": v["a"]["state"], "err": v["errText"], "chips": bx.get("chips"), "new": ne})
    check("(a) the note's upload finished (presign -> PUT -> finalize seen) and Hark's Send is ready; the bridge reported 'attached next to 1 attachment'",
          bool(vr) and vr[-1].get("ok") and vr[-1].get("attached") and vr[-1].get("others") == 1 and bx.get("sendEnabled") and int(vr[-1].get("bytes") or 0) > 0,
          {"voice_result": vr[-1:], "send": bx.get("sendEnabled")})
    check("(a) tile: '📎 Attached' + 'Press Send in Hark to post it', draft kept (saved) until posted",
          "Attached" in v["pillText"] and v["sub"] == "Press Send in Hark to post it" and v["a"].get("saved") not in ("none", "") and not v["errShown"],
          {"pill": v["pillText"], "saved": v["a"].get("saved"), "sending_phase_seen": s1})
    pump(8)
    bx2 = BX(t); ne2 = ours_in(new_entries(t, ids0))
    check("(d) pressed twice: exactly ONE voice chip (no duplicate attachment), still nothing posted 8 s later",
          len([c for c in (bx2.get("chips") or []) if c.startswith("voice-note-")]) == 1 and len(bx2.get("chips") or []) == 2 and not ne2 and len([r for r in vr if r.get("attached")]) == 1,
          {"chips": bx2.get("chips"), "new": ne2, "attach_reports": len([r for r in vr if r.get("attached")])})
    # the user's own Send in Hark (a real mouse click on Hark's Send button)
    pump(1)
    hs = BX(t).get("sendC")
    if hs:
        click_at(t, hs)
    wait(lambda: S(t) == "sent", 60, 0.5); pump(3)
    v = V(t); ne = new_entries(t, ids0); bx = BX(t)
    mine = ours_in(ne)
    vr = [r for tg, r in vlog(i0) if tg == t]
    grabs("v25_a2_posted_together", t)
    check("(a) the user's Hark Send posts ONE message carrying BOTH files (image + voice note)",
          len(mine) == 1 and vn and vn[0] in mine[0]["files"] and (any(f.startswith(IMGBASE) for f in mine[0]["files"]) or any(IMGBASE in x for x in mine[0]["labels"] + mine[0]["imgs"]))
          and not bx.get("chips"), {"mine": mine, "box": bx.get("chips")})
    check("(a) tile -> Sent ✓ with that message id; saved draft deleted; bridge reported 'posted'",
          v["a"]["state"] == "sent" and mine and v["a"].get("sent-msg") == mine[0]["id"] and v["a"].get("together") == "1" and any(r.get("posted") for r in vr),
          {"state": v["a"]["state"], "msg": v["a"].get("sent-msg"), "together": v["a"].get("together"), "posted": [r.get("posted") for r in vr]})
    wait(lambda: V(t)["a"].get("saved") == "none", 10, 0.5)
    check("(a) saved draft gone after the post", V(t)["a"].get("saved") == "none", V(t)["a"].get("saved"))
    if mine and vn:
        pl = tab[t].ev(PLAY + f"({json.dumps(vn[0])})")
        check("(a) the posted note is playable in Hark's preview", isinstance(pl, dict) and pl.get("dur", 0) > 2 and pl.get("played") and not pl.get("err"), pl)
    pump(5)
    check("(a) nothing more posted later", len(ours_in(new_entries(t, ids0))) == 1, [e["files"] for e in ours_in(new_entries(t, ids0))])
    screen_shot("v25_09_multiview_end.png")
    try:
        win.grab().save(os.path.join(OUT, "v25_09_end_wingrab.png"))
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
    kill_ours()
    import ctypes
    from ctypes import wintypes
    sys.stdout.flush(); sys.stderr.flush()
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.TerminateProcess(k.GetCurrentProcess(), 1 if n_fail else 0)
    os._exit(1 if n_fail else 0)
