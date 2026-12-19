import os
import sys
import threading
import time
import traceback

T_START = time.perf_counter()

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

APP_NAME = "HarkBrowserManager"          # same as config.APP_NAME (config is imported later, behind the splash)


class Startup(QObject):
    """v1.0.28: loads the Manager behind the splash, one step per event-loop turn (slow file / keyring / import work
    on a worker thread), so the splash keeps moving. Then shows the main window, ready, with a short fade.
    A failing step turns the splash into an error card: Retry runs that step again, Quit exits."""

    def __init__(self, app, server, minimized):
        super().__init__()
        self.app, self.server, self.minimized = app, server, minimized
        self.ctl = self.win = None
        self.pending = None               # "show" / "quit" asked by a second launch before the window was ready
        self.done = 0
        self.total = 24                   # grows to the real count once the Controller / window steps are known
        from . import startup_probe as probe
        self.probe = probe
        from .version import APP_VERSION
        from .ui.splash import Splash, saved_theme, close_boot_splash
        probe.mark("splash module imported")
        self.splash = Splash(f"v{APP_VERSION}", saved_theme())
        self.splash.retry.connect(self.on_retry)
        self.splash.quit.connect(self.on_quit)
        self.splash.center()
        if not minimized:
            self.splash.show()
            self.splash.raise_()
        close_boot_splash()
        probe.mark("splash shown" if not minimized else "start minimized: no splash")
        probe.watch_gui(self)
        self.queue = [("Loading modules…", self.s_imports, True),
                      ("Checking bridge extension…", self.s_extension, True),
                      ("Loading settings…", self.s_controller, False)]
        QTimer.singleShot(0, self.next)

    # ---------- steps ----------
    def s_imports(self):
        # worker thread: Python imports only (no Qt object is made at import time in these modules)
        import hark_manager.config            # noqa: F401
        import hark_manager.core               # noqa: F401
        import hark_manager.ui.main_window     # noqa: F401
        import hark_manager.ui.style           # noqa: F401

    def s_extension(self):
        from .config import ensure_extension
        ensure_extension()

    def s_controller(self):
        from .core import Controller
        self.ctl = Controller(staged=True)
        steps = self.ctl.startup_steps() + [("Applying theme…", self.s_theme, False),
                                            ("Building window…", self.s_window, False)]
        self.queue[1:1] = steps          # right after this step (still queue[0] until it ends)

    def s_theme(self):
        from .ui import style
        style.apply_theme(self.ctl.settings["theme"] or "light")     # the saved theme, before any window is built

    def s_window(self):
        from .ui.main_window import MainWindow
        self.win = MainWindow(self.ctl, staged=True)
        self.queue[1:1] = self.win.build_steps() + [("Preparing window…", self.s_polish, False),
                                                    ("Restoring windows…", self.s_restore, False)]
        self.total = self.done + len(self.queue)

    def s_polish(self):
        # style sheets + layouts resolved now, so the first show / paint of the big window is short
        from PySide6.QtWidgets import QWidget
        self.win.ensurePolished()
        for w in self.win.findChildren(QWidget):
            w.ensurePolished()
        if self.win.layout() is not None:
            self.win.layout().activate()

    def s_restore(self):
        # browser windows the last run was hosting come back (was a 1.5 s timer before v1.0.28)
        self.ctl.recover_hosted()

    # ---------- runner ----------
    def next(self):
        if not self.queue:
            return self.finish()
        text = self.queue[0][0]
        self.splash.set_status(text, self.done, max(self.total, self.done + len(self.queue)))
        self.probe.step(text, self.queue[0][1])        # self-test runs only (HBM_SELFTEST_OUT); nothing otherwise
        text, fn, thread = self.queue[0]
        if thread:
            box = {}

            def run():
                try:
                    fn()
                except BaseException as e:          # noqa: BLE001 - shown on the splash
                    box["err"] = (e, traceback.format_exc())
                box["done"] = True
            threading.Thread(target=run, daemon=True, name="hbm-startup").start()

            def poll():
                if not box.get("done"):
                    return QTimer.singleShot(15, poll)
                self.after(text, box.get("err"))
            QTimer.singleShot(15, poll)
        else:
            # one turn of the event loop first: the new status line and the spinner paint before the step runs
            QTimer.singleShot(0, lambda: self.run_gui(text, fn))

    def run_gui(self, text, fn):
        err = None
        try:
            fn()
        except Exception as e:
            err = (e, traceback.format_exc())
        self.after(text, err)

    def after(self, text, err):
        if err:
            e, tb = err
            self._log(f"startup failed at '{text}': {e!r}\n{tb}")
            self.probe.mark(f"error at {text}")
            self.splash.show_error(f"{text.rstrip('…')} failed:\n{type(e).__name__}: {e}")
            self.probe.error_shown(self.splash)
            return
        self.queue.pop(0)
        self.done += 1
        self.probe.step_end(text)
        QTimer.singleShot(0, self.next)

    def on_retry(self):
        self.splash.clear_error()
        if not self.minimized:
            self.splash.show()
        self.probe.mark("retry")
        QTimer.singleShot(0, self.next)

    def on_quit(self):
        self._log("startup: Quit pressed on the error card")
        try:
            if self.ctl is not None and getattr(self.ctl, "bridge", None) is not None:
                self.ctl.bridge.stop()
        except Exception:
            pass
        self.app.exit(1)

    def finish(self):
        win = self.win
        self.splash.set_status("Ready", 1, 1)
        from .version import version_text
        self._log(f"started {version_text()} from {sys.argv[0]}  ({int((time.perf_counter() - T_START) * 1000)} ms to ready)")
        if self.minimized:
            self.splash.close()
            self.probe.mark("ready (start minimized: window stays hidden, tray only)")
            self.probe.ready(win, self.ctl, None)
        else:
            self.probe.step("showing main window", None)
            win.setWindowOpacity(0.0)
            win.show()
            win.raise_()
            win.activateWindow()
            self.probe.mark("main window shown (fading in)")
            a = self.fade = QPropertyAnimation(win, b"windowOpacity", self)
            a.setDuration(240)
            a.setStartValue(0.0)
            a.setEndValue(1.0)
            a.setEasingCurve(QEasingCurve.OutCubic)

            def done():
                win.setWindowOpacity(1.0)
                self.splash.close()
                self.probe.mark("fade done, splash closed")
                self.probe.ready(win, self.ctl, self.splash)
            a.finished.connect(done)
            a.start()
        p, self.pending = self.pending, None
        if p == "quit":
            QTimer.singleShot(0, win.quit)
        elif p == "show":
            QTimer.singleShot(300, win.show_normal)

    def on_conn(self):
        c = self.server.nextPendingConnection()

        def read():
            # "quit" (python run.py --quit): close cleanly, every docked Cent window goes back to the desktop first
            data = bytes(c.readAll().data())
            if self.win is None or self.queue:
                self.pending = "quit" if data.startswith(b"quit") else "show"
                if self.pending == "show" and self.minimized:
                    self.minimized = False          # a second launch while starting minimized: show it when ready
                    self.splash.show()
                return
            if data.startswith(b"quit"):
                self._log("quit requested by a second launch (--quit)")
                self.win.quit()
            else:
                self.win.show_normal()
        c.readyRead.connect(read)
        if c.bytesAvailable():
            read()

    @staticmethod
    def _log(msg):
        try:
            from .config import log
            log(msg)
        except Exception:
            pass


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    # v1.0.45: a native browser host must not turn all its sibling widgets into native windows (Qt's default):
    # in the Live Multi-View that made ~150 native windows (every label / button of every pane) and every scroll
    # step repainted and moved each of them, so scrolling through the grid hung
    QApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)
    app = QApplication(sys.argv)
    app.setApplicationName("Hark Browser Manager")
    app.setQuitOnLastWindowClosed(False)
    from . import startup_probe
    startup_probe.begin(T_START)
    startup_probe.mark("QApplication ready")
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Hark.BrowserManager")
    except Exception:
        pass

    # single instance: a second launch just brings the first window up (prevents duplicate alerts)
    # HBM_INSTANCE=<name>: an isolated test instance (own APPDATA) next to the user's own Manager, never talking to it
    inst = APP_NAME + (("-" + os.environ["HBM_INSTANCE"]) if os.environ.get("HBM_INSTANCE") else "")
    sock = QLocalSocket()
    sock.connectToServer(inst)
    if sock.waitForConnected(400):
        sock.write(b"quit" if "--quit" in sys.argv else b"show")
        sock.flush()
        sock.waitForBytesWritten(400)
        from .ui.splash import close_boot_splash
        close_boot_splash()
        return 0
    QLocalServer.removeServer(inst)
    server = QLocalServer()
    server.listen(inst)
    startup_probe.mark("single-instance check done")
    st = Startup(app, server, "--minimized" in sys.argv)
    # a second launch while loading is remembered and acted on once the window is ready (Startup.finish)
    server.newConnection.connect(st.on_conn)
    rc = app.exec()
    startup_probe.end()
    return rc
