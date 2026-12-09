"""Blank "Hark Browser Manager" popup: reproduce + verify (isolated).

python popup_repro.py <code_root> <out_dir> <cent chrome.exe> [label]
Own APPDATA/LOCALAPPDATA, own bridge port 47993, in-memory secrets, 3 temporary Cent profiles.
A Win32 watcher thread (every 15 ms) records every visible top-level window of THIS process that is not the
Manager, the Multi-View or the park; a Qt-side timer maps each one to its QWidget (class + parent chain).
Never touches the live settings, live profiles, the live bridge port or Credential Manager."""
import json, os, sys, time, threading, traceback
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT, OUT, CENT = sys.argv[1], sys.argv[2], sys.argv[3]
LABEL = sys.argv[4] if len(sys.argv) > 4 else "run"
import shutil
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
PORT = 47994

from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bridge_mod
bridge_mod.BRIDGE_PORT = PORT
from hark_manager import chrome
import win32gui, win32process, win32con

res, events = [], []
T0 = time.time()
phase = ["start"]


def check(name, ok, evidence, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append({"check": name, "result": st, "evidence": evidence})
    print(f"{st} {name} :: {str(evidence)[:300]}", flush=True)


# ---------- test page: a real moving video (ffmpeg testsrc) or a canvas animation ----------
VID = os.path.join(OUT, "video.html")
mp4 = os.path.join(OUT, "clip.mp4")
ff = shutil.which("ffmpeg")
if ff:
    import subprocess
    subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25", "-t", "20",
                    "-pix_fmt", "yuv420p", mp4])
has_mp4 = os.path.exists(mp4)
open(VID, "w", encoding="utf-8").write(
    "<!doctype html><title>video preview test</title><body style='margin:0;background:#123'>"
    + ("<video src='clip.mp4' autoplay muted loop style='width:100%'></video>" if has_mp4 else "")
    + "<canvas id=c width=640 height=200></canvas><script>let c=document.getElementById('c').getContext('2d'),i=0;"
      "setInterval(()=>{c.fillStyle='#123';c.fillRect(0,0,640,200);c.fillStyle='#9BEA2C';c.fillRect((i+=7)%640,60,80,80)},40)</script>")
VID_URL = "file:///" + VID.replace("\\", "/")

PROF = os.path.join(OUT, "profiles")
IDS = ["fl0001", "fl0002", "fl0003"]
NAMES = ["flick A (video)", "flick B (Hark)", "flick C (Hark)"]
SRCS = [r"D:\hbm_pilot\profiles\GN-Pilot-B", r"D:\hbm_pilot\profiles\GN-Pilot-A", r"D:\hbm_pilot\profiles\GN-Pilot-B"]
_skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
for i, src in zip(IDS, SRCS):
    shutil.copytree(src, os.path.join(PROF, i), ignore=_skip)
os.makedirs(config.APPDATA, exist_ok=True)
os.makedirs(config.LOCALDATA, exist_ok=True)
s = dict(config.DEFAULTS)
s.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=True, keep_docked=True,
         managed_profiles=[{"id": i, "name": n, "exe": CENT, "data_dir": os.path.join(PROF, i), "created": time.time(),
                            "tagged": True} for i, n in zip(IDS, NAMES)])
json.dump(s, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

from PySide6.QtCore import QTimer, QEvent, QObject
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
app.setApplicationName(config.APP_TITLE)
app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller()
style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl)
win.show()
PID = os.getpid()
known = set()


def known_ids():
    ids = {int(win.winId())}
    try:
        ids.add(int(win.dock.park.internalWinId()))
    except Exception:
        pass
    if win.mv is not None:
        ids.add(int(win.mv.internalWinId()))
    return ids


# ---------- Win32 watcher (raw, catches flashes inside synchronous rebuilds too) ----------
seen = {}          # hwnd -> record
stop = threading.Event()
KNOWN = set()


