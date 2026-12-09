"""Refresh recovery with DOCKED windows (the real Manager setup): real Cent, own APPDATA (D:\\hbm_recd, port 47996),
signed-in profile copies X (Extensions tab already open), Y (Manager must open it), L (already live).
Clicks the real Profiles > Refresh button. python refresh_recovery_docked_test.py <code_root> <label>"""
import json, os, sys, time, shutil, traceback, urllib.request
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass
ROOT, LABEL = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "run")
BASE = r"D:\hbm_recd"
OUT = os.path.join(BASE, LABEL)
shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(BASE, "appdata", "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(BASE, "appdata", "Local")
shutil.rmtree(os.path.join(BASE, "appdata"), ignore_errors=True)
sys.path.insert(0, ROOT)
PORT = 47996
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
PROF = os.path.join(BASE, "profiles")
SRC = {"rdx001": r"D:\hbm_pilot\profiles\GN-Pilot-B", "rdy001": r"D:\hbm_pilot\profiles\GN-Pilot-B", "rdl001": r"D:\hbm_pilot\profiles\GN-Pilot-A"}
NAMES = {"rdx001": "Rec X (ext tab open)", "rdy001": "Rec Y (Manager opens)", "rdl001": "Rec L (live)"}
DIRS = {t: os.path.join(PROF, t) for t in SRC}
CDP = {DIRS["rdx001"]: 9561, DIRS["rdy001"]: 9562, DIRS["rdl001"]: 9563}
res = []
def check(name, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL"); res.append({"check": name, "result": st, "evidence": ev})
    print(f"{st} {name} :: {str(ev)[:700]}", flush=True)
def note(*a): print("..", *a, flush=True)
import psutil
def kill_dir(d):
    for x in psutil.process_iter(["name", "cmdline"]):
        if (x.info["name"] or "").lower() == "chrome.exe" and any(d.lower() in (c or "").lower() for c in (x.info["cmdline"] or [])):
            try: x.kill()
            except Exception: pass
for d in DIRS.values(): kill_dir(d)
time.sleep(2)
skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
for t, s in SRC.items():
    shutil.rmtree(DIRS[t], ignore_errors=True); shutil.copytree(s, DIRS[t], ignore=skip)
from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bridge_mod
bridge_mod.BRIDGE_PORT = PORT
from hark_manager import chrome, installer
import websocket
s = dict(config.DEFAULTS)
s.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, keep_docked=True, show_previews=True,
         managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": DIRS[t], "created": time.time(), "tagged": True} for t in SRC])
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
json.dump(s, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
config.ensure_extension()
from hark_manager import core
DROP = set()
_hr = core.Controller.handle_report
def _drop(self, rep):
    try:
        if any(t in json.dumps(rep, default=str) for t in DROP): return None
    except Exception: pass
    return _hr(self, rep)
core.Controller.handle_report = _drop
ctl = core.Controller()
from hark_manager.ui import style, pages
style.apply_theme("light")
X, Y, L = (ctl.profile("hbm:" + t) for t in ("rdx001", "rdy001", "rdl001"))
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.02)
def launch(p, url="https://hark.com/chat"):
    chrome.launch_managed(p, CENT, url, ext_dir=None, extra=[f"--remote-debugging-port={CDP[p.data_dir]}"])
def close(p):
    import win32gui, win32con
    hs = [it[0] for it in chrome.windows_for(p)] + ([ctl.embedded[p.directory]] if p.directory in ctl.embedded else [])
    for h in hs:
        try: win32gui.PostMessage(int(h), win32con.WM_CLOSE, 0, 0)
        except Exception: pass
    pump(7); kill_dir(p.data_dir); pump(2)
def cdp(p, method, params):
    port = CDP[p.data_dir]
    ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5))
    bw = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    bw.send(json.dumps({"id": 1, "method": method, "params": params}))
    while True:
        m = json.loads(bw.recv())
        if m.get("id") == 1: bw.close(); return m.get("result")
def cdp_ext(p, expr):
    tid = cdp(p, "Target.createTarget", {"url": "chrome://extensions", "background": True})["targetId"]
    pump(3)
    port = CDP[p.data_dir]
    t = next(x for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5)) if x["id"] == tid)
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
    out = None
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == 2:
            r = m.get("result") or {}; out = r.get("result", {}).get("value") if "exceptionDetails" not in r else {"exc": str(r["exceptionDetails"])[:300]}; break
    ws.close(); cdp(p, "Target.closeTarget", {"targetId": tid}); pump(1)
    return out
EXT = "(async()=>{const c=await chrome.developerPrivate.getProfileConfiguration(); const l=await chrome.developerPrivate.getExtensionsInfo({includeDisabled:true}); return {dev:c.inDeveloperMode, bridge:l.filter(e=>e.name==='Hark Browser Manager Bridge').map(e=>({id:e.id,state:e.state,path:(e.prettifiedPath||'')}))}})()"
def tabs(p):
    try: return [((x.get("title") or "")[:40], (x.get("url") or "")[:50]) for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP[p.data_dir]}/json", timeout=5)) if x.get("type") == "page"]
    except Exception as e: return str(e)
