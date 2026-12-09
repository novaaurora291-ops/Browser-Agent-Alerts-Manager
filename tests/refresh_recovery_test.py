"""Refresh recovery test: real Cent, pilot APPDATA (port 47992), profile copies E (signed-in) + M (fresh, no bridge)."""
import json, os, sys, time, shutil, traceback, urllib.request
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass
ROOT = sys.argv[1]
BASE = r"D:\hbm_pilot"
os.environ["APPDATA"] = os.path.join(BASE, "appdata", "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(BASE, "appdata", "Local")
sys.path.insert(0, ROOT)
PORT = 47992
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRC = os.path.join(BASE, "profiles", "GN-Pilot-B")
E_DIR = os.path.join(BASE, "profiles", "GN-Pilot-E"); M_DIR = os.path.join(BASE, "profiles", "HBM-Missing")
CDP = {E_DIR: 9557, M_DIR: 9558}
res = []
def check(name, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL"); res.append({"check": name, "result": st, "evidence": ev})
    print(f"{st} {name} :: {str(ev)[:600]}", flush=True)
def note(*a): print("..", *a, flush=True)
import psutil
def kill_dir(d):
    for x in psutil.process_iter(["name", "cmdline"]):
        if (x.info["name"] or "").lower() == "chrome.exe" and any(d.lower() in (c or "").lower() for c in (x.info["cmdline"] or [])):
            try: x.kill()
            except Exception: pass
for d in (E_DIR, M_DIR): kill_dir(d)
time.sleep(2)
for d in (E_DIR, M_DIR):
    if os.path.exists(d): shutil.rmtree(d, ignore_errors=True)
skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
shutil.copytree(SRC, E_DIR, ignore=skip)
os.makedirs(M_DIR)
from hark_manager import config
config.BRIDGE_PORT = PORT
SEC = os.path.join(BASE, "appdata", "pilot_secrets.json")
def _load():
    try: return json.load(open(SEC, encoding="utf-8"))
    except Exception: return {}
def _set(n, v):
    d = _load(); d[n] = v; json.dump(d, open(SEC, "w", encoding="utf-8"))
config.get_secret, config.set_secret = (lambda n: _load().get(n)), _set
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bridge_mod
bridge_mod.BRIDGE_PORT = PORT
from hark_manager import chrome, installer
import websocket
s = dict(config.DEFAULTS)
s.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, keep_docked=False,
         managed_profiles=[{"id": "gnpe01", "name": "Rec E", "exe": CENT, "data_dir": E_DIR, "created": time.time(), "tagged": True},
                           {"id": "gnpm01", "name": "Rec Missing", "exe": CENT, "data_dir": M_DIR, "created": time.time(), "tagged": True}])
os.makedirs(config.APPDATA, exist_ok=True)
json.dump(s, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
for fn in ("last_refresh.json",):
    try: os.remove(os.path.join(config.APPDATA, fn))
    except Exception: pass
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setQuitOnLastWindowClosed(False)
config.ensure_extension()
from hark_manager import core
ctl = core.Controller()
from hark_manager.ui import pages
page = pages.ProfilesPage(ctl)
E = ctl.profile("hbm:gnpe01"); M = ctl.profile("hbm:gnpm01")
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.02)
def launch(p, url="https://hark.com/chat"):
    # straight launch: no --load-extension and no launch-time Developer mode fix, as a profile the user opened earlier
    chrome.launch_managed(p, CENT, url, ext_dir=None, extra=[f"--remote-debugging-port={CDP[p.data_dir]}"])
def close(p):
    import win32gui, win32con
    for it in chrome.windows_for(p):
        h = it[0] if isinstance(it, (tuple, list)) else it
        try: win32gui.PostMessage(int(h), win32con.WM_CLOSE, 0, 0)
        except Exception: pass
    pump(7); kill_dir(p.data_dir); pump(2)
def cdp_ext(p, expr):
    """Evaluate expr on a CDP-made chrome://extensions target (closed again)."""
    port = CDP[p.data_dir]
    ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5))
    bw = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    bw.send(json.dumps({"id": 1, "method": "Target.createTarget", "params": {"url": "chrome://extensions", "background": True}}))
    tid = None
    while tid is None:
        m = json.loads(bw.recv())
        if m.get("id") == 1: tid = m["result"]["targetId"]
    pump(3)
    t = next(x for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5)) if x["id"] == tid)
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
    out = None
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == 2:
            r = m.get("result") or {}; out = r.get("result", {}).get("value") if "exceptionDetails" not in r else {"exc": str(r["exceptionDetails"])[:300]}; break
    ws.close()
    bw.send(json.dumps({"id": 3, "method": "Target.closeTarget", "params": {"targetId": tid}})); pump(1); bw.close()
    return out
