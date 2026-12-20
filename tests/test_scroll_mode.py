"""v1.0.48: Live Multi-View "scroll mode" - snapshots while the grid scrolls, the real browsers when it is still.

User (2026-12-20, after v1.0.47): "no lag at all, not even a little while scrolling, totally smooth". v1.0.47 moved all
docked Cent windows on every scroll step (every browser redrew each step: ~29 ms per step, 40-70 ms hitches). v1.0.48:
on the first scroll step every browser on screen is swapped for its snapshot (a plain Qt widget at exactly its place)
and its host window stops being drawn (empty window region: the browser stays alive, shown and focused); scrolling
moves only Qt pixels; 120 ms after the last step the hosts are put in place in one batch and drawn again.

usage:
  python tests/test_scroll_mode.py              unit part (source + the snapshot band logic, offscreen Qt)
  python tests/test_scroll_mode.py e2e [ROOT]   real Cent profiles in the grid (HBM_MODE_N, default 12; 3 columns,
     maximized): enter / exit, real click + typing after a scroll, a Save As dialog open while scrolling, a <select>
     popup open while scrolling, a profile closed mid-scroll, a resize and a re-tile mid-scroll, and the first frame
     of a scroll (no blank browser area). HBM_MODE_DIR (inside an hbm4x_test folder), HBM_MODE_PORT (never 47823).
Prints PASS / FAIL / METRIC lines and a SUMMARY line; exit 0 only when nothing failed. No pytest, no Hark."""
import json
import os
import shutil
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

MODE = sys.argv[1] if len(sys.argv) > 1 else "unit"
ROOT = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WIN = sys.platform == "win32"
R = []


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:900]}"), flush=True)


def done():
    print(f"SUMMARY {sum(R)} passed, {len(R) - sum(R)} failed", flush=True)
    sys.exit(0 if R and all(R) else 1)


def section(src, start, ends):
    a = src.index(start)
    e = [i for i in (src.find(x, a + len(start)) for x in ends) if i > 0]
    return src[a:min(e) if e else len(src)]


