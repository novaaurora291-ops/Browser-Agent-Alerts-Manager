"""v1.0.44: native dialogs (Save As / Open / Upload / Print) of a docked Cent window in the Live Multi-View Grid.

Bug (user, 2026-12-20): a Save As dialog opened by any profile's browser in the 3-column grid looked ghosted /
semi-transparent, overlapped the panes, and Cancel / X did not close it properly. Root cause: MultiView.clip_popups
-> chrome.owned_popups listed EVERY visible window the docked browser owns, the #32770 file dialog included, and
chrome.clip_popups put a window region (SetWindowRgn) on it every 700 ms cutting it down to the pane's visible rect.

usage:
  python tests/test_dialog_passthrough.py            unit part (real Win32 test windows in this process; skipped off Windows)
  python tests/test_dialog_passthrough.py e2e [ROOT] real Cent profiles in the Live Multi-View + a real Save As dialog
     (Windows only; HBM_DLG_DIR = isolated output folder, must be inside an hbm4x_test folder; ROOT = code to test,
      default: this checkout - point it at an unfixed copy to reproduce the bug)
Prints PASS / FAIL lines and a SUMMARY line; exit code 0 only when nothing failed. No pytest, no Hark message."""
import ctypes
import json
import os
import shutil
import sys
import threading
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


if not WIN:
    print("NOT RUN (needs Windows)")
    print("SUMMARY 0 passed, 0 failed")
    sys.exit(0)

import win32gui      # noqa: E402
import win32con      # noqa: E402
from ctypes import wintypes   # noqa: E402

u32 = ctypes.windll.user32
u32.GetAncestor.restype = wintypes.HWND
u32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
u32.GetWindow.restype = wintypes.HWND
u32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
u32.GetDesktopWindow.restype = wintypes.HWND


def region(w):
    r = wintypes.RECT()
    return int(u32.GetWindowRgnBox(w, ctypes.byref(r)))


def alpha(w):
    ex = win32gui.GetWindowLong(w, win32con.GWL_EXSTYLE) & 0xFFFFFFFF
    if not ex & 0x80000:
        return 255
    k, a, f = wintypes.DWORD(), ctypes.c_ubyte(), wintypes.DWORD()
    if u32.GetLayeredWindowAttributes(w, ctypes.byref(k), ctypes.byref(a), ctypes.byref(f)) and f.value & 2:
        return a.value
    return 255


def top_level(w):
    return int(u32.GetAncestor(w, 1) or 0) == int(u32.GetDesktopWindow())


def state(w):
    try:
        return {"visible": bool(win32gui.IsWindowVisible(w)), "region": region(w), "alpha": alpha(w), "toplevel": top_level(w),
                "owner": int(u32.GetWindow(w, 4) or 0), "rect": win32gui.GetWindowRect(w),
                "enabled": bool(u32.IsWindowEnabled(w)), "class": win32gui.GetClassName(w), "title": win32gui.GetWindowText(w)}
    except Exception as e:
        return {"error": repr(e)}