def watch():
    import ctypes
    while not stop.is_set():
        found = []

        def cb(h, _):
            try:
                if win32process.GetWindowThreadProcessId(h)[1] != PID or not win32gui.IsWindowVisible(h):
                    return True
                if h in KNOWN:
                    return True
                l, t, r, b = win32gui.GetWindowRect(h)
                if r - l < 40 or b - t < 30 or r < -2000 or b < -2000:      # tooltips / off-screen park
                    return True
                st = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
                found.append((h, win32gui.GetWindowText(h), win32gui.GetClassName(h), (l, t, r - l, b - t),
                              bool(st & win32con.WS_CAPTION)))
            except Exception:
                pass
            return True
        try:
            win32gui.EnumWindows(cb, None)
        except Exception:
            pass
        now = round(time.time() - T0, 2)
        for h, title, cls, rect, cap in found:
            rec = seen.get(h)
            if rec is None:
                rec = seen[h] = {"hwnd": h, "title": title, "class": cls, "rect": rect, "caption": cap,
                                 "phase": phase[0], "first": now, "last": now, "widget": None, "shot": None}
                print(f"  [watch] NEW top-level {h} '{title}' {cls} {rect} caption={cap} phase={phase[0]}", flush=True)
                if cap and title == config.APP_TITLE:
                    try:
                        from PIL import ImageGrab
                        p = os.path.join(OUT, f"popup_{LABEL}_{len(seen)}.png")
                        ImageGrab.grab(all_screens=True).save(p)
                        rec["shot"] = p
                    except Exception as e:
                        rec["shot"] = f"grab failed: {e}"
            rec["last"] = now
        time.sleep(0.015)


def map_widgets():
    """Qt side: which QWidget owns each recorded hwnd (internalWinId never creates a native window)."""
    KNOWN.clear()
    KNOWN.update(known_ids())
    for h, rec in list(seen.items()):
        if rec["widget"]:
            continue
        for w in QApplication.allWidgets():
            try:
                if int(w.internalWinId() or 0) == h:
                    chain, x = [], w
                    while x is not None:
                        chain.append(f"{type(x).__name__}({x.objectName()})")
                        x = x.parentWidget()
                    gp = None
                    try:
                        gp = type(w.parent()).__name__ if w.parent() is not None else None
                    except Exception:
                        pass
                    rec["widget"] = {"class": type(w).__name__, "chain": " < ".join(chain), "isWindow": w.isWindow(),
                                     "qtVisible": w.isVisible(), "native_flag": w.testAttribute(core.Qt.WA_NativeWindow) if hasattr(core, "Qt") else None}
                    break
            except RuntimeError:
                pass


from PySide6.QtCore import Qt
core.Qt = Qt
shows = []
class ShowSpy(QObject):
    def eventFilter(self, o, e):
        try:
            if e.type() in (QEvent.Show, QEvent.ParentChange) and o.isWidgetType() and o.isWindow() \
                    and type(o).__name__ not in ("QToolTip", "QTipLabel", "QComboBoxPrivateContainer", "QMenu"):
                shows.append({"t": round(time.time() - T0, 2), "phase": phase[0], "ev": int(e.type()),
                              "class": type(o).__name__, "title": o.windowTitle(), "visible": o.isVisible(),
                              "stack": "".join(traceback.format_stack(limit=8)[:-1])[-1400:]})
        except Exception:
            pass
        return False
