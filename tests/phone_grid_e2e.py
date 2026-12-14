"""Phone Live grid with REAL running profiles (v1.0.34), fully isolated, never on the user's work: 3 FRESH Cent profiles
(new empty data folders under <out>, a public test page, no Hark account, nothing is sent anywhere), the Manager's own
Controller + main window + Live Multi-View, its bridge on an own port, the phone server on 127.0.0.1:<port> (no
tunnel) and a headless 412 px Chromium (Playwright) as the phone.

  G1  Multi-View open, 3 docked tiles: the phone's Live grid lists 3 profiles, every one "Online" (green dot) with a
      picture within 5 s of opening the page
  G2  tap a tile: a picture within ~3 s ("Connecting…" never sticks: last picture / JPEG first, live video later)
  G3  Multi-View MINIMIZED on the PC (the usual case while the user is away): still 3 Online, pictures keep coming
      (bridge screencast) or at least the last picture stays; the tile view shows a picture within ~3 s
  G4  a bridge that is slow / silent (bridge_seen False) while Cent runs: the profile stays Online in the grid
  G5  Multi-View closed: the running profiles (own windows) stay listed and Online with pictures
usage: python tests/phone_grid_e2e.py <code_root> <out_dir> [phone_port] [bridge_port]"""
import json
import os
import shutil
import sys
import threading
import time

ROOT, OUT = sys.argv[1], sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 48142
BPORT = int(sys.argv[4]) if len(sys.argv) > 4 else 48141
assert 47823 not in (PORT, BPORT)
CENT = os.environ.get("HBM_TEST_CENT") or r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
TAGS = ["grd001", "grd002", "grd003"]
NAMES = {t: f"Grid {i + 1}" for i, t in enumerate(TAGS)}
PROF = os.path.join(OUT, "profiles")
SHOTS = os.environ.get("HBM_GRID_SHOTS") or OUT
TEST_URL = os.environ.get("HBM_GRID_URL") or "https://example.com/"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(PROF, exist_ok=True)
os.makedirs(SHOTS, exist_ok=True)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"))
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
os.environ["HBM_BRIDGE_PORT"] = str(BPORT)
os.environ["HBM_INSTANCE"] = "HBM_GRID_E2E"
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, ROOT)
import psutil   # noqa: E402

R, RES = [], {}
LOGF = open(os.path.join(OUT, "e2e.log"), "w", encoding="utf-8")


def log(*a):
    s = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(s, flush=True)
    LOGF.write(s + "\n")
    LOGF.flush()


def check(name, ok, info=""):
    R.append(bool(ok))
    log(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:900]))


def ours():
    out = []
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                out.append(x)
        except Exception:
            pass
    return out


from hark_manager import config   # noqa: E402
assert config.BRIDGE_PORT == BPORT, config.BRIDGE_PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
os.makedirs(config.APPDATA, exist_ok=True)
os.makedirs(config.LOCALDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
          low_usage_sound=False, auto_handoff=False, restore_last_view=False, phone_link=False,
          managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True}
                            for t in TAGS])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtCore import QSettings          # noqa: E402
from PySide6.QtWidgets import QApplication    # noqa: E402
app = QApplication(sys.argv)
app.setApplicationName(config.APP_TITLE)
app.setQuitOnLastWindowClosed(False)
_q = QSettings(os.environ["HBM_QSETTINGS_INI"], QSettings.IniFormat)
_q.setValue("multiview/layout", "3 Columns (Portrait)")
_q.sync()
from hark_manager import core, phone_link     # noqa: E402
from hark_manager.ui import style             # noqa: E402
from hark_manager.ui.main_window import MainWindow   # noqa: E402
ctl = core.Controller()
style.apply_theme("light")
win = MainWindow(ctl)
win.resize(1500, 950)
win.show()
prof = {p.tag: p for p in ctl.profiles}
ph = ctl.phone


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.02)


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


def frames_info():
    now = time.time()
    with ph.lock:
        return {t: {"src": f.get("src"), "why": f.get("why"), "n": f.get("n"), "age": round(now - f.get("t", 0), 1) if f.get("t") else None}
                for t, f in ph.frames.items()}


# ---------------- the phone (its own thread; Qt keeps pumping here) ----------------
CMD, ANS = [], {}
DONE = threading.Event()


def phone_call(name, s=120):
    """Ask the phone thread to run step `name`; pump Qt until it answers."""
    ev = threading.Event()
    CMD.append((name, ev))
    t = time.time() + s
    while not ev.is_set() and time.time() < t and not DONE.is_set():
        app.processEvents()
        time.sleep(0.02)
    return ANS.get(name)


GRID_JS = """() => [...document.querySelectorAll('#tiles .tile')].map(b => ({id: b.dataset.id, st: b.querySelector('.sub .st').textContent,
    off: b.querySelector('.sub .d').classList.contains('off'), pic: !b.querySelector('.thumb img').hidden && !!b.querySelector('.thumb img').src,
    tw: b.querySelector('.tw').hidden ? '' : b.querySelector('.tw').textContent}))"""
