"""v1.0.47: no ghost / smear while scrolling the Live Multi-View Grid, and every docked browser moves WITH its pane.

Bug (user screen recording, 2026-12-20, v1.0.45/46): 12 open profiles, 3 columns. Scrolling with the Grid scrollbar or
the wheel painted the pane headers ("C33 | D 62% ...") and cover strips several times stacked on top of each other and
the docked browser windows stayed behind their headers until the scrolling stopped.

usage: python tests/test_grid_ghost.py e2e [ROOT]
  12 fresh empty Cent profiles with (fake) covers docked in the grid (3 columns, maximized). Real input: mouse wheel,
  Grid scrollbar thumb drag and the down / up buttons. After every scroll step (mid-scroll, no idle wait) it takes a
  REAL desktop capture (screen DC, so native windows count) and checks
    G1  every docked browser window (GetWindowRect) is directly under its own pane header / cover (<= 2 px) in that frame
    G2  the frame equals the at-rest frame of the same scroll position outside the browser areas (no stale / stacked
        header or cover bands; diff pixels <= 0.3 % of the compared area)
  HBM_GHOST_DIR (inside an hbm4x_test folder), HBM_GHOST_PORT (never 47823), HBM_GHOST_SHOTS = where to save the worst
  mid-scroll capture + its at-rest twin (PNG). Prints PASS / FAIL / METRIC lines and a SUMMARY line."""
import json
import os
import shutil
import statistics
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

MODE = sys.argv[1] if len(sys.argv) > 1 else "e2e"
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