def hark_ok(p):
    t = tabs(p)
    return isinstance(t, list) and any("hark.com" in u and "hark" in ti.lower() and "sign" not in ti.lower() and "log in" not in ti.lower() for ti, u in t)
def wait_live(p, sec):
    end = time.time() + sec
    while time.time() < end:
        pump(1)
        if ctl.bridge_live(p): return True
    return False
def loglines(t0, pat):
    out = []
    for l in open(config.LOG_PATH, encoding="utf-8", errors="replace"):
        if pat in l and l[:19] >= time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)): out.append(l.strip()[:240])
    return out
def shot(name):
    p = os.path.join(OUT, name + ".png")
    try: win.grab().save(p)
    except Exception as e: return f"grab failed {e}"
    return p
def card(p):
    w = page.items.get(p.directory)
    return {"badge": w.badge.text() if w is not None and w.res.isVisible() else "", "sub": w.badge_sub.text() if w is not None and w.res.isVisible() else "",
            "tooltip": w.badge.toolTip() if w is not None else ""} if w is not None else {}
def dock_all():
    win.open_multiview(); pump(15)
    mv = win.mv
    if mv is not None: mv.close()
    pump(6); ctl.refresh_windows(); pump(2)
def click_refresh(sec=300):
    t0 = time.time()
    b = page.refresh_btn
    b.click(); pump(1)
    texts = {b.text().strip()}
    end = time.time() + sec
    while time.time() < end:
        pump(0.5); texts.add(b.text().strip())
        if b.isEnabled() and not ctl.fr.get("running") and ctl.fr.get("end", 0) and ctl.fr["end"] > t0: break
    pump(2)
    try: lr = json.load(open(os.path.join(config.APPDATA, "last_refresh.json"), encoding="utf-8"))
    except Exception as e: lr = {"err": str(e)}
    return round(time.time() - t0, 1), lr, b.text().strip(), b.isEnabled(), sorted(texts)[:8]
def make_dev_off(p):
    cdp_ext(p, "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode:false}).then(()=>1)")
    pump(8); ctl.refresh_windows(); pump(2)   # no relaunch: a launch through the Manager turns it ON again
    (ctl.state.get(p.directory) or {})["t"] = 0