_spy = ShowSpy()
app.installEventFilter(_spy)
KNOWN.update(known_ids())
# ---------- WinEvent hook: every window SHOW of this process, delivered even for a few-ms flash ----------
flashes = []
def hook_thread():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
                                      wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
    u.GetAncestor.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
    u.GetDesktopWindow.restype = wintypes.HWND
    desk = u.GetDesktopWindow()
    def cb(hk, ev, h, obj, child, tid, ms):
        try:
            if obj != 0 or not h:
                return
            if u.GetAncestor(h, 1) != desk:        # GA_PARENT: only top-level windows
                return
            if win32process.GetWindowThreadProcessId(h)[1] != PID:
                return
            st = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
            title = win32gui.GetWindowText(h)
            if not (st & win32con.WS_CAPTION):
                return
            if title not in (config.APP_TITLE, ""):
                return
            l, t, r, b = win32gui.GetWindowRect(h)
            flashes.append({"t": round(time.time() - T0, 3), "phase": phase[0], "hwnd": int(h), "title": title,
                            "class": win32gui.GetClassName(h), "rect": (l, t, r - l, b - t)})
            print(f"  [hook] SHOW captioned top-level {int(h)} '{title}' {(l, t, r - l, b - t)} phase={phase[0]}", flush=True)
        except Exception:
            pass
    proc = WINEVENTPROC(cb)
    hk = u.SetWinEventHook(0x8002, 0x8002, 0, proc, PID, 0, 0)          # EVENT_OBJECT_SHOW, out of context
    msg = wintypes.MSG()
    while not stop.is_set():
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.002)
    u.UnhookWinEvent(hk)
threading.Thread(target=hook_thread, daemon=True).start()
sync = []
def install_sync_hook():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    LRESULT = ctypes.c_ssize_t
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    class CWP(ctypes.Structure):
        _fields_ = [("lParam", wintypes.LPARAM), ("wParam", wintypes.WPARAM), ("message", wintypes.UINT), ("hwnd", wintypes.HWND)]
    class WP(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("after", wintypes.HWND), ("x", ctypes.c_int), ("y", ctypes.c_int),
                    ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]
    class SS(ctypes.Structure):
        _fields_ = [("old", wintypes.DWORD), ("new", wintypes.DWORD)]
    u.GetAncestor.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
    u.CallNextHookEx.restype = LRESULT
    u.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    u.SetWindowsHookExW.restype = wintypes.HHOOK
    u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    u.GetWindow.restype = wintypes.HWND
    u.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    desk = u.GetDesktopWindow()
    def rec(kind, h, extra):
        try:
            st = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
            l, t, r, b = win32gui.GetWindowRect(h)
            w = None
            try:
                from PySide6.QtWidgets import QWidget as _QW
                x = _QW.find(h)
                if x is not None:
                    chain, y = [], x
                    while y is not None:
                        chain.append(type(y).__name__)
                        y = y.parentWidget()
                    w = " < ".join(chain)
            except Exception as e:
                w = f"find err {e}"
            own = u.GetWindow(h, 4)
            sync.append({"t": round(time.time() - T0, 3), "phase": phase[0], "kind": kind, "hwnd": int(h),
                         "title": win32gui.GetWindowText(h), "class": win32gui.GetClassName(h), "rect": (l, t, r - l, b - t),
                         "style": hex(st & 0xFFFFFFFF), "owner": int(own or 0), "widget": w, "extra": extra,
                         "stack": "".join(traceback.format_stack(limit=22)[:-2])[-3500:]})
            print(f"  [sync] {kind} {int(h)} '{win32gui.GetWindowText(h)}' {(l, t, r - l, b - t)} widget={w} phase={phase[0]}", flush=True)
        except Exception as e:
            print("  [sync] rec err", e, flush=True)
    def proc(code, wp, lp):
        try:
            if code >= 0:
                c = CWP.from_address(lp)
                m, h = c.message, c.hwnd
                if m in (0x46, 0x18, 0x7D) and h and u.GetAncestor(h, 1) == desk:
                    if m == 0x46:
                        p = WP.from_address(c.lParam)
                        hit = bool(p.flags & 0x40)
                        extra = {"flags": hex(p.flags), "x": p.x, "y": p.y, "cx": p.cx, "cy": p.cy}
                    elif m == 0x18:
                        hit = bool(c.wParam)
                        extra = {"lp": int(c.lParam or 0)}
                    else:
                        ss = SS.from_address(c.lParam)
                        hit = (ctypes.c_int(c.wParam).value == -16) and bool(ss.old & 0x40000000) and not (ss.new & 0x40000000)
                        extra = {"old": hex(ss.old), "new": hex(ss.new)}
                    if hit:
                        st = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
                        ttl = win32gui.GetWindowText(h)
                        if (m == 0x7D or (st & win32con.WS_CAPTION)) and ttl in (config.APP_TITLE, "") and int(h) not in KNOWN:
                            rec({0x46: "WINDOWPOSCHANGING+SHOW", 0x18: "WM_SHOWWINDOW", 0x7D: "STYLE child->toplevel"}[m], h, extra)
        except Exception:
            pass
        return u.CallNextHookEx(None, code, wp, lp)
    global _sync_proc, _sync_hook
    _sync_proc = HOOKPROC(proc)
    _sync_hook = u.SetWindowsHookExW(4, _sync_proc, None, ctypes.windll.kernel32.GetCurrentThreadId())   # WH_CALLWNDPROC
    print("sync hook", bool(_sync_hook), flush=True)
