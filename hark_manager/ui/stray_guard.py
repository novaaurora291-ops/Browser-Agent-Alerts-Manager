"""Stray blank window guard.

The blank "Hark Browser Manager" window that showed up over the Live Multi-View (and over the hosted Hark chats /
video previews) is not a window the Manager ever opens on purpose: every real window has its own title (main
window "Hark Browser Manager  v…", "… Live Multi-View", "Add profile", "Shared Repo Team", message boxes). A Qt
widget that has no title of its own gets the application name as its caption, so the popup is one of our grid or
card widgets, or a native browser host, that ended up as a top-level window of its own.

Two ways that happens, both handled here:
  1. a Qt widget meant to live inside the grid / dashboard (a Pane, a splitter, a card, a label, a Host) is shown
     while it has no parent: caught on its Show event, logged with the Python stack that showed it, and hidden.
  2. a native host (Host: WA_NativeWindow, the HWND a Cent window is docked into) is turned into a captioned
     top-level HWND at the Win32 level (no Qt Show event): caught by a light scan, logged, and hidden.
Real windows (QMainWindow, QDialog, QMessageBox, the Multi-View, the off-screen park) are never touched."""
import os
import time
import traceback

from PySide6.QtCore import QObject, QEvent, QTimer, Qt
from PySide6.QtWidgets import QApplication, QWidget, QMainWindow, QDialog

from .. import frame_guard
from ..config import APP_TITLE, log

# classes that are only ever children (grid panes, splitters, cards, rows, labels, native browser hosts)
_CHILD_ONLY = {"Pane", "PaneHeader", "Host", "QSplitter", "QFrame", "QLabel", "QWidget", "ProfileCard", "ProfileRow",
               "ClosedRow", "AlertRow", "StatusLabel", "VpnBadge", "Preview", "IconLabel", "Dot", "QScrollArea"}


def _is_real_window(w):
    if isinstance(w, (QMainWindow, QDialog)):
        return True
    name = type(w).__name__
    if name in ("MultiView", "TeamDispatchWindow"):
        return True
    if w.windowTitle().strip():
        return True                       # a window with its own title is a window we opened on purpose
    t = w.windowType()
    if t in (Qt.Popup, Qt.ToolTip, Qt.SplashScreen, Qt.Tool, Qt.Drawer, Qt.Sheet):
        return True                       # menus, combo drop-downs, tooltips, the park (Tool)
    return False


class StrayWindowGuard(QObject):
    _inst = None

    @classmethod
    def install(cls):
        app = QApplication.instance()
        if cls._inst is None and app is not None:
            cls._inst = StrayWindowGuard(app)
            app.installEventFilter(cls._inst)
            cls._inst.t.start()
        return cls._inst

    def __init__(self, parent):
        super().__init__(parent)
        self.hits = []                    # (time, kind, description) of every stray window caught
        self.t = QTimer(self, interval=400, timeout=frame_guard.later(self.scan, "stray_guard"))
        self.pid = os.getpid()

    # ---------- 1. a parentless Qt child-widget being shown ----------
    def eventFilter(self, o, e):
        try:
            if e.type() == QEvent.Show and isinstance(o, QWidget) and o.isWindow() and self._stray(o):
                stack = "".join(traceback.format_stack(limit=10)[:-1])
                self._hit("qt-show", o, stack)
                QTimer.singleShot(0, lambda w=o: self._hide(w))
        except Exception:
            pass
        return False

    def _stray(self, w):
        if _is_real_window(w):
            return False
        return type(w).__name__ in _CHILD_ONLY or w.testAttribute(Qt.WA_NativeWindow)

    def _hide(self, w):
        try:
            if w.isWindow() and w.isVisible() and self._stray(w):
                w.hide()
        except RuntimeError:
            pass                           # already deleted

    def _hit(self, kind, w, extra=""):
        try:
            g = w.geometry()
            desc = (f"{type(w).__name__}('{w.objectName()}') {g.width()}x{g.height()}+{g.x()}+{g.y()} "
                    f"native={w.testAttribute(Qt.WA_NativeWindow)} children={len(w.children())}")
        except Exception:
            desc = repr(w)
        self.hits.append((time.time(), kind, desc))
        log(f"stray window guard: blank top-level {kind} {desc} hidden" + (f"\n{extra}" if extra else ""))

    # ---------- 2. a captioned top-level HWND of ours that is no real window ----------
    def scan(self):
        try:
            import win32gui
            import win32process
            import win32con
        except Exception:
            return
        real = {}
        hosts = {}
        for w in QApplication.topLevelWidgets():
            try:
                h = int(w.internalWinId() or 0)
                if h:
                    real[h] = w
            except RuntimeError:
                pass
        for w in QApplication.allWidgets():
            try:
                if not w.isWindow() and w.testAttribute(Qt.WA_NativeWindow):
                    h = int(w.internalWinId() or 0)
                    if h:
                        hosts[h] = w
            except RuntimeError:
                pass
        found = []

        def cb(h, _):
            try:
                if win32process.GetWindowThreadProcessId(h)[1] != self.pid or not win32gui.IsWindowVisible(h):
                    return True
                if not (win32gui.GetWindowLong(h, win32con.GWL_STYLE) & win32con.WS_CAPTION):
                    return True
                if win32gui.GetWindowText(h) != APP_TITLE:
                    return True
                w = real.get(h)
                if w is not None and not self._stray(w):
                    return True
                found.append((h, w or hosts.get(h)))
            except Exception:
                pass
            return True
        try:
            win32gui.EnumWindows(cb, None)
        except Exception:
            return
        for h, w in found:
            if w is not None:
                self._hit("hwnd", w)
                if w.isWindow():
                    self._hide(w)
                    continue
            else:
                l, t, r, b = win32gui.GetWindowRect(h)
                self.hits.append((time.time(), "hwnd", f"hwnd={h} {r - l}x{b - t}+{l}+{t} (no widget)"))
                log(f"stray window guard: blank captioned top-level hwnd={h} {r - l}x{b - t}+{l}+{t} (no Qt widget) hidden")
            win32gui.ShowWindow(h, win32con.SW_HIDE)
