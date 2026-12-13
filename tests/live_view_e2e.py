"""v1.0.28 Phone Link live view, real Windows E2E, fully isolated: a FRESH Cent test profile (no account, nothing of the
user's), own APPDATA / LOCALAPPDATA / keyring service / bridge port, a local animated test page (the counter and
colour change 10x per second), the real bridge extension (1.0.30) and the real Controller + PhoneLink capture + phone
server (no tunnel unless --tunnel <cloudflared.exe>: then the stream is also read through a trycloudflare link).

Cases, each measured from the phone's live stream (/api/stream, the records the phone page reads):
  1 window visible            -> source window (PrintWindow), fps, pictures change
  2 window covered by another -> source window, fps, pictures change
  3 window minimized          -> source bridge (DevTools screencast), fps, pictures change, no "debugging" bar
  4 window hidden (SW_HIDE)   -> source bridge, fps
  5 restored                  -> back to window, the bridge screencast stops by itself
  6 a profile started WITHOUT the v1.0.28 flag, minimized -> 'Tile hidden' with the reason (no debugging bar risk)
  7 phone page (Playwright, Pixel 7) on the stream while minimized: pictures update, fps badge
usage: python live_view_e2e.py <code_root> <out_dir> [--tunnel path\\to\\cloudflared.exe]"""
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], os.path.abspath(sys.argv[2])
CF = sys.argv[sys.argv.index("--tunnel") + 1] if "--tunnel" in sys.argv else ""
CENT = os.path.join(os.environ["LOCALAPPDATA"], "CentBrowser", "Application", "chrome.exe")
PW_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright")
PORT = "47996"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ.update(APPDATA=os.path.join(OUT, "Roaming"), LOCALAPPDATA=os.path.join(OUT, "Local"), HBM_BRIDGE_PORT=PORT,
                  HBM_KEYRING_SERVICE="HarkBrowserManager-hbm28test", HBM_MUTE_SOUND="1",
                  HBM_QSETTINGS_INI=os.path.join(OUT, "mv.ini"), HBM_INSTANCE="hbm28_live")
sys.path.insert(0, ROOT)
import psutil                                          # noqa: E402
import win32con                                        # noqa: E402
import win32gui                                        # noqa: E402

R = []