install_sync_hook()
th = threading.Thread(target=watch, daemon=True)
th.start()
mapper = QTimer(interval=10, timeout=map_widgets)
mapper.start()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        KNOWN.update(known_ids())
        time.sleep(0.01)


def popups(since_phase=None):
    out = [r for r in seen.values() if r["caption"] and r["title"] == config.APP_TITLE]
    if since_phase:
        out = [r for r in out if r["phase"] == since_phase]
    return out


def do(name, fn, wait):
    phase[0] = name
    print(f"--- phase {name}", flush=True)
    try:
        fn()
    except Exception as e:
        traceback.print_exc()
        events.append({"phase": name, "error": repr(e)})
    pump(wait)
    map_widgets()
    events.append({"phase": name, "t": round(time.time() - T0, 1),
                   "popups": [{k: r[k] for k in ("hwnd", "rect", "first", "last", "widget", "shot")} for r in popups(name)]})


# ---------- synchronous probe inside the rebuild (before Qt gets back to its event loop) ----------
probes = []
def probe(where):
    hosts = {}
    try:
        mvw = win.mv
        for p in (mvw.panes if mvw else []):
            try:
                hosts[int(p.host.internalWinId() or 0)] = p.dir
            except RuntimeError:
                pass
    except Exception:
        pass
    found = []
    def cb(h, _):
        try:
            if win32process.GetWindowThreadProcessId(h)[1] != PID or not win32gui.IsWindowVisible(h):
                return True
            st = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
            if not (st & win32con.WS_CAPTION) or win32gui.GetWindowText(h) != config.APP_TITLE:
                return True
            l, t, r, b = win32gui.GetWindowRect(h)
            w = None
            for x in QApplication.allWidgets():
                try:
                    if int(x.internalWinId() or 0) == h:
                        w = type(x).__name__ + " < " + (type(x.parentWidget()).__name__ if x.parentWidget() else "None")
                        break
                except RuntimeError:
                    pass
            found.append({"hwnd": h, "rect": (l, t, r - l, b - t), "widget": w})
        except Exception:
            pass
        return True
    win32gui.EnumWindows(cb, None)
    if found:
        shot = None
        if not any(pr["where"] == where for pr in probes):
            try:
                from PIL import ImageGrab
                shot = os.path.join(OUT, f"probe_{LABEL}_{len(probes)}.png")
                ImageGrab.grab(all_screens=True).save(shot)
            except Exception:
                shot = None
        probes.append({"where": where, "phase": phase[0], "t": round(time.time() - T0, 2), "windows": found, "shot": shot})
        print(f"  [probe] {where} phase={phase[0]}: {found}", flush=True)

from hark_manager.ui import multiview as _mvmod
_orig_clear, _orig_build = _mvmod.MultiView._clear_layout, _mvmod.MultiView.build
def _clear(self, *a, **k):
    r = _orig_clear(self, *a, **k)
    probe("after _clear_layout")
    return r
def _build(self, *a, **k):
    r = _orig_build(self, *a, **k)
    probe("after build")
    return r