TILE_JS = """() => ({ph: !document.getElementById('ph').hidden, phT: document.getElementById('phT').textContent,
    phS: document.getElementById('phS').textContent, img: !document.getElementById('frame').hidden, vid: !document.getElementById('vidT').hidden,
    mode: window.__hbm.views.tile.mode, frames: window.__hbm.views.tile.frames, live: document.getElementById('liveT').textContent})"""


def watch_grid(page, secs, need=3):
    """Poll the grid until `need` tiles are Online (green) with a picture; returns (seconds or None, last state)."""
    t0 = time.time()
    g = []
    while time.time() - t0 < secs:
        g = page.evaluate(GRID_JS)
        good = [x for x in g if x["st"].startswith("Online") and not x["off"] and x["pic"]]
        if len(g) == need and len(good) == need:
            return round(time.time() - t0, 2), g
        time.sleep(0.1)
    return None, g


def watch_tile(page, secs):
    """Open state of the tile view: seconds until a picture shows, the placeholder texts seen on the way."""
    t0 = time.time()
    seen = []
    while time.time() - t0 < secs:
        s = page.evaluate(TILE_JS)
        if s["ph"] and s["phT"] not in seen:
            seen.append(s["phT"])
        if not s["ph"] and (s["img"] or s["vid"]):
            return round(time.time() - t0, 2), seen, s
        time.sleep(0.05)
    return None, seen, page.evaluate(TILE_JS)


def phone():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            br = p.chromium.launch(headless=True)
            ctx = br.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2.625, is_mobile=True, has_touch=True, locale="en-US")
            page = ctx.new_page()
            page.on("console", lambda m: log("console", m.type, m.text[:200]) if m.type in ("error", "warning") else None)
            while not DONE.is_set():
                if not CMD:
                    time.sleep(0.05)
                    continue
                name, ev = CMD.pop(0)
                try:
                    ANS[name] = STEPS[name](page)
                except Exception as e:
                    import traceback
                    ANS[name] = {"EXC": repr(e), "tb": traceback.format_exc()[-1500:]}
                ev.set()
                if name == "close":
                    break
            br.close()
    except Exception as e:
        import traceback
        log("PHONE CRASH", repr(e), traceback.format_exc())
    finally:
        DONE.set()


def st_login(page):
    page.goto(f"http://localhost:{PORT}/", wait_until="domcontentloaded")
    page.wait_for_selector("#login:not([hidden])", timeout=15000)
    page.evaluate("() => { localStorage.setItem('hbm_tab', 'grid'); localStorage.setItem('hbm_cfg', JSON.stringify({video:'auto', fps:5, q:'medium', thumb:3})); }")
    t0 = time.time()
    page.fill("#pin", "482913")
    page.wait_for_selector("#app:not([hidden])", timeout=15000)
    t, g = watch_grid(page, 12)
    page.screenshot(path=os.path.join(SHOTS, "grid_g1.png"))
    return {"t": t, "grid": g, "since_pin": round(time.time() - t0, 2)}


def st_tile(page):
    page.click("#tiles .tile[data-id=grd001]")
    page.wait_for_selector("#tab-tile:not([hidden])")
    t, seen, s = watch_tile(page, 15)
    time.sleep(1.5)
    s2 = page.evaluate(TILE_JS)
    page.screenshot(path=os.path.join(SHOTS, "tile_g2.png"))
    page.click("#back")
    return {"t": t, "seen": seen, "s": s, "after": s2}


def st_grid(page):
    page.click("#tabs button[data-tab=grid]")
    t, g = watch_grid(page, 12)
    return {"t": t, "grid": g}


def st_grid_fresh(page):
    """A fresh page load (no pictures cached in the page), then the grid."""
    page.reload()
    page.wait_for_selector("#app:not([hidden])", timeout=15000)
    page.click("#tabs button[data-tab=grid]")
    t, g = watch_grid(page, 12)
    return {"t": t, "grid": g}


def st_pics_flow(page):
    """Are the grid pictures still being renewed (new blob URLs) over 8 s?"""
    a = page.evaluate("() => [...document.querySelectorAll('#tiles .thumb img')].map(i => i.src)")
    time.sleep(8)
    b = page.evaluate("() => [...document.querySelectorAll('#tiles .thumb img')].map(i => i.src)")
    return {"renewed": sum(1 for x, y in zip(a, b) if x and y and x != y), "n": len(b)}


def st_shot(page):
    page.screenshot(path=os.path.join(SHOTS, "grid_now.png"))
    return True


STEPS = {"login": st_login, "tile": st_tile, "grid": st_grid, "grid_fresh": st_grid_fresh, "pics_flow": st_pics_flow, "shot": st_shot,
         "close": lambda page: True}