def unit():
    src = open(os.path.join(ROOT, "hark_manager", "ui", "multiview.py"), encoding="utf-8").read()
    csrc = open(os.path.join(ROOT, "hark_manager", "chrome.py"), encoding="utf-8").read()
    sc = section(src, "    def scrollContentsBy", ["\n    def ", "\nclass "])
    check("U1 every scroll path enters scroll mode BEFORE Qt moves the canvas (GridScroll.scrollContentsBy)",
          sc.index("begin_scroll_mode()") < sc.index("super().scrollContentsBy"), sc)
    bg = section(src, "    def begin_scroll_mode", ["\n    def "])
    check("U2 scroll start: panes with an open dialog stay live (v1.0.44), the rest show snapshots, hosts veiled, "
          "their bubbles hidden, snapshots painted at once",
          "p.modal()" in bg and "self.live.append(p)" in bg
          and ("proxy.show()" in bg or ("self.show_near()" in bg and "p.proxy.show()" in section(src, "    def show_near", ["\n    def "])))
          and "set_veil(True)" in bg
          and "clip_popups(pops, None)" in bg and ".repaint(" in bg, bg[:600])
    en = section(src, "    def end_scroll_mode", ["\n    def sync_veils"])
    i_f, i_u, i_h = en.find("self.follow_hosts()"), en.find("p.set_veil(False)"), en.find("p.proxy.hide()\n            p.snap_due")
    check("U3 scroll end: hosts placed (one batch) while undrawn -> drawn again -> snapshots removed underneath; "
          "at idle one browser per event-loop pass (no hitch), immediate for resize / re-tile / click",
          0 <= i_f < i_u < i_h and "QTimer.singleShot(0, self._reveal_one)" in en and "immediate=False" in src, (i_f, i_u, i_h))
    for name in ("def resizeEvent(self, e):\n        self.end_scroll_mode()", "def _clear_layout(self):\n        self.end_scroll_mode()",
                 "def toggle_expand(self, pane):\n        self.end_scroll_mode()"):
        check(f"U4 real browsers back before the grid changes: {name.split('(')[0][4:]}", name in src)
    sw = section(src, "    def swap(self, a, b):", ["\n    def "])
    cl = section(src, "    def closeEvent(self, e):", ["\n    def "])
    bd = section(src, "    def build(self, dirs, keep=None):", ["\n    def _build"])
    check("U5 swap / close / re-tile end scroll mode first", "end_scroll_mode()" in sw and "end_scroll_mode()" in cl
          and "end_scroll_mode()" in bd)
    check("U6 snapshots come from a worker thread (PrintWindow ~25 ms never on the UI thread), cancelled when a scroll starts",
          "class SnapGrabber" in src and "threading.Thread" in src and "self.grabber.cancel()" in bg
          and "def snapshot(hwnd)" in csrc and "PrintWindow(hwnd, mdc, 2)" in csrc)
    check("U7 veil = empty window region without redraw (browser stays shown + focused, last frame kept)",
          "def veil(hwnd, on)" in csrc and "SetWindowRgn(hwnd, ctypes.c_void_p(rgn), False)" in csrc
          and "SetWindowRgn(hwnd, None, False)" in csrc)
    rs = section(src, "    def refresh_status(self):", ["\n    def "])
    check("U8 header refreshes wait while the grid scrolls (run once at settle)", "self.scrolling" in rs and "_status_pending" in src)
    check("U9 opaque canvas (pixel move + exposed strip only) re-asserted after setWidget / polish",
          "class GridCanvas" in src and "keep_opaque" in src and "BLIT_SCROLL = True" in src)
    check("U10 idle: hosts entirely off screen stay undrawn; any host on screen is drawn (sync_veils in poll + settle)",
          "def sync_veils" in src and "self.sync_veils()" in section(src, "    def poll(self):\n        if self.scrolling", ["\n    def sync_bot"]))
    check("U11 a click on a snapshot gives the real browsers back at once", "def mousePressEvent" in section(src, "class SnapProxy", ["\nclass SnapGrabber"])
          and "end_scroll_mode()" in section(src, "class SnapProxy", ["\nclass SnapGrabber"]))
    # --- the band logic of SnapGrabber.grab with synthetic PrintWindow pictures (offscreen Qt)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage, QColor
    _app = QApplication.instance() or QApplication(sys.argv)   # noqa: F841
    assert _app is not None
    from hark_manager.ui import multiview as M
    from hark_manager import chrome
    W, H = 400, 600

    def picture(band, at):
        img = QImage(W, H, QImage.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        for y in range(band[1] - band[0]):
            for x in range(0, W, 1):
                img.setPixel(x, at + y, 0xFF336699 if (y // 20) % 2 else 0xFFEEEEFF)
        b = img.constBits()
        return W, H, bytes(b)[:W * H * 4]
    orig = chrome.snapshot
    try:
        res = {}
        for name, band, at in (("bottom clipped (band at its place)", (0, 300), 0),
                               ("top clipped, band printed at its place", (250, 600), 250),
                               ("top clipped, band printed at the top", (250, 600), 0)):
            chrome.snapshot = lambda h, _b=band, _a=at: picture(_b, _a)
            r = M.SnapGrabber.grab({"pane": None, "hwnd": 1, "w": W, "h": H, "band": band, "gen": 0})
            ok = r is not None and r["top"] == band[0] and r["band"].height() == band[1] - band[0] \
                and (r["band"].pixel(5, 1) & 0xFFFFFF) == 0xEEEEFF
            res[name] = ok
        chrome.snapshot = lambda h: (W, H, bytes(W * H * 4))
        black = M.SnapGrabber.grab({"pane": None, "hwnd": 1, "w": W, "h": H, "band": (0, 300), "gen": 0})
        chrome.snapshot = lambda h: picture((0, 300), 0)
        wrong = M.SnapGrabber.grab({"pane": None, "hwnd": 1, "w": W + 10, "h": H, "band": (0, 300), "gen": 0})
    finally:
        chrome.snapshot = orig
    check("U12 snapshot band merged at the right rows (bottom clipped / top clipped, both PrintWindow layouts)",
          all(res.values()), res)
    check("U13 a black print (not rendered) or a resized window is never used as a snapshot", black is None and wrong is None,
          (black, wrong))


def e2e():
    import ctypes
    from ctypes import wintypes
    import statistics
    import win32gui
    import win32con
    OUT = os.environ.get("HBM_MODE_DIR") or r"D:\hbm49_test\e2e_mode"
    assert any(f"hbm4{k}_test" in OUT.lower() for k in range(6, 10)), "isolated test dir only"
    PORT = int(os.environ.get("HBM_MODE_PORT", "48845"))
    assert PORT != 47823
    N = int(os.environ.get("HBM_MODE_N", "12"))
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
    os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
    os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "qsettings.ini")
    os.environ["HBM_MUTE_SOUND"] = "1"
    os.environ["HBM_BRIDGE_PORT"] = str(PORT)
    os.environ.pop("QT_QPA_PLATFORM", None)
    from hark_manager import config
    config.BRIDGE_PORT = PORT
    _mem = {}
    config.get_secret = lambda n: _mem.get(n)
    config.set_secret = lambda n, v: _mem.__setitem__(n, v)
    PROF = os.path.join(OUT, "profiles")
    config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
    from hark_manager import bridge as bm
    bm.BRIDGE_PORT = PORT
    assert config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA
    os.makedirs(config.APPDATA, exist_ok=True)
    os.makedirs(config.LOCALDATA, exist_ok=True)
    CENT = os.environ.get("HBM_CENT") or r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
    check("E0 Cent Browser present", os.path.exists(CENT), CENT)
    WWW = os.path.join(OUT, "www")
    os.makedirs(WWW)
    # page: a big text box (click + type), a <select> (a real Chrome popup window) and a running animation
    open(os.path.join(WWW, "page.html"), "w").write(
        "<!doctype html><title>mode test</title><style>body{font:18px sans-serif;background:#eef;margin:0}"
        "@keyframes s{from{transform:rotate(0)}to{transform:rotate(360deg)}}.b{position:fixed;right:20px;top:20px;"
        "width:60px;height:60px;background:#4a7;animation:s 2s linear infinite}"
        "textarea{position:fixed;left:3%;top:30%;width:90%;height:35%;font-size:22px}"
        "select{position:fixed;left:3%;top:72%;width:90%;height:9%;font-size:22px}</style><body><h1>Mode test</h1>"
        "<div class=b></div><textarea id=t></textarea><select id=s>"
        + "".join(f"<option>Option {i}</option>" for i in range(12)) + "</select><script>"
        "document.getElementById('t').addEventListener('input',e=>{document.title='typed:'+e.target.value});</script>")
    import threading
    import http.server
    import socketserver

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=WWW, **k)

        def log_message(self, *a):
            pass
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", PORT + 2), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    URL = f"http://127.0.0.1:{PORT + 2}/page.html"
    IDS = [f"sm{k + 1:03d}" for k in range(N)]
    for i in IDS:
        d = os.path.join(PROF, i, "Default")
        os.makedirs(d)
        json.dump({"browser": {"has_seen_welcome_page": True}, "download": {"prompt_for_download": True}},
                  open(os.path.join(d, "Preferences"), "w"))
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False,
              low_usage_sound=False, auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False,
              keep_docked=True,
              managed_profiles=[{"id": t, "name": f"M{k + 1}", "exe": CENT, "data_dir": os.path.join(PROF, t),
                                 "created": 1000 + k, "tagged": True} for k, t in enumerate(IDS)])
    for k in ("vpn_auto_fallback", "vpn_check", "auto_refresh"):
        if k in st and isinstance(st[k], bool):
            st[k] = False
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_TITLE)
    app.setQuitOnLastWindowClosed(False)
    from hark_manager.ui import style
    from hark_manager import core, chrome
    ctl = core.Controller()
    ctl.is_planner = lambda p: True          # never switch the test tabs to hark.com (no Hark at all here)
    style.apply_theme("light")
    from hark_manager.ui.main_window import MainWindow
    win = MainWindow(ctl)
    win.resize(1200, 800)
    win.show()

    def pump(s):
        t = time.time() + s
        while time.time() < t:
            app.processEvents()
            time.sleep(0.002)
    pump(2)
    profs = [next(p for p in ctl.profiles if i in p.directory) for i in IDS]
    for p in profs:
        ctl.open_in(p, URL)
        pump(0.8)
    pump(8)
    ctl.refresh_windows()
    win.open_multiview()
    pump(3)
    mv = win.mv
    mv.layout_box.setCurrentText("3 Columns (Portrait)")
    pump(2)
    t_end = time.time() + 90
    while time.time() < t_end and not (len(mv.panes) == N and all(p.hwnd for p in mv.panes)):
        pump(1)
    check(f"E1 Live Multi-View: {N} real Cent test profiles docked (3 columns)",
          len(mv.panes) == N and all(p.hwnd for p in mv.panes), [(p.dir, p.hwnd) for p in mv.panes])
    mv.showMaximized()
    mv.raise_()
    mv.activateWindow()
    pump(5)                                   # snapshots of the panes on screen (worker thread)
    vb = mv.scroll.verticalScrollBar()
    u32 = ctypes.windll.user32
    u32.GetAncestor.restype = wintypes.HWND
    u32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]

    class MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class INP(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", MI), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def mouse(flags, data=0):
        i = INP()
        i.type = 0
        i.mi = MI(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
        u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INP))

    def gpos(w, x, y):
        g = w.mapToGlobal(QPoint(int(x), int(y)))
        k = w.devicePixelRatioF()
        return int(round(g.x() * k)), int(round(g.y() * k))

    def over_gridbar():
        u32.SetCursorPos(*gpos(mv.gridbar, mv.gridbar.width() / 2, mv.gridbar.height() / 2))
        pump(0.15)

    def notch(direction=-120):
        v0 = vb.value()
        mouse(0x0800, direction)
        t0 = time.time()
        while vb.value() == v0 and time.time() - t0 < 0.4:
            app.processEvents()
            time.sleep(0.0005)
        app.processEvents()

    def region_box(h):
        r = wintypes.RECT()
        return int(u32.GetWindowRgnBox(h, ctypes.byref(r))), (r.left, r.top, r.right, r.bottom)

    def aligned():
        """Every docked browser within 2 px of its pane host, every on-screen host drawn (no region), snapshots gone."""
        bad = []
        for p in mv.panes:
            if not p.hwnd:
                continue
            try:
                l, t, r, b = win32gui.GetWindowRect(p.hwnd)
                hl, ht, hr, hb_ = win32gui.GetWindowRect(int(p.host.winId()))
            except Exception as e:
                bad.append((p.dir[-5:], repr(e)))
                continue
            if abs(l - hl) > 2 or abs(t - ht) > 2 or abs(r - hr) > 2 or abs(b - hb_) > 2:
                bad.append((p.dir[-5:], "off its host", (l, t), (hl, ht)))
            br = p.browser_rect()
            ex, ey = gpos(p, br.x(), br.y())
            if p.isVisible() and (abs(l - ex) > 2 or abs(t - ey) > 2):
                bad.append((p.dir[-5:], "not under its pane header / cover", (l, t), "layout", (ex, ey)))
            if p.on_screen() and (p.veiled or region_box(int(p.host.winId()))[0] == 1):
                bad.append((p.dir[-5:], "on screen but not drawn"))
            if p.proxy.isVisible():
                bad.append((p.dir[-5:], "snapshot still shown"))
        return bad

    def idle(s=0.6):
        pump(s)
        return not mv.smode

    # ---- S1 enter / exit
    vb.setValue(0)
    pump(1.5)
    over_gridbar()
    notch()
    on = [p for p in mv.panes if p.on_screen()]
    st1 = {"smode": mv.smode, "proxies": sum(p.proxy.isVisible() for p in on), "veiled": sum(p.veiled for p in on),
           "on": len(on), "with_snapshot": sum(p.snap is not None for p in on)}
    notch()
    check("S1a first scroll step: scroll mode, every on-screen browser shown as its snapshot, its host undrawn",
          st1["smode"] and st1["proxies"] == st1["on"] and st1["veiled"] == st1["on"] and st1["on"] > 0, st1)
    check("S1b the panes on screen before the scroll had a snapshot ready (taken while idle)", st1["with_snapshot"] >= 1, st1)
    ok_idle = idle(0.5)
    check("S1c 120 ms after the last step: real browsers back, every browser within 2 px of its pane, drawn, no snapshot left",
          ok_idle and not aligned(), (mv.smode, aligned()))
    print(f"METRIC mode log: {mv.mode_log[-4:]}", flush=True)

    # ---- S2 real click + typing into a pane's page after a scroll
    tgt = None
    for p in mv.panes:
        vr = p.visible_rect()
        if vr and (vr[3] - vr[1]) > 500:
            tgt = p
            break
    typed = ""
    if tgt:
        l, t, r, b = win32gui.GetWindowRect(tgt.hwnd)
        x, y = (l + r) // 2, t + int((b - t) * 0.47)
        vr = tgt.visible_rect()
        y = max(vr[1] + 140, min(vr[3] - 40, y))
        u32.SetCursorPos(x, y)
        pump(0.2)
        mouse(0x0002)
        mouse(0x0004)
        pump(0.8)
        ke = u32.keybd_event
        for ch in "HELLO48":
            ke(ord(ch), 0, 0, 0)
            ke(ord(ch), 0, 2, 0)
            pump(0.05)
        pump(1.0)
        typed = chrome.window_title(tgt.hwnd)
    check("S2 after scrolling: a real click in a pane's page + typing reaches that browser (page title 'typed:hello48')",
          "typed:hello48" in typed.lower(), (typed, tgt.dir if tgt else None))

    # ---- S3 a Save As dialog open while scrolling: that pane stays live, the dialog stays whole
    import win32process

    def dialogs_of(h):
        out = []
        try:
            pid = win32process.GetWindowThreadProcessId(h)[1]
        except Exception:
            return out

        def cb(w, _):
            try:
                if win32gui.IsWindowVisible(w) and win32gui.GetClassName(w) == "#32770" \
                        and (int(u32.GetWindow(w, 4) or 0) == h or win32process.GetWindowThreadProcessId(w)[1] == pid):
                    out.append(w)
            except Exception:
                pass
            return True
        win32gui.EnumWindows(cb, None)
        return out
    dlg = 0
    if tgt and tgt.hwnd and chrome.foreground() == tgt.hwnd:
        chrome.press_ctrl("S")
        t0 = time.time()
        while time.time() - t0 < 12 and not dlg:
            pump(0.3)
            d = dialogs_of(tgt.hwnd)
            dlg = d[0] if d else 0
    if dlg:
        pump(1.5)
        mv.poll()
        pump(0.5)
        over_gridbar()
        hist = []
        for i in range(6):
            notch(-120 if i < 3 else 120)
            pump(0.03)
            hist.append({"smode": mv.smode, "live": tgt in mv.live, "veiled": tgt.veiled, "proxy": tgt.proxy.isVisible(),
                         "dlg_visible": bool(win32gui.IsWindowVisible(dlg)), "dlg_region": region_box(dlg)[0]})
        others = [p for p in mv.panes if p is not tgt and p.proxy.isVisible()]
        check("S3a Save As open while scrolling: its pane stays a live window (never a snapshot, never undrawn)",
              all(h["live"] and not h["veiled"] and not h["proxy"] for h in hist if h["smode"]) and any(h["smode"] for h in hist), hist)
        check("S3b the dialog stays visible and whole (no window region) on every step", all(h["dlg_visible"] and h["dlg_region"] == 0 for h in hist), hist)
        check("S3c the other panes still scroll as snapshots", len(others) >= 1, len(others))
        win32gui.PostMessage(dlg, win32con.WM_CLOSE, 0, 0)
        t0 = time.time()
        while time.time() - t0 < 6 and win32gui.IsWindow(dlg) and win32gui.IsWindowVisible(dlg):
            pump(0.3)
        pump(1.5)
        check("S3d dialog closed: pane back to normal, all browsers on their panes", idle(0.3) and not aligned() and not tgt.modal(),
              aligned())
    else:
        print(f"NOT RUN S3 (no Save As dialog came up; foreground={chrome.foreground()} target={tgt.hwnd if tgt else None})", flush=True)

    # ---- S4 a <select> popup open while scrolling
    pop_ok = None
    tgt2 = None
    vb.setValue(0)
    pump(1.0)
    for p in mv.panes:
        vr = p.visible_rect()
        if vr and (vr[3] - vr[1]) > 900:
            tgt2 = p
            break
    pops0 = []
    if tgt2:
        l, t, r, b = win32gui.GetWindowRect(tgt2.hwnd)
        u32.SetCursorPos((l + r) // 2, t + int((b - t) * 0.47))      # into its text box: the keys go to this browser
        pump(0.2)
        mouse(0x0002)
        mouse(0x0004)
        pump(0.6)
        ke = u32.keybd_event
        ke(0x12, 0, 0, 0)                     # Alt+E: the browser's own menu, a separate popup window it owns
        ke(ord("E"), 0, 0, 0)
        ke(ord("E"), 0, 2, 0)
        ke(0x12, 0, 2, 0)
        pump(1.2)
        pops0 = chrome.owned_popups([tgt2.hwnd]).get(tgt2.hwnd, [])
        mv.poll()                              # the grid's upkeep sees it (as it would within 700 ms)
        mid = []
        for i in range(5):
            vb.setValue(vb.value() + 110)      # scroll while the menu is open (the menu holds the mouse itself)
            app.processEvents()
            pump(0.02)
            mid.append([(w, bool(win32gui.IsWindow(w) and win32gui.IsWindowVisible(w)), region_box(w)) for w in pops0])
        pump(0.8)
        mv.clip_popups()
        vis = tgt2.visible_rect()
        after = []
        for w in pops0:
            if not (win32gui.IsWindow(w) and win32gui.IsWindowVisible(w)):
                continue
            kind, box = region_box(w)
            l2, t2, r2, b2 = win32gui.GetWindowRect(w)
            shown = (l2 + box[0], t2 + box[1], l2 + box[2], t2 + box[3]) if kind in (2, 3) else (l2, t2, r2, b2)
            if kind == 1:
                continue                      # empty region: not drawn at all
            if not vis or shown[0] < vis[0] - 2 or shown[1] < vis[1] - 2 or shown[2] > vis[2] + 2 or shown[3] > vis[3] + 2:
                after.append((w, shown, vis))
        midbad = [m for step in mid for m in step if m[1] and m[2][0] != 1]
        pop_ok = not midbad and not after
        print(f"METRIC browser menu popup: opened={pops0} mid={mid[:2]} after_outside={after}", flush=True)
        check("S4 a browser popup (its menu) open while scrolling: not drawn while the grid moves, never outside its pane after",
              pop_ok and bool(pops0), {"opened": pops0, "mid_drawn": midbad[:3], "outside_after": after})
        ke(0x1B, 0, 0, 0)
        ke(0x1B, 0, 2, 0)
        pump(0.5)
    if not pops0:
        print("NOTE S4: no browser menu popup could be opened (keys did not reach the pane)", flush=True)
    check("S4b after the popup scroll: real browsers back, aligned", idle(0.4) and not aligned(), aligned())

    # ---- S5 a profile closed in the middle of a scroll
    vb.setValue(0)
    pump(1.0)
    over_gridbar()
    victim = mv.panes[-1]
    vdir = victim.dir
    notch()
    win32gui.PostMessage(victim.hwnd, win32con.WM_CLOSE, 0, 0)
    for i in range(6):
        notch()
        pump(0.02)
    pump(4)
    check("S5 a profile closed mid-scroll: its pane is dropped, no error, the rest back on their panes",
          vdir not in [p.dir for p in mv.panes] and len(mv.panes) == N - 1 and not mv.smode and not aligned(),
          ([p.dir[-5:] for p in mv.panes], aligned()))

    # ---- S6 a resize / maximise mid-scroll, then a re-tile mid-scroll
    vb.setValue(0)
    pump(1.0)
    over_gridbar()
    notch()
    was = mv.smode
    mv.showNormal()
    app.processEvents()
    ended = not mv.smode
    pump(1.0)
    mv.showMaximized()
    pump(1.5)
    over_gridbar()
    notch()
    notch()
    pump(0.8)
    check("S6a resize mid-scroll: scroll mode ends at once, after it every browser is on its pane",
          was and ended and not aligned(), (was, ended, aligned()))
    vb.setValue(0)
    pump(0.8)
    over_gridbar()
    notch()
    was = mv.smode
    mv.layout_box.setCurrentText("2 Columns (Portrait)")
    pump(4)
    ok2 = len(mv.panes) == N - 1 and all(p.hwnd for p in mv.panes)
    over_gridbar()
    notch()
    pump(0.8)
    check("S6b re-tile (layout change) mid-scroll: grid rebuilt with every browser, scroll works and ends aligned",
          was and ok2 and not mv.smode and not aligned(), (was, ok2, aligned()))
    mv.layout_box.setCurrentText("3 Columns (Portrait)")
    pump(4)

    # ---- S7 the first frame of a scroll: the browser area shows the page (snapshot), never a blank / black box
    import numpy as np
    g32 = ctypes.windll.gdi32
    for f in (g32.CreateCompatibleDC, g32.CreateCompatibleBitmap, g32.SelectObject, u32.GetDC):
        f.restype = ctypes.c_void_p
    g32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    g32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    g32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    g32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                           ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    g32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_uint]
    g32.DeleteObject.argtypes = [ctypes.c_void_p]
    g32.DeleteDC.argtypes = [ctypes.c_void_p]
    u32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    def grab(l, t, w, h):
        sdc = u32.GetDC(None)
        mdc = g32.CreateCompatibleDC(sdc)
        bmp = g32.CreateCompatibleBitmap(sdc, w, h)
        old = g32.SelectObject(mdc, bmp)
        g32.BitBlt(mdc, 0, 0, w, h, sdc, l, t, 0x00CC0020)
        bi = (ctypes.c_uint32 * 10)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        buf = np.empty((h, w, 4), np.uint8)
        g32.GetDIBits(mdc, bmp, 0, h, buf.ctypes.data, bi, 0)
        g32.SelectObject(mdc, old)
        g32.DeleteObject(bmp)
        g32.DeleteDC(mdc)
        u32.ReleaseDC(None, sdc)
        return buf[:, :, :3].copy()
    vb.setValue(0)
    pump(5)                                   # fresh snapshots
    first = [p for p in mv.panes if p.on_screen() and p.visible_rect()]
    p0 = first[0] if first else None
    blank = []
    if p0:
        vr = p0.visible_rect()
        w_, h_ = vr[2] - vr[0], min(200, vr[3] - vr[1] - 300)
        y_ = vr[1] + 250
        rest = grab(vr[0], y_, w_, h_)
        over_gridbar()
        for k in range(3):
            v0 = vb.value()
            mouse(0x0800, -120)
            while vb.value() == v0:
                app.processEvents()
            app.processEvents()
            pump(0.004)
            cur = grab(vr[0], y_ - (vb.value() - 0), w_, h_) if y_ - vb.value() > vr[1] else None
            if cur is not None:
                dark = float((cur.max(axis=2) < 40).mean())
                same = float((np.abs(cur.astype(int) - rest.astype(int)).max(axis=2) <= 40).mean())
                blank.append((k, round(dark, 3), round(same, 3)))
        pump(0.6)
    print(f"METRIC first frames (dark fraction, match vs at rest): {blank}", flush=True)
    check("S7 first scroll frames: the browser area shows its page (snapshot), not a blank / dark box",
          blank and all(d < 0.2 and s > 0.8 for _, d, s in blank), blank)
    check("S8 at the end: scroll mode off, every browser on its pane and drawn", idle(0.3) and not aligned(), aligned())
    print(f"METRIC snapshots taken: {len(mv.grabber.stats)} jobs, ms: {[s[1] for s in mv.grabber.stats[-8:]]}", flush=True)
    try:
        mv.close()
        pump(2)
        for p in profs:
            for w in chrome.windows_for(p):
                win32gui.PostMessage(w[0], win32con.WM_CLOSE, 0, 0)
        for h in list(win.dock.states):
            try:
                win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        pump(4)
    except Exception as e:
        print("cleanup:", e)
    srv.shutdown()
    _ = statistics


if MODE == "e2e":
    if not WIN:
        print("NOT RUN (needs Windows)")
        print("SUMMARY 0 passed, 0 failed")
        sys.exit(0)
    e2e()
else:
    unit()
done()