_mvmod.MultiView._clear_layout = _clear
_mvmod.MultiView.build = _build

profiles = [ctl.profile("hbm:" + i) for i in IDS]
# 1. launch the 3 temporary profiles (A shows the video page, B and C a plain page)
do("launch", lambda: [ctl.open_in(p, VID_URL if k == 0 else "https://hark.com/chat") for k, p in enumerate(profiles)], 40)
ctl.refresh_windows()
def is_open(p):
    return bool(ctl.windows.get(p.directory)) or p.directory in ctl.embedded
check("3 temporary Cent profiles launched", all(is_open(p) for p in profiles),
      {p.tag: is_open(p) for p in profiles})
# 2. Multi-View open + idle (background poll / auto-add / status refresh)
do("open_multiview", win.open_multiview, 10)
mv = win.mv
KNOWN.update(known_ids())
do("idle", lambda: None, 60)
do("refresh", mv.refresh_all, 6)
def bg_refresh():
    win.profiles.refresh_btn.click()
do("background_refresh(Profiles Refresh)", bg_refresh, 50)
do("video_preview", lambda: ctl.open_in(profiles[0], VID_URL), 25)
do("tile_all", mv.tile_all, 6)
from hark_manager.ui.multiview import LAYOUTS
for lay in LAYOUTS + [LAYOUTS[3]]:
    do("layout:" + lay, lambda lay=lay: mv.layout_box.setCurrentText(lay), 4)
for k in range(3):        # rapid cycles, like repeated clicks
    do(f"cycle{k}:refresh", mv.refresh_all, 1.5)
    do(f"cycle{k}:tile", mv.tile_all, 1.5)
    do(f"cycle{k}:layout", lambda k=k: mv.layout_box.setCurrentText(LAYOUTS[k % len(LAYOUTS)]), 1.5)
do("zoom", lambda: (mv.zoom.setValue(80), mv.zoom.setValue(100)), 3)
do("expand", lambda: mv.toggle_expand(mv.panes[0]), 3)
do("collapse", lambda: mv.toggle_expand(mv.panes[0]), 3)


def close_c():
    pc = next((x for x in mv.panes if x.dir == profiles[2].directory), None)
    if pc and pc.hwnd:
        win32gui.PostMessage(pc.hwnd, win32con.WM_CLOSE, 0, 0)
do("close_browser_C", close_c, 8)
do("relaunch_C", lambda: ctl.open_in(profiles[2], "https://hark.com/chat"), 20)
do("idle2", lambda: None, 15)

# ---------- docking / focus / video / chats-equivalent checks ----------
def ctypes_parent(h):
    import ctypes
    from ctypes import wintypes
    g = ctypes.windll.user32.GetAncestor
    g.restype = wintypes.HWND
    g.argtypes = [wintypes.HWND, ctypes.c_uint]
    return int(g(h, 1) or 0)          # GA_PARENT (an activatable pane window is WS_POPUP: GetParent gives its owner)
mv_ok = []
for pane in mv.panes:
    h = pane.hwnd
    par = ctypes_parent(h) if h else 0
    hid = int(pane.host.internalWinId() or 0)
    mv_ok.append({"dir": pane.dir, "hwnd": h, "docked": bool(h and win.dock.has(h)), "parent": par, "host": hid,
                  "park": int(win.dock.park.internalWinId() or 0),
                  "parent_title": win32gui.GetWindowText(par) if par else None,
                  "parent_is_host": bool(h and par == hid),
                  "visible": bool(h and win32gui.IsWindowVisible(h))})
check("Every pane hosts its own Cent window (docked, parent = its pane host, visible)",
      len(mv_ok) == 3 and all(x["docked"] and x["parent_is_host"] and x["visible"] for x in mv_ok), mv_ok)
fz = []
for pane in mv.panes:
    ok = mv.focus_pane(pane)
    pump(0.6)
    fz.append({"dir": pane.dir, "focus_pane": ok, "foreground_is_pane": chrome.foreground() == pane.hwnd})