# =====================================================================================================================
def unit():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication(sys.argv)   # noqa: F841  (QTimer in Pane.set_dialogs)
    from hark_manager import chrome
    from hark_manager.ui import multiview as M
    have = all(hasattr(chrome, n) for n in ("popup_kind", "owned_dialogs", "keep_dialog_usable", "has_modal"))
    check("U0 chrome has popup_kind / owned_dialogs / keep_dialog_usable / has_modal (v1.0.44)", have)
    if not have:
        return
    hinst = win32gui.GetModuleHandle(None)
    wc = win32gui.WNDCLASS()
    wc.lpszClassName = "Chrome_WidgetWin_1"            # a stand-in browser frame + bubble with Chrome's class name
    wc.lpfnWndProc = lambda h, m, w, l: win32gui.DefWindowProc(h, m, w, l)
    wc.hInstance = hinst
    try:
        win32gui.RegisterClass(wc)
    except Exception:
        pass
    POP = win32con.WS_POPUP | win32con.WS_VISIBLE
    owner = win32gui.CreateWindowEx(0, "Chrome_WidgetWin_1", "fake browser", POP, 100, 100, 500, 400, 0, 0, hinst, None)
    bubble = win32gui.CreateWindowEx(win32con.WS_EX_TOOLWINDOW, "Chrome_WidgetWin_1", "", POP, 450, 150, 300, 120, owner, 0, hinst, None)
    dlg = win32gui.CreateWindowEx(win32con.WS_EX_DLGMODALFRAME, "#32770", "Save As",
                                  POP | win32con.WS_CAPTION | win32con.WS_SYSMENU, 250, 200, 900, 600, owner, 0, hinst, None)
    capt = win32gui.CreateWindowEx(0, "Chrome_WidgetWin_1", "Print", POP | win32con.WS_CAPTION, 300, 250, 700, 500, owner, 0, hinst, None)
    other = win32gui.CreateWindowEx(0, "Chrome_WidgetWin_1", "", POP, 0, 0, 50, 50, 0, 0, hinst, None)
    otherdlg = win32gui.CreateWindowEx(0, "#32770", "not ours", POP, 0, 0, 80, 80, other, 0, hinst, None)
    wins = {"owner": owner, "bubble": bubble, "dlg": dlg, "capt": capt}
    try:
        kinds = {k: chrome.popup_kind(w, owner) for k, w in wins.items() if k != "owner"}
        check("U1 popup_kind: Chrome bubble = bubble; #32770 Save As and a captioned window = dialog",
              kinds == {"bubble": "bubble", "dlg": "dialog", "capt": "dialog"}, kinds)
        pops = chrome.owned_popups([owner])[owner]
        dl = chrome.owned_dialogs([owner])[owner]
        check("U2 owned_popups (clipped by the grid) has the bubble only, never the dialogs",
              pops == [bubble], {"pops": pops, "want": bubble})
        check("U3 owned_dialogs has the #32770 dialog and the captioned window; another owner's dialog not listed",
              sorted(dl) == sorted([dlg, capt]) and otherdlg not in dl, dl)
        rect0 = win32gui.GetWindowRect(dlg)
        vis = (100, 100, 400, 300)                       # a narrow pane: the dialog is far bigger than it
        # the grid's upkeep, many cycles, through the real MultiView.clip_popups with real Pane methods
        class FakeHost:
            def isVisible(self):
                return True

        class P:
            pass
        p = P()
        p.hwnd, p.dir, p.dialogs, p.host = owner, "fake", [], FakeHost()
        for n in ("modal", "set_dialogs", "clip_popups"):
            setattr(p, n, getattr(M.Pane, n).__get__(p))
        p.visible_rect = lambda: vis
        p.keep_in_place = lambda: None

        class MV:
            pass
        mv = MV()
        mv.panes = [p]
        M.MultiView.clip_popups(mv)
        rect1 = win32gui.GetWindowRect(dlg)          # centred over the pane once, when the grid first sees it
        for _ in range(5):
            M.MultiView.clip_popups(mv)
        s = state(dlg)
        check("U4 after 6 grid upkeep cycles the Save As dialog has no window region (not cut to the pane)", s["region"] == 0, s)
        size = lambda r: (r[2] - r[0], r[3] - r[1])      # noqa: E731
        check("U5 dialog stays visible, opaque (alpha 255), top-level (not a child of a Qt window), same owner, same size",
              s["visible"] and s["alpha"] == 255 and s["toplevel"] and s["owner"] == owner and size(s["rect"]) == size(rect0), (s, rect0))
        cx = (rect1[0] + rect1[2]) // 2
        check("U5b moved only once (centred over the pane, clamped to the screen), then left where it is",
              s["rect"] == rect1 and (abs(cx - 250) <= 2 or rect1[0] >= 0), (rect0, rect1, s["rect"]))
        check("U6 the pane knows its dialogs (it is left alone while they are open)", sorted(p.dialogs) == sorted([dlg, capt]) and p.modal(),
              p.dialogs)
        check("U7 captioned window: no region either", region(capt) == 0, state(capt))
        # while a dialog is open the bubble is not clipped either; once it closes the bubble is clipped again
        check("U8 while the dialog is open the bubble is not clipped", region(bubble) == 0, state(bubble))
        win32gui.DestroyWindow(dlg)
        win32gui.DestroyWindow(capt)
        M.MultiView.clip_popups(mv)
        check("U9 dialogs closed: pane back to normal (no dialogs), the bubble is clipped to the pane again",
              p.dialogs == [] and not p.modal() and region(bubble) != 0, (p.dialogs, state(bubble)))
        # damage from an older Manager (or anything else) is undone: region + alpha 128 -> whole + opaque
        dlg2 = win32gui.CreateWindowEx(0x80000, "#32770", "Open", POP | win32con.WS_CAPTION, 250, 200, 800, 500, owner, 0, hinst, None)
        u32.SetLayeredWindowAttributes(dlg2, 0, 128, 2)
        gdi = ctypes.windll.gdi32
        gdi.CreateRectRgn.restype = ctypes.c_void_p
        u32.SetWindowRgn(dlg2, ctypes.c_void_p(gdi.CreateRectRgn(0, 0, 100, 100)), True)
        before = (region(dlg2), alpha(dlg2))
        M.MultiView.clip_popups(mv)
        after = (region(dlg2), alpha(dlg2))
        check("U10 a ghosted dialog (region + layered alpha 128) is made whole and opaque again",
              before[0] != 0 and before[1] == 128 and after == (0, 255), {"before": before, "after": after})
        win32gui.DestroyWindow(dlg2)
        # modal: owner disabled -> every owned popup is treated as part of the dialog flow, pane modal
        u32.EnableWindow(owner, False)
        check("U11 owner disabled (modal dialog open): has_modal, pane modal, its popups never clipped",
              chrome.has_modal(owner) and p.modal() and chrome.popup_kind(bubble, owner) == "dialog", chrome.popup_kind(bubble, owner))
        u32.EnableWindow(owner, True)
        # a re-tile while a dialog is open is deferred, then run once it closes
        calls = []

        class MV2:
            pass
        m2 = MV2()
        m2.panes = [p]
        p.dialogs = [12345]
        m2.any_modal = M.MultiView.any_modal.__get__(m2)
        m2._pending_build = None
        orig = M.MultiView.build
        try:
            M.MultiView.build(m2, ["a", "b"])
            check("U12 re-tile (Tile All / layout / auto-add) while a dialog is open: deferred, panes untouched",
                  m2._pending_build == (["a", "b"], {}), m2._pending_build)
        finally:
            M.MultiView.build = orig
        p.dialogs = []
        src = open(M.__file__, encoding="utf-8").read()
        check("U13 grid poll runs the deferred re-tile after the dialog closes; drop_closed / auto_add wait too",
              "_pending_build" in src and "not self.any_modal()" in src and "if not gone or self.any_modal()" in src)
        csrc = open(chrome.__file__, encoding="utf-8").read()
        fe = csrc[csrc.index("def focus_embedded"):csrc.index("def has_focus")]
        check("U14 focus_embedded gives the keys to the open dialog, never activates the blocked browser over it",
              "modal_dialog_of(hwnd)" in fe and "SetForegroundWindow(dlg)" in fe and chrome.modal_dialog_of(owner) == 0)
    finally:
        for w in (otherdlg, other, bubble, owner):
            try:
                win32gui.DestroyWindow(w)
            except Exception:
                pass
        chrome.unclip_popups()


