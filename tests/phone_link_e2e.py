"""Real Windows E2E for v1.0.26 Phone Link, fully isolated: COPIES of the approved signed-in test profiles
(D:\\hbm_ume\\fixed7 umb001 + D:\\hbm_refe\\run3 ref-e2e, one shared Hark account), own APPDATA / LOCALAPPDATA, bridge port
47994 (HBM_BRIDGE_PORT), CDP 9401 / 9402, Multi-View QSettings in an .ini, an EMPTY tool folder (cloudflared is
downloaded), and a headless mobile-emulated Chromium (Playwright, Pixel 7, fake mic = a short spoken WAV) as the phone,
run in its own process (tests/phone_client.py) and driven through handshake files.

  Settings toggle ON -> cloudflared downloaded + quick tunnel up -> trycloudflare URL; QR dialog grabbed and decoded;
  the sandbox checks the URL from the internet (PIN page, 401 without auth, wrong PIN, 5-try lockout) while this run
  waits; phone: wrong PIN, right PIN, tiles = open Multi-View tiles, live JPEG frames update, hidden tile placeholder,
  Focus, Usage check, hold-to-record voice note -> delivered ONCE into the test copy's chat and seen; logout;
  toggle OFF -> no cloudflared / server left.
usage: python phone_link_e2e.py <code_root> <out_dir> <spoken_wav>"""
import base64, hashlib, json, os, re, shutil, subprocess, sys, time, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, WAV = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
A, B = "umb001", "refe01"
SRC = {A: r"D:\hbm_ume\fixed7\profiles\umb001", B: r"D:\hbm_refe\run3\profiles\ref-e2e_058fb6"}
NAMES = {A: "Phone A (umb001)", B: "Phone B (refe)"}
CDP = {A: int(os.environ.get("HBM_E2E_CDP_A") or 9401), B: int(os.environ.get("HBM_E2E_CDP_B") or 9402)}
PORT = int(os.environ.get("HBM_E2E_BRIDGE_PORT") or 47994)
PROF = os.path.join(OUT, "profiles")
TOOL = os.path.join(OUT, "tool")
HS = os.path.join(OUT, "hs")
shutil.rmtree(OUT, ignore_errors=True)
for d in (OUT, TOOL, HS):
    os.makedirs(d, exist_ok=True)
PW_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright")
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
os.environ["HBM_BRIDGE_PORT"] = str(PORT)
sys.path.insert(0, ROOT)
import psutil, websocket
from PIL import Image

LOGF = os.path.join(OUT, "checks.jsonl")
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
                out.append(x)
        except Exception:
            pass
    return out


def kill_ours():
    for x in ours():
        try:
            x.kill()
        except Exception:
            pass


def our_cloudflared():
    """cloudflared processes started from THIS run's tool folder (the user's own cloudflared is never looked at)."""
    out = []
    for x in psutil.process_iter(["pid", "name", "exe"]):
        try:
            if (x.info["name"] or "").lower() == "cloudflared.exe" and (x.info["exe"] or "").lower().startswith(TOOL.lower()):
                out.append(x.info["pid"])
        except Exception:
            pass
    return out


busy = [v for v in SRC.values() if any(v.lower() in " ".join(x.info["cmdline"] or []).lower()
        for x in psutil.process_iter(["cmdline"]) if x.info.get("cmdline"))]
if busy:
    print("NOT RUN: a source profile is open (not touched):", busy, flush=True)
    os._exit(2)
from hark_manager import config
assert config.BRIDGE_PORT == PORT, config.BRIDGE_PORT
config.TOOL_DIR = TOOL
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
for t, s in SRC.items():
    shutil.copytree(s, os.path.join(PROF, t), ignore=skip)
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
          low_usage_sound=False, auto_handoff=False, restore_last_view=False, phone_link=False,
          managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t in SRC])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
QS_INI = os.environ["HBM_QSETTINGS_INI"]
_q = QSettings(QS_INI, QSettings.IniFormat); _q.setValue("multiview/layout", "2 Columns (Portrait)"); _q.sync()
from hark_manager.ui import style
from hark_manager import core, phone_link
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
prof = {p.tag: p for p in ctl.profiles}
ph = ctl.phone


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
    """CDP session on a profile's Hark chat tab; round trips in a worker thread while Qt keeps pumping."""
    def __init__(self, tag):
        self.tag, self.ws, self.i = tag, None, 0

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