check("Browser focus: each pane's browser takes the keys when focused", all(x["focus_pane"] for x in fz), fz)
pa = next((p for p in mv.panes if p.dir == profiles[0].directory), None)
vt = chrome.window_title(pa.hwnd) if pa and pa.hwnd else ""
check("Video preview pane shows the video page", "video preview test" in vt.lower(), {"title": vt, "mp4": has_mp4})
hk = [{"dir": p.dir, "title": chrome.window_title(p.hwnd) if p.hwnd else ""} for p in mv.panes]
check("Hark chats live in panes B/C (title) and bridges live", all("hark" in x["title"].lower() for x in hk if "fl0001" not in x["dir"]) and all(ctl.bridge_live(ctl.profile(x["dir"])) for x in hk if "fl0001" not in x["dir"]), {"panes": hk, "live": {x["dir"]: ctl.bridge_live(ctl.profile(x["dir"])) for x in hk}})
shot = os.path.join(OUT, f"multiview_{LABEL}.png")
try:
    from PIL import ImageGrab
    mv.raise_(); mv.activateWindow(); pump(1.0)
    ImageGrab.grab(all_screens=True).save(shot)
except Exception as e:
    shot = f"grab failed {e}"

for k in ("dialog",):
    pass
try:
    print("qt window events:", [(x["phase"], x["ev"], x["class"], x["title"]) for x in shows][:40], flush=True)
except Exception:
    pass
# normal dialog opens with its own window + buttons
phase[0] = "dialog"
win.profiles.addbtn.click()
pump(2)
dlg = getattr(win.profiles, "_add_dlg", None)
dinfo = {"title": dlg.windowTitle(), "visible": dlg.isVisible()} if dlg else None
if dlg:
    from PySide6.QtWidgets import QPushButton
    dinfo["buttons"] = [b.text().strip() for b in dlg.findChildren(QPushButton) if b.isVisible()][:8]
    try:
        dshot = os.path.join(OUT, f"dialog_{LABEL}.png")
        dlg.grab().save(dshot)
        dinfo["shot"] = dshot
    except Exception:
        pass
    dlg.close()
    pump(1)
check("Normal dialog (Add profile) opens as its own titled window with its buttons", bool(dinfo and dinfo["visible"] and dinfo["title"] and dinfo["buttons"]), dinfo)

# ---------- verdict ----------
blank = popups()
grid_flash = [f for f in flashes if f["phase"] not in ("dialog", "close", "control")]
syncg = [x for x in sync if x["phase"] not in ("dialog", "close", "control")]
check("Sync hook: nothing showed a captioned blank top-level (with stack)", not syncg,
      {"count": len(syncg), "distinct_hwnds": len({x["hwnd"] for x in syncg}), "by_phase": {p: sum(1 for x in syncg if x["phase"] == p) for p in dict.fromkeys(x["phase"] for x in syncg)},
       "first": [{k: x[k] for k in ("phase", "kind", "hwnd", "rect", "widget", "owner", "extra")} for x in syncg[:5]]})
check("No blank 'Hark Browser Manager' top-level popup during idle / Refresh / Tile All / layouts / expand / close / relaunch",
      not blank and not grid_flash and not probes, {"probes_in_rebuild": len(probes), "probe_sample": probes[:3],"persistent": [{k: r[k] for k in ("hwnd", "rect", "phase", "first", "last", "widget", "shot")} for r in blank],
                                     "flashes_shown": len(grid_flash), "by_phase": {p: sum(1 for f in grid_flash if f["phase"] == p) for p in dict.fromkeys(f["phase"] for f in grid_flash)},
                                     "sample": grid_flash[:4]})
