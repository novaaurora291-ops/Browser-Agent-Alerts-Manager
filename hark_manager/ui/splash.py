"""v1.0.28 startup splash: shown at once (frameless, centered, the green grid icon, name, version, progress bar, a
spinner and a short English status line) while the Manager loads; turns into an error card with Retry / Quit when a
startup step fails. Imports only Qt, so it can be on screen before the heavy modules load.

`python -m hark_manager.ui.splash --render out.png` draws it to a PNG (build.bat: PyInstaller's boot splash, shown
while the one-file EXE unpacks, so the same card is on screen from the first moment)."""
import json
import os
import sys

from PySide6.QtCore import QByteArray, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget)

W, H = 500, 310

LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<rect x="2" y="2" width="9" height="9" rx="2.2" fill="#9BEA2C"/><rect x="13" y="2" width="9" height="9" rx="2.2" fill="#7BD21A"/>'
            '<rect x="2" y="13" width="9" height="9" rx="2.2" fill="#7BD21A"/><rect x="13" y="13" width="9" height="9" rx="2.2" fill="#9BEA2C"/></svg>')

THEME = {
    "light": {"bg": "#FFFFFF", "border": "#E3E6EA", "fg": "#111418", "muted": "#5B616B", "track": "#EEF0F3", "err": "#DC2626"},
    "dark": {"bg": "#16191D", "border": "#2B3037", "fg": "#F2F4F7", "muted": "#9AA3AE", "track": "#262B31", "err": "#F87171"},
}
GREEN = "#7BD21A"


def saved_theme():
    """The theme saved in settings.json ('light' / 'dark'), read directly (config is not imported yet)."""
    try:
        base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "HarkBrowserManager", "settings.json")
        with open(base, encoding="utf-8") as f:
            t = json.load(f).get("theme")
        return t if t in THEME else "light"
    except Exception:
        return "light"


def logo_pixmap(size, dpr=1.0):
    from PySide6.QtSvg import QSvgRenderer
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.fill(Qt.transparent)
    p = QPainter(px)
    QSvgRenderer(QByteArray(LOGO_SVG.encode())).render(p)
    p.end()
    px.setDevicePixelRatio(dpr)
    return px


class Spinner(QWidget):
    """A small turning arc: keeps moving while the UI thread is free (a frozen arc = a busy UI thread)."""

    def __init__(self, color, track, parent=None):
        super().__init__(parent)
        self.setFixedSize(20, 20)
        self.a = 0
        self.c, self.track = QColor(color), QColor(track)
        self.t = QTimer(self, interval=16, timeout=self._tick)
        self.t.start()

    def _tick(self):
        self.a = (self.a + 8) % 360
        self.update()

    def stop(self):
        self.t.stop()
        self.hide()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(2.5, 2.5, 15, 15)
        p.setPen(QPen(self.track, 3))
        p.drawEllipse(r)
        pen = QPen(self.c, 3)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(r, -self.a * 16, 100 * 16)