CHAT = r"""(()=>{const l=document.querySelector('[data-testid=message-list]'); if(!l) return null;
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
const ta=document.querySelector('textarea[data-testid=chat-input]');
return {url:location.href.split('#')[0], n:es.length, ids:es.map(e=>e.getAttribute('data-message-id')||''),
 composer:(ta||{}).value||'', locked:!!ta&&(ta.disabled||ta.readOnly||!!ta.closest('[inert],[aria-disabled=true],fieldset[disabled]')),
 limit:/reached your (daily |weekly |monthly |usage )*limit/i.test(document.body.innerText||'')};})()"""
NOTES = r"""((pre)=>{const l=document.querySelector('[data-testid=message-list]'); if(!l) return [];
return [...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]')).map(e=>({id:e.getAttribute('data-message-id')||'',
 files:[...e.querySelectorAll('[data-attachment-file]')].map(c=>(c.getAttribute('aria-label')||'').replace('Open preview for ',''))})).filter(x=>x.files.some(f=>f.startsWith(pre)));})"""
BOX = r"""(()=>{const ta=document.querySelector('textarea[data-testid=chat-input]'); const pill=ta&&ta.closest('[data-composer-pill]'); const sc=(pill&&pill.parentElement)||document;
const chips=[...sc.querySelectorAll('[data-testid=carousel] [aria-label^="Open preview for "]')].filter(x=>!x.closest('[data-testid=message-list]')).map(x=>x.getAttribute('aria-label').replace('Open preview for ',''));
const stop=[...document.querySelectorAll('button[aria-label]')].some(b=>/^stop( generating| run| task)?$/i.test(b.getAttribute('aria-label'))&&b.offsetParent);
return {chips, text:(ta||{}).value||'', stop};})()"""
PLAY = r"""(async(name)=>{const l=document.querySelector('[data-testid=message-list]');
const c=[...l.querySelectorAll('[data-attachment-file]')].find(x=>x.getAttribute('aria-label')==='Open preview for '+name); if(!c) return {err:'chip not found'};
c.click(); let a=null; for(let i=0;i<40&&!a;i++){await new Promise(r=>setTimeout(r,250)); a=document.querySelector('[role=dialog] audio');}
if(!a) return {err:'no audio element in the preview'};
for(let i=0;i<40&&!(a.readyState>=1&&isFinite(a.duration)&&a.duration>0);i++) await new Promise(r=>setTimeout(r,250));
const out={dur:a.duration, rs:a.readyState, err:a.error&&a.error.code};
a.muted=true; try{await a.play(); out.played=true;}catch(e){out.played=false; out.playErr=String(e);}
await new Promise(r=>setTimeout(r,1200)); out.cur=a.currentTime; a.pause();
document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})); await new Promise(r=>setTimeout(r,500)); return out;})"""
tab = {}


def C(t):
    try:
        return tab[t].ev(CHAT)
    except Exception:
        return None


def BX(t):
    try:
        return tab[t].ev(BOX) or {}
    except Exception:
        return {}


def notes(t, pre):
    try:
        return tab[t].ev(NOTES + f"({json.dumps(pre)})") or []
    except Exception:
        return []


def ready(tag):
    return ctl.bridge_live(prof[tag]) and bool(ctl.getnote.active_chat(prof[tag])[2])


def clear_box(t):
    tab[t].ev("(()=>{const t=document.querySelector('textarea[data-testid=chat-input]'); if(t){t.focus(); t.select();} return !!t})()")
    for _ in range(3):
        tab[t].call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
        tab[t].call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
        pump(0.2)
        if not BX(t).get("text"):
            break
    for n in BX(t).get("chips") or []:
        tab[t].ev("(()=>{const b=[...document.querySelectorAll('button[aria-label]')].find(x=>x.getAttribute('aria-label')==='Remove '+" + json.dumps(n) + "); if(b) b.click(); return !!b})()")
        pump(0.5)
    return BX(t)


def hs_wait(name, s):
    p = os.path.join(HS, name + ".req")
    if wait(lambda: os.path.exists(p), s, 0.2):
        pump(0.1)
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            pump(0.5)
            return json.load(open(p, encoding="utf-8"))
    return None


