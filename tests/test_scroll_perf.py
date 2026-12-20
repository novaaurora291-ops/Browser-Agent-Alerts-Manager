"""v1.0.45: smooth scrolling of the Live Multi-View Grid with many docked Cent windows.

Bug (user, 2026-12-20): Multi-View with 3 columns and ~11 docked Cent profiles: scrolling down/up with the right
Grid scrollbar, the mouse wheel or the up/down buttons was very jerky and hung ("bilkul hang") on a strong PC.

usage:
  python tests/test_scroll_perf.py              unit part (no Windows needed: scroll plumbing in source)
  python tests/test_scroll_perf.py e2e [ROOT]   11 fresh empty Cent profiles docked in the grid (3 columns); scrolls
     top -> bottom -> top by real mouse wheel input, by dragging the Grid scrollbar thumb and with the down/up
     buttons, measures per-step latency and the longest UI stall (QTimer heartbeat gap), checks every docked
     window ends exactly on its pane and inside the grid viewport (never over the header).
     HBM_SCROLL_DIR = isolated output folder (must be inside an hbm4x_test folder), HBM_SCROLL_PORT = bridge port
     (never 47823). ROOT = code to test (point it at an unfixed copy to measure the old code).
Prints PASS / FAIL lines, METRIC lines and a SUMMARY line; exit 0 only when nothing failed. No pytest, no Hark."""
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

MODE = sys.argv[1] if len(sys.argv) > 1 else "unit"
ROOT = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WIN = sys.platform == "win32"
R = []
STRICT = os.environ.get("HBM_SCROLL_STRICT", "1") == "1"


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:900]}"), flush=True)


def done():
    print(f"SUMMARY {sum(R)} passed, {len(R) - sum(R)} failed", flush=True)
    sys.exit(0 if R and all(R) else 1)


def unit():
    src = open(os.path.join(ROOT, "hark_manager", "ui", "multiview.py"), encoding="utf-8").read()
    csrc = open(os.path.join(ROOT, "hark_manager", "chrome.py"), encoding="utf-8").read()
    a = src.index("    def on_scrolled")
    e = [i for i in (src.find("    def scroll_settled", a), src.find("    def clip_popups(self):", a),
                     src.find("\n    def ", a + 10)) if i > 0]   # v1.0.48: on_scrolled body only (begin_scroll_mode follows)
    on = src[a:min(e)]
    check("U1 a scroll step does no expensive per-window work (no keep_in_place / EnumWindows / popup clipping; "
          "v1.0.47 only one batched host move + posted WM_MOVE)",
          "keep_in_place()" not in on and "owned_popups" not in on and "clip_popups(" not in on, on[:400])
    check("U2 scroll work is coalesced: a settle timer runs the follow-up once scrolling stops",
          "_settle_t" in src and "def scroll_settled" in src)
    check("U3 the grid canvas is NOT native; v1.0.48: opaque (pixel move + exposed strip) because no native browser is "
          "drawn while scrolling (scroll mode)",
          "BLIT_SCROLL = True" in src and "class GridCanvas" in src and "WA_OpaquePaintEvent" in src
          and "self.canvas.setAttribute(Qt.WA_NativeWindow, True)" not in src)
    check("U11 v1.0.48: a scroll step moves no browser window (scroll mode); only a pane kept live for a dialog follows, "
          "in one batch (follow_hosts / DeferWindowPos); the hosts are placed in one batch when scrolling ends",
          "self.follow_hosts(self.live)" in on and "begin_scroll_mode" in on and "def move_children" in csrc
          and "DeferWindowPos" in csrc and "self.follow_hosts()" in src[src.index("    def end_scroll_mode"):], on[:400])
    check("U9 one EnumWindows pass per upkeep tick for bubbles + dialogs", "owned_popups_and_dialogs" in src
          and "def owned_popups_and_dialogs" in csrc)
    bv = open(os.path.join(ROOT, "hark_manager", "ui", "browser_view.py"), encoding="utf-8").read()
    check("U10 grid browser hosts are never painted / flushed by Qt (WA_PaintOnScreen, no paint engine)",
          "Host(foreign_paint=True)" in src and "WA_PaintOnScreen" in bv)
    a = src.index("    def poll(self):", src.index("class MultiView"))
    poll = src[a:src.index("    def sync_bot", a)]
    check("U4 the 700 ms poll leaves popups / panes alone while the grid is scrolling", "scrolling" in poll, poll[:300])
    check("U5 Grid scrollbar drag is coalesced to one move per frame", "_bar_t" in src and "setTracking" in src)
    asrc = open(os.path.join(ROOT, "hark_manager", "app.py"), encoding="utf-8").read()
    check("U7 native browser hosts do not turn their sibling widgets native (AA_DontCreateNativeWidgetSiblings, app + grid)",
          "AA_DontCreateNativeWidgetSiblings" in asrc and "AA_DontCreateNativeWidgetSiblings" in src)
    cv = open(os.path.join(ROOT, "hark_manager", "ui", "cover_ui.py"), encoding="utf-8").read()
    check("U8 the cover strip paints from a cached render (no image re-scale per repaint)", "_cache_key" in cv)
    check("U6 v1.0.44 dialog handling kept (owned_dialogs / set_dialogs / modal)",
          "def set_dialogs" in src and "def owned_dialogs" in csrc and "def popup_kind" in csrc)