def e2e():
    import ctypes
    from ctypes import wintypes
    import win32gui
    import win32con
    OUT = os.environ.get("HBM_GHOST_DIR") or r"D:\hbm48_test\e2e_ghost"
    assert any(f"hbm4{k}_test" in OUT.lower() for k in range(6, 10)), "isolated test dir only"
    LABEL = os.environ.get("HBM_GHOST_LABEL", "new")
    PORT = int(os.environ.get("HBM_GHOST_PORT", "48445"))
    assert PORT != 47823
    N = int(os.environ.get("HBM_GHOST_N", "12"))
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
    # a busy page (like a live chat): text + a running CSS animation, so the browsers keep painting
    open(os.path.join(WWW, "page.html"), "w").write(
        "<!doctype html><title>scroll test</title><style>body{font:18px sans-serif;background:#eef;margin:20px}"
        "@keyframes s{from{transform:rotate(0)}to{transform:rotate(360deg)}}.b{width:80px;height:80px;background:#4a7;"
        "animation:s 2s linear infinite}</style><body><h1>Scroll test</h1><div class=b></div>"
        + "".join(f"<p>Line {i}: lorem ipsum dolor sit amet, consectetur adipiscing elit.</p>" for i in range(60)))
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
    IDS = [f"gh{k + 1:03d}" for k in range(N)]
    for i in IDS:
        d = os.path.join(PROF, i, "Default")
        os.makedirs(d)
        json.dump({"browser": {"has_seen_welcome_page": True}}, open(os.path.join(d, "Preferences"), "w"))
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False,
              low_usage_sound=False, auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False,
              keep_docked=True,
              managed_profiles=[{"id": t, "name": f"C{k + 31}", "exe": CENT, "data_dir": os.path.join(PROF, t),
                                 "created": 1000 + k, "tagged": True} for k, t in enumerate(IDS)])
    for k in ("vpn_auto_fallback", "vpn_check", "auto_refresh"):
        if k in st and isinstance(st[k], bool):
            st[k] = False
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
    from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider
    from PySide6.QtCore import QTimer, Qt, QPoint, QElapsedTimer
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

    clock = QElapsedTimer()
    clock.start()
    beats = []
    hb = QTimer()
    hb.setTimerType(Qt.PreciseTimer)
    hb.setInterval(2)
    hb.timeout.connect(lambda: beats.append(clock.nsecsElapsed() / 1e6))

    def now():
        return clock.nsecsElapsed() / 1e6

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
    SLOW = []
    from hark_manager.ui import multiview as M

    def timed(cls, name):
        f = getattr(cls, name, None)
        if not f:
            return

        def w(*a, **k):
            t0 = now()
            try:
                return f(*a, **k)
            finally:
                d = now() - t0
                if d > 25:
                    SLOW.append((round(t0), name, round(d, 1)))
        setattr(cls, name, w)
    for c, n in ((M.MultiView, "scroll_settled"), (M.MultiView, "poll"), (M.MultiView, "clip_popups"),
                 (M.MultiView, "on_scrolled"), (M.Pane, "keep_in_place"), (M.Pane, "poll"), (M.Pane, "fit"),
                 (M.GridBar, "_from_bar"), (M.GridBar, "_apply_bar"), (M.MultiView, "refresh_status"),
                 (M.MultiView, "auto_add"), (M.MultiView, "sync_bot")):
        timed(c, n)
    from PySide6.QtGui import QImage, QPainter as _QP, QColor as _QC, QFont as _QF, QLinearGradient as _LG
    COV = {}
    for k, t in enumerate(IDS):
        img = QImage(1200, 200, QImage.Format_RGB32)
        g = _LG(0, 0, 1200, 0)
        g.setColorAt(0, _QC.fromHsv((k * 29) % 360, 200, 90))
        g.setColorAt(1, _QC.fromHsv((k * 29 + 120) % 360, 230, 230))
        q = _QP(img)
        q.fillRect(img.rect(), g)
        q.setPen(_QC("white"))
        q.setFont(_QF("Segoe UI", 60, 700))
        q.drawText(img.rect(), Qt.AlignCenter, f"COVER {k + 31}")
        q.end()
        COV[t] = os.path.join(OUT, f"cover_{t}.png")
        img.save(COV[t])
    if os.environ.get("HBM_GHOST_BLIT") == "1":
        M.MultiView.BLIT_SCROLL = True        # experiment: let Qt bit-blit the canvas (v1.0.45 style)
    M.Pane.refresh_cover = lambda self, p: self.cover.set_cover(COV.get(p.tag) or COV.get(os.path.basename(p.directory)) or next(iter(COV.values())), f"Project {p.name}", "cover")
    ctl.refresh_windows()
    win.open_multiview()
    pump(3)
    mv = win.mv
    mv.layout_box.setCurrentText("3 Columns (Portrait)")
    pump(2)
    t_end = time.time() + 90
    while time.time() < t_end and not (len(mv.panes) == N and all(p.hwnd for p in mv.panes)):
        pump(1)
    check(f"E1 Live Multi-View: {N} real Cent test profiles docked as panes (3 columns)",
          len(mv.panes) == N and all(p.hwnd for p in mv.panes), [(p.dir, p.hwnd) for p in mv.panes])
    mv.showMaximized()
    mv.raise_()
    mv.activateWindow()
    pump(4)
    vb = mv.scroll.verticalScrollBar()
    LBL = os.environ.get("HBM_GHOST_LABEL", "new")
    SHOTS = os.environ.get("HBM_GHOST_SHOTS") or OUT
    os.makedirs(SHOTS, exist_ok=True)
    check("G0 grid is scrollable (canvas taller than the view)", vb.maximum() > 1000, vb.maximum())
    import numpy as np
    from PySide6.QtGui import QImage
    u32 = ctypes.windll.user32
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
        """A real desktop capture (screen DC: what the user sees, native windows included)."""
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

    def save_png(a, path):
        h, w = a.shape[:2]
        rgba = np.dstack([a[:, :, 2], a[:, :, 1], a[:, :, 0], np.full((h, w), 255, np.uint8)]).copy()
        QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy().save(path)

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

    vp = int(mv.scroll.viewport().winId())
    VL, VT = win32gui.ClientToScreen(vp, (0, 0))
    _, _, VW, VH = win32gui.GetClientRect(vp)
    print(f"METRIC {LBL} viewport {VL},{VT} {VW}x{VH} range 0..{vb.maximum()} panes {len(mv.panes)}", flush=True)

    def expected():
        """Per pane: (expected browser top-left from Qt's layout, size, header top) in screen device px."""
        out = []
        for p in mv.panes:
            if not p.hwnd or not p.host.isVisible():
                continue
            k = p.host.devicePixelRatioF()
            # where Qt's layout puts the browser area NOW (through the non-native pane: a native host's own
            # mapToGlobal reports where its window was last placed, not where its pane is)
            br = p.browser_rect() if hasattr(p, "browser_rect") else p.host.geometry()
            x, y = gpos(p, br.x(), br.y())
            out.append((p, x, y, int(round(br.width() * k)), int(round(br.height() * k)), gpos(p.head, 0, 0)[1]))
        return out

    def sample():
        """Called mid-scroll (no idle wait): G1 data for this frame + the frame itself."""
        exp = expected()
        mis = []
        for p, x, y, w, h, hy in exp:
            if y + h < VT or y > VT + VH:
                continue                      # not on screen
            px = getattr(p, "proxy", None)
            if not getattr(p, "veiled", False):
                l, t, r, b = win32gui.GetWindowRect(p.hwnd)
                if abs(l - x) > 2 or abs(t - y) > 2:
                    mis.append((p.dir[-5:], "browser", (l, t), "expected", (x, y), "header_y", hy))
            else:
                # v1.0.48 scroll mode: what is drawn there is the browser's snapshot, so IT must be under the header
                if px is None or not px.isVisible():
                    mis.append((p.dir[-5:], "browser undrawn and no snapshot shown"))
                else:
                    sx, sy = gpos(px, 0, 0)
                    if abs(sx - x) > 2 or abs(sy - y) > 2:
                        mis.append((p.dir[-5:], "snapshot", (sx, sy), "expected", (x, y), "proxy/host geo",
                                    px.geometry().getRect(), p.host.geometry().getRect(), "smode", mv.smode,
                                    "reveal", len(getattr(mv, "_reveal_q", []))))
        img = grab(VL, VT, VW, VH)
        return {"v": vb.value(), "mis": mis, "img": img, "exp": [(x, y, w, h) for _, x, y, w, h, _ in exp]}

    def mask_for(exp):
        m = np.ones((VH, VW), bool)
        for x, y, w, h in exp:
            a, b_ = max(0, y - VT - 3), min(VH, y - VT + h + 3)
            c, d = max(0, x - VL - 3), min(VW, x - VL + w + 3)
            if b_ > a and d > c:
                m[a:b_, c:d] = False
        return m

    def pump_ms(ms):
        t0 = time.time()
        while (time.time() - t0) * 1000 < ms:
            app.processEvents()
            time.sleep(0.001)

    worst = {"frac": -1}
    summary = {}

    def judge(mode, samples):
        mis = [(s["v"], s["mis"]) for s in samples if s["mis"]]
        fr = []
        for s in samples:
            vb.setValue(s["v"])
            pump_ms(900)                      # at rest (past the settle timer)
            rest = grab(VL, VT, VW, VH)
            m = mask_for(s["exp"]) & mask_for([(e[1], e[2], e[3], e[4]) for e in expected()])
            diff = (np.abs(s["img"].astype(np.int16) - rest.astype(np.int16)).max(axis=2) > 40) & m
            f = diff.sum() / max(1, m.sum())
            fr.append(f)
            if f > worst["frac"]:
                worst.update(frac=f, mode=mode, v=s["v"], mid=s["img"], rest=rest, diff=diff)
        bad = [round(f * 100, 2) for f in fr if f > 0.003]
        summary[mode] = (len(samples), len(mis), max(fr) * 100 if fr else -1)
        print(f"METRIC {LBL} {mode}: frames={len(samples)} misaligned_frames={len(mis)} "
              f"max_ghost_diff={max(fr) * 100 if fr else -1:.2f}% median={statistics.median(fr) * 100 if fr else -1:.2f}%", flush=True)
        check(f"G1 {mode}: every docked browser stays under its own pane header in EVERY mid-scroll frame (<= 2 px)",
              samples and not mis, mis[:3])
        check(f"G2 {mode}: no ghost / stacked header or cover bands mid-scroll (frame == at-rest frame outside browsers)",
              samples and not bad, f"{len(bad)} of {len(fr)} frames differ, worst {max(fr) * 100:.2f}%")

    # ---- 1. mouse wheel over the Grid column (real input), down then back up
    vb.setValue(0)
    pump_ms(1000)
    cx, cy = gpos(mv.gridbar, mv.gridbar.width() / 2, mv.gridbar.height() / 2)
    u32.SetCursorPos(cx, cy)
    pump_ms(300)
    S = []
    for direction, n in ((-120, 14), (120, 6)):
        for i in range(n):
            v0 = vb.value()
            mouse(0x0800, direction)
            t0 = time.time()
            while vb.value() == v0 and time.time() - t0 < 0.3:
                app.processEvents()
                time.sleep(0.0005)
            pump_ms(30)                       # one or two frames, far below the 150 ms settle
            if i % 2 == 1:
                S.append(sample())
    judge("wheel", S)

    # ---- 2. drag the Grid scrollbar thumb down (real mouse drag)
    vb.setValue(0)
    pump_ms(1000)
    bar = mv.gridbar.bar
    opt = QStyleOptionSlider()
    bar.initStyleOption(opt)
    th = bar.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, bar)
    groove = bar.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarGroove, bar)
    sx, sy = gpos(bar, th.center().x(), th.center().y())
    _, gy1 = gpos(bar, 0, groove.bottom() - th.height() / 2)
    u32.SetCursorPos(sx, sy)
    pump_ms(300)
    S = []
    mouse(0x0002)
    pump_ms(50)
    n = 24
    for k in range(1, n + 1):
        u32.SetCursorPos(sx, int(sy + (gy1 - sy) * k / n))
        mouse(0x0001)
        pump_ms(30)
        if k % 2 == 0:
            S.append(sample())
    smp_hold = S
    mouse(0x0004)
    pump_ms(400)                              # v1.0.48: let the release land first (it applies the last thumb position)
    judge("drag", smp_hold)

    # ---- 3. the down / up buttons
    vb.setValue(0)
    pump_ms(1000)
    S = []
    x, y = gpos(mv.gridbar.down, mv.gridbar.down.width() / 2, mv.gridbar.down.height() / 2)
    u32.SetCursorPos(x, y)
    pump_ms(200)
    for i in range(5):
        v0 = vb.value()
        mouse(0x0002)
        mouse(0x0004)
        t0 = time.time()
        while vb.value() == v0 and time.time() - t0 < 0.4:
            app.processEvents()
            time.sleep(0.0005)
        pump_ms(25)
        S.append(sample())
        pump_ms(60)
        S.append(sample())
        pump_ms(200)
    judge("buttons", S)
    if worst["frac"] >= 0:
        save_png(worst["mid"], os.path.join(SHOTS, f"ghost_{LBL}_midscroll.png"))
        save_png(worst["rest"], os.path.join(SHOTS, f"ghost_{LBL}_atrest.png"))
        print(f"METRIC {LBL} worst frame: {worst['mode']} v={worst['v']} diff={worst['frac'] * 100:.2f}% saved to {SHOTS}", flush=True)
    try:
        mv.close()
        pump_ms(2000)
        for p in profs:
            for w in chrome.windows_for(p):
                win32gui.PostMessage(w[0], win32con.WM_CLOSE, 0, 0)
        for h in list(win.dock.states):
            try:
                win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        pump_ms(4000)
    except Exception as e:
        print("cleanup:", e)
    srv.shutdown()


if not WIN:
    print("NOT RUN (needs Windows)")
    print("SUMMARY 0 passed, 0 failed")
    sys.exit(0)
e2e()
done()