# =====================================================================================================================
def e2e():
    OUT = os.environ.get("HBM_DLG_DIR") or r"D:\hbm45_test\e2e_dlg"
    assert any(f"hbm4{k}_test" in OUT.lower() for k in range(5, 10)), "isolated test dir only"
    LABEL = os.environ.get("HBM_DLG_LABEL", "fixed")
    SHOTS = os.environ.get("HBM_DLG_SHOTS") or os.path.join(os.path.dirname(OUT), "shots")
    PORT = int(os.environ.get("HBM_DLG_PORT", "48245"))
    assert PORT != 47823
    WWW_PORT = PORT + 2
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    os.makedirs(SHOTS, exist_ok=True)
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
    DL = os.path.join(OUT, "downloads")
    os.makedirs(DL)
    # local test pages (no internet, no Hark): a page, a file download, an upload form
    WWW = os.path.join(OUT, "www")
    os.makedirs(WWW)
    open(os.path.join(WWW, "page.html"), "w").write("<!doctype html><title>dialog test page</title><body style='font:20px sans-serif;"
                                                    "background:#eef'><h1>Dialog test</h1><p>Save As / Open dialogs</p>")
    open(os.path.join(WWW, "upload.html"), "w").write("<!doctype html><title>upload test</title><body><input type=file id=f autofocus>"
                                                      "<script>document.getElementById('f').focus()</script>")
    open(os.path.join(WWW, "file.bin"), "wb").write(os.urandom(2048))
    import http.server
    import socketserver

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=WWW, **k)

        def end_headers(self):
            if self.path.endswith(".bin"):
                self.send_header("Content-Disposition", "attachment; filename=dialog_test.bin")
            super().end_headers()

        def log_message(self, *a):
            pass
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", WWW_PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    BASE = f"http://127.0.0.1:{WWW_PORT}/"

    IDS = ["dlg001", "dlg002", "dlg003"]
    for i in IDS:
        d = os.path.join(PROF, i, "Default")
        os.makedirs(d)
        json.dump({"download": {"prompt_for_download": True, "default_directory": DL, "directory_upgrade": True},
                   "savefile": {"default_directory": DL}, "browser": {"has_seen_welcome_page": True}},
                  open(os.path.join(d, "Preferences"), "w"))
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False,
              low_usage_sound=False, auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False,
              keep_docked=True,
              managed_profiles=[{"id": t, "name": f"DLG{k + 1}", "exe": CENT, "data_dir": os.path.join(PROF, t),
                                 "created": 1000 + k, "tagged": True} for k, t in enumerate(IDS)])
    for k in ("vpn_auto_fallback", "vpn_check", "auto_refresh"):
        if k in st and isinstance(st[k], bool):
            st[k] = False
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
    from PySide6.QtWidgets import QApplication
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
            time.sleep(0.02)
    pump(2)
    profs = [ctl.profile("hbm:" + i) or next(p for p in ctl.profiles if i in p.directory) for i in IDS]
    for k, p in enumerate(profs):
        ctl.open_in(p, BASE + ("page.html" if k == 0 else "upload.html"))     # panes 2 + 3: a file input (Open dialog)
        pump(1.5)
    pump(10)
    ctl.refresh_windows()
    win.open_multiview()
    pump(3)
    mv = win.mv
    mv.layout_box.setCurrentText("3 Columns (Portrait)")
    pump(2)
    t_end = time.time() + 45
    while time.time() < t_end and not (len(mv.panes) == 3 and all(p.hwnd for p in mv.panes)):
        pump(1)
    check("E1 Live Multi-View: 3 real Cent test profiles docked as panes (3 columns)",
          len(mv.panes) == 3 and all(p.hwnd for p in mv.panes), [(p.dir, p.hwnd) for p in mv.panes])
    if not (mv.panes and mv.panes[0].hwnd):
        return
    pane = mv.panes[0]
    pane_dir = pane.dir
    bh = pane.hwnd
    mvh = int(mv.winId())

    def grab(name):
        try:
            from PIL import ImageGrab
            f = os.path.join(SHOTS, f"{name}_{LABEL}.png")
            ImageGrab.grab(all_screens=True).save(f)
            return f
        except Exception as e:
            return f"grab failed: {e}"

    import win32process

    def dialogs_of(h):
        """Visible #32770 windows owned by the browser window (Chrome shows them from another process) or of its process."""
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

    def wait_dialog(h, secs):
        t = time.time() + secs
        while time.time() < t:
            pump(0.3)
            d = dialogs_of(h)
            if d:
                return d[0]
        return 0

    def give_keys(h, tries=5, click=True):
        """The keys to this pane's browser: the Manager's own focus path, then a real click in the pane's page."""
        ke = ctypes.windll.user32.keybd_event
        for k in range(tries):
            ke(0x12, 0, 0, 0)
            ke(0x12, 0, 2, 0)                  # a bare Alt tap lifts the foreground lock for SetForegroundWindow
            try:
                u32.SetForegroundWindow(mvh)
            except Exception:
                pass
            pump(0.3)
            chrome.focus_embedded(h)
            pump(0.5)
            if chrome.foreground() == h:
                return True
            if not click:
                continue
            try:
                l, t, r, b = win32gui.GetWindowRect(h)
                x, y = (l + r) // 2, t + int((b - t) * 0.6)
                u32.SetCursorPos(x, y)
                u32.mouse_event(2, 0, 0, 0, 0)
                u32.mouse_event(4, 0, 0, 0, 0)
            except Exception:
                pass
            pump(0.8)
            if chrome.foreground() == h:
                return True
        return False

    grab("before_dialog")
    # --- trigger a real Save As: Ctrl+S in the pane's browser (the user's path); fallback: a download (prompt on)
    how = ""
    ok_focus = give_keys(bh)
    if ok_focus:
        chrome.press_ctrl("S")
        how = "Ctrl+S"
    dlg = wait_dialog(bh, 15) if how else 0
    if not dlg and give_keys(bh):
        chrome.press_ctrl("S")
        how += " (retry Ctrl+S)"
        dlg = wait_dialog(bh, 15)
    check("E2 a real Save As dialog (#32770) of the pane's browser is open", bool(dlg),
          {"how": how, "focus": ok_focus, "fg": chrome.foreground(), "bh": bh})
    if not dlg:
        fg = chrome.foreground()
        print("  diag fg:", fg, state(fg) if fg else None, "pid", win32process.GetWindowThreadProcessId(fg)[1] if fg else None, flush=True)
        bpid = win32process.GetWindowThreadProcessId(bh)[1]
        print("  diag browser pid", bpid, "downloads:", os.listdir(DL), flush=True)

        def cb(w, _):
            try:
                if win32gui.IsWindowVisible(w):
                    pid = win32process.GetWindowThreadProcessId(w)[1]
                    if pid == bpid or "save" in win32gui.GetWindowText(w).lower():
                        print("   win", w, pid, state(w), flush=True)
            except Exception:
                pass
            return True
        win32gui.EnumWindows(cb, None)
        grab("diag_no_dialog")
        return
    s0 = state(dlg)
    own = s0.get("owner")
    print(f"  dialog {dlg} via {how}: {s0}; browser={bh} mv={mvh} host={int(pane.host.winId())} "
          f"owner_is={'browser' if own == bh else 'multiview' if own == mvh else own}", flush=True)
    for _ in range(5):                        # a few 700 ms grid upkeep ticks
        pump(0.5)
        print(f"  tick: {state(dlg)}", flush=True)
    s0 = state(dlg)                           # after the grid saw it once (it is centred over its pane once)
    try:
        import win32api
        vr = pane.visible_rect()
        mi = win32api.GetMonitorInfo(win32api.MonitorFromRect(vr, 2))["Work"]
        l, t, r, b = s0["rect"]
        ex = min(max((vr[0] + vr[2]) // 2 - (r - l) // 2, mi[0]), max(mi[0], mi[2] - (r - l)))
        ey = min(max((vr[1] + vr[3]) // 2 - (b - t) // 2, mi[1]), max(mi[1], mi[3] - (b - t)))
        check("E7b dialog centred over its pane (inside the monitor work area)", abs(l - ex) <= 2 and abs(t - ey) <= 2,
              {"rect": s0["rect"], "want": (ex, ey), "pane": vr, "work": mi})
    except Exception as e:
        check("E7b dialog centred over its pane (inside the monitor work area)", False, repr(e))
    shot_open = grab("dialog_open")
    hist = []
    for k in range(4):                        # tiling cycles: upkeep, scroll re-place, Tile All, layout switch
        mv.poll()
        mv.on_scrolled()
        pump(0.8)
        if k == 1:
            mv.tile_all()
        if k == 2:
            mv.layout_box.setCurrentText("2x3 Grid (6 Panels)")
        if k == 3:
            mv.layout_box.setCurrentText("3 Columns (Portrait)")
        pump(1.0)
        hist.append(state(dlg))
    s1 = state(dlg)
    print(f"  after cycles: {s1}", flush=True)
    check("E3 dialog visible after the tiling cycles", all(h.get("visible") for h in hist), hist)
    check("E4 dialog never clipped (no window region) - the ghosted/cut-off bug", all(h.get("region") == 0 for h in hist),
          [h.get("region") for h in hist])
    check("E5 dialog opaque (not layered / alpha 255)", all(h.get("alpha") == 255 for h in hist), [h.get("alpha") for h in hist])
    check("E6 dialog is a top-level window, not a child of the Qt window, its owner unchanged",
          all(h.get("toplevel") and h.get("owner") == own for h in hist), hist)
    check("E7 dialog not moved / resized by the grid", all(h.get("rect") == s0.get("rect") for h in hist), [h.get("rect") for h in hist])
    # z-order: the dialog is above the Multi-View window
    order = []
    win32gui.EnumWindows(lambda w, _: order.append(w) or True, None)
    above = dlg in order and mvh in order and order.index(dlg) < order.index(mvh)
    check("E8 dialog is above the Live Multi-View window (on top)", above,
          {"dlg_i": order.index(dlg) if dlg in order else None, "mv_i": order.index(mvh) if mvh in order else None})
    l, t, r, b = s1["rect"]
    sw, sh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
    vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
    check("E9 dialog fully on screen", l >= vx - 8 and t >= vy - 8 and r <= vx + sw + 8 and b <= vy + sh + 8, (s1["rect"], (vx, vy, sw, sh)))
    pane_ok_during = bool(chrome.is_window(bh)) and pane.hwnd == bh
    check("E10 the pane keeps its browser while the dialog is open (no re-dock under the dialog)", pane_ok_during, (pane.hwnd, bh))
    # --- close it: WM_CLOSE (= the X / Esc), then IDCANCEL if needed
    win32gui.PostMessage(dlg, win32con.WM_CLOSE, 0, 0)
    closed_by = "WM_CLOSE"
    t = time.time() + 6
    while time.time() < t and win32gui.IsWindow(dlg) and win32gui.IsWindowVisible(dlg):
        pump(0.3)
    if win32gui.IsWindow(dlg) and win32gui.IsWindowVisible(dlg):
        win32gui.PostMessage(dlg, win32con.WM_COMMAND, 2, 0)            # IDCANCEL = the Cancel button
        closed_by = "Cancel (IDCANCEL)"
        t = time.time() + 6
        while time.time() < t and win32gui.IsWindow(dlg) and win32gui.IsWindowVisible(dlg):
            pump(0.3)
    gone = not (win32gui.IsWindow(dlg) and win32gui.IsWindowVisible(dlg))
    check(f"E11 dialog closes normally ({closed_by})", gone and closed_by == "WM_CLOSE", closed_by)
    pump(3)
    shot_after = grab("dialog_closed")
    d0 = pane_dir
    pane = next((x for x in mv.panes if x.dir == d0), None)       # the deferred re-tile made new pane objects
    if pane is None:
        check("E12 pane of the profile still in the grid after the dialog closed", False, [x.dir for x in mv.panes])
        return
    hh = int(pane.host.winId())
    ok_after = pane.hwnd == bh and chrome.is_window(bh) and bool(u32.IsWindowEnabled(bh)) and not dialogs_of(bh)
    try:
        br = win32gui.GetWindowRect(bh)
        hl, ht = win32gui.ClientToScreen(hh, (0, 0))
        placed = abs(br[0] - hl) <= 1 and abs(br[1] - ht) <= 1
    except Exception as e:
        placed, br = False, repr(e)
    check("E12 pane normal afterwards: same browser docked, enabled, in place over its pane, no dialog left",
          ok_after and placed and not getattr(pane, "dialogs", []), {"hwnd": pane.hwnd, "bh": bh, "br": br, "placed": placed})
    check("E13 grid still has 3 panes with their browsers after the deferred re-tile", len(mv.panes) == 3 and all(p.hwnd for p in mv.panes),
          [(p.dir, p.hwnd) for p in mv.panes])
    # --- second dialog type: the Open (upload) dialog of a file input, in the second pane
    p2 = mv.panes[1]
    h2 = p2.hwnd
    d2 = 0
    ctl.open_in(ctl.profile(p2.dir), BASE + "upload.html")     # a fresh tab: its file input has the focus (autofocus)
    pump(4)
    gk = give_keys(h2, click=False) or give_keys(h2)
    print(f"  upload pane: keys={gk} fg={chrome.foreground()} h2={h2} title={chrome.window_title(h2)!r}", flush=True)
    if gk:
        ke = ctypes.windll.user32.keybd_event
        for keys in ([0x20], [0x09, 0x20], [0x09, 0x20]):    # Space on the autofocused input, else Tab to it first
            for vk in keys:
                ke(vk, 0, 0, 0)
                ke(vk, 0, 2, 0)
                pump(0.25)
            d2 = wait_dialog(h2, 5)
            if d2:
                break
    if d2:
        pump(2.5)
        mv.poll()
        pump(1)
        s2 = state(d2)
        grab("upload_dialog_open")
        check("E14 Open (upload) dialog: visible, no region, opaque, top-level",
              s2["visible"] and s2["region"] == 0 and s2["alpha"] == 255 and s2["toplevel"], s2)
        win32gui.PostMessage(d2, win32con.WM_CLOSE, 0, 0)
        t = time.time() + 6
        while time.time() < t and win32gui.IsWindow(d2) and win32gui.IsWindowVisible(d2):
            pump(0.3)
        check("E15 Open dialog closes with WM_CLOSE", not (win32gui.IsWindow(d2) and win32gui.IsWindowVisible(d2)))
    else:
        print(f"NOT RUN E14/E15 upload dialog (keys to the pane: {gk}; no Open dialog appeared)", flush=True)
    print(f"  shots: {shot_open} | {shot_after}", flush=True)
    # --- clean exit: close the grid, quit the test browsers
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
    e2e()
else:
    unit()
done()