def row(lr, p): return (lr.get("profiles") or {}).get(p.name, {})
def fresh_ok(r): return bool(r) and r.get("activity") not in (None, "unknown") and r.get("vpn") not in (None, "unknown") and "Unknown" not in (r.get("limit") or "Unknown")
win = None
try:
    # ---------- setup: X and Y get their own unpacked bridge, paired, then Developer mode OFF ----------
    for p in (X, Y):
        launch(p); pump(15)
        for b in (cdp_ext(p, EXT) or {}).get("bridge", []):
            cdp_ext(p, f"chrome.management.uninstall('{b['id']}',{{showConfirmDialog:false}}).then(()=>1)")
        ok, msg = installer.install_bridge(p, config.ensure_profile_extension(p.data_dir, p.tag), CENT)
        pump(8); ctl.pair_bridge(p); lv = wait_live(p, 60)
        cdp_ext(p, "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode:false}).then(()=>1)")
        close(p)
        st = chrome.bridge_devmode_state(p)
        check(f"Setup {p.name}: own bridge installed + Developer mode OFF", ok and st["installed"] and st["dev_mode"] is False, {"install": msg, "live_after_install": lv, "state": st})
    from hark_manager.ui.main_window import MainWindow
    win = MainWindow(ctl); win.resize(1700, 1000); win.show()
    page = win.profiles
    pump(3)
    # ---------- open: X with Extensions tab in front, Y on Hark chat, L live through the Manager ----------
    launch(X); launch(Y); pump(18)
    cdp(X, "Target.createTarget", {"url": "chrome://extensions", "background": False}); pump(4)
    ctl.open_in(L, "https://hark.com/chat")
    lvL = wait_live(L, 70)
    ctl.refresh_windows(); pump(2)
    dock_all()
    docked = {p.name: p.directory in ctl.embedded and not chrome.windows_for(p) for p in (X, Y, L)}
    devX, devY = cdp_ext(X, EXT), cdp_ext(Y, EXT)
    selX, selY = installer._selected_tabs(X), installer._selected_tabs(Y)
    check("Precondition: X, Y, L docked inside the Manager (no desktop window)", all(docked.values()), docked)
    check("Precondition: X + Y bridge installed but off (Developer mode OFF), not live; L live", devX["dev"] is False and devY["dev"] is False and not ctl.bridge_live(X) and not ctl.bridge_live(Y) and lvL and ctl.bridge_live(L),
          {"X": devX, "Y": devY, "L_live": ctl.bridge_live(L)})
    check("Precondition: X has its Extensions tab in front, Y its Hark chat", any(n.lower().startswith("extensions") for _h, n in selX) and any("hark" in n.lower() for _h, n in selY), {"X": selX, "Y": selY})
    tabsX0, tabsY0, tabsL0 = tabs(X), tabs(Y), tabs(L)
    before = shot("1_before_refresh")
    # ---------- Run 1: the real Refresh click ----------
    t1 = time.time()
    dur, lr, btxt, ben, seen_txt = click_refresh()
    after = shot("2_after_refresh")
    rec = loglines(t1, "refresh recovery")
    devX1, devY1 = cdp_ext(X, EXT), cdp_ext(Y, EXT)
    for p, dv, sel0, t0s in ((X, devX1, selX, tabsX0), (Y, devY1, selY, tabsY0)):
        mine = [l for l in rec if p.directory in l]
        check(f"{p.name}: Developer mode ON in THIS profile", dv["dev"] is True and any("developer mode on (" in l or "developer mode already" in l for l in mine), {"cdp": dv, "log": [l for l in mine if "developer mode" in l]})
        check(f"{p.name}: fresh Bridge Live heartbeat from this profile", any("fresh heartbeat seen" in l for l in mine) and ctl.bridge_live(p), {"log": [l for l in mine if "heartbeat" in l], "live": ctl.bridge_live(p)})
        check(f"{p.name}: then Hark, VPN and Limit refreshed", fresh_ok(row(lr, p)), row(lr, p))
        selA = installer._selected_tabs(p)
        check(f"{p.name}: Hark tab + session kept, same tab in front as before", hark_ok(p) and [n for _h, n in selA] == [n for _h, n in sel0], {"before": sel0, "after": selA, "tabs": tabs(p)})
    extX = [u for _t, u in tabs(X) if u.startswith("chrome://extensions")]
    extY = [u for _t, u in tabs(Y) if u.startswith("chrome://extensions")]
    check("X: user's own Extensions tab left open; Y: temporary Extensions tab closed", len(extX) == 1 and not extY, {"X": tabs(X), "Y": tabs(Y)})
    recL = [l for l in rec if L.directory in l]
    check(f"{L.name}: already live -> normal Refresh, no recovery, tabs unchanged", not recL and fresh_ok(row(lr, L)) and tabs(L) == tabsL0, {"recovery_lines": recL, "row": row(lr, L)})
    check("Refresh button back to 'Refresh' and enabled", btxt == "Refresh" and ben, {"text": btxt, "enabled": ben, "seen": seen_txt, "secs": dur})
    # ---------- Run 2: toggle locked (simulated: the real toggle reported disabled) on Y ----------
    make_dev_off(Y); dock_all()
    real = installer._dev_toggle
    class Locked:
        def __init__(s, b): s.b = b
        def get_toggle_state(s): return s.b.get_toggle_state()
        def is_enabled(s): return False
        def toggle(s): raise RuntimeError("locked")
    installer._dev_toggle = lambda w: (Locked(real(w)) if real(w) else None)
    t2 = time.time()
    dur2, lr2, btxt2, ben2, seen2 = click_refresh()
    installer._dev_toggle = real
    lock = shot("3_after_lock")
    dv2 = cdp_ext(Y, EXT); c2 = card(Y)
    check(f"{Y.name} LOCK (simulated): exact reason on the profile, toggle untouched, temp tab closed, button back", "Developer mode blocked by policy" in c2.get("badge", "") and "policy se locked" in c2.get("tooltip", "") and dv2["dev"] is False
          and not any(u.startswith("chrome://extensions") for _t, u in tabs(Y)) and btxt2 == "Refresh" and ben2 and hark_ok(Y), {"card": c2, "dev": dv2["dev"], "button": btxt2, "secs": dur2})
    # ---------- Run 3: recovery timeout on Y (toggle works, but its heartbeat never arrives) ----------
    make_dev_off(Y); dock_all()
    DROP.add("rdy001")
    if hasattr(pages, "RECOVERY_WAIT"): pages.RECOVERY_WAIT = 20
    dur3, lr3, btxt3, ben3, seen3 = click_refresh()
    DROP.discard("rdy001")
    tmo = shot("4_after_timeout")
    c3 = card(Y)
    check(f"{Y.name} TIMEOUT: exact reason on the profile, button back to Refresh", "Bridge live nahi" in c3.get("badge", "") and "timeout" in c3.get("tooltip", "").lower() and btxt3 == "Refresh" and ben3 and hark_ok(Y),
          {"card": c3, "button": btxt3, "secs": dur3})
    check(f"{X.name} + {L.name} unaffected in lock/timeout runs", fresh_ok(row(lr2, X)) and fresh_ok(row(lr2, L)) and fresh_ok(row(lr3, X)) and fresh_ok(row(lr3, L)),
          {"run2": [row(lr2, X), row(lr2, L)], "run3": [row(lr3, X), row(lr3, L)]})
    print("SHOTS", json.dumps([before, after, lock, tmo]), flush=True)
except Exception:
    check("script error", False, traceback.format_exc()[-1200:])
finally:
    json.dump(res, open(os.path.join(OUT, "result.json"), "w", encoding="utf-8"), indent=1, default=str)
    print("SUMMARY", LABEL, {k: sum(1 for r in res if r["result"] == k) for k in ("PASS", "FAIL")}, flush=True)
    try:
        if win is not None and win.mv is not None: win.mv.close()
    except Exception: pass
    for d in DIRS.values(): kill_dir(d)
    os._exit(0)