def all_online(g):
    return len(g or []) == 3 and all(x["st"].startswith("Online") and not x["off"] for x in g)


try:
    if ours():
        log("NOT RUN: test profiles already running")
        os._exit(2)
    pump(2)
    for t in TAGS:
        ctl.open_in(prof[t], TEST_URL)
    ok = wait(lambda: all(ctl.bridge_live(prof[t]) for t in TAGS), 150)
    check("3 fresh Cent profiles running with the Manager's bridge live", ok,
          {t: (ctl.bridge_live(prof[t]), (ctl.state.get(prof[t].directory) or {}).get("ver")) for t in TAGS})
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in TAGS), 90)
    pump(3)
    check("Live Multi-View: 3 docked tiles", ok, [(p.dir, p.hwnd) for p in (win.mv.panes if win.mv else [])])

    # phone server like PhoneLink.start(), without a tunnel
    ph.store.set_pin("482913")
    ph.server = phone_link.PhoneServer(ph, ph.store, os.path.join(ROOT, "hark_manager", "phone_web"), log=lambda m: log("srv", m))
    ph.server.start(PORT)
    ph.t_snap.start()
    ph._snapshot()
    ph.cap_run = True
    threading.Thread(target=ph._cap_loop, daemon=True).start()
    threading.Thread(target=phone, daemon=True).start()

    # ---- G1 ----
    r = phone_call("login", 60) or {}
    RES["g1"] = r
    log("G1", json.dumps(r, default=str)[:1500], frames_info())
    check("G1 Multi-View open: the phone grid shows 3 profiles, all Online (green) with a picture within 5 s",
          r.get("t") is not None and r["t"] <= 5.0 and all_online(r.get("grid")), r)

    # ---- G2 ----
    r = phone_call("tile", 60) or {}
    RES["g2"] = r
    log("G2", json.dumps(r, default=str)[:1500])
    check("G2 tap a tile (Multi-View open): a picture within 3 s, no lasting 'Connecting'", r.get("t") is not None and r["t"] <= 3.0, r)

    # ---- G3: Multi-View minimized ----
    win.mv.showMinimized()
    pump(4)
    r = phone_call("grid_fresh", 60) or {}
    RES["g3_grid"] = r
    log("G3 grid", json.dumps(r, default=str)[:1500], frames_info())
    check("G3 Multi-View minimized: after a fresh page load the grid shows all 3 Online with a picture within 5 s",
          r.get("t") is not None and r["t"] <= 5.0 and all_online(r.get("grid")), r)
    r = phone_call("pics_flow", 30) or {}
    RES["g3_flow"] = r
    log("G3 flow", r, frames_info())
    check("G3 Multi-View minimized: grid pictures keep being renewed (live, not frozen)", r.get("renewed", 0) >= 2, r)
    r = phone_call("tile", 60) or {}
    RES["g3_tile"] = r
    log("G3 tile", json.dumps(r, default=str)[:1500], frames_info())
    check("G3 Multi-View minimized: tap a tile -> a picture within 3 s", r.get("t") is not None and r["t"] <= 3.0, r)
    win.mv.showNormal()
    pump(3)

    # ---- G4: bridge silent while Cent runs ----
    orig_seen = ctl.bridge_seen
    ctl.bridge_seen = lambda p, s=75: False
    pump(2.5)
    r = phone_call("grid", 30) or {}
    RES["g4"] = r
    log("G4", json.dumps(r, default=str)[:1200])
    check("G4 bridge silent (not seen) while Cent runs: still listed and Online with a picture", all_online(r.get("grid")) and r.get("t") is not None, r)
    ctl.bridge_seen = orig_seen
    wait(lambda: all(ph._proc_running(prof[t]) for t in TAGS), 12)
    check("G4 the process check (off the UI thread) sees every running Cent: a profile stays listed with no window and a silent bridge",
          all(ph._proc_running(prof[t]) for t in TAGS), {t: ph._proc_running(prof[t]) for t in TAGS})

    # ---- G5: Multi-View closed ----
    win.mv.close()
    pump(5)
    r = phone_call("grid_fresh", 60) or {}
    RES["g5"] = r
    log("G5", json.dumps(r, default=str)[:1500], frames_info())
    check("G5 Multi-View closed: the 3 running profiles stay listed, Online, with a picture within 5 s",
          r.get("t") is not None and r["t"] <= 5.0 and all_online(r.get("grid")), r)
    phone_call("shot", 20)
    phone_call("close", 20)
except Exception:
    import traceback
    log("HARNESS", traceback.format_exc())
    R.append(False)
finally:
    DONE.set()
    try:
        ph.stop()
    except Exception:
        pass
    for x in ours():
        try:
            x.kill()
        except Exception:
            pass
    json.dump(RES, open(os.path.join(OUT, "results.json"), "w"), indent=1, default=str)
    log(f"SUMMARY {sum(R)}/{len(R)} PASS")
    LOGF.close()
    os._exit(0 if R and all(R) else 1)