def hs_ack(name, obj=None):
    tmp = os.path.join(HS, name + ".ack.tmp")
    json.dump(obj or {}, open(tmp, "w", encoding="utf-8"))
    os.replace(tmp, os.path.join(HS, name + ".ack"))


def grab(w, name):
    try:
        w.grab().save(os.path.join(OUT, name))
        return True
    except Exception as e:
        print("grab", name, e, flush=True)
        return False


def voice_checks():
    r = hs_wait("voice_ready", 120)
    ok_idle = wait(lambda: not BX(A).get("stop"), 240, 1)
    bx = clear_box(A)
    ids0 = (C(A) or {}).get("ids") or []
    vl0 = len(ctl.voice_log)
    check("voice setup: tile A's Hark chat idle with an empty box", ok_idle and not bx.get("chips") and not bx.get("text"), bx)
    hs_ack("voice_ready")
    r = hs_wait("voice_sent", 360)
    vid = (r or {}).get("vid") or ""
    pre = f"voice-note-ph{vid}-1."
    found = notes(A, pre) if vid else []
    wait(lambda: notes(A, pre), 30, 1)
    found = notes(A, pre)
    vr = [x for tg, x in ctl.voice_log[vl0:] if x.get("phone_vid") == vid]
    check("phone: hold 🎤 -> Paused draft (▶ Play plays it) -> ✈ Send (pressed twice) -> 'Sent ✓'",
          r and "Sent ✓" in r.get("msg", "") and r.get("draft") and r.get("played") and r.get("uploads") == 1, r)
    check("delivered ONCE into tile A's chat as an Opus .ogg (voice-note-ph<vid>-1.ogg), confirmed by its message id",
          len(found) == 1 and found[0]["files"][0].endswith(".ogg") and found[0]["id"] not in ids0 and vr and vr[-1].get("ok") and vr[-1].get("msgId") == found[0]["id"],
          {"found": found, "results": vr[-2:]})
    if found:
        pl = tab[A].ev(PLAY + f"({json.dumps(found[0]['files'][0])})")
        check("the delivered note plays in Hark's preview (length ~ the recording)", isinstance(pl, dict) and pl.get("played") and pl.get("dur", 0) > 1.5, pl)
    job = ph.jobs.get(vid) or {}
    check("the send went to the profile + chat of the tile selected when recording started", job.get("tag") == A and job.get("url") == ((C(A) or {}).get("url")), {k: job.get(k) for k in ("tag", "url", "state")})
    hs_ack("voice_sent")
    r = hs_wait("voice_again", 120)
    pump(8)
    found2 = notes(A, pre)
    check("upload of the same note again (retry) -> 'sent' answer, still exactly ONE message 10 s later", r and r.get("state") == "sent" and len(found2) == 1, {"phone": r, "found": found2})
    hs_ack("voice_again")