EXT = "(async()=>{const c=await chrome.developerPrivate.getProfileConfiguration(); const l=await chrome.developerPrivate.getExtensionsInfo({includeDisabled:true}); return {dev:c.inDeveloperMode, bridge:l.filter(e=>e.name==='Hark Browser Manager Bridge').map(e=>({id:e.id,state:e.state,path:(e.prettifiedPath||''),unsupportedDev:e.disableReasons&&e.disableReasons.unsupportedDeveloperExtension}))}})()"
def tab_titles(p):
    try: return [(x.get("type"), (x.get("url") or "")[:60]) for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP[p.data_dir]}/json", timeout=5)) if x.get("type") == "page"]
    except Exception as e: return str(e)
def wait_live(p, sec):
    end = time.time() + sec
    while time.time() < end:
        pump(1)
        if ctl.bridge_live(p): return True
    return False
def click_refresh(sec=240):
    t0 = time.time()
    page.refresh_btn.click()
    pump(1)
    end = time.time() + sec
    while time.time() < end:
        pump(0.5)
        if page.refresh_btn.isEnabled() and not ctl.fr.get("running") and ctl.fr.get("end", 0) and ctl.fr["end"] > t0: break
    try: lr = json.load(open(os.path.join(config.APPDATA, "last_refresh.json"), encoding="utf-8"))
    except Exception as e: lr = {"err": str(e)}
    return round(time.time() - t0, 1), lr
def loglines(t0, pat):
    out = []
    for l in open(config.LOG_PATH, encoding="utf-8", errors="replace"):
        if pat in l and l[:19] >= time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)): out.append(l.strip()[:220])
    return out
