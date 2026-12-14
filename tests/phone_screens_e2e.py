"""Phone Link Screens + Control end to end (v1.0.32-phone), on the real PC, never on the user's work:

  - the Manager's real PhoneLink backend (fake controller, no Hark, no tunnel) + PhoneServer on 127.0.0.1:<port>
  - a test window (tests/phone_target_window.py, topmost, records clicks / wheel / keys in physical pixels)
  - the phone: headless Chromium (Playwright), 412 px wide, touch, PIN login, the real phone page
Phases:
  A  WebRTC: Screens tab connects peer to peer (aiortc), frames arrive; fps / KB/s measured with the test window
     animating and still; taps (plain, at 200 % zoom + pan, long-press = right click), scroll, keyboard text + Enter
     land on the right pixels of the test window
  B  tile Control mode: the test window as a Multi-View tile (its hwnd): WebRTC video of the tile, a tap in Control
     clicks the right spot, Live mode taps don't click, the composer's text reaches the profile's send path once
  C  fallback, WebRTC forced off (HBM_PHONE_NO_RTC=1): JPEG pictures over the link; fps / KB/s; a tap still clicks
  D  fallback after a WebRTC that never connects (answer without candidates): pictures after ~8 s
  E  Allow phone control OFF on the PC (v1.0.32-phone), live with no reload: the phone shows "Control is turned off
     on the PC", hides the keyboard / scroll buttons / composer, disables Control; video keeps playing; a tap clicks
     nothing, /api/input and /api/tile/send answer 403; ON again -> taps click again
  screenshots of the Screens tab and the tile Control mode (412 px wide) -> <shots>
usage: python tests/phone_screens_e2e.py <code_root> <out_dir> <shots_dir> [port]"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT, OUT, SHOTS = sys.argv[1:4]
PORT = int(sys.argv[4]) if len(sys.argv) > 4 else 48105
os.makedirs(OUT, exist_ok=True)
os.makedirs(SHOTS, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="hbm_phone_e2e_", dir=OUT)
# Playwright's browsers stay where they are installed (the test's own LOCALAPPDATA has none)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ["HBM_BRIDGE_PORT"] = "48106"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))     # like the Qt GUI Manager (PMv2)
except Exception:
    pass
sys.path.insert(0, ROOT)
from PySide6.QtCore import QCoreApplication                          # noqa: E402
from hark_manager import phone_backend as pb, phone_link as pl, phone_rtc, phone_screens as ps   # noqa: E402

R, RES = [], {}
LOG = open(os.path.join(OUT, "e2e.log"), "w", encoding="utf-8")


def log(*a):
    s = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(s, flush=True)
    LOG.write(s + "\n")
    LOG.flush()


def check(name, ok, info=""):
    R.append(bool(ok))
    log(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:600]))


# ---------------- fake controller (one profile = the test window) ----------------
class Settings(dict):
    def save(self):
        pass


class Prof:
    tag, name, directory, data_dir = "lvT", "Cent 2", "dirT", ""


class GetNote:
    def active_chat(self, p):
        return "https://hark.com/chat/test", "Test chat", "https://hark.com/chat/test"


class Ctl:
    def __init__(self):
        self.settings = Settings(phone_link=True)
        self.state = {"dirT": {"tabs": [{"id": 7, "active": True, "url": "https://hark.com/chat/test"}]}}
        self.getnote = GetNote()
        self.sent = []
        self.dispatches = {}
        self.profiles = [Prof()]

    def profile(self, d):
        return Prof() if d == "dirT" else None

    def bridge_seen(self, p, s):
        return True

    def send_prompt(self, tag, tab_id, url, text, alias="", key_extra="", allow_chat=False, allow_busy=False):
        did = os.urandom(16).hex()
        self.sent.append({"tag": tag, "tab": tab_id, "url": url, "text": text, "allow_chat": allow_chat})
        self.dispatches[did] = {"id": did, "status": "queued"}
        threading.Timer(1.5, lambda: self.dispatches[did].update(status="sent")).start()   # the page confirmed it
        return {"id": did}


app = QCoreApplication([])
ctl = Ctl()
ph = pb.PhoneLink(ctl)
ph.store.set_pin("482913")
ph.server = pl.PhoneServer(ph, ph.store, os.path.join(ROOT, "hark_manager", "phone_web"), log=lambda m: log("srv", m))
ph.server.start(PORT)
ph.cap_run = True
threading.Thread(target=ph._cap_loop, daemon=True).start()
BASE = f"http://localhost:{PORT}"
log("server", BASE, "aiortc", phone_rtc.available())

# ---------------- the test window ----------------
mons = ps.list_monitors()
m1 = mons[0]
WX, WY, WW, WH = m1["x"] + 220, m1["y"] + 180, 1000, 640
STATE = os.path.join(OUT, "target_state.json")
for p in (STATE, STATE + ".anim"):
    if os.path.exists(p):
        os.remove(p)
tw = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "phone_target_window.py"), STATE, str(WX), str(WY), str(WW), str(WH)])


def tstate():
    for _ in range(50):
        try:
            return json.load(open(STATE, encoding="utf-8"))
        except Exception:
            time.sleep(0.1)
    return {}


t_end = time.time() + 15
while time.time() < t_end and not os.path.exists(STATE):
    time.sleep(0.2)
st = tstate()
log("monitors", mons, "test window", st.get("rect"), "hwnd", st.get("hwnd"))
check("test window up at the asked spot (physical pixels)", st.get("rect") == [WX, WY, WW, WH], st.get("rect"))
HWND = st.get("hwnd")
with ph.lock:
    ph.snap = {"tiles": [{"id": "lvT", "dir": "dirT", "data_dir": "", "name": "Cent 2", "hwnd": HWND, "mv": True,
                          "usage": {"text": "D 62% · M 80%", "bg": "#e7f8c8", "fg": "#2f5d0a", "level": "ok"}, "checked": 0, "bridge": True}],
               "mv_open": True, "t": time.time()}


def wait_event(kind, n_before, s=6.0):
    t = time.time() + s
    while time.time() < t:
        evs = [e for e in tstate().get("events", []) if e["kind"] == kind]
        if len(evs) > n_before:
            return evs[-1]
        time.sleep(0.1)
    return None


def n_events(kind):
    return len([e for e in tstate().get("events", []) if e["kind"] == kind])


def anim(on):
    if on:
        open(STATE + ".anim", "w").close()
    elif os.path.exists(STATE + ".anim"):
        os.remove(STATE + ".anim")


# ---------------- the phone ----------------
DONE = threading.Event()


def phone():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            br = p.chromium.launch(headless=True, args=["--disable-features=WebRtcHideLocalIpsWithMdns", "--autoplay-policy=no-user-gesture-required"])
            ctx = br.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2.625, is_mobile=True, has_touch=True,
                                 user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36",
                                 locale="en-US")
            page = ctx.new_page()
            page.on("console", lambda m: log("console", m.type, m.text[:200]) if m.type in ("error", "warning") else None)
            run_phone(page, ctx)
            br.close()
    except Exception as e:
        import traceback
        log("PHONE CRASH", repr(e), traceback.format_exc())
        R.append(False)
    finally:
        DONE.set()


def media_rect(page, which):
    return page.evaluate("""(w) => { const v = document.getElementById(w === 's' ? 'vidS' : 'vidT'), i = document.getElementById(w === 's' ? 'sframe' : 'frame');
        const m = v.hidden ? i : v; const r = m.getBoundingClientRect(); return {l: r.left, t: r.top, w: r.width, h: r.height, vid: !v.hidden}; }""", which)


def tap_pixel(page, which, px, py, rect, long=False):
    """Tap the phone picture where the PC pixel (px, py) of rect (x, y, w, h) is shown."""
    r = media_rect(page, which)
    nx, ny = (px - rect[0] + 0.5) / rect[2], (py - rect[1] + 0.5) / rect[3]
    cx, cy = r["l"] + nx * r["w"], r["t"] + ny * r["h"]
    if long:
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": cx, "y": cy}]})
        time.sleep(0.9)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    else:
        page.touchscreen.tap(cx, cy)
    return cx, cy


def sample(page, view, secs):
    """Average fps / KB/s of a view over secs (the page's own meters: WebRTC inbound stats / bytes read)."""
    xs = []
    f0 = page.evaluate(f"() => {{ const V = window.__hbm.views.{view}; return [V.frames, V.rxBytes || 0, Date.now()]; }}")
    b0 = ph.meter.info()["session"]
    for _ in range(int(secs)):
        time.sleep(1)
        xs.append(page.evaluate(f"() => {{ const V = window.__hbm.views.{view}; return [V.mode, V.fps || 0, V.kbps || 0]; }}"))
    f1 = page.evaluate(f"() => {{ const V = window.__hbm.views.{view}; return [V.frames, V.rxBytes || 0, Date.now()]; }}")
    b1 = ph.meter.info()["session"]
    dt = (f1[2] - f0[2]) / 1000
    return {"mode": xs[-1][0], "fps_frames": round((f1[0] - f0[0]) / dt, 2), "fps_meter_avg": round(sum(x[1] for x in xs) / len(xs), 2),
            "kbps_meter_avg": round(sum(x[2] for x in xs) / len(xs), 1), "kbps_pc_meter": round((b1 - b0) / 1024 / dt, 1), "secs": round(dt, 1)}


def wait_mode(page, view, mode, s):
    t0 = time.time()
    while time.time() - t0 < s:
        m = page.evaluate(f"() => window.__hbm.views.{view} && window.__hbm.views.{view}.mode")
        if m == mode:
            return round(time.time() - t0, 2)
        time.sleep(0.2)
    return None


def run_phone(page, ctx):
    page.goto(BASE + "/", wait_until="domcontentloaded")
    page.wait_for_selector("#login:not([hidden])", timeout=15000)
    page.fill("#pin", "482913")
    page.wait_for_selector("#app:not([hidden])", timeout=15000)
    check("PIN login opens the app (tabs + bottom nav)", page.is_visible("#tabs") and page.is_visible("#bnav"))
    page.evaluate("() => { localStorage.setItem('hbm_cfg', JSON.stringify({video:'auto', fps:10, q:'medium', thumb:3})); }")
    page.reload()
    page.wait_for_selector("#app:not([hidden])", timeout=15000)
    page.wait_for_function("() => document.querySelectorAll('#tiles .tile').length === 1", timeout=15000)
    time.sleep(4)
    page.screenshot(path=os.path.join(SHOTS, "phone_live_grid.png"))

    # ---------- A: Screens over WebRTC ----------
    page.click("#tabs button[data-tab=screens]")
    t = wait_mode(page, "screen", "webrtc", 20)
    check("A Screens: WebRTC (aiortc, peer to peer) connects and shows frames", t is not None, page.evaluate("() => window.__hbm.views.screen.note"))
    RES["webrtc_connect_s"] = t
    segs = page.evaluate("() => [...document.querySelectorAll('#monSeg button')].map(b => b.textContent)")
    check("A monitor switch lists every PC monitor as 'Screen N (Orientation)'", segs and segs[0].startswith("Screen 1 (") and len(segs) == len(mons), segs)
    anim(True)
    time.sleep(2)
    RES["webrtc_animated"] = sample(page, "screen", 10)
    anim(False)
    time.sleep(3)
    RES["webrtc_still"] = sample(page, "screen", 10)
    log("webrtc", RES["webrtc_animated"], RES["webrtc_still"])
    check("A WebRTC frames arrive (> 2 fps while the test window animates)", RES["webrtc_animated"]["fps_frames"] > 2, RES["webrtc_animated"])
    check("A data saver: a still screen sends far fewer frames than an animated one",
          RES["webrtc_still"]["fps_frames"] < RES["webrtc_animated"]["fps_frames"] / 2, (RES["webrtc_still"], RES["webrtc_animated"]))
    page.screenshot(path=os.path.join(SHOTS, "phone_screens_tab.png"))
    rect = (m1["x"], m1["y"], m1["w"], m1["h"])
    taps = []
    for tx, ty in st["targets"][:2]:
        n0 = n_events("click")
        tap_pixel(page, "s", tx, ty, rect)
        e = wait_event("click", n0)
        taps.append((tx, ty, e and (e["x"], e["y"])))
    err = [abs(e[0] - tx) + abs(e[1] - ty) if e else 999 for tx, ty, e in taps]
    tol = max(2, m1["w"] / media_rect(page, "s")["w"] / 2 + 1)        # one phone CSS pixel = this many PC pixels
    RES["tap_webrtc"] = {"taps": taps, "err_px": err, "tol_px": round(tol, 1)}
    check(f"A tap -> click on the test window at the right pixel (error <= {tol:.1f} px)", all(x <= tol for x in err), taps)
    # zoom 200 % + pan, then tap again
    page.select_option("#zoomS", "2")
    time.sleep(0.4)
    cdp = page.context.new_cdp_session(page)
    vr = page.evaluate("() => { const r = document.getElementById('sview').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
    cx, cy = vr[0] + vr[2] * 0.6, vr[1] + vr[3] * 0.5
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": cx, "y": cy}]})
    for k in range(1, 6):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": cx + 15 * k, "y": cy + 8 * k}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    time.sleep(0.4)
    tx, ty = st["targets"][0]                    # top-left part of the screen: visible after panning right / down
    n0 = n_events("click")
    tap_pixel(page, "s", tx, ty, rect)
    e = wait_event("click", n0)
    z = page.evaluate("() => document.getElementById('stageS').style.transform")
    zerr = abs(e["x"] - tx) + abs(e["y"] - ty) if e else 999
    tolz = max(2, tol / 2 + 1)
    RES["tap_zoomed"] = {"target": [tx, ty], "click": e and [e["x"], e["y"]], "err_px": zerr, "transform": z}
    check("A pinch-zoom 200 % + pan, then tap: still the right pixel", "scale(2)" in z and zerr <= tolz, RES["tap_zoomed"])
    # two-finger pinch gesture changes the zoom
    page.select_option("#zoomS", "1")
    time.sleep(0.2)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": cx - 20, "y": cy, "id": 1}, {"x": cx + 20, "y": cy, "id": 2}]})
    for k in range(1, 8):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": cx - 20 - 10 * k, "y": cy, "id": 1}, {"x": cx + 20 + 10 * k, "y": cy, "id": 2}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    time.sleep(0.3)
    zt = page.evaluate("() => document.getElementById('stageS').style.transform")
    check("A two-finger pinch zooms the picture", "scale(" in zt, zt)
    page.select_option("#zoomS", "1")
    time.sleep(0.3)
    n0 = n_events("rclick")
    tap_pixel(page, "s", st["targets"][0][0], st["targets"][0][1], rect, long=True)
    e = wait_event("rclick", n0)
    check("A long-press = right click at the right pixel", e is not None and abs(e["x"] - st["targets"][0][0]) + abs(e["y"] - st["targets"][0][1]) <= tol, e)
    n0 = n_events("wheel")
    page.click("#scDown")
    e = wait_event("wheel", n0)
    check("A scroll button -> mouse wheel on the PC (down = negative delta)", e is not None and e.get("delta", 0) < 0, e)
    ex, ey = WX + WW // 2, WY + WH - 55                                  # the test window's entry
    n0 = n_events("entry_click")
    tap_pixel(page, "s", ex, ey, rect)
    wait_event("entry_click", n0)
    page.click("#kbB")
    page.fill("#kbText", "hello phone 42")
    page.click("#kbSend")
    time.sleep(1.2)
    n0 = n_events("key")
    page.click("#keys button[data-k=enter]")
    time.sleep(0.8)
    st2 = tstate()
    keys = [e.get("keysym") for e in st2.get("events", []) if e["kind"] == "key"]
    check("A keyboard: text typed into the focused PC window, Enter key sent", st2.get("entry") == "hello phone 42" and "Return" in keys, (st2.get("entry"), keys[-5:]))
    page.click("#kbClose")
    d = page.evaluate("() => fetch('/api/data', {headers: {'X-HBM-Phone': '1'}}).then(r => r.json())")
    page.click("#tabs button[data-tab=settings]")
    time.sleep(1.5)
    shown = page.inner_text("#dSess")
    check("data meter: MB this session counted (WebRTC bytes) and shown in Settings", d["data"]["session"] > 0 and "MB" in shown, (d["data"], shown))
    RES["meter_after_A"] = d["data"]
    page.screenshot(path=os.path.join(SHOTS, "phone_settings.png"))

    # ---------- B: tile Control mode ----------
    page.click("#tabs button[data-tab=grid]")
    page.click("#tiles .tile[data-id=lvT]")
    page.wait_for_selector("#tab-tile:not([hidden])")
    t = wait_mode(page, "tile", "webrtc", 20)
    check("B tile view: WebRTC video of the tile (its window via PrintWindow)", t is not None, page.evaluate("() => window.__hbm.views.tile.note"))
    page.click("#modeLive")
    wr = (WX, WY, WW, WH)
    n0 = n_events("click")
    tap_pixel(page, "t", st["targets"][0][0], st["targets"][0][1], wr)
    time.sleep(1.0)
    check("B Live mode: a tap does NOT click the PC", n_events("click") == n0, n_events("click"))
    page.click("#modeCtl")
    check("B Control mode: scroll strip + 'Tap to click | Pinch to zoom' shown", page.is_visible("#sstrip") and page.is_visible("#hintT"))
    n0 = n_events("click")
    tx, ty = st["targets"][1]
    tap_pixel(page, "t", tx, ty, wr)
    e = wait_event("click", n0)
    tolt = max(2, WW / media_rect(page, "t")["w"] / 2 + 1)
    terr = abs(e["x"] - tx) + abs(e["y"] - ty) if e else 999
    RES["tap_tile"] = {"target": [tx, ty], "click": e and [e["x"], e["y"]], "err_px": terr, "tol": round(tolt, 1)}
    check("B Control mode: a tap clicks the tile window at the right pixel", terr <= tolt, RES["tap_tile"])
    n0 = n_events("wheel")
    page.click("#sDown")
    check("B scroll strip scrolls the tile", wait_event("wheel", n0) is not None)
    page.fill("#ctext", "Status update please")
    page.click("#ctSend")
    page.wait_for_function("() => /Sent ✓/.test(document.getElementById('msg').textContent)", timeout=15000)
    check("B composer: text goes once to that profile's active Hark chat (send path), 'Sent ✓'",
          len(ctl.sent) == 1 and ctl.sent[0]["text"] == "Status update please" and ctl.sent[0]["tag"] == "lvT" and ctl.sent[0]["tab"] == 7, ctl.sent)
    page.fill("#ctext", "")
    page.evaluate("() => { document.getElementById('msg').textContent=''; document.getElementById('msg').className='msg'; }")
    page.select_option("#zoomT", "1.25")
    time.sleep(1.0)
    page.screenshot(path=os.path.join(SHOTS, "phone_tile_control.png"))
    page.select_option("#zoomT", "1")
    page.click("#modeLive")
    time.sleep(0.5)
    page.screenshot(path=os.path.join(SHOTS, "phone_tile_live.png"))

    # ---------- C: fallback, WebRTC forced off ----------
    os.environ["HBM_PHONE_NO_RTC"] = "1"
    page.click("#tabs button[data-tab=screens]")
    page.reload()
    page.wait_for_selector("#app:not([hidden])", timeout=15000)
    page.click("#tabs button[data-tab=screens]")
    t = wait_mode(page, "screen", "jpeg", 10)
    page.wait_for_function("() => window.__hbm.views.screen.frames > 0", timeout=15000)
    check("C WebRTC off on the PC: pictures over the link (JPEG) start", t is not None, page.evaluate("() => window.__hbm.views.screen.note"))
    anim(True)
    time.sleep(2)
    RES["jpeg_animated"] = sample(page, "screen", 10)
    anim(False)
    time.sleep(3)
    RES["jpeg_still"] = sample(page, "screen", 10)
    log("jpeg", RES["jpeg_animated"], RES["jpeg_still"])
    check("C JPEG frames arrive (> 2 fps while animating)", RES["jpeg_animated"]["fps_frames"] > 2, RES["jpeg_animated"])
    check("C data saver: still screen -> few pictures (changed frames only)", RES["jpeg_still"]["fps_frames"] < RES["jpeg_animated"]["fps_frames"] / 2,
          (RES["jpeg_still"], RES["jpeg_animated"]))
    n0 = n_events("click")
    tx, ty = st["targets"][0]
    tap_pixel(page, "s", tx, ty, rect)
    e = wait_event("click", n0)
    check("C fallback: a tap still clicks the right pixel", e is not None and abs(e["x"] - tx) + abs(e["y"] - ty) <= tol, e)
    page.screenshot(path=os.path.join(SHOTS, "phone_screens_jpeg_fallback.png"))

    # ---------- D: WebRTC that never connects -> pictures after ~8 s ----------
    os.environ.pop("HBM_PHONE_NO_RTC", None)
    orig = phone_rtc.RtcHub._offer

    def strip(sdp):
        return "\r\n".join(x for x in sdp.split("\r\n") if not x.startswith("a=candidate"))

    async def no_cands(self, sdp, *a, **k):       # neither side learns a candidate: ICE can never connect
        r = await orig(self, strip(sdp), *a, **k)
        r["sdp"] = strip(r["sdp"])
        return r
    phone_rtc.RtcHub._offer = no_cands
    page.reload()
    page.wait_for_selector("#app:not([hidden])", timeout=15000)
    page.click("#tabs button[data-tab=screens]")
    t0 = time.time()
    t = wait_mode(page, "screen", "jpeg", 25)
    note = page.evaluate("() => window.__hbm.views.screen.note")
    log("D mode", page.evaluate("() => window.__hbm.views.screen.mode"), note)
    RES["fallback_after_s"] = round(time.time() - t0, 1)
    check("D WebRTC without a path: falls back to pictures after ~8 s", t is not None and 7 <= RES["fallback_after_s"] <= 16 and "8 s" in note,
          (RES["fallback_after_s"], note))
    phone_rtc.RtcHub._offer = orig

    # ---------- E: Allow phone control OFF (applies live, no reload) ----------
    page.click("#tabs button[data-tab=screens]")
    page.wait_for_function("() => window.__hbm.views.screen.frames > 0", timeout=20000)
    page.evaluate("() => { const m = document.getElementById('smsg'); m.textContent = ''; m.className = 'msg'; }")
    check("E control ON: no 'turned off' banner, keyboard + scroll buttons shown", page.is_hidden("#ctlOff") and page.is_visible("#kbB") and page.is_visible("#scUp"))
    ph.set_control_allowed(False)
    t0 = time.time()
    try:
        page.wait_for_selector("#ctlOff:not([hidden])", timeout=8000)
        RES["control_off_seen_s"] = round(time.time() - t0, 1)
    except Exception:
        RES["control_off_seen_s"] = None
    check("E OFF on the PC: the phone picks it up on its next status poll (no reload), shows 'Control is turned off on the PC'",
          RES["control_off_seen_s"] is not None and "Control is turned off on the PC" in page.inner_text("#ctlOff"), RES["control_off_seen_s"])
    check("E OFF: keyboard button, scroll buttons and keyboard sheet hidden; Focus on PC disabled",
          page.is_hidden("#kbB") and page.is_hidden("#scUp") and page.is_hidden("#kb") and page.is_disabled("#sfocus"))
    f0 = page.evaluate("() => window.__hbm.views.screen.frames")
    anim(True)
    time.sleep(3)
    anim(False)
    f1 = page.evaluate("() => window.__hbm.views.screen.frames")
    check("E OFF: the Screens video keeps playing (view-only)", f1 > f0, (f0, f1))
    n0 = n_events("click")
    tx, ty = st["targets"][0]
    tap_pixel(page, "s", tx, ty, rect)
    time.sleep(1.5)
    check("E OFF: a tap on the Screens picture clicks nothing on the PC and says why",
          n_events("click") == n0 and "Control is turned off on the PC" in page.inner_text("#smsg"), (n_events("click"), n0, page.inner_text("#smsg")))
    raw = page.evaluate("""() => Promise.all([
        fetch('/api/input', {method: 'POST', headers: {'X-HBM-Phone': '1', 'Content-Type': 'application/json'},
              body: JSON.stringify({action: 'click', target: {kind: 'monitor', id: 1}, x: 0.3, y: 0.3})}).then(async r => [r.status, await r.json()]),
        fetch('/api/tile/send', {method: 'POST', headers: {'X-HBM-Phone': '1', 'Content-Type': 'application/json'},
              body: JSON.stringify({tile: 'lvT', text: 'should not go'})}).then(async r => [r.status, await r.json()])])""")
    time.sleep(1.0)
    check("E OFF: /api/input and /api/tile/send from the signed-in phone -> 403 control_off, nothing clicked or sent",
          all(x[0] == 403 and x[1].get("error") == "control_off" for x in raw) and n_events("click") == n0 and len(ctl.sent) == 1, (raw, len(ctl.sent)))
    page.evaluate("() => { const m = document.getElementById('smsg'); m.textContent = ''; m.className = 'msg'; }")
    time.sleep(0.5)
    page.screenshot(path=os.path.join(SHOTS, "phone_control_off.png"))
    page.click("#tabs button[data-tab=grid]")
    page.click("#tiles .tile[data-id=lvT]")
    page.wait_for_selector("#tab-tile:not([hidden])")
    page.click("#modeCtl", force=True)
    time.sleep(0.4)
    tst = {"ctl_disabled": page.is_disabled("#modeCtl"), "live_on": "on" in (page.get_attribute("#modeLive", "class") or ""),
           "ctext_hidden": page.is_hidden("#ctext"), "mic_hidden": page.is_hidden("#mic"), "sstrip_hidden": page.is_hidden("#sstrip"),
           "focus_disabled": page.is_disabled("#focus")}
    check("E OFF tile page: Control disabled (stays Live), composer + scroll strip hidden, Focus on PC disabled", all(tst.values()), tst)
    n0 = n_events("click")
    tap_pixel(page, "t", st["targets"][1][0], st["targets"][1][1], (WX, WY, WW, WH))
    time.sleep(1.5)
    check("E OFF tile page: a tap clicks nothing", n_events("click") == n0)
    page.evaluate("() => { const m = document.getElementById('msg'); m.textContent = ''; m.className = 'msg'; }")
    time.sleep(0.8)
    page.screenshot(path=os.path.join(SHOTS, "phone_control_off_tile.png"))
    ph.set_control_allowed(True)
    t0 = time.time()
    try:
        page.wait_for_selector("#ctlOff", state="hidden", timeout=8000)
        ok_on = True
    except Exception:
        ok_on = False
    RES["control_on_seen_s"] = round(time.time() - t0, 1)
    check("E ON again on the PC: banner gone on the next poll, Control + composer back", ok_on and not page.is_disabled("#modeCtl") and page.is_visible("#ctext"))
    page.click("#tabs button[data-tab=screens]")
    page.wait_for_function("() => window.__hbm.views.screen.frames > 0", timeout=20000)
    n0 = n_events("click")
    tap_pixel(page, "s", tx, ty, rect)
    e = wait_event("click", n0)
    check("E ON again: a tap clicks the PC again", e is not None, e)
    page.click("#tabs button[data-tab=settings]")


th = threading.Thread(target=phone, daemon=True)
th.start()
while not DONE.is_set():
    app.processEvents()
    time.sleep(0.01)

# ---------------- auth on input, from outside the page ----------------
import http.client   # noqa: E402
c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
n0 = n_events("click")
c.request("POST", "/api/input", body=json.dumps({"action": "click", "target": {"kind": "monitor", "id": 1}, "x": 0.3, "y": 0.3}),
          headers={"Content-Type": "application/json", "X-HBM-Phone": "1"})
r = c.getresponse()
r.read()
time.sleep(0.8)
check("no PIN session: /api/input refused 401 and nothing clicked on the PC", r.status == 401 and n_events("click") == n0, r.status)
RES["meter_end"] = ph.meter.info()
RES["rtc_info"] = ph.rtc.info()
anim(False)
tw.terminate()
ph.rtc.stop()
ph.meter.flush()
ph.server.stop()
ph.cap_run = False
try:
    RES["meter_file"] = json.load(open(os.path.join(os.environ["APPDATA"], "HarkBrowserManager", "phone_data.json")))
except Exception as e:
    RES["meter_file"] = {"months": {}, "err": repr(e)}
check("data meter persisted to phone_data.json (this month)", sum(RES["meter_file"]["months"].values()) > 0, RES["meter_file"])
json.dump(RES, open(os.path.join(OUT, "results.json"), "w"), indent=1, default=str)
log("RESULTS", json.dumps(RES, default=str))
log(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) and R else 1)