client = None
try:
    pump(2)
    for t in (A, B):
        ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"])
    ok = wait(lambda: ready(A) and ready(B), 180)
    for t in (A, B):
        tab[t] = Tab(t); wait(lambda: tab[t].open(), 60, 1)
    check(f"A ({A}) + B ({B}) signed-in Cent copies launched, bridge {core.EXT_VERSION} live on port {PORT}, a Hark chat tab each",
          ok, {t: (ctl.bridge_live(prof[t]), (ctl.state.get(prof[t].directory) or {}).get("ver"), ctl.getnote.active_chat(prof[t])[2]) for t in (A, B)})
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in (A, B)), 90)
    pump(4)
    for t in tab:
        wait(lambda: tab[t].open(), 30, 1)
    check("Live Multi-View: A + B docked tiles", ok, [(p.dir, p.hwnd) for p in win.mv.panes])
    for t in (A, B):
        cb = C(t) or {}
        if cb.get("locked") or cb.get("limit"):
            check(f"{t} chat usable (not limit-locked)", False, cb)

    # ===== Settings toggle ON: download + tunnel =====
    win.go(2) if hasattr(win, "go") else None
    pump(1)
    sec = win.settings.phone_sec
    check("Settings > Phone Link: toggle OFF by default, 6-digit PIN shown, Show QR + Logout all phones", not sec.toggle.isChecked() and phone_link.valid_pin(sec.pin.text())
          and sec.b_qr.text() == "Show QR" and sec.b_out.text() == "Logout all phones" and not ph.server, {"pin_len": len(sec.pin.text()), "state": ph.state})
    prog = []
    ph.progress.connect(lambda d, tt: prog.append((d, tt)))
    t0 = time.time()
    sec.toggle.setChecked(True)                    # the user's click: saved, starts the server + tunnel, opens the QR dialog
    wait(lambda: ph.state in ("live", "error"), 240, 0.3)
    exe = os.path.join(TOOL, "cloudflared.exe")
    check("toggle ON with no cloudflared.exe: the official Windows amd64 release downloaded once into TOOL_DIR, with progress",
          os.path.isfile(exe) and os.path.getsize(exe) > 10_000_000 and len(prog) > 3 and prog[-1][0] == prog[-1][1] and ctl.settings["phone_link"],
          {"size": os.path.getsize(exe) if os.path.isfile(exe) else 0, "progress_events": len(prog), "last": prog[-1:] if prog else None})
    url = ph.url
    check("quick tunnel up: https://<words>.trycloudflare.com parsed, server on 127.0.0.1:<free port>",
          ph.state == "live" and re.match(r"^https://[a-z0-9-]+\.trycloudflare\.com$", url or "") and ph.server.httpd.server_address[0] == "127.0.0.1",
          {"state": ph.state, "err": ph.error, "url": url, "addr": ph.server.httpd.server_address if ph.server else None, "secs": round(time.time() - t0, 1)})
    cf = our_cloudflared()
    check("exactly one cloudflared from the tool folder runs", len(cf) == 1, cf)
    pump(1.5)
    dlg = sec.dlg
    shot = os.path.join(OUT, "qr_dialog.png")
    grab(dlg, "qr_dialog.png")
    grab(win, "settings_phone_link.png")
    try:
        import cv2
        img = cv2.imread(shot)
        data = cv2.QRCodeDetector().detectAndDecode(img)[0] or cv2.QRCodeDetectorAruco().detectAndDecode(img)[0]
    except Exception as e:
        data = f"decode error {e!r}"
    check("QR dialog: visible, its QR decodes (OpenCV) to exactly the current URL; PIN + steps shown", dlg is not None and dlg.isVisible() and data == url
          and dlg.url.text() == url and dlg.pin.text().replace(" ", "") == ph.pin and "Add to Home screen" in "".join(phone_link.STEPS),
          {"decoded": data, "url": url})
    # wait until the public URL answers here too (DNS of a fresh quick tunnel takes a few seconds)
    def reach():
        try:
            return urllib.request.urlopen(url + "/", timeout=8).status == 200
        except Exception:
            return False
    ok = wait(reach, 90, 2)
    check("the trycloudflare URL is reachable over the internet from this PC (phone page 200)", ok, url)
    # the sandbox checks it from outside, incl. wrong PIN + lockout, while this run waits
    open(os.path.join(OUT, "url.txt"), "w").write(url)
    open(os.path.join(OUT, "pin.txt"), "w").write(ph.pin)          # test copy only (never in the app log)
    sb = os.path.join(OUT, "sandbox_done.txt")
    got = wait(lambda: os.path.exists(sb), 600, 1)
    sbr = open(sb, encoding="utf-8", errors="replace").read() if got else ""
    check("sandbox (internet) checks of the URL finished", got and "SANDBOX_OK" in sbr, sbr[:900], status=None if got else "NOT RUN")
    check("server saw the sandbox's 5 wrong PINs: logins locked (429) for 5 minutes", ph.server.guard.locked_for() > 200, ph.server.guard.locked_for())
    applog = open(config.LOG_PATH, encoding="utf-8", errors="replace").read()
    check("the PIN never appears in the Manager's log", ph.pin not in applog, len(applog))
    ph.server.guard.reset()                        # test only: lift the lockout for the phone run

    # ===== the phone (Playwright, Pixel 7, fake mic) in its own process =====
    tiles_exp = [{"id": prof[pane_tag].tag, "name": prof[pane_tag].name} for pane_tag in [next(k for k in prof if prof[k].directory == pn.dir) for pn in win.mv.panes]]
    cl = os.path.join(ROOT, "tests", "phone_client.py")
    client = subprocess.Popen([sys.executable, "-u", cl, url, ph.pin, OUT, WAV, A, B], stdout=open(os.path.join(OUT, "client.log"), "w", encoding="utf-8"),
                              stderr=subprocess.STDOUT, env=dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=PW_BROWSERS))
    r = hs_wait("tiles", 180)
    check("phone: wrong PIN -> 'Wrong PIN. 4 tries left', right PIN -> app", bool(r) and "4 tries left" in (r or {}).get("wrong_msg", "") and r.get("app"), r)
    ids = [t["id"] for t in (r or {}).get("tiles", [])]
    check("phone tile list = the open Multi-View tiles (same profiles, same order, names)", r and ids == [t["id"] for t in tiles_exp]
          and [t["name"] for t in r["tiles"]] == [t["name"] for t in tiles_exp], {"phone": (r or {}).get("tiles"), "mv": tiles_exp})
    pills = {t["id"]: t for t in (r or {}).get("tiles", [])}
    okp = True
    for t in (A, B):
        d, m = ctl.usage.left(t)
        want = phone_link.usage_pill(d, m)
        got_p = pills.get(t, {}).get("usage") or {}
        okp = okp and got_p.get("bg") == want["bg"] and got_p.get("text") == want["text"]
    check("phone usage pills: same text + colour rule as the Closed tab (usage.json)", okp, {t: (pills.get(t, {}).get("usage"), ctl.usage.left(t)) for t in (A, B)})
    hs_ack("tiles")
    r = hs_wait("frame_change", 120)
    tab[A].ev("(()=>{const t=document.querySelector('textarea[data-testid=chat-input]'); t.focus(); return 1})()")
    tab[A].call("Input.insertText", {"text": "phone link live frame test " + time.strftime("%H:%M:%S")}); pump(1.5)
    hs_ack("frame_change")
    r = hs_wait("frames", 120)
    fr = (r or {}).get("frames") or []
    ats = [f["at"] for f in fr]
    check("phone: live JPEG frames of tile A (image/jpeg, 300-960 px wide), newer captures keep coming",
          len(fr) >= 4 and all(f["type"] == "image/jpeg" and f["w"] in range(300, 961) for f in fr) and all(b >= a for a, b in zip(ats, ats[1:])) and len(set(ats)) >= 2,
          [{k: f[k] for k in ("type", "w", "at")} for f in fr])
    check("phone: frame content follows the tile (text typed in tile A appears -> the JPEG changes)", r and r.get("changed"), {k: r.get(k) for k in ("changed", "md5s")} if r else r)
    check("phone page: the tile view shows a picture within 3 s of opening (v1.0.34)", r and r.get("first_pic_s", 99) <= 3.0, r and r.get("first_pic_s"))
    lv0, lv1 = (r or {}).get("live0") or {}, (r or {}).get("live1") or {}
    check("phone page: the tile is live (direct video or pictures over the link), its frames keep coming", lv1.get("mode") in ("webrtc", "jpeg", "poll")
          and lv1.get("frames", 0) > lv0.get("frames", 0) and not lv1.get("ph"), (lv0, lv1))
    clear_box(A)
    hs_ack("frames")
    # hidden tile: B expanded -> A hidden in the grid; then the whole Multi-View minimized
    r = hs_wait("hide1", 60)
    win.mv.toggle_expand(win.mv.pane_for(prof[B].directory)); pump(2.5)
    hs_ack("hide1")
    r = hs_wait("hide1_seen", 60)
    # v1.0.34 expectation (v1.0.28+ behaviour): a hidden tile stays LIVE through its bridge screencast; never a lasting
    # 'Connecting' (the v1.0.32 'Tile hidden' expectation was out of date: the picture was there, only the text was stale)
    check("phone: a tile hidden behind an expanded tile stays live (picture shown, new frames, no 'Connecting')", r and not r.get("ph") and r.get("new_frames", 0) > 0, r)
    win.mv.toggle_expand(win.mv.expanded); pump(2)
    win.mv.showMinimized(); pump(2.5)
    hs_ack("hide1_seen")
    r = hs_wait("hide2_seen", 60)
    check("phone: Multi-View minimized -> the tile stays live (bridge screencast: picture shown, new frames)", r and not r.get("ph") and r.get("new_frames", 0) > 0, r)
    win.mv.showMaximized(); pump(3)
    hs_ack("hide2_seen")
    r = hs_wait("back_seen", 60)
    check("phone: back to the live picture once the Multi-View is restored", r and not r.get("ph"), r)
    hs_ack("back_seen")
    # Focus
    r = hs_wait("focus", 90)
    lf = win.mv.last_focus or {}
    check("phone 'Focus on PC' -> the Multi-View's own Focus ran on that tile (highlight)", r and "focused" in r.get("msg", "") and lf.get("dir") == prof[r.get("tile", A)].directory
          and win.mv.highlight is not None, {"phone": r, "last_focus": lf.get("dir")})
    hs_ack("focus")
    u0 = ctl.usage.get(A).get("checked") or 0
    r = hs_wait("usage", 120)
    u1 = ctl.usage.get(A).get("checked") or 0
    check("phone 'Usage check' -> the existing usage check for that profile ran, new reading saved, phone shows it",
          r and "Usage update" in r.get("msg", "") and u1 > u0 and ctl.usage_asked.get(A, 0) > t0, {"phone": r, "checked": (u0, u1)})
    hs_ack("usage")
    # voice note: a REAL Hark send, only with HBM_E2E_VOICE=1 (off by default: no Hark sends in a normal run)
    if os.environ.get("HBM_E2E_VOICE") != "1":
        r = hs_wait("voice_skipped", 120)
        check("phone voice note -> delivered ONCE into tile A's chat (real Hark send)", True,
              "NOT RUN: HBM_E2E_VOICE not set (no Hark sends); voice upload / delivery covered by test_phone_link + content_voice + phone_screens_e2e", status="NOT RUN")
        hs_ack("voice_skipped")
    else:
        voice_checks()
    r = hs_wait("logout", 60)
    check("phone Logout -> PIN page, the API refuses the old session (401)", r and r.get("login") and r.get("status") == 401, r)
    hs_ack("logout")
    r = hs_wait("done", 60)
    shots = ("phone_01_login.png", "phone_02_live.png", "phone_04_hidden.png") + (("phone_03_sent.png",) if os.environ.get("HBM_E2E_VOICE") == "1" else ())
    check("phone screenshots saved (login, live, hidden" + (", sent" if len(shots) == 4 else "") + ")", r and all(os.path.exists(os.path.join(OUT, f)) for f in shots), r)
    try:
        client.wait(30)
    except Exception:
        client.kill()
    # Logout all phones
    srv_port = ph.server.port
    ck_before = ph.store.secret
    sec.b_out.click(); pump(0.5)
    check("Settings 'Logout all phones' rotates the session secret", ph.store.secret != ck_before)

    # ===== toggle OFF =====
    pid = ph.tunnel.proc.pid if ph.tunnel and ph.tunnel.proc else None
    sec.toggle.setChecked(False)
    pump(3)
    import socket
    s = socket.socket(); s.settimeout(2)
    port_open = s.connect_ex(("127.0.0.1", srv_port)) == 0
    s.close()
    check("toggle OFF: cloudflared process ended, no cloudflared from the tool folder left, server port closed, setting saved OFF",
          not our_cloudflared() and (pid is None or not psutil.pid_exists(pid)) and not port_open and not ctl.settings["phone_link"] and ph.state == "off",
          {"cf": our_cloudflared(), "pid": pid, "port_open": port_open, "state": ph.state})
    open(os.path.join(OUT, "off.txt"), "w").write(url)
    def gone():
        try:
            urllib.request.urlopen(url + "/", timeout=8)
            return False
        except Exception:
            return True
    check("after OFF the old trycloudflare URL no longer reaches the Manager", wait(gone, 40, 2), url)
    check("real phone (Android Chrome / iOS Safari, Add to Home screen, real mic)", True, "no real phone available: headless mobile emulation only", status="NOT RUN")
except Exception:
    import traceback
    tb = traceback.format_exc()
    print(tb, flush=True)
    check("harness ran to the end", False, tb[-1500:])
finally:
    n_pass = sum(1 for _, s in res if s == "PASS"); n_fail = sum(1 for _, s in res if s == "FAIL")
    print(f"SUMMARY {n_pass} PASS / {n_fail} FAIL / {len(res) - n_pass - n_fail} NOT RUN", flush=True)
    try:
        if client and client.poll() is None:
            client.kill()
    except Exception:
        pass
    try:
        ph.stop()
    except Exception:
        pass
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