try:
    # ---------- setup: E has its own unpacked bridge (Load unpacked), paired, then Developer mode OFF ----------
    launch(E); pump(15)
    ids = cdp_ext(E, EXT)
    note("setup start", ids)
    for b in (ids or {}).get("bridge", []):
        cdp_ext(E, f"chrome.management.uninstall('{b['id']}',{{showConfirmDialog:false}}).then(()=>1)")
    ext = config.ensure_profile_extension(E.data_dir, E.tag)
    ok, msg = installer.install_bridge(E, ext, CENT)
    note("install", ok, msg)
    pump(8); ctl.pair_bridge(E)
    lv = wait_live(E, 60)
    note("setup live after install", lv)
    cdp_ext(E, "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode:false}).then(()=>1)")
    close(E)
    pre = chrome.bridge_devmode_state(E)
    check("Setup: E has own unpacked bridge (location 4) + Developer mode OFF", ok and pre["installed"] and pre["dev_mode"] is False, {"install": msg, "paired_live": lv, "state": pre})
    # ---------- Case A: installed + Developer mode OFF, opened without the bridge flag ----------
    launch(E); launch(M, "https://hark.com/")
    pump(25)
    ctl.refresh_windows(); pump(2)
    st0 = cdp_ext(E, EXT)
    check("Case A precondition: E open, bridge disabled (unsupported developer extension), not live", (not ctl.bridge_live(E)) and any(b["state"] != "ENABLED" for b in st0["bridge"]), {"live": ctl.bridge_live(E), "ext": st0})
    before_tabs = installer._selected_tabs(E)
    note("E selected tab before", before_tabs, tab_titles(E))
    tA = time.time()
    dur, lr = click_refresh()
    after_tabs = installer._selected_tabs(E)
    stA = cdp_ext(E, EXT)
    rec = loglines(tA, "refresh recovery")
    check("Case A: Developer mode switched ON through chrome://extensions toggle", stA["dev"] is True and any("developer mode on (" in l for l in rec), {"cdp": stA, "log": [l for l in rec if "developer mode" in l]})
    check("Case A: fresh Bridge heartbeat after toggle", any("fresh heartbeat seen" in l for l in rec) and ctl.bridge_live(E), {"log": [l for l in rec if "heartbeat" in l], "bridge_live": ctl.bridge_live(E)})
    rE = (lr.get("profiles") or {}).get("Rec E", {})
    check("Case A: VPN, Hark status and Check Limit refreshed after Live", bool(rE) and rE.get("activity") not in (None, "unknown", "Unknown") and rE.get("vpn") not in (None, "unknown") and "Unknown" not in (rE.get("limit") or "Unknown"), {"secs": dur, "row": rE})
    check("Case A: temporary Extensions tab closed, previous tab in front again", not any("chrome://extensions" in u for _t, u in tab_titles(E)) and [n for _h, n in after_tabs] == [n for _h, n in before_tabs], {"before": before_tabs, "after": after_tabs, "tabs": tab_titles(E)})
    rM = (lr.get("recovery_only") or {}).get("Rec Missing") or (lr.get("profiles") or {}).get("Rec Missing", {}).get("recovery")
    check("Case C: Bridge missing shown, no recovery attempted", "Bridge missing" in str(rM) and not any(M.data_dir in l and "developer mode" in l for l in rec), {"M": rM, "M_tabs": tab_titles(M)})
    # ---------- Case B: already live -> straight normal refresh ----------
    tB = time.time()
    durB, lrB = click_refresh()
    recB = [l for l in loglines(tB, "refresh recovery") if E.data_dir in l]
    rEB = (lrB.get("profiles") or {}).get("Rec E", {})
    check("Case B: already live -> no recovery, normal refresh", not recB and bool(rEB) and rEB.get("activity") not in (None, "unknown") and not any("chrome://extensions" in u for _t, u in tab_titles(E)),
          {"recovery_lines_for_E": recB, "secs": durB, "row": rEB})
    # ---------- Case D: toggle locked (simulated: the real toggle reported as disabled) ----------
    cdp_ext(E, "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode:false}).then(()=>1)")
    close(E); launch(E); pump(25); ctl.refresh_windows(); pump(2)
    # the bridge state is cleared after STALE; force "not live" for this profile so the click sees it as down
    (ctl.state.get(E.directory) or {})["t"] = 0
    real = installer._dev_toggle
    class Locked:
        def __init__(s, b): s.b = b
        def get_toggle_state(s): return s.b.get_toggle_state()
        def is_enabled(s): return False
        def toggle(s): raise RuntimeError("locked")
    installer._dev_toggle = lambda w: (Locked(real(w)) if real(w) else None)
    tD = time.time()
    durD, lrD = click_refresh()
    installer._dev_toggle = real
    recD = loglines(tD, "refresh recovery")
    stD = cdp_ext(E, EXT)
    rED = (lrD.get("profiles") or {}).get("Rec E", {})
    check("Case D (simulated lock): 'Developer mode blocked by policy' shown, toggle untouched, tab closed", "Developer mode blocked by policy" in rED.get("recovery", "") and stD["dev"] is False and not any("chrome://extensions" in u for _t, u in tab_titles(E)),
          {"row": rED, "dev_after": stD["dev"], "log": [l for l in recD if "developer mode" in l]})
except Exception:
    check("script error", False, traceback.format_exc()[-900:])
finally:
    json.dump(res, open(os.path.join(BASE, "logs", "rectest.json"), "w", encoding="utf-8"), indent=1, default=str)
    print("SUMMARY", {k: sum(1 for r in res if r["result"] == k) for k in ("PASS", "FAIL")}, flush=True)
    for d in (E_DIR, M_DIR): kill_dir(d)
    os._exit(0)