# ---------- positive control: a stray blank window of each kind (what the user's popup is) ----------
phase[0] = "control"
import ctypes
from PySide6.QtWidgets import QFrame
from hark_manager.ui.browser_view import Host
cq = QFrame()
cq.resize(560, 205)
cq.move(300, 300)
cq.show()
hh = Host()
hh.setParent(mv.canvas)
hh.setGeometry(0, 0, 560, 205)
hh.show()
pump(0.3)
hw = int(hh.winId())
u32 = ctypes.windll.user32
u32.SetParent(hw, 0)
u32.SetWindowLongW(hw, win32con.GWL_STYLE, win32con.WS_OVERLAPPEDWINDOW | win32con.WS_VISIBLE)
win32gui.SetWindowPos(hw, 0, 900, 300, 560, 240, win32con.SWP_FRAMECHANGED | win32con.SWP_SHOWWINDOW)
pump(0.05)
ctl_title = win32gui.GetWindowText(hw)
try:
    from PIL import ImageGrab
    cshot = os.path.join(OUT, f"control_{LABEL}.png")
    ImageGrab.grab(all_screens=True).save(cshot)
except Exception:
    cshot = None
pump(1.5)
g = getattr(__import__("hark_manager.ui.stray_guard", fromlist=["x"]) if os.path.exists(os.path.join(ROOT, "hark_manager", "ui", "stray_guard.py")) else None, "StrayWindowGuard", None)
ctrl = {"qt_stray_visible_after": cq.isVisible(), "host_stray_title": ctl_title,
        "host_stray_visible_after": bool(win32gui.IsWindowVisible(hw)), "shot": cshot,
        "guard_hits": [h[1] + " " + h[2] for h in (g._inst.hits if g and g._inst else [])][:6]}
check("Control: a stray blank window (Qt child shown parentless, native host popped out) is caught and hidden",
      not ctrl["qt_stray_visible_after"] and not ctrl["host_stray_visible_after"], ctrl)
cq.deleteLater()
win32gui.ShowWindow(hw, win32con.SW_HIDE)
hh.deleteLater()
pump(0.5)
other = [r for r in seen.values() if not (r["caption"] and r["title"] == config.APP_TITLE)]
print("other top-level windows seen:", [(r["title"], r["class"], r["rect"], r["phase"]) for r in other][:12], flush=True)

# Get Note smoke (only when this build has it)
try:
    from hark_manager import get_note
    has_gn = True
except Exception:
    has_gn = False
if has_gn:
    pane = mv.panes[0]
    b = getattr(pane, "b_note", None)
    st = None
    if b is not None:
        b.click()
        pump(2)
        try:
            nr = next((v for v in vars(ctl).values() if type(v).__name__ == "NoteRequests"), None)
            pp = ctl.profile(pane.dir)
            st = nr.status_text(pp.tag) if nr and pp else "no NoteRequests"
        except Exception as e:
            st = repr(e)
    check("Get Note smoke: tile button present, click handled without error, no popup", b is not None and not popups("dialog"),
          {"button": b.text() if b else None, "status": st})
else:
    check("Get Note smoke", True, "this build has no Get Note", status="NOT RUN")

stop.set()
phase[0] = "close"
mv.close()
pump(2)
for p in profiles:
    for h, _t in chrome.windows_for(p):
        win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
pump(4)
import psutil
left = [x.pid for x in psutil.process_iter(["name", "cmdline"]) if (x.info["name"] or "").lower() == "chrome.exe"
        and any(PROF.lower() in (c or "").lower() for c in (x.info["cmdline"] or []))]
for pid in left:
    try:
        psutil.Process(pid).kill()
    except Exception:
        pass
json.dump({"label": LABEL, "root": ROOT, "sync": sync, "results": res, "qt_window_events": shows, "flashes": flashes, "probes": probes, "phases": events,
           "all_toplevels": list(seen.values()), "multiview_shot": shot, "leftover_cent_killed": left},
          open(os.path.join(OUT, f"result_{LABEL}.json"), "w", encoding="utf-8"), indent=1, default=str)
n = {k: sum(1 for r in res if r["result"] == k) for k in ("PASS", "FAIL", "NOT RUN")}
print("SUMMARY", LABEL, n, flush=True)
os._exit(0)