def e2e():
    import ctypes
    from ctypes import wintypes
    import win32gui
    import win32con
    OUT = os.environ.get("HBM_SCROLL_DIR") or r"D:\hbm46_test\e2e_scroll"
    assert any(f"hbm4{k}_test" in OUT.lower() for k in range(6, 10)), "isolated test dir only"
    LABEL = os.environ.get("HBM_SCROLL_LABEL", "new")
    PORT = int(os.environ.get("HBM_SCROLL_PORT", "48345"))
    assert PORT != 47823
    N = int(os.environ.get("HBM_SCROLL_N", "11"))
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
    IDS = [f"scr{k + 1:03d}" for k in range(N)]
    for i in IDS:
        d = os.path.join(PROF, i, "Default")
        os.makedirs(d)
        json.dump({"browser": {"has_seen_welcome_page": True}}, open(os.path.join(d, "Preferences"), "w"))
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False,
              low_usage_sound=False, auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False,
              keep_docked=True,
              managed_profiles=[{"id": t, "name": f"SCR{k + 1}", "exe": CENT, "data_dir": os.path.join(PROF, t),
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
                if d > 8:
                    SLOW.append((round(t0), name, round(d, 1)))
        setattr(cls, name, w)
    for c, n in ((M.MultiView, "scroll_settled"), (M.MultiView, "poll"), (M.MultiView, "clip_popups"),
                 (M.MultiView, "on_scrolled"), (M.Pane, "keep_in_place"), (M.Pane, "poll"), (M.Pane, "fit"),
                 (M.GridBar, "_from_bar"), (M.GridBar, "_apply_bar"), (M.MultiView, "refresh_status"),
                 (M.MultiView, "auto_add"), (M.MultiView, "sync_bot"), (M.MultiView, "begin_scroll_mode"),
                 (M.MultiView, "end_scroll_mode"), (M.MultiView, "snap_tick"), (M.MultiView, "merge_snap"),
                 (M.MultiView, "sync_veils"), (M.MultiView, "follow_hosts")):
        timed(c, n)
    try:
        from hark_manager import frame_guard as _fg
        _orig_run = _fg._run

        def _timed_run(fn):
            t0 = now()
            try:
                return _orig_run(fn)
            finally:
                d = now() - t0
                if d > 8:
                    SLOW.append((round(t0), "held:" + getattr(fn, "__qualname__", "?"), round(d, 1)))
        _fg._run = _timed_run
    except Exception:
        pass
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
    print(f"METRIC {LABEL} range 0..{vb.maximum()} viewport {mv.scroll.viewport().height()} canvas {mv.canvas.height()}", flush=True)
    check("E2 grid is scrollable (canvas taller than the view)", vb.maximum() > 1000, vb.maximum())

    u32 = ctypes.windll.user32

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
        return int(g.x() * k), int(g.y() * k)

    def settle_positions(timeout=1.5):
        """ms until every docked window sits exactly on its host (or timeout)."""
        t0 = now()
        while now() - t0 < timeout * 1000:
            if all(placed(p) for p in mv.panes if p.hwnd):
                return now() - t0
            app.processEvents()
        return None

    def placed(p):
        try:
            l, t, r, b = win32gui.GetWindowRect(p.hwnd)
            hl, ht, hr, hb_ = win32gui.GetWindowRect(int(p.host.winId()))
            return abs(l - hl) <= 1 and abs(t - ht) <= 1 and abs(r - hr) <= 2 and abs(b - hb_) <= 2
        except Exception:
            return False

    WIN_INFO = []

    def pct(v, q):
        v = sorted(v)
        return v[min(len(v) - 1, max(0, int(round(len(v) * q)) - 1))] if v else -1

    def stats(name, steps, gaps):
        med = statistics.median(steps) if steps else -1
        p95 = pct(steps, 0.95)
        mx = max(gaps) if gaps else -1
        gi = max(range(len(gaps)), key=lambda i: gaps[i]) if gaps else -1
        print(f"METRIC {LABEL} {name}: worst gap ends at t={beats[gi + 1] if gaps and gi + 1 < len(beats) else -1:.0f}ms; slow calls: {SLOW[-12:]}", flush=True)
        print(f"METRIC {LABEL} {name}: steps={len(steps)} median_step={med:.1f}ms p95_step={p95:.1f}ms "
              f"max_step={max(steps) if steps else -1:.1f}ms max_stall={mx:.1f}ms", flush=True)
        # v1.0.48 report: frame stall percentiles (heartbeat gaps) next to the step percentiles
        print(f"METRIC {LABEL} {name} PCT: step p50={med:.1f} p95={p95:.1f} max={max(steps) if steps else -1:.1f} | "
              f"stall p50={pct(gaps, 0.5):.1f} p95={pct(gaps, 0.95):.1f} max={mx:.1f} ms", flush=True)
        print(f"METRIC {LABEL} {name} worst gaps (ms, ends at ms after the last input; <0 = during input): {WIN_INFO} "
              f"| slow: {[(t, n, d) for t, n, d in SLOW if d > 8][-10:]}", flush=True)
        ml = getattr(mv, "mode_log", None)
        if ml is not None:
            print(f"METRIC {LABEL} {name} scroll mode: {ml[-6:]} | snapshots: {getattr(mv.grabber, 'stats', [])[-4:]}", flush=True)
        SLOW.clear()
        return med, mx

    def stall_window(fn):
        """Run fn while the heartbeat runs; return the heartbeat gaps (ms) during it."""
        beats.clear()
        hb.start()
        pump(0.2)
        a = len(beats)
        fn()
        b = len(beats)
        t_in = now()
        pump(0.6)                     # include anything that runs after the input stopped (settle work)
        hb.stop()
        seq = beats[max(0, a - 1):]
        gaps = [y - x for x, y in zip(seq, seq[1:])]
        top = sorted(range(len(gaps)), key=lambda i: -gaps[i])[:4]
        WIN_INFO[:] = [(round(gaps[i], 1), round(seq[i + 1] - t_in)) for i in top]   # (gap ms, ends at ms after input end)
        return gaps, b - a

    if os.environ.get("HBM_SCROLL_DIAG"):
        import cProfile
        import pstats
        import io

        def prog(tag, n=30):
            vb.setValue(0)
            pump(0.5)
            ts, tp = [], []
            for k in range(n):
                t0 = now()
                vb.setValue(vb.value() + 110)
                t1 = now()
                app.processEvents()
                t2 = now()
                ts.append(t1 - t0)
                tp.append(t2 - t1)
                while now() - t0 < 17:
                    app.processEvents()
            print(f"METRIC {LABEL} DIAG {tag}: setValue median={statistics.median(ts):.1f} max={max(ts):.1f} | "
                  f"processEvents median={statistics.median(tp):.1f} max={max(tp):.1f}", flush=True)
        prog("normal")
        pr = cProfile.Profile()
        pr.enable()
        prog("profiled")
        pr.disable()
        sio = io.StringIO()
        pstats.Stats(pr, stream=sio).sort_stats("tottime").print_stats(18)
        print(sio.getvalue()[:5000], flush=True)
        for p in mv.panes:
            p.cover.hide()
        pump(0.5)
        mv.canvas.setUpdatesEnabled(False)
        prog("canvas updates off")
        mv.canvas.setUpdatesEnabled(True)
        pump(0.5)
        print(f"METRIC {LABEL} DIAG native windows under the grid viewport: "
              f"{sum(1 for w in mv.scroll.viewport().findChildren(M.QWidget) if w.internalWinId())}", flush=True)
        prog("no covers")
        for p in mv.panes:
            p.head.hide()
        pump(0.5)
        prog("no covers no headers")
        for p in mv.panes:
            p.host.hide()
        pump(0.5)
        prog("no browsers either")
        for p in mv.panes:
            p.host.show()
            p.head.show()
            p.cover.show()
        pump(1)
        for p in mv.panes:
            if p.hwnd:
                win32gui.ShowWindow(p.hwnd, 0)
        pump(0.5)
        prog("browser windows hidden (hosts shown)")
        for p in mv.panes:
            if p.hwnd:
                win32gui.ShowWindow(p.hwnd, 8)
        pump(1)
    results = {}
    # ---- 1. mouse wheel over the Grid column, 60 notches/s down then up (real input)
    vb.setValue(0)
    pump(1)
    cx, cy = gpos(mv.gridbar, mv.gridbar.width() / 2, mv.gridbar.height() / 2)
    u32.SetCursorPos(cx, cy)
    pump(0.3)
    steps = []

    def wheel_run():
        for direction in (-120, 120):
            guard = 0
            while guard < 400:
                guard += 1
                v0 = vb.value()
                if (direction < 0 and v0 >= vb.maximum()) or (direction > 0 and v0 <= 0):
                    break
                t0 = now()
                mouse(0x0800, direction)          # MOUSEEVENTF_WHEEL
                while vb.value() == v0 and now() - t0 < 300:
                    app.processEvents()
                    time.sleep(0.0005)
                # wait for the event queue to drain (the move is done and painted)
                app.processEvents()
                steps.append(now() - t0)
                while now() - t0 < 16.7:
                    app.processEvents()
                    time.sleep(0.0005)
    gaps, _ = stall_window(wheel_run)
    results["wheel"] = stats("wheel", steps, gaps)
    pump(0.5)
    t_set = settle_positions()
    check("E3 after wheel scrolling: grid back at the top, every docked window exactly on its pane",
          vb.value() == 0 and t_set is not None, (vb.value(), t_set))

    # ---- 2. drag the Grid scrollbar thumb top -> bottom -> top (real mouse drag, 125 Hz moves)
    bar = mv.gridbar.bar
    opt = QStyleOptionSlider()
    bar.initStyleOption(opt)
    th = bar.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, bar)
    groove = bar.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarGroove, bar)
    sx, sy = gpos(bar, th.center().x(), th.center().y())
    _, gy1 = gpos(bar, 0, groove.bottom() - th.height() / 2 + 6)
    u32.SetCursorPos(sx, sy)
    pump(0.3)
    dsteps = []

    def drag_run():
        mouse(0x0002)                     # left down
        pump(0.05)
        for y0, y1 in ((sy, gy1), (gy1, sy)):
            n = max(1, abs(y1 - y0) // 4)
            for k in range(1, n + 1):
                t0 = now()
                v0 = vb.value()
                u32.SetCursorPos(sx, int(y0 + (y1 - y0) * k / n))
                mouse(0x0001)             # a move event at the new position
                dt_in = now() - t0
                if dt_in > 25:
                    SLOW.append((round(t0), "SendInput/SetCursorPos", round(dt_in, 1)))
                while now() - t0 < 8:
                    tp = now()
                    app.processEvents()
                    if now() - tp > 25:
                        SLOW.append((round(tp), "processEvents(drag)", round(now() - tp, 1)))
                    time.sleep(0.0005)
                if vb.value() != v0:
                    dsteps.append(now() - t0)
        mouse(0x0004)                     # left up
    gaps, _ = stall_window(drag_run)
    results["drag"] = stats("drag", dsteps, gaps)
    pump(0.5)
    t_set = settle_positions()
    check("E4 after the scrollbar drag: back at the top, every docked window exactly on its pane",
          vb.value() <= 2 and t_set is not None, (vb.value(), t_set))

    # ---- 3. the down / up buttons (one grid row per click)
    bsteps = []

    def buttons_run():
        for b, cond in ((mv.gridbar.down, lambda: vb.value() < vb.maximum()), (mv.gridbar.up, lambda: vb.value() > 0)):
            x, y = gpos(b, b.width() / 2, b.height() / 2)
            u32.SetCursorPos(x, y)
            pump(0.05)
            guard = 0
            while cond() and guard < 20:
                guard += 1
                v0 = vb.value()
                t0 = now()
                mouse(0x0002)
                mouse(0x0004)
                while vb.value() == v0 and now() - t0 < 400:
                    app.processEvents()
                    time.sleep(0.0005)
                app.processEvents()
                bsteps.append(now() - t0)
                pump(0.15)
    gaps, _ = stall_window(buttons_run)
    stats("buttons", [s for s in bsteps], gaps)
    results["buttons_stall"] = max(gaps) if gaps else -1
    check("E5 after the up/down buttons: back at the top, windows on their panes",
          vb.value() == 0 and settle_positions() is not None, vb.value())

    # ---- 4. a scrolled position: every docked window on its pane and inside the grid viewport (never over the header)
    vb.setValue(vb.maximum() // 2)
    pump(1.0)
    vp = int(mv.scroll.viewport().winId())
    vl, vt = win32gui.ClientToScreen(vp, (0, 0))
    bad = []
    for p in mv.panes:
        if not p.hwnd:
            continue
        if not placed(p):
            bad.append((p.dir, "not on its pane"))
        u32.GetAncestor.restype = wintypes.HWND
        u32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        chain, h = [], p.hwnd
        for _ in range(10):
            h = u32.GetAncestor(h, 1)          # GA_PARENT
            if not h:
                break
            chain.append(int(h))
        a = int(vp) in chain
        if not a:
            chain, h = [], p.hwnd
            for _ in range(8):
                h = u32.GetAncestor(h, 1)          # GA_PARENT
                if not h:
                    break
                chain.append((h, win32gui.GetClassName(h)))
            bad.append((p.dir, "vp", vp, chain[:5]))
        if not a:
            bad.append((p.dir, "not clipped by the grid viewport"))
    check("E6 mid-scroll: all docked windows exactly on their panes and clipped by the grid viewport (header never covered)",
          not bad, bad)
    # header row widgets stay in place
    head = mv.scroll.viewport().mapTo(mv, QPoint(0, 0)).y()
    check("E7 the grid viewport starts below the Multi-View top bar", head > 20, head)
    wm, ws = results["wheel"]
    dm, ds = results["drag"]
    if STRICT:
        # v1.0.47: correctness first - every step now moves the browsers with their panes and repaints the visible
        # headers / covers (no stale bit-blit: tests/test_grid_ghost.py), so the v1.0.45 "one frame" target (which came
        # with ghosting) is replaced by "clearly better than v1.0.44" (v1.0.44 measured: wheel 37.8 ms median, stalls 56-66 ms)
        check("E8 wheel: median step <= 33 ms", wm <= 33, wm)
        check("E9 wheel: max UI stall < 60 ms", ws < 60, ws)
        check("E10 scrollbar drag: median step <= 33 ms", dm <= 33, dm)
        check("E11 scrollbar drag: max UI stall < 60 ms", ds < 60, ds)
        check("E12 buttons: max UI stall < 60 ms", results["buttons_stall"] < 60, results["buttons_stall"])
    if os.environ.get("HBM_SCROLL_TARGET", "48") == "48":
        # v1.0.48 target (user: "no lag at all, totally smooth"): one frame or less per step, never a visible hitch
        check("E13 wheel: median step <= 10 ms", wm <= 10, wm)
        check("E14 wheel: max frame stall < 20 ms", ws < 20, ws)
        check("E15 scrollbar drag: median step <= 10 ms", dm <= 10, dm)
        check("E16 scrollbar drag: max frame stall < 20 ms", ds < 20, ds)
        check("E17 buttons: max frame stall < 20 ms", results["buttons_stall"] < 20, results["buttons_stall"])
    # --- clean exit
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


if MODE == "e2e":
    if not WIN:
        print("NOT RUN (needs Windows)")
        print("SUMMARY 0 passed, 0 failed")
        sys.exit(0)
    e2e()
else:
    unit()
done()