class Splash(QWidget):
    retry = Signal()
    quit = Signal()

    def __init__(self, version, theme="light"):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setObjectName("hbmSplash")
        self.setWindowTitle("Hark Browser Manager")
        self.setAccessibleName("Hark Browser Manager is starting")
        self.c = c = THEME.get(theme, THEME["light"])
        self.setFixedSize(W, H)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#hbmSplash{{background:{c['bg']};border:1px solid {c['border']};border-radius:0px;}}"
                           f"QLabel{{color:{c['fg']};background:transparent;}}")
        v = QVBoxLayout(self)
        v.setContentsMargins(36, 34, 36, 26)
        v.setSpacing(0)
        self.icon = QLabel()
        dpr = self.devicePixelRatioF() if QGuiApplication.instance() else 1.0
        self.icon.setPixmap(logo_pixmap(76, max(1.0, dpr)))
        self.icon.setAlignment(Qt.AlignHCenter)
        v.addWidget(self.icon)
        v.addSpacing(14)
        self.title = QLabel("Hark Browser Manager")
        self.title.setAlignment(Qt.AlignHCenter)
        f = QFont("Segoe UI", 19)
        f.setBold(True)
        self.title.setFont(f)
        v.addWidget(self.title)
        v.addSpacing(2)
        self.ver = QLabel(version)
        self.ver.setAlignment(Qt.AlignHCenter)
        self.ver.setFont(QFont("Segoe UI", 10))
        self.ver.setStyleSheet(f"color:{c['muted']};")
        self.ver.setAccessibleName("App version")
        v.addWidget(self.ver)
        v.addStretch(1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setStyleSheet(f"QProgressBar{{background:{c['track']};border:none;border-radius:3px;}}"
                               f"QProgressBar::chunk{{background:{GREEN};border-radius:3px;}}")
        v.addWidget(self.bar)
        v.addSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.spin = Spinner(GREEN, c["track"])
        row.addWidget(self.spin)
        self.status = QLabel("Starting…")
        self.status.setFont(QFont("Segoe UI", 10))
        self.status.setStyleSheet(f"color:{c['muted']};")
        self.status.setAccessibleName("Startup status")
        row.addWidget(self.status, 1)
        v.addLayout(row)
        # error card (hidden until a step fails)
        self.err = QLabel("")
        self.err.setWordWrap(True)
        self.err.setFont(QFont("Segoe UI", 10))
        self.err.setStyleSheet(f"color:{c['err']};")
        self.err.setAccessibleName("Startup error")
        self.err.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.err.hide()
        v.addWidget(self.err)
        btns = QHBoxLayout()
        btns.addStretch(1)
        css = ("QPushButton{{background:{bg};color:{fg};border:1px solid {bd};border-radius:8px;padding:6px 18px;"
               "font:600 10pt 'Segoe UI';}}")
        self.b_retry = QPushButton("Retry")
        self.b_retry.setStyleSheet(css.format(bg=GREEN, fg="#0B1A00", bd=GREEN))
        self.b_quit = QPushButton("Quit")
        self.b_quit.setStyleSheet(css.format(bg=c["bg"], fg=c["fg"], bd=c["border"]))
        for b in (self.b_retry, self.b_quit):
            b.setCursor(Qt.PointingHandCursor)
            b.hide()
            btns.addWidget(b)
        self.b_retry.clicked.connect(self.retry.emit)
        self.b_quit.clicked.connect(self.quit.emit)
        v.addLayout(btns)

    def center(self):
        scr = QGuiApplication.primaryScreen()
        if scr:
            g = scr.availableGeometry()
            self.move(g.center().x() - W // 2, g.center().y() - H // 2)

    def set_status(self, text, done, total):
        self.status.setText(text)
        self.bar.setValue(int(100 * done / max(1, total)))

    def show_error(self, msg):
        self.spin.stop()
        self.status.setText("Startup failed")
        self.err.setText(msg)
        self.err.show()
        self.b_retry.show()
        self.b_quit.show()
        self.setFixedSize(W, H + 70)
        self.center()
        self.show()
        self.raise_()
        self.activateWindow()

    def clear_error(self):
        self.err.hide()
        self.b_retry.hide()
        self.b_quit.hide()
        self.setFixedSize(W, H)
        self.spin.show()
        self.spin.t.start()
        self.center()


def close_boot_splash():
    """The PyInstaller boot splash (EXE built with --splash): closed once the Qt splash is on screen."""
    if "_PYI_SPLASH_IPC" in os.environ or getattr(sys, "frozen", False):
        try:
            import pyi_splash
            pyi_splash.close()
        except Exception:
            pass


def render(path, version):
    """Draw the splash (light theme, status 'Starting…') to a PNG for PyInstaller's boot splash."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    app = QApplication.instance() or QApplication([])
    s = Splash(version, "light")
    s.spin.stop()
    s.status.setText("Starting…")
    s.resize(W, H)
    s.grab().save(path)
    return path


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--render":
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        from hark_manager.version import APP_VERSION
        print(render(sys.argv[2], f"v{APP_VERSION}"))