def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    R.append(st)
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
    with open(os.path.join(OUT, "checks.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")


# ---------- local animated test page ----------
WEB = os.path.join(OUT, "web")
os.makedirs(WEB, exist_ok=True)
with open(os.path.join(WEB, "anim.html"), "w", encoding="utf-8") as f:
    f.write("<!doctype html><title>HBM live view test</title><body style='margin:0;font:90px Segoe UI'>"
            "<div id=c style='padding:40px'>0</div><div id=h style='font-size:24px;padding:0 40px'></div><script>"
            "let i=0;setInterval(()=>{c.textContent=++i;document.body.style.background='hsl('+(i*9%360)+',70%,62%)';"
            "h.textContent='innerHeight '+innerHeight},100)</script>")


class Quiet(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def log_message(self, *a):
        pass


web = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
threading.Thread(target=web.serve_forever, daemon=True).start()
PAGE = f"http://127.0.0.1:{web.server_port}/anim.html"

from hark_manager import config, chrome, phone_link      # noqa: E402
PROF = os.path.join(OUT, "profiles")
os.makedirs(config.APPDATA, exist_ok=True)
os.makedirs(config.LOCALDATA, exist_ok=True)
TAGS = {"lvA": "Live A (flag)", "lvB": "Live B (no flag)"}
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=False,
          usage_monitor=False, restore_last_view=False, phone_link=False,
          managed_profiles=[{"id": t, "name": n, "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True}
                            for t, n in TAGS.items()])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

from PySide6.QtCore import Qt, QTimer                    # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget      # noqa: E402
app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
from hark_manager import core                           # noqa: E402
ctl = core.Controller()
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


def ours():
    out = []
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                out.append(x)
        except Exception:
            pass
    return out


def launch(tag, silent, x):
    p = prof[tag]
    os.makedirs(p.data_dir, exist_ok=True)
    chrome.ensure_developer_mode(p.data_dir)
    ext = config.ensure_profile_extension(p.data_dir, p.tag)
    args = [CENT, f"--user-data-dir={p.data_dir}", "--no-first-run", "--no-default-browser-check",
            "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
            "--disable-features=CalculateNativeWinOcclusion", f"--load-extension={ext}",
            f"--window-position={x},60", "--window-size=760,560", PAGE]
    if silent:
        args.insert(1, "--silent-debugger-extension-api")
        args.insert(1, "--remote-debugging-port=9434")    # test only: reads the page's innerHeight (debugging-bar check)
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 4                                   # SW_SHOWNOACTIVATE: the user's focus is not taken
    subprocess.Popen(args, startupinfo=si, creationflags=0x00000008 | 0x00000200)


def inner_height():
    import urllib.request
    import websocket
    tabs = json.load(urllib.request.urlopen("http://127.0.0.1:9434/json", timeout=5))
    t = next(x for x in tabs if x.get("type") == "page" and "anim.html" in x.get("url", ""))
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=5, suppress_origin=True)
    ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": "innerHeight", "returnByValue": True}}))
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == 1:
            ws.close()
            return m["result"]["result"]["value"]


def main_hwnd(tag):
    ctl.refresh_windows()
    ws = ctl.windows.get(prof[tag].directory) or []
    for h, title, _a, _m in ws:
        if "live view test" in (title or "").lower():
            return h
    return ws[0][0] if ws else 0


# ---------- phone server (no tunnel), PIN, capture thread ----------
ph.store.set_pin("246810")
srv = phone_link.PhoneServer(ph, ph.store, os.path.join(ROOT, "hark_manager", "phone_web"))
srv.tokens.rotate(ph.store.secret)
ph.server = srv
sport = srv.start(0)
ph.t_snap.start()
ph.cap_run = True
threading.Thread(target=ph._cap_loop, daemon=True).start()
c = http.client.HTTPConnection("127.0.0.1", sport, timeout=10)
c.request("POST", "/api/login", body=json.dumps({"pin": "246810"}), headers={"Content-Type": "application/json", "X-HBM-Phone": "1"})
r = c.getresponse()
cookie = (r.getheader("Set-Cookie") or "").split(";")[0]
r.read()
check("isolated phone server up, PIN login gives the session cookie", sport != 47823 and cookie, (sport, bool(cookie)))


def read_stream(tag, secs, host="127.0.0.1", port=None, https=False, path_fps=5):
    """Frames from /api/stream for secs: (fps, distinct pictures, sources seen, last state, sizes, first jpeg)."""
    conn = (http.client.HTTPSConnection(host, timeout=15) if https else http.client.HTTPConnection(host, port or sport, timeout=15))
    conn.request("GET", f"/api/stream?tile={tag}&fps={path_fps}", headers={"Cookie": cookie, "X-HBM-Phone": "1"})
    resp = conn.getresponse()
    if resp.status != 200:
        return {"err": resp.status}
    t0, frames, hashes, srcs, state, sizes, first, last = time.time(), [], set(), set(), {}, [], None, None

    def rd(n):
        b = b""
        while len(b) < n:
            x = resp.read(n - len(b))
            if not x:
                raise EOFError
            b += x
        return b
    try:
        while time.time() - t0 < secs:
            h = rd(5)
            ln = int.from_bytes(h[1:], "big")
            pl = rd(ln)
            if h[0] == 1:
                frames.append(time.time())
                hashes.add(hashlib.md5(pl).hexdigest())
                sizes.append(len(pl))
                first = first or pl
                last = pl
            else:
                state = json.loads(pl)
                if state.get("src"):
                    srcs.add(state["src"])
    except Exception as e:
        state["_err"] = repr(e)
    conn.close()
    w = [t for t in frames if t - t0 > 1.0]                # skip the first second (start-up)
    fps = round(len(w) / max(0.1, secs - 1.0), 2)
    return {"fps": fps, "frames": len(frames), "distinct": len(hashes), "srcs": sorted(srcs), "state": state,
            "avg_kb": round(sum(sizes) / max(1, len(sizes)) / 1024, 1), "first": first, "last": last}


def save(name, b):
    if b:
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(b)


try:
    launch("lvA", True, 1400)
    launch("lvB", False, 1460)
    ok = wait(lambda: main_hwnd("lvA") and main_hwnd("lvB") and ctl.bridge_seen(prof["lvA"], 75) and ctl.bridge_seen(prof["lvB"], 75), 60)
    hA, hB = main_hwnd("lvA"), main_hwnd("lvB")
    check(f"fresh test profiles launched (A with --silent-debugger-extension-api, B without), bridge {core.EXT_VERSION} reporting",
          ok, (hA, hB, ctl.bridge_seen(prof["lvA"], 75), ctl.bridge_seen(prof["lvB"], 75)))
    pump(1.5)
    tl = ph.tiles()["tiles"]
    check("phone tile list has both running profiles (not in Multi-View)", {t["id"] for t in tl} >= {"lvA", "lvB"}, tl)

    def case(n, name, want_src, secs=8):
        res = {}
        th = threading.Thread(target=lambda: res.update(read_stream("lvA", secs)))
        th.start()
        while th.is_alive():
            pump(0.1)
        save(f"case{n}_{want_src}.jpg", res.get("last"))
        ok = want_src in res.get("srcs", []) and res.get("fps", 0) >= 3.0 and res.get("distinct", 0) >= 10
        check(f"case {n} {name}: source {want_src}, {res.get('fps')} fps, {res.get('distinct')} different pictures, ~{res.get('avg_kb')} KB each",
              ok, {k: v for k, v in res.items() if k not in ("first", "last")})
        return res

    # 1 visible
    case(1, "window visible", "window")
    # 2 covered by another window (frameless, never activated)
    cov = QWidget(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
    cov.setAttribute(Qt.WA_ShowWithoutActivating, True)
    cov.setStyleSheet("background:#202020")
    l, t, r_, b = win32gui.GetWindowRect(hA)
    scr = app.primaryScreen().devicePixelRatio()
    cov.setGeometry(int(l / scr), int(t / scr), int((r_ - l) / scr), int((b - t) / scr))
    cov.show()
    pump(0.6)
    case(2, "window covered by another window", "window")
    cov.close()
    # 3 minimized
    base_ih = inner_height()
    win32gui.ShowWindow(hA, win32con.SW_SHOWMINNOACTIVE)
    pump(0.8)
    check("window A is minimized", win32gui.IsIconic(hA), win32gui.IsIconic(hA))
    r3 = case(3, "window minimized", "bridge", secs=12)
    # restore while the bridge screenshots are still attached (kept asked for 10 s): a 'debugging' bar would make
    # the page shorter
    ctl.bridge.cast_request("lvA", 5, 72, 960, hold=10)
    win32gui.ShowWindow(hA, win32con.SW_SHOWNOACTIVATE)
    pump(1.0)
    from hark_manager.phone_backend import grab_hwnd
    save("case3_restored_while_attached.jpg", grab_hwnd(hA, 760, 80))
    ih = inner_height()
    attached = time.time() - ctl.bridge.cast_alive("lvA") < 2.5
    check(f"no 'started debugging' bar: page height {ih} px with the screencast attached = {base_ih} px before",
          attached and ih == base_ih, (base_ih, ih, f"keep-alive {time.time() - ctl.bridge.cast_alive('lvA'):.1f} s ago"))
    # 4 hidden
    win32gui.ShowWindow(hA, win32con.SW_HIDE)
    pump(0.8)
    case(4, "window hidden (SW_HIDE)", "bridge")
    win32gui.ShowWindow(hA, win32con.SW_SHOWNOACTIVATE)
    pump(0.5)
    # 5 restored: back to the window picture; the bridge's screencast stops by itself
    case(5, "window restored", "window", secs=6)
    stopped = wait(lambda: time.time() - ctl.bridge.cast_alive("lvA") > 3.0, 15)
    check("bridge screencast stopped by itself once not needed", stopped, f"last keep-alive {time.time() - ctl.bridge.cast_alive('lvA'):.1f} s ago")
    # 6 profile without the flag, minimized: honest 'Tile hidden' with the reason, no screencast asked
    win32gui.ShowWindow(hB, win32con.SW_SHOWMINNOACTIVE)
    pump(0.8)
    res = {}
    th = threading.Thread(target=lambda: res.update(read_stream("lvB", 6)))
    th.start()
    while th.is_alive():
        pump(0.1)
    why = (res.get("state") or {}).get("why", "")
    tl = {t["id"]: t for t in ph.tiles()["tiles"]}
    check("case 6 no-flag profile minimized: 'Tile hidden' with the reason (Stop and Play once), no screencast",
          "Stop and Play" in why and tl["lvB"]["hidden"] and not ctl.bridge.cast_frame("lvB"), (why, tl["lvB"]["hidden"]))
    win32gui.ShowWindow(hB, win32con.SW_SHOWNOACTIVATE)
    # 7 the phone page itself (Pixel 7) on the stream while A is minimized
    win32gui.ShowWindow(hA, win32con.SW_SHOWMINNOACTIVE)
    pump(0.5)
    res7 = {}

    def phone():
        from playwright.sync_api import sync_playwright
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = PW_BROWSERS
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            cx = b.new_context(**p.devices["Pixel 7"])
            pg = cx.new_page()
            pg.goto(f"http://localhost:{sport}/", wait_until="domcontentloaded")
            pg.fill("#pin", "246810")
            pg.wait_for_selector("#app:not([hidden])", timeout=15000)
            pg.evaluate("id => { localStorage.setItem('hbm_sel', id) }", "lvA")
            pg.click("button.tile[data-id=lvA]")
            pg.wait_for_timeout(3000)
            srcs = set()
            t0 = time.time()
            while time.time() - t0 < 5:
                srcs.add(pg.eval_on_selector("#frame", "e => e.src"))
                pg.wait_for_timeout(50)
            res7.update(changes=len(srcs), badge=pg.inner_text("#age"), ph_hidden=pg.eval_on_selector("#ph", "e => e.hidden"))
            pg.screenshot(path=os.path.join(OUT, "phone_minimized_live.png"))
            b.close()
    th = threading.Thread(target=phone)
    th.start()
    while th.is_alive():
        pump(0.1)
    check(f"case 7 phone page (Pixel 7) on a minimized profile: picture changed {res7.get('changes')} times in 5 s, badge '{res7.get('badge')}'",
          res7.get("changes", 0) >= 12 and res7.get("ph_hidden") is True and "fps" in (res7.get("badge") or ""), res7)
    # tunnel (optional): the same stream through a trycloudflare link
    if CF and os.path.isfile(CF):
        tn = phone_link.Tunnel(CF, sport, log=lambda m: None)
        urls = []
        tn.on_url = lambda u: urls.append(u)
        tn.start()
        wait(lambda: urls, 45)
        if urls:
            host = urls[0].split("//", 1)[1].strip("/")
            with open(os.path.join(OUT, "tunnel_url.txt"), "w") as f:
                f.write(urls[0])
            pump(4)
            res = {}
            th = threading.Thread(target=lambda: res.update(read_stream("lvA", 10, host=host, https=True)))
            th.start()
            while th.is_alive():
                pump(0.1)
            check(f"through the trycloudflare tunnel (minimized A): {res.get('fps')} fps, ~{res.get('avg_kb')} KB per picture",
                  res.get("fps", 0) >= 2.0 and "bridge" in res.get("srcs", []), {k: v for k, v in res.items() if k not in ("first", "last")})
        else:
            check("through the trycloudflare tunnel", False, "no tunnel URL", status="NOT RUN")
        tn.stop()
    else:
        check("through the trycloudflare tunnel", True, "no --tunnel cloudflared.exe given", status="NOT RUN")
finally:
    ph.cap_run = False
    try:
        srv.stop()
    except Exception:
        pass
    for x in ours():
        try:
            x.kill()
        except Exception:
            pass
    try:
        ctl.bridge.stop()
    except Exception:
        pass
    try:
        import keyring
        for t in TAGS:
            try:
                keyring.delete_password("HarkBrowserManager-hbm28test", f"bridge_token_{t}")
            except Exception:
                pass
    except Exception:
        pass
    web.shutdown()
print(f"SUMMARY {R.count('PASS')} PASS / {R.count('FAIL')} FAIL / {R.count('NOT RUN')} NOT RUN", flush=True)
os._exit(0 if "FAIL" not in R else 1)
