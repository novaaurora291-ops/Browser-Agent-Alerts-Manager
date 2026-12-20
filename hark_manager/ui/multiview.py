"""Live Multi-View: the open profiles' real browser windows side by side in a separate, maximised window.

Every running Cent window (docked in the Manager or still on the desktop) is docked into a pane with Win32
SetParent: its own process, data folder and signed-in session, so its Hark chat can be read, scrolled and
answered right there. Docked windows have no taskbar button. A Cent profile launched while the grid is open is
added to it automatically. Close (or the window's X): with "Keep Cent windows docked" on (default) every window
stays docked and running inside the Manager; with it off each returns to its desktop position, size,
maximised/minimised state and taskbar button. A window whose docking fails is put back on the desktop as it was."""
import gc
import json
import math
import threading
import time

from PySide6.QtCore import (Qt, QTimer, QSettings, QEvent, QPoint, QRect, QRectF, QElapsedTimer, QVariantAnimation, QSize,
                            QEasingCurve, QObject)
from PySide6.QtGui import (QKeySequence, QShortcut, QPainter, QPen, QColor, QPixmap, QPainterPath, QIcon, QImage, QFont,
                           QRegion)
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFrame, QLabel, QComboBox, QSlider, QSplitter,
                               QScrollArea, QScrollBar, QPushButton, QApplication, QDialog, QCheckBox,
                               QDialogButtonBox, QSizePolicy, QMessageBox)

from .browser_view import Host, EmbedFocus
from .widgets import label, button, Dot, VpnBadge, UsageBadge, VpnRefreshButton, RecoveryButton
from .style import build_qss, GREEN, LIME
from . import icons
from .. import chrome, frame_guard
from ..config import log

LAYOUTS = ["2 Columns (Portrait)", "3 Columns (Portrait)", "2 Rows (Horizontal)", "2x3 Grid (6 Panels)", "Auto Fit"]
DEFAULT_LAYOUT = "2x3 Grid (6 Panels)"


def anim_off():
    """Windows "Show animations" off (or HBM_NO_ANIM=1): ▲ / ▼ jump instead of gliding."""
    import os
    if os.environ.get("HBM_NO_ANIM") == "1":
        return True
    try:
        import ctypes
        v = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(v), 0):    # SPI_GETCLIENTAREAANIMATION
            return not v.value
    except Exception:
        pass
    return False


def mv_settings():
    """The Multi-View layout settings. HBM_QSETTINGS_INI=<file.ini> keeps them in that file (tests and isolated test
    copies), so nothing but the real app ever writes the registry key HKCU\\Software\\Hark\\HarkBrowserManager."""
    import os
    from PySide6.QtCore import QSettings as _QS
    ini = os.environ.get("HBM_QSETTINGS_INI", "").strip()
    if ini:
        return QSettings(ini, _QS.IniFormat)
    return QSettings("Hark", "HarkBrowserManager")


def grid_for(layout, n):
    """(columns, visible columns, visible rows) for n panes."""
    n = max(1, n)
    if layout.startswith("2 Columns"):
        return 2, 2, 1
    if layout.startswith("3 Columns"):
        return 3, 3, 1
    if layout.startswith("2 Rows"):
        return 1, 1, 2
    if layout.startswith("2x3"):
        return 3, 3, 2
    cols = math.ceil(math.sqrt(n))                      # Auto Fit: everything on one screen
    return cols, cols, math.ceil(n / cols)


class NoteButton(QPushButton):
    """The tile header's Get Note notepad icon. While this profile's Get Note request runs (queued -> verifying ->
    sending -> reading, until the note is saved, fails or times out) a thin lime ring spins AROUND the icon (the
    icon stays in the centre). Fixed size: the header never shifts when the ring appears."""
    RING = QColor("#7BD21A")
    FPS_MS = 16                        # ~60 fps

    def __init__(self):
        super().__init__()
        self._spin = False
        self._clock = QElapsedTimer()
        self.frames = 0                    # test hook: frames painted with the ring
        self._t = QTimer(self, interval=self.FPS_MS, timeout=self.update)
        self._t.setTimerType(Qt.PreciseTimer)

    def spinning(self):
        return self._spin

    def set_spinning(self, on):
        on = bool(on)
        if on == self._spin:
            return
        self._spin = on
        if on:
            self._clock.restart()
            self._t.start()
        else:
            self._t.stop()
        self.setProperty("spinning", on)
        self.update()

    def angle(self):
        return (self._clock.elapsed() * 0.36) % 360.0 if self._spin else 0.0     # one turn per second

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self._spin:
            return
        self.frames += 1
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        d = min(self.width(), self.height()) - 3.0
        r = QRectF((self.width() - d) / 2.0, (self.height() - d) / 2.0, d, d)
        track = QColor(self.RING)
        track.setAlpha(55)
        pen = QPen(track, 2.2)
        p.setPen(pen)
        p.drawEllipse(r)
        pen = QPen(self.RING, 2.4)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(r, int(-self.angle() * 16), int(110 * 16))
        p.end()

    def hideEvent(self, e):
        self._t.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if self._spin:
            self._t.start()


class TileHighlight(QWidget):
    """Focus / Show Profile highlight of ONE Multi-View tile (v1.0.18): a thin lime dotted grid, rounded corners on all
    four sides, a lime outline and a soft green outer glow over the whole tile (header to message box).

    The docked Cent is a NATIVE child window of the tile: a Qt child overlay would be painted under it. So this is a
    separate frameless, translucent, click-through top-level layered window owned by the Multi-View window
    (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, WA_TransparentForMouseEvents, never
    activated / never takes the keys), kept over the tile's on-screen rect (it follows scrolling, clipped to the grid).
    Two smooth pulses (only the overlay opacity animates: everything fades in -> out together, twice), then it is
    removed; by HOLD_MS at the latest. start() again restarts from the beginning (one overlay, no stacking)."""
    PULSE_MS = 4400                    # 2 pulses
    HOLD_MS = 4900                     # hard stop: gone before 5 s
    GLOW = 14                          # px of soft glow outside the tile
    RADIUS = 12
    DOT_STEP = 13
    LIME = QColor("#9BEA2C")
    EDGE = QColor("#8FE01F")

    def __init__(self, mv):
        super().__init__(mv, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus |
                         Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.mv = mv
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("tileHighlight")
        self.pane = None
        self.op = 0.0
        self.starts = 0                    # test hooks
        self.started_at = 0.0
        self.stopped_at = 0.0
        self.peaks = []                    # times (s since start) where the opacity peaked
        self._last_op = 0.0
        self._rising = False
        self._pm = None
        self._pm_key = None
        self._tile = QRect()               # the tile rect in global coords
        self.anim = QVariantAnimation(self)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.setDuration(self.PULSE_MS)
        self.anim.valueChanged.connect(self._on_value)
        self.anim.finished.connect(self.stop)
        self.t_end = QTimer(self, singleShot=True, interval=self.HOLD_MS, timeout=self.stop)
        self.t_track = QTimer(self, interval=16, timeout=self.track)

    @staticmethod
    def opacity_at(v):
        """v 0..1 over PULSE_MS -> opacity: two smooth pulses, 0 at the start, the middle and the end."""
        return math.sin(2.0 * math.pi * v) ** 2

    def active(self):
        return self.isVisible() and self.anim.state() == QVariantAnimation.Running

    def start(self, pane):
        self.anim.stop()
        self.t_end.stop()
        self.pane = pane
        self.op = 0.0
        self._last_op, self._rising = 0.0, True
        self.peaks = []
        self.starts += 1
        self.started_at = time.time()
        self.stopped_at = 0.0
        self.track()
        self.show()
        self._native_flags()
        self.raise_()
        self.anim.start()
        self.t_end.start()
        self.t_track.start()
        log(f"multiview highlight {pane.dir}: start #{self.starts}")

    def stop(self):
        if self.anim.state() == QVariantAnimation.Running:
            self.anim.stop()
        self.t_end.stop()
        self.t_track.stop()
        self.op = 0.0
        if self.isVisible():
            self.hide()
            self.stopped_at = time.time()
            log(f"multiview highlight: removed after {self.stopped_at - self.started_at:.2f} s")

    def _on_value(self, v):
        op = self.opacity_at(float(v))
        if op < self._last_op and self._rising:
            self.peaks.append(round(time.time() - self.started_at, 3))
            self._rising = False
        elif op > self._last_op:
            self._rising = True
        self._last_op = op
        self.op = op
        self.update()

    def ex_style(self):
        try:
            return chrome.user32.GetWindowLongPtrW(int(self.winId()), -20)
        except Exception:
            return 0

    def _native_flags(self):
        try:
            hwnd = int(self.winId())
            ex = chrome.user32.GetWindowLongPtrW(hwnd, -20)
            want = ex | 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080   # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW
            if want != ex:
                chrome.user32.SetWindowLongPtrW(hwnd, -20, want)
        except Exception as e:
            log(f"multiview highlight: ex style: {e}")

    def track(self):
        """Follow the tile (grid scroll / resize); clip to the grid's visible area (+ the glow)."""
        p = self.pane
        try:
            if p is None or p not in self.mv.panes or not p.isVisible() or not self.mv.isVisible() or self.mv.isMinimized():
                return self.stop()
        except RuntimeError:
            return self.stop()
        tile = QRect(p.mapToGlobal(QPoint(0, 0)), p.size())
        vp = self.mv.scroll.viewport()
        view = QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size())
        g = self.GLOW
        area = tile.adjusted(-g, -g, g, g).intersected(view.adjusted(-g, -g, g, g))
        if area.isEmpty():
            self.hide()
            return
        if not self.isVisible() and self.anim.state() == QVariantAnimation.Running:
            self.show()
        self._tile = tile
        if self.geometry() != area:
            self.setGeometry(area)
        self.update()

    def _pixmap(self):
        """The static overlay (glow + dots + outline) for the current tile size, drawn once."""
        t = self._tile
        dpr = self.devicePixelRatioF()
        key = (t.width(), t.height(), dpr)
        if self._pm is not None and self._pm_key == key:
            return self._pm
        g, rad = self.GLOW, self.RADIUS
        pm = QPixmap(int((t.width() + 2 * g) * dpr), int((t.height() + 2 * g) * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(g, g, t.width(), t.height())
        # soft green outer glow
        for i in range(g, 0, -1):
            c = QColor(self.LIME)
            c.setAlpha(int(70 * (1.0 - i / float(g)) ** 2) + 4)
            qp.setPen(QPen(c, 2.0))
            qp.setBrush(Qt.NoBrush)
            qp.drawRoundedRect(r.adjusted(-i, -i, i, i), rad + i, rad + i)
        # thin dotted grid, clipped to the rounded tile
        path = QPainterPath()
        path.addRoundedRect(r.adjusted(2, 2, -2, -2), rad, rad)
        qp.save()
        qp.setClipPath(path)
        qp.fillRect(r, QColor(155, 234, 44, 18))
        dot = QColor(self.LIME)
        dot.setAlpha(255)
        qp.setPen(Qt.NoPen)
        qp.setBrush(dot)
        st = self.DOT_STEP
        y = r.top() + st / 2.0
        while y < r.bottom():
            x = r.left() + st / 2.0
            while x < r.right():
                qp.drawEllipse(QRectF(x - 1.8, y - 1.8, 3.6, 3.6))
                x += st
            y += st
        qp.restore()
        # lime outline, rounded on all four sides
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(self.EDGE, 4.0))
        qp.drawRoundedRect(r.adjusted(2, 2, -2, -2), rad, rad)
        qp.end()
        self._pm, self._pm_key = pm, key
        return pm

    def paintEvent(self, e):
        if self.op <= 0.001 or self._tile.isEmpty():
            return
        qp = QPainter(self)
        qp.setOpacity(self.op)
        org = self._tile.topLeft() - QPoint(self.GLOW, self.GLOW) - self.geometry().topLeft()
        qp.drawPixmap(org, self._pixmap())
        qp.end()


class PaneHeader(QFrame):
    """Pane title bar; dragging it onto another pane swaps the two."""

    def __init__(self, pane):
        super().__init__()
        self.pane = pane
        self.setObjectName("paneHead")
        self.setCursor(Qt.OpenHandCursor)
        self._press = None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint()
            if self.pane.hwnd:
                self.pane.mv.kb_hwnd = self.pane.hwnd       # this pane is the one Ctrl+L (from the grid) goes to
            e.accept()

    def mouseMoveEvent(self, e):
        if self._press is not None:
            g = e.globalPosition().toPoint()
            if (g - self._press).manhattanLength() > 8:
                self.setCursor(Qt.ClosedHandCursor)
                self.pane.mv.drag_hover(self.pane, g)

    def mouseReleaseEvent(self, e):
        if self._press is not None and e.button() == Qt.LeftButton:
            g = e.globalPosition().toPoint()
            moved = (g - self._press).manhattanLength() > 8
            self._press = None
            self.setCursor(Qt.OpenHandCursor)
            self.pane.mv.drag_drop(self.pane, g if moved else None)


class GridScroll(QScrollArea):
    """The grid's scroll area. The mouse wheel over a pane header, a splitter gap or a pane message scrolls the
    whole grid (those events bubble up here). The wheel inside a docked browser is never seen here: Windows
    delivers it to the browser window under the cursor (its own process) and the pane's Host swallows anything
    the browser would hand back, so a chat scrolls only itself."""
    WHEEL_PX = 110                    # pixels per wheel notch (120 units)

    def scrollContentsBy(self, dx, dy):
        # v1.0.48: every way of scrolling (wheel, Grid thumb drag, ▲ / ▼, keys, Focus scrolling a tile into view) ends
        # here BEFORE Qt moves the canvas: the browsers switch to their snapshots first, so not one frame shows a real
        # browser window somewhere other than under its own header
        mv = getattr(self, "mv", None)
        if mv is not None and (dx or dy):
            mv.begin_scroll_mode()
        super().scrollContentsBy(dx, dy)

    FRAME_MS = 15                     # v1.0.48: a fast / free-spinning wheel moves the grid at most once per frame

    def wheelEvent(self, e):
        d = e.angleDelta()
        horiz = bool(e.modifiers() & Qt.ShiftModifier) or (d.x() and not d.y())
        delta = (d.y() or d.x())
        if not delta and not e.pixelDelta().isNull():
            px = -(e.pixelDelta().y() or e.pixelDelta().x())
        else:
            px = -int(delta * self.WHEEL_PX / 120)
        e.accept()
        if not px:
            return
        key = "h" if horiz else "v"
        pend = getattr(self, "_wheel_pend", None) or {}
        pend[key] = pend.get(key, 0) + px
        self._wheel_pend = pend
        t = getattr(self, "_wheel_t", None)
        if t is None:
            t = self._wheel_t = QTimer(self, singleShot=True, timeout=self._apply_wheel)
        if t.isActive():
            return
        wait = self.FRAME_MS - (time.perf_counter() - getattr(self, "_wheel_last", 0.0)) * 1000
        if wait <= 0:
            self._apply_wheel()
        else:
            t.start(max(1, int(wait)))

    def _apply_wheel(self):
        pend, self._wheel_pend = getattr(self, "_wheel_pend", None) or {}, {}
        self._wheel_last = time.perf_counter()
        for key, px in pend.items():
            bar = self.horizontalScrollBar() if key == "h" else self.verticalScrollBar()
            bar.setValue(bar.value() + px)


class GridBar(QFrame):
    """Always visible "Grid" scrollbar on the right edge, outside the panes (▲ / thumb / ▼). It mirrors the grid
    scroll area's own vertical bar (kept hidden): dragging it, ▲ / ▼ (one grid row at a time) and the wheel over
    headers / gaps all move the same value."""
    # v1.0.45: thumb moves queued in one event-loop pass collapse into one grid move. v1.0.48: and at most one grid move
    # per display frame (a mouse sends 125-1000 moves/s; pushing frames faster than the screen shows them only makes
    # the window flush wait for the compositor - the 20-40 ms drag hitches)
    FRAME_MS = 15

    def __init__(self, mv, inner):
        super().__init__()
        self.mv, self.inner = mv, inner
        self.setObjectName("gridCol")
        self.setFixedWidth(58)
        v = QVBoxLayout(self)
        v.setContentsMargins(7, 8, 7, 8)
        v.setSpacing(8)
        cap = QLabel("Grid")
        cap.setObjectName("gridCap")
        cap.setAlignment(Qt.AlignCenter)
        cap.setFixedHeight(32)
        cap.setAccessibleName("Grid scroll")
        v.addWidget(cap)
        self.up = QPushButton("▲")
        self.up.setObjectName("gridBtn")
        self.up.setFixedSize(44, 40)
        self.up.setAutoRepeat(True)
        self.up.setAutoRepeatDelay(450)
        self.up.setAutoRepeatInterval(220)
        self.up.setToolTip("Grid upar scroll (ek row)")
        self.up.setAccessibleName("Grid scroll up")
        self.up.clicked.connect(lambda: self.step(-1))
        v.addWidget(self.up, 0, Qt.AlignHCenter)
        self.bar = QScrollBar(Qt.Vertical)
        self.bar.setObjectName("gridBar")
        self.bar.setAccessibleName("Grid scrollbar")
        self.bar.setToolTip("Poori grid scroll karein")
        v.addWidget(self.bar, 1, Qt.AlignHCenter)
        self.down = QPushButton("▼")
        self.down.setObjectName("gridBtn")
        self.down.setFixedSize(44, 40)
        self.down.setAutoRepeat(True)
        self.down.setAutoRepeatDelay(450)
        self.down.setAutoRepeatInterval(220)
        self.down.setToolTip("Grid neeche scroll (ek row)")
        self.down.setAccessibleName("Grid scroll down")
        self.down.clicked.connect(lambda: self.step(1))
        v.addWidget(self.down, 0, Qt.AlignHCenter)
        for w in (self.up, self.down, self.bar):
            w.setFocusPolicy(Qt.NoFocus)        # keys typed for a pane never land on the Grid controls
        inner.rangeChanged.connect(self.sync_range)
        inner.valueChanged.connect(self._from_inner)
        # v1.0.45: dragging the thumb can send hundreds of moves a second: moves that pile up while the grid is busy
        # collapse into one (the newest position wins), so the scroll never queues up behind the mouse
        self.bar.setTracking(True)
        self._bar_val = None
        self._bar_t = QTimer(self, singleShot=True, interval=self.FRAME_MS, timeout=self._apply_bar)
        self.bar.valueChanged.connect(self._from_bar)
        self.bar.sliderReleased.connect(self._apply_bar)
        self.sync_range(inner.minimum(), inner.maximum())

    def sync_range(self, lo, hi):
        self.bar.setRange(lo, hi)
        self.bar.setPageStep(max(1, self.mv.scroll.viewport().height()))
        self.bar.setSingleStep(60)
        self.bar.setValue(self.inner.value())
        self.bar.setEnabled(hi > lo)
        self.up.setEnabled(hi > lo)
        self.down.setEnabled(hi > lo)

    def _from_inner(self, val):
        if self.bar.value() != val:
            self.bar.setValue(val)

    def _from_bar(self, val):
        if self.inner.value() == val:
            return
        if not self.bar.isSliderDown():
            self._bar_val = None
            self.inner.setValue(val)          # a click in the groove / keys: at once
            return
        self._bar_val = val
        if self._bar_t.isActive():
            return                            # the newest position goes with the next frame
        wait = self.FRAME_MS - (time.perf_counter() - getattr(self, "_last_apply", 0.0)) * 1000
        if wait <= 0:
            self._apply_bar()                 # a frame has passed since the last move: at once
        else:
            self._bar_t.start(max(1, int(wait)))

    def _apply_bar(self):
        val, self._bar_val = self._bar_val, None
        if val is not None and self.inner.value() != val:
            self._last_apply = time.perf_counter()
            self.inner.setValue(val)

    def wheelEvent(self, e):
        self.mv.scroll.wheelEvent(e)

    STEP_MS = 180              # v1.0.48: ▲ / ▼ glide to the next row in ~11 even frames instead of jumping a whole screen

    def step(self, direction):
        """One grid row up / down: the next row starts at the top of the view (the last stop is the bottom).
        v1.0.48: it glides there (a jump repainted the whole grid in one frame - a visible hitch); a click during the
        glide continues from where the glide is going."""
        anim = getattr(self, "_anim", None)
        going = anim is not None and anim.state() == QVariantAnimation.Running
        cur, hi = (self._anim_to if going else self.inner.value()), self.inner.maximum()
        tops = sorted({r.mapTo(self.mv.canvas, QPoint(0, 0)).y() for r in self.mv.rows if r.isVisible()})
        if direction > 0:
            nxt = [t for t in tops if t > cur + 2]
            to = min(hi, nxt[0]) if nxt else hi
        else:
            prv = [t for t in tops if t < cur - 2]
            to = prv[-1] if prv else 0
        self.glide(to)

    def glide(self, to):
        if anim_off() or self.STEP_MS <= 0:
            self.inner.setValue(to)
            return
        if getattr(self, "_anim", None) is None:
            self._anim = QVariantAnimation(self)
            self._anim.setEasingCurve(QEasingCurve.Linear)     # even steps: no frame paints a big strip
            self._anim.valueChanged.connect(lambda v: self.inner.setValue(int(v)))
        a = self._anim
        a.stop()
        self._anim_to = int(to)
        a.setStartValue(int(self.inner.value()))
        a.setEndValue(int(to))
        a.setDuration(self.STEP_MS)
        a.start()



class SnapProxy(QWidget):
    """v1.0.48 scroll mode: stands in for a pane's docked browser while the grid scrolls. A plain (non-native) widget
    that paints the browser's last snapshot, so a scroll step moves only Qt pixels (no native window is moved, no
    browser repaints, nothing can lag behind its header). Shown only while scrolling, exactly where the browser is."""

    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.hide()

    def paintEvent(self, e):
        q = QPainter(self)
        img = self.pane.snap_pm if self.pane.snap_pm is not None else self.pane.snap
        r = e.rect()
        if img is not None and not img.isNull():
            k = img.devicePixelRatio()
            src = QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k)
            if isinstance(img, QPixmap):
                q.drawPixmap(QRectF(r), img, src)          # screen format: a plain copy
            else:
                q.drawImage(QRectF(r), img, src)
            w, h = img.width() / img.devicePixelRatio(), img.height() / img.devicePixelRatio()
            if w < self.width() - 1 or h < self.height() - 1:          # pane grew since the snapshot
                q.fillRect(QRect(int(w), 0, self.width(), self.height()), QColor("#1E2430"))
                q.fillRect(QRect(0, int(h), self.width(), self.height()), QColor("#1E2430"))
        else:
            # never shown on screen yet (it was below the fold since the grid opened): a calm placeholder
            q.fillRect(r, QColor("#1E2430"))
            q.setPen(QColor("#5B6472"))
            f = QFont(self.font())
            f.setPixelSize(22)
            f.setBold(True)
            q.setFont(f)
            q.drawText(self.rect(), Qt.AlignCenter, self.pane.name.text())
        q.end()

    def mousePressEvent(self, e):
        # a click lands on the snapshot only while the grid is scrolling: give the real browsers back at once
        self.pane.mv.end_scroll_mode()
        e.accept()


class HeadProxy(QWidget):
    """v1.0.48 scroll mode: the pane's header + cover strip as one cached picture (rendered while idle), so a scroll step
    that brings a header into view draws one pixmap instead of a dozen styled widgets with Python paint code."""

    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.hide()

    def paintEvent(self, e):
        pm = self.pane.head_pix
        q = QPainter(self)
        if pm is not None and not pm.isNull():
            k = pm.devicePixelRatio()
            r = e.rect()
            q.drawPixmap(QRectF(r), pm, QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k))
        else:
            q.fillRect(e.rect(), QColor("#FFFFFF"))
        q.end()

    def mousePressEvent(self, e):
        self.pane.mv.end_scroll_mode()
        e.accept()


class HeadWatch(QObject):
    """Any repaint of a pane's header / cover widgets outside scroll mode (new text, badge, cover, hover) makes the
    cached header picture stale; it is rendered again at the next idle moment."""

    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane

    def eventFilter(self, o, e):
        if e.type() == QEvent.Paint and not self.pane._grabbing and not getattr(self.pane.mv, "smode", False) \
                and time.time() > self.pane._expose_until:
            self.pane.head_pix = None
        return False


class SnapGrabber:
    """v1.0.48: keeps each visible pane's browser snapshot fresh from a worker thread (PrintWindow takes ~25 ms per
    pane on a 1440p screen, far too long for the UI thread). PrintWindow returns only the part of a docked browser
    that is inside the grid viewport; that band is merged into the pane's snapshot (the rest keeps what was seen
    before). Results are picked up on the UI thread by MultiView.snap_tick."""

    def __init__(self):
        self.jobs = []
        self.done = []
        self.cv = threading.Condition()
        self.busy = False
        self.stop = False
        self.t = None
        self.stats = []           # (start time, ms, ok) of the last jobs (tests / diagnostics)

    def submit(self, job):
        with self.cv:
            if self.t is None or not self.t.is_alive():
                self.t = threading.Thread(target=self.run, name="hbm-snap", daemon=True)
                self.t.start()
            self.jobs = [j for j in self.jobs if j["pane"] is not job["pane"]] + [job]
            self.cv.notify()

    def cancel(self):
        with self.cv:
            self.jobs = []

    def idle(self):
        with self.cv:
            return not self.jobs and not self.busy

    def take(self):
        with self.cv:
            out, self.done = self.done, []
        return out

    def shutdown(self):
        with self.cv:
            self.stop = True
            self.jobs = []
            self.cv.notify()

    def run(self):
        while True:
            with self.cv:
                while not self.jobs and not self.stop:
                    self.cv.wait(5)
                if self.stop:
                    return
                job = self.jobs.pop(0)
                self.busy = True
            t0 = time.time()
            try:
                res = self.grab(job)
            except Exception as e:
                log(f"multiview snapshot: {e}")
                res = None
            with self.cv:
                self.stats.append((t0, round((time.time() - t0) * 1000, 1), res is not None))
                del self.stats[:-60]
                self.busy = False
                if res is not None:
                    self.done.append(res)

    @staticmethod
    def grab(job):
        snap = chrome.snapshot(job["hwnd"])
        if not snap:
            return None
        w, h, data = snap
        top, bot = job["band"]                      # the visible rows of the window (window px) at request time
        if w != job["w"] or h != job["h"] or bot - top < 8:
            return None
        bh = bot - top
        img = QImage(data, w, h, w * 4, QImage.Format_RGB32)

        def lit(y0):
            # how many sample pixels of the band starting at row y0 are not black
            n = 0
            for fy in (0.25, 0.5, 0.75):
                y = min(h - 1, y0 + int(bh * fy))
                for fx in (0.1, 0.3, 0.5, 0.7, 0.9):
                    c = img.pixel(int(w * fx), y) & 0xFFFFFF
                    n += 1 if c > 0x0A0A0A and (c & 0xF0F0F0) else 0
            return n
        # PrintWindow puts a docked window's visible band either where it is in the window or at the top
        src = top
        if top > 0 and lit(top) < 3 and lit(0) >= 8:
            src = 0
        if lit(src) < 3:
            return None                             # printed black (moved / veiled meanwhile)
        band = img.copy(QRect(0, src, w, bh))
        return {"pane": job["pane"], "gen": job["gen"], "w": w, "h": h, "top": top, "band": band}


class Pane(QFrame):
    def __init__(self, mv, directory):
        super().__init__()
        self.mv, self.dir = mv, directory
        self.hwnd = None
        self.hark_tries, self.hark_next = 0, 0
        self.deadline = time.time() + 25
        self.gone = False         # its browser was closed and the profile has no other window: the grid drops it
        self.lost_at = 0          # when its window closed (a short grace to pick up another window of the profile)
        self.dialogs = []         # v1.0.44: its open Save As / Open / Print dialogs (left alone by the grid)
        self.setObjectName("pane")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.head = PaneHeader(self)
        h = QHBoxLayout(self.head)
        h.setContentsMargins(16, 6, 10, 6)
        h.setSpacing(10)
        self.name = label("", size=20, bold=True)
        self.name.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        h.addWidget(self.name)
        # Get Note: '|  Clipro · Downloads videos in batches and generates AI captions automatically.'
        self.proj = ElideLabel()
        self.proj.setObjectName("paneNote")
        self.proj.setStyleSheet("QLabel#paneNote{color:#4A5058;font-size:15px;}")
        self.proj.setMinimumWidth(0)       # takes the hover (full note tooltip); clicks still reach the header
        self.proj.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        # the tooltip reads THIS profile's full saved note at hover time (never the elided label text)
        self.proj.note_source = lambda: (lambda p: self.mv.ctl.notes.latest_reply(p.tag) if p else "")(
            self.mv.ctl.profile(self.dir))
        h.addWidget(self.proj, 1)
        # right side, in this order: Get Note (notepad icon), usage 'D 55% • M 81%', VPN badge, expand
        self.b_note = NoteButton()
        self.b_note.setObjectName("noteBtn")
        _ni = icons.icon("note", 22, "#2B3036")
        _ni.addPixmap(icons.pixmap("note", 22, "#2B3036"), QIcon.Disabled)    # the icon stays as it is while it spins
        self.b_note.setIcon(_ni)
        self.b_note.setProperty("hbm_icon", "note:22")
        self.b_note.setCursor(Qt.PointingHandCursor)
        self.b_note.setStyleSheet("QPushButton#noteBtn{border:none;border-radius:8px;background:transparent;padding:3px;}"
                                  "QPushButton#noteBtn:hover{background:#EAF8D2;}QPushButton#noteBtn:disabled{background:transparent;}")
        self.b_note.setFixedSize(36, 32)
        self.b_note.setToolTip("Get Note: is profile ki active Hark chat se project ka maqsad lo")
        self.b_note.setAccessibleName("Get Note")
        self.b_note.clicked.connect(self.get_note)
        h.addWidget(self.b_note)
        self.usage = UsageBadge(compact=True)
        h.addWidget(self.usage)
        self.vpn = VpnBadge(14)
        h.addWidget(self.vpn)
        self.vpn_ref = VpnRefreshButton(mv.ctl, lambda: mv.ctl.profile(self.dir), self.vpn, 14)
        h.addWidget(self.vpn_ref)
        # v1.0.37: no other VPN buttons here: the refresh icon runs the whole check + automatic fix (fixed-width badge)
        # v1.0.38 the profile's own Refresh (master recovery), a fixed-size icon: the header never changes width
        self.b_rec = RecoveryButton(mv.ctl, lambda: mv.ctl.profile(self.dir), compact=True)
        h.addWidget(self.b_rec)
        self.b_exp = button("", "link", "expand", 20)
        self.b_exp.setFixedSize(38, 34)
        self.b_exp.setToolTip("Expand")
        self.b_exp.clicked.connect(lambda: self.mv.toggle_expand(self))
        h.addWidget(self.b_exp)
        v.addWidget(self.head)
        # v1.0.32 Project Cover: 6:1 strip (cover of the chat this profile is on) + Get Cover / Full View
        from .cover_ui import CoverStrip
        self.cover = CoverStrip()
        self.cover.get_cover.connect(self.get_cover)
        self.cover.full_view.connect(self.full_view)
        v.addWidget(self.cover)
        self.msg = QLabel("")
        self.msg.setAlignment(Qt.AlignCenter)
        self.msg.setStyleSheet("color:#C9CED6;font-size:15px;background:#1E2430;")
        self.host = Host(foreign_paint=True)
        self.host.setMinimumSize(120, 80)
        self.host.resized.connect(self.fit)
        v.addWidget(self.msg, 1)
        v.addWidget(self.host, 1)
        self.host.hide()
        # v1.0.48 scroll mode: the browser's snapshot (device px, size of its window) + the widget that shows it
        self.snap = None
        self.snap_pm = None            # the same snapshot as a QPixmap (screen format, fastest to draw)
        self.snap_t = 0.0
        self.veiled = False            # its host has an empty window region (not drawn): scroll mode / off screen
        self.proxy = SnapProxy(self)
        self.head_pix = None           # header + cover rendered while idle (HeadProxy), None = stale
        self.head_key = None
        self.headp = HeadProxy(self)
        self._grabbing = False
        self._expose_until = 0.0       # repaints right after scroll mode only re-expose the same header (cache stays)
        self._headwatch = HeadWatch(self)
        for w in [self.head, self.cover] + self.head.findChildren(QWidget) + self.cover.findChildren(QWidget):
            w.installEventFilter(self._headwatch)
        self.refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        px = getattr(self, "proxy", None)
        if px is not None and px.isVisible():
            px.setGeometry(self.browser_rect())
        if getattr(self, "headp", None) is not None:
            self.head_pix = None
            if self.headp.isVisible():
                self.headp.hide()
        t = getattr(self.mv, "_veil_t", None)
        if t is not None:
            t.start()

    def set_expanded(self, on):
        self.b_exp.setIcon(icons.icon("collapse" if on else "expand", 20))
        self.b_exp.setProperty("hbm_icon", f"{'collapse' if on else 'expand'}:20")
        self.b_exp.setToolTip("Collapse" if on else "Expand")
        self.b_exp.setAccessibleName(f"{'Collapse' if on else 'Expand'} {self.name.text()}")

    def set_drop_target(self, on):
        self.setProperty("drop", on)
        self.setStyleSheet(f"QFrame#pane{{border:3px solid {LIME};}}" if on else "")

    def refresh(self):
        ctl = self.mv.ctl
        p = ctl.profile(self.dir)
        if not p:
            return
        self.name.setText(p.name)
        self.name.setToolTip(p.name_tip() if hasattr(p, "name_tip") else p.name)   # v1.0.40: old name / email
        busy = ctl.getnote.active_for(p.tag)
        reply = ctl.notes.latest_reply(p.tag)          # only Hark's saved Get Note reply, no project title / prefix
        status = ctl.getnote.status_text(p.tag)
        self.proj.setText(("|  " + reply) if reply else "")    # elided to the header width (ElideLabel)
        self.b_note.setEnabled(not busy)
        self.b_note.set_spinning(bool(busy))         # the ring runs exactly while this profile's request runs
        self.b_note.setToolTip(("Get Note chal raha hai\u2026 " + status) if busy else
                               "Get Note: is profile ki active Hark chat se project ka maqsad lo")
        self.b_note.setAccessibleName(f"Get Note {p.name}" + (" (busy)" if busy else ""))
        self.usage.set_usage(ctl.usage, p.tag, p.name)
        self.vpn.set_state(*ctl.vpn(p), who=p.name, meta=ctl.vpn_meta(p) if hasattr(ctl, "vpn_meta") else None)
        self.setAccessibleName(f"Pane {p.name}")
        self.head.setAccessibleName(f"Pane header {p.name}")
        # the bridge (extension) version this profile really runs, on hover over the tile's title bar
        from ..core import EXT_VERSION
        try:
            ver = ctl.bridge_ver(p)
        except Exception:          # a controller without bridge state (tests / not started)
            ver = ""
        who = p.name_tip() if hasattr(p, "name_tip") else p.name      # v1.0.40: 'C3 · was <old name> · email'
        tip = (f"{who} · Bridge v{ver}" + ("" if ver == EXT_VERSION else f" → v{EXT_VERSION} update ho raha hai")) if ver else \
              f"{who} · Bridge abhi connect nahi"
        if self.head.toolTip() != tip:
            self.head.setToolTip(tip)
        self.set_expanded(self.mv.expanded is self)
        self.refresh_cover(p)

    # ---------- v1.0.32 Project Cover ----------
    def cover_chat(self, p=None):
        """The chat whose cover this tile shows: the profile's active Hark chat (saved, so it is known after a restart
        before its bridge reports)."""
        p = p or self.mv.ctl.profile(self.dir)
        return ((self.mv.ctl.notes.rec(p.tag).get("current") or {}).get("url") or "") if p else ""

    def refresh_cover(self, p):
        cv = getattr(self.mv.ctl, "cover", None)
        if cv is None:
            self.cover.hide()
            return
        url = self.cover_chat(p)
        rec = cv.cover_for(p.tag, url) if url else {}
        path = cv.store.file(p.tag, rec.get("cover")) if rec.get("cover") else ""
        title = rec.get("title") or rec.get("chat_title") or ""
        busy = cv.active_for(p.tag)
        fail = cv.failed_for(p.tag)
        if busy:
            txt = cv.status_text(p.tag) or "Generating cover\u2026"
            if busy.get("url") and url and busy["url"] != url and busy.get("url_final") != url:
                txt = "Generating cover\u2026 (pichli chat ke liye, wahin save hoga)"
            self.cover.set_cover(path, title, "busy", busy_text=txt)
        elif fail and (not fail.get("url") or fail["url"] == url or fail.get("url_final") == url):
            self.cover.set_cover(path, title, "failed", fail_text=f"Cover fail: {fail['reason']}")
        else:
            self.cover.set_cover(path, title, "cover" if path else "empty")
        self.cover.setAccessibleName(f"Cover {p.name}: {title or 'none'}")

    def get_cover(self):
        """The tile's Get Cover (strip button) and, v1.0.43, each profile of Get Covers…: the same call.
        Returns CoverRequests.request's (record, error text); (None, 'profile not found') when the profile is gone."""
        p = self.mv.ctl.profile(self.dir)
        if not p:
            return None, "profile not found"
        res = self.mv.ctl.cover.request(p)
        self.refresh()
        return res

    def full_view(self):
        p = self.mv.ctl.profile(self.dir)
        if not p:
            return None
        cv = self.mv.ctl.cover
        url = self.cover_chat(p)
        rec = cv.cover_for(p.tag, url) if url else {}
        if not rec.get("cover"):
            return None
        from .cover_ui import CoverFullView
        dlg = CoverFullView(self.mv, p.name, rec, cv.store.file(p.tag, rec.get("cover")))
        self.mv.cover_dialog = dlg
        dlg.setAttribute(Qt.WA_DeleteOnClose, True)
        dlg.open()
        return dlg

    def get_note(self):
        p = self.mv.ctl.profile(self.dir)
        if p:
            self.mv.ctl.getnote.request(p)
            self.refresh()

    # ---------- embedding ----------
    def host_size(self):
        import win32gui
        try:
            l, t, r, b = win32gui.GetClientRect(int(self.host.winId()))
            return r - l, b - t
        except Exception:
            k = self.host.devicePixelRatioF()
            return int(self.host.width() * k), int(self.host.height() * k)

    def fit(self):
        if self.hwnd:
            w, h = self.host_size()
            chrome.embed_resize(self.hwnd, w, h)

    def take(self, hwnd):
        """Dock this Cent window into the pane (from the desktop, or moved over from where it is docked)."""
        self.host.show()
        self.msg.hide()
        self.set_veil(False)
        hid = int(self.host.winId())
        dock = self.mv.dock
        origin = "dock" if dock.has(hwnd) else "desktop"
        if not dock.dock(self.dir, hwnd, hid, "grid", origin):
            self.host.hide()
            self.msg.setText("Docking fail hui: window apni jagah desktop par wapas hai.")
            self.msg.show()
            self.failed = hwnd
            return
        self.hwnd = hwnd
        # activatable inside the pane: a click in its address bar / Ctrl+L / typing reach THIS browser (set_activatable)
        chrome.set_activatable(hwnd, True)
        self.fit()
        self.hark_tries, self.hark_next = 0, 0
        self.ask_hark()

    def ask_hark(self):
        """Bring this window's Hark chat tab to the front (the bridge opens hark.com/chat only when it has none).
        Retried a few times: a bridge picks commands up on its next report (<= 30 s) or may be reloading."""
        p = self.mv.ctl.profile(self.dir)
        if p and self.mv.ctl.is_planner(p):
            # the Shared Repo Team's Planner works in ChatGPT: never switch its tab to Hark
            if self.hark_tries < 99:
                log(f"multiview {self.dir}: team Planner, its tab is left as it is (no show_hark)")
            self.hark_tries = 99
            return
        if not self.hwnd or self.hark_tries >= 4:
            return
        if "hark" in chrome.window_title(self.hwnd).lower() or self.mv.kb_hwnd == self.hwnd \
                or chrome.foreground() == self.hwnd:
            # its Hark tab is in front, or the user works in this pane: done. A tab the user opens or picks later
            # (Ctrl+T, a URL typed in the address bar) is never switched back to Hark behind their back.
            self.hark_tries = 99
            return
        if p and self.hark_tries >= 2 and not getattr(self, "hark_opened", False):
            # an older bridge copy has no show_hark: open hark.com/chat; the browser puts it in this (hosted) window
            self.hark_opened = True
            self.hark_tries += 1
            self.hark_next = time.time() + 35
            log(f"multiview {self.dir}: bridge did not show a Hark tab, opening hark.com/chat")
            self.mv.ctl.open_in(p, "https://hark.com/chat")
            return
        if p:
            key = self.mv.ctl.bridge_key(p)
            with self.mv.ctl.bridge.lock:
                q = self.mv.ctl.bridge.commands.get(key) or []
                self.mv.ctl.bridge.commands[key] = [c for c in q if c.get("type") != "show_hark"]
            cmd = {"type": "show_hark"}
            wurl = self.mv.ctl.team_worker_url(p)
            if wurl:
                cmd["url"] = wurl         # a team worker: its own project tab, never another Hark tab
            self.mv.ctl.bridge.queue_command(key, cmd)
            self.hark_tries += 1
            self.hark_next = time.time() + 35

    def poll(self):
        if self.hwnd:
            if not chrome.is_window(self.hwnd):
                self.mv.dock.forget(self.hwnd)
                self.hwnd = None
                self.lost_at = time.time()
                self.host.hide()
                self.msg.setText("Browser window band ho gayi\u2026")
                self.msg.show()
                return
            if self.modal():
                return            # a dialog of this browser is open: the grid does not touch the pane until it closes
            if not chrome.is_activatable(self.hwnd):
                chrome.set_activatable(self.hwnd, True)
            self.keep_in_place()
            if time.time() > getattr(self, "hark_next", 0):
                self.ask_hark()
            return
        p = self.mv.ctl.profile(self.dir)
        if not p:
            return
        dock = self.mv.dock
        h = dock.window_of(self.dir, "park")
        if h:
            return self.take(h)
        wins = [w for w in chrome.windows_for(p) if chrome.is_window(w[0]) and not dock.has(w[0])
                and w[0] != getattr(self, "failed", None)]
        if wins:
            hark = [w for w in wins if "hark" in (w[1] or "").lower()]
            self.lost_at = 0
            return self.take((hark or wins)[0][0])
        # closed by the user (or never came up): no window of this profile left -> the pane goes
        if (self.lost_at and time.time() - self.lost_at > 0.6) or time.time() > self.deadline:
            if not any(chrome.is_window(w[0]) for w in chrome.windows_for(p)):
                self.gone = True
                return
        if time.time() > self.deadline:
            self.msg.setText("Window nahi mili. Profile launch karke Refresh dabayein.")
        else:
            self.msg.setText(f"{p.name} ki window dhoond raha hoon…")
        self.msg.show()

    def modal(self):
        """A Save As / Open / Print (or other) dialog of this pane's browser is open."""
        return bool(self.hwnd) and (bool(self.dialogs) or chrome.has_modal(self.hwnd))

    def set_dialogs(self, dialogs):
        """v1.0.44: the dialogs this pane's browser owns right now. They are never clipped, moved, resized, hidden or
        re-parented by the grid; a new one is raised and centred over this pane once (then the user may move it), and any
        region / transparency is undone."""
        new = [d for d in dialogs if d not in self.dialogs]
        for d in dialogs:
            fixed = chrome.keep_dialog_usable(d, first=d in new, center_on=self.visible_rect() if d in new else None)
            if d in new:
                log(f"multiview {self.dir}: dialog {d} '{chrome.window_title(d)}' open - pane left alone until it closes"
                    + (f" ({', '.join(fixed)})" if fixed else ""))
            elif fixed:
                log(f"multiview {self.dir}: dialog {d}: {', '.join(fixed)}")
        if self.dialogs and not dialogs:
            log(f"multiview {self.dir}: dialog closed, pane back to normal")
            QTimer.singleShot(0, self.keep_in_place)
        self.dialogs = list(dialogs)

    def keep_in_place(self):
        import win32gui
        import win32con
        if self.modal():
            return
        try:
            if win32gui.IsIconic(self.hwnd):
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
            l, t, r, b = win32gui.GetWindowRect(self.hwnd)
            hl, ht = win32gui.ClientToScreen(int(self.host.winId()), (0, 0))
            w, h = self.host_size()
            if (l, t) != (hl, ht) or abs((r - l) - w) > 1 or abs((b - t) - h) > 1:
                self.fit()
        except Exception:
            pass

    def cache_head(self):
        """Render header + cover strip into head_pix (idle only; ~2-4 ms)."""
        top = self.browser_rect().top()
        if top <= 0 or self.width() < 50 or not self.isVisible():
            return False
        key = (self.width(), top)
        if self.head_pix is not None and self.head_key == key:
            return False
        self._grabbing = True
        try:
            self.head_pix = self.grab(QRect(0, 0, self.width(), top))
        finally:
            self._grabbing = False
        self.head_key = key
        return True

    def browser_rect(self):
        """v1.0.48: where the browser area of this pane is, from the layout of the plain (non-native) header and cover
        strip. The native host's own Qt geometry is not used for placing: while the grid scrolls Qt does not move native
        windows, and a window message can make Qt re-read a host's stale native position into its geometry."""
        top = 0
        if self.head.isVisible():
            top = self.head.geometry().bottom() + 1
        if self.cover.isVisible():
            top = max(top, self.cover.geometry().bottom() + 1)
        return QRect(0, top, self.width(), max(1, self.height() - top))

    def set_veil(self, on):
        """v1.0.48: host (with its docked browser) drawn (False) or not drawn (True); see chrome.veil."""
        on = bool(on)
        if on == self.veiled:
            return
        hid = self.host.internalWinId()
        if hid and chrome.veil(int(hid), on):
            self.veiled = on
        elif not on:
            self.veiled = False

    def on_screen(self, margin=0):
        """The browser area intersects the grid viewport (Qt geometry, logical px)."""
        if not self.isVisible() or not self.host.isVisible() and not self.proxy.isVisible():
            return False
        vp = self.mv.scroll.viewport()
        b = self.browser_rect()
        r = QRect(self.mapTo(vp, b.topLeft()), b.size())
        return r.adjusted(-margin, -margin, margin, margin).intersects(vp.rect())

    def visible_rect(self):
        """Screen rect (device pixels) of this pane's browser area that is on screen: host ∩ grid viewport."""
        import win32gui
        try:
            if not self.host.isVisible():
                return None
            l, t, r, b = win32gui.GetWindowRect(int(self.host.winId()))
            vp = int(self.mv.scroll.viewport().winId())
            vl, vt = win32gui.ClientToScreen(vp, (0, 0))
            _, _, vw, vh = win32gui.GetClientRect(vp)
            l, t, r, b = max(l, vl), max(t, vt), min(r, vl + vw), min(b, vt + vh)
            return (l, t, r, b) if r > l and b > t else None
        except Exception:
            return None

    def clip_popups(self, popups):
        if self.modal():
            chrome.unclip_popups(popups)        # while a dialog is open nothing of this browser is clipped
            return
        chrome.clip_popups(popups, self.visible_rect())


NOTE_TIP_MAX_W = 420           # the header note's hover tooltip wraps at this width (px)


def note_tip_html(note):
    """The full note as tooltip rich text: HTML-escaped, line breaks kept, very long unbroken runs given break points."""
    import html
    import re
    t = re.sub(r"(\S{40})(?=\S)", "\\1\u200b", (note or "").strip())   # a 60-char URL still wraps inside the max width
    t = html.escape(t)
    return t.replace("\r\n", "\n").replace("\n", "<br>")


class NoteTip(QLabel):
    """The header note's hover tooltip: ONE frameless top-level Qt.ToolTip window (never a child, so a docked Cent
    window, which is a native child of the tile, can never cover it), word-wrapped at NOTE_TIP_MAX_W px, click-through
    and never activated. Shared by every tile; owner = the note label it is showing for."""
    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = NoteTip()
        return cls._inst

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setObjectName("hbmNoteTip")
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setTextFormat(Qt.RichText)
        self.setWordWrap(True)
        self.setMaximumWidth(NOTE_TIP_MAX_W)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setStyleSheet("QLabel#hbmNoteTip{background:#FFFFFF;color:#111418;border:1px solid #CDD1D6;"
                           "border-radius:6px;padding:7px 10px;font-size:14px;}")
        self.owner = None
        self.note = ""

    def show_for(self, owner, note, gpos):
        note = (note or "").strip()
        if not note:
            self.hide_tip()
            return False
        self.owner, self.note = owner, note
        self.setText(note_tip_html(note))
        self.setMaximumWidth(NOTE_TIP_MAX_W)
        self.setMinimumSize(0, 0)
        m = self.contentsMargins()
        pad = m.left() + m.right() + 22                     # stylesheet padding + border
        natural = max(self.fontMetrics().horizontalAdvance(line) for line in note.splitlines() or [note])
        w = max(60, min(NOTE_TIP_MAX_W, natural + pad))
        h = self.heightForWidth(w)
        self.setFixedSize(w, h if h > 0 else self.sizeHint().height())
        scr = QApplication.screenAt(gpos) or QApplication.primaryScreen()
        x, y = gpos.x() + 12, gpos.y() + 22
        if scr:
            g = scr.availableGeometry()
            x = max(g.left() + 4, min(x, g.right() - w - 4))
            if y + self.height() > g.bottom() - 4:
                y = gpos.y() - self.height() - 10
        self.move(x, y)
        self.show()
        self.raise_()
        return True

    def hide_tip(self, owner=None):
        if owner is None or owner is self.owner:
            self.hide()
            self.owner = None


class ElideLabel(QLabel):
    """One line that ends in '…' (Qt elidedText, ElideRight) when the tile is too narrow; re-elided on every resize,
    plain text only and never wider than the space the header gives it, so the header never grows or shifts.
    Hovering the TEXT (not the empty space after it) opens NoteTip with the FULL saved note read from `note_source`
    at that moment (not the elided label text); it hides the moment the mouse leaves the text / label."""
    HOVER_MS = 450

    def __init__(self):
        super().__init__("")
        self._full = ""
        self.note_source = None        # callable -> this profile's full saved note ('' = no tooltip)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(False)
        self.setMouseTracking(True)
        self._hover = QTimer(self)
        self._hover.setSingleShot(True)
        self._hover.timeout.connect(self._hover_fire)

    def setText(self, t):
        self._full = t or ""
        self._elide()
        tip = NoteTip._inst
        if tip is not None and tip.owner is self and tip.isVisible():
            if self.full_note():
                tip.show_for(self, self.full_note(), tip.pos() - QPoint(12, 22))   # note changed while open
            else:
                tip.hide_tip(self)

    def text(self):
        return self._full

    def shown_text(self):
        return QLabel.text(self)

    def sizeHint(self):
        return QSize(0, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._elide()

    def avail_width(self):
        return max(0, self.contentsRect().width() - 2)

    def _elide(self):
        w = self.avail_width()
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.ElideRight, w) if w else "")

    # ---------- hover tooltip ----------
    def full_note(self):
        try:
            return (self.note_source() if self.note_source else "") or ""
        except Exception:
            return ""

    def text_rect(self):
        shown = self.shown_text()
        if not shown:
            return QRect()
        cr = self.contentsRect()
        return QRect(cr.left(), cr.top(), min(cr.width(), self.fontMetrics().horizontalAdvance(shown) + 2), cr.height())

    def over_text(self, pos):
        return self.text_rect().contains(pos)

    def show_tip(self, gpos=None):
        from PySide6.QtGui import QCursor
        gpos = gpos if gpos is not None else QCursor.pos()
        note = self.full_note()
        if not note or not self.shown_text():
            NoteTip.get().hide_tip(self)
            return False
        return NoteTip.get().show_for(self, note, gpos)

    def hide_tip(self):
        self._hover.stop()
        if NoteTip._inst is not None:
            NoteTip._inst.hide_tip(self)

    def tip_visible(self):
        return NoteTip._inst is not None and NoteTip._inst.owner is self and NoteTip._inst.isVisible()

    def _hover_fire(self):
        from PySide6.QtGui import QCursor
        if self.underMouse() and self.over_text(self.mapFromGlobal(QCursor.pos())):
            self.show_tip(QCursor.pos())

    def event(self, e):
        t = e.type()
        if t == QEvent.ToolTip:                      # no Qt QToolTip (it could sit under a docked native window)
            if self.over_text(e.pos()):
                self.show_tip(e.globalPos())
            else:
                self.hide_tip()
            return True
        if t == QEvent.MouseMove:
            if self.over_text(e.position().toPoint()):
                if not self.tip_visible() and not self._hover.isActive():
                    self._hover.start(self.HOVER_MS)
            else:
                self.hide_tip()
        elif t == QEvent.Enter:
            self._hover.start(self.HOVER_MS)
        elif t in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress, QEvent.WindowDeactivate):
            self.hide_tip()
        return super().event(e)


class GetNotesDialog(QDialog):
    """Checklist of the open profiles (Multi-View panes): Get Note runs only for the ones the user ticks."""

    def __init__(self, mv):
        super().__init__(mv)
        self.setWindowTitle("Get Notes")
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(8)
        v.addWidget(label("Kin profiles ka note lena hai?", size=17, bold=True))
        self.boxes = []
        for pane in mv.panes:
            p = mv.ctl.profile(pane.dir)
            if not p:
                continue
            title, _ = mv.ctl.notes.live_parts(p.tag)
            cb = QCheckBox(p.name + (f"  \u00b7  {title}" if title else ""))
            cb.setStyleSheet("font-size:15px;")
            busy = mv.ctl.getnote.active_for(p.tag)
            cb.setEnabled(not busy)
            if busy:
                cb.setText(cb.text() + "  (note aa raha hai)")
            cb.setProperty("dir", p.directory)
            v.addWidget(cb)
            self.boxes.append(cb)
        row = QHBoxLayout()
        b_all = button("Select all", "link")
        b_all.clicked.connect(lambda: [c.setChecked(True) for c in self.boxes if c.isEnabled()])
        b_none = button("Clear", "link")
        b_none.clicked.connect(lambda: [c.setChecked(False) for c in self.boxes])
        row.addWidget(b_all)
        row.addWidget(b_none)
        row.addStretch(1)
        v.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Get Notes")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def selected(self):
        return [c.property("dir") for c in self.boxes if c.isChecked() and c.isEnabled()]


class GetCoversDialog(QDialog):
    """v1.0.43 Get Covers…: the Get Notes checklist for Project Cover. Every open profile (Multi-View pane) is listed
    and ticked; a profile whose Get Cover is already running is shown greyed out ("cover in progress")."""

    def __init__(self, mv):
        super().__init__(mv)
        self.setWindowTitle("Get Covers")
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(8)
        v.addWidget(label("Get a Project Cover for these profiles?", size=17, bold=True))
        self.boxes = []
        cv = mv.ctl.cover
        for pane in mv.panes:
            p = mv.ctl.profile(pane.dir)
            if not p:
                continue
            title, _ = mv.ctl.notes.live_parts(p.tag)
            cb = QCheckBox(p.name + (f"  \u00b7  {title}" if title else ""))
            cb.setStyleSheet("font-size:15px;")
            busy = cv.active_for(p.tag)
            cb.setEnabled(not busy)
            cb.setChecked(not busy)                 # all open profiles preselected
            if busy:
                cb.setText(cb.text() + "  (cover in progress)")
            cb.setProperty("dir", p.directory)
            v.addWidget(cb)
            self.boxes.append(cb)
        if not self.boxes:
            v.addWidget(label("No open profiles in the grid.", size=14))
        row = QHBoxLayout()
        b_all = button("Select all", "link")
        b_all.clicked.connect(lambda: [c.setChecked(True) for c in self.boxes if c.isEnabled()])
        b_none = button("Clear", "link")
        b_none.clicked.connect(lambda: [c.setChecked(False) for c in self.boxes])
        row.addWidget(b_all)
        row.addWidget(b_none)
        row.addStretch(1)
        v.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Get Covers")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def selected(self):
        return [c.property("dir") for c in self.boxes if c.isChecked() and c.isEnabled()]


class GridCanvas(QWidget):
    """v1.0.48: the grid's canvas. Opaque (it fills what its children leave uncovered), so a scroll step is a pixel move
    plus the newly exposed strip instead of a repaint of every visible header, cover and snapshot."""
    BG = QColor("#2A303B")

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_OpaquePaintEvent, MultiView.BLIT_SCROLL)

    def keep_opaque(self):
        if MultiView.BLIT_SCROLL and not self.testAttribute(Qt.WA_OpaquePaintEvent):
            self.setAttribute(Qt.WA_OpaquePaintEvent, True)

    def event(self, e):
        r = super().event(e)
        if e.type() in (QEvent.Polish, QEvent.StyleChange, QEvent.Show):
            self.keep_opaque()
        return r

    def paintEvent(self, e):
        q = QPainter(self)
        q.fillRect(e.rect(), self.BG)
        q.end()


class MultiView(QWidget):
    SETTLE_MS = 120            # v1.0.48: scroll mode ends (real browsers back) after the grid was still this long
    # v1.0.48: the canvas is opaque again, so Qt scrolls it by moving its pixels and paints only the strip that comes into
    # view. Safe now: while the grid scrolls no native browser window is drawn over it (scroll mode: snapshots), which is
    # what made v1.0.45's blit leave ghost bands. A pane whose browser has a dialog open stays live and forces a full
    # repaint on each step (the v1.0.47 way).
    BLIT_SCROLL = True
    SNAP_MS = 300              # v1.0.48: how often an idle grid may refresh one pane's snapshot (worker thread)
    SNAP_MAX_AGE = 3.0         # a visible pane's snapshot is refreshed when it is older than this (s)

    def __init__(self, ctl, release_main=None, dock=None):
        super().__init__(None, Qt.Window)
        # v1.0.45 smooth scrolling: native browser hosts must not make their sibling widgets native too (Qt's default:
        # ~150 native windows in an 11-pane grid - every header label / button / cover strip - each repainted and moved
        # on every scroll step). Set here as well so it holds however the app was started.
        QApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)
        self.ctl = ctl
        self.release_main = release_main or (lambda d: None)
        self.dock = dock
        self.panes = []
        self.expanded = None
        self.rows = []
        self.qs = mv_settings()
        self.setWindowTitle("Hark Browser Manager — Live Multi-View")
        self.setWindowIcon(icons.icon("logo", 32))
        self.setStyleSheet(build_qss() + """
            QWidget#mvRoot{background:#F6F7F8;}
            QFrame#pane{background:#1E2430;border:none;}
            QFrame#paneHead{background:#FFFFFF;border-bottom:1px solid #E3E6EA;}
            QSplitter::handle{background:#D5D9DE;}
            QSplitter::handle:hover{background:#9BEA2C;}
            QSlider::groove:horizontal{height:6px;background:#E3E6EA;border-radius:3px;}
            QSlider::sub-page:horizontal{background:#9BEA2C;border-radius:3px;}
            QSlider::handle:horizontal{background:white;border:2px solid #7BD21A;width:16px;margin:-7px 0;border-radius:10px;}
            QFrame#gridCol{background:#FFFFFF;border-left:1px solid #E3E6EA;}
            QLabel#gridCap{background:#2A303B;color:white;font-size:15px;font-weight:700;border-radius:7px;}
            QPushButton#gridBtn{background:#FFFFFF;border:1px solid #CDD1D6;border-radius:9px;font-size:15px;color:#111418;padding:0;}
            QPushButton#gridBtn:hover{background:#EAF8D2;border-color:#7BD21A;}
            QPushButton#gridBtn:disabled{color:#B8BDC4;}
            QScrollBar#gridBar:vertical{width:16px;background:#E9ECEF;border-radius:8px;margin:0;}
            QScrollBar#gridBar::handle:vertical{background:#9BEA2C;border-radius:8px;min-height:48px;}
            QScrollBar#gridBar::handle:vertical:hover{background:#8FE01F;}
            QScrollBar#gridBar::handle:vertical:disabled{background:#D5D9DE;}
            QScrollBar#gridBar::add-line, QScrollBar#gridBar::sub-line{height:0;}
            QScrollBar#gridBar::add-page, QScrollBar#gridBar::sub-page{background:transparent;}
        """)
        self.setObjectName("mvRoot")
        self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("mvBar")
        bar.setStyleSheet("QFrame#mvBar{background:#FFFFFF;border-bottom:1px solid #E3E6EA;}")
        b = QHBoxLayout(bar)
        b.setContentsMargins(18, 8, 16, 8)
        b.setSpacing(16)
        b.addWidget(Dot(GREEN, 14))
        self.title = label("Live Multi-View Grid", size=21, bold=True)
        self.title.setAccessibleName("Multi-View title")
        b.addWidget(self.title)
        b.addStretch(1)
        self.layout_box = QComboBox()
        self.layout_box.addItems(LAYOUTS)
        self.layout_box.setMinimumHeight(40)
        self.layout_box.setMinimumWidth(230)
        self.layout_box.setAccessibleName("Layout")
        b.addWidget(self.layout_box)
        b.addSpacing(8)
        b.addWidget(label("Panel Size", size=16, bold=True))
        sl = QVBoxLayout()
        sl.setSpacing(0)
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(50, 150)
        self.zoom.setSingleStep(5)
        self.zoom.setPageStep(10)
        self.zoom.setFixedWidth(170)
        self.zoom.setAccessibleName("Panel Size")
        sl.addWidget(self.zoom)
        ends = QHBoxLayout()
        ends.addWidget(label("50%", size=12))
        ends.addStretch(1)
        ends.addWidget(label("150%", size=12))
        sl.addLayout(ends)
        b.addLayout(sl)
        self.zoom_lbl = label("100%", size=16, bold=True)
        self.zoom_lbl.setMinimumWidth(52)
        self.zoom_lbl.setAccessibleName("Panel Size value")
        b.addWidget(self.zoom_lbl)
        self.b_tile = button("Tile All", "primary")
        self.b_tile.setMinimumSize(110, 40)
        self.b_tile.clicked.connect(self.tile_all)
        b.addWidget(self.b_tile)
        self.b_notes = button("Get Notes\u2026", "plain")
        self.b_notes.setMinimumSize(120, 40)
        self.b_notes.setToolTip("Chune hue open profiles ki Hark chats se project ka maqsad lo")
        self.b_notes.clicked.connect(self.get_notes)
        b.addWidget(self.b_notes)
        # v1.0.43 Get Covers…: Get Cover for every open profile in one go (same path as each tile's Get Cover)
        self.b_covers = button("Get Covers\u2026", "primary")
        self.b_covers.setObjectName("primary")
        self.b_covers.setMinimumHeight(40)
        self.b_covers.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.b_covers.setAccessibleName("Get Covers")
        self.b_covers.setToolTip("Get Cover for all open profiles at once (each tile shows its own progress)")
        self.b_covers.clicked.connect(self.get_covers)
        self.b_covers.setVisible(getattr(ctl, "cover", None) is not None)
        b.addWidget(self.b_covers)
        self.covers_result = None        # last Get Covers run: {"started": [names], "skipped": [(name, reason)]}
        self.covers_box = None
        self.b_ref = button("Refresh", "plain")
        self.b_ref.setMinimumSize(110, 40)
        self.b_ref.clicked.connect(self.refresh_all)
        b.addWidget(self.b_ref)
        self.b_close = button("✕  Close", "plain")
        self.b_close.setMinimumSize(110, 40)
        self.b_close.setAccessibleName("Close Multi-View")
        self.b_close.clicked.connect(self.close)
        b.addWidget(self.b_close)
        v.addWidget(bar)

        self.scroll = GridScroll()
        self.scroll.mv = self
        self.scroll.setWidgetResizable(False)
        # the vertical bar is the "Grid" column on the right (GridBar); the area's own one stays hidden
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        # a native viewport clips the hosted browser windows to the visible area while scrolling
        self.scroll.viewport().setAttribute(Qt.WA_NativeWindow, True)
        self.scroll.setStyleSheet("QScrollArea{background:#2A303B;border:none;}")
        self.canvas = GridCanvas()
        self.canvas.setObjectName("mvCanvas")
        # v1.0.45 smooth scrolling: the canvas stays a plain (non-native) widget - measured, a native canvas makes Qt
        # repaint the whole visible grid on every step and could stall a thumb drag for seconds.
        # v1.0.47 made it non-opaque (no bit-blit) because the docked browsers above it left stale header / cover bands.
        # v1.0.48: opaque again (GridCanvas paints its own background, WA_OpaquePaintEvent - a style sheet resets
        # autoFillBackground): while the grid scrolls no native browser is drawn (scroll mode), so Qt can move the grid's
        # pixels and paint only the strip coming into view (measured 14 -> 4 ms per step at 2560x1440).
        self.cv = QVBoxLayout(self.canvas)
        self.cv.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.canvas)
        self.canvas.keep_opaque()        # setWidget / style sheet polish reset it
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.scroll, 1)
        self.gridbar = GridBar(self, self.scroll.verticalScrollBar())
        body.addWidget(self.gridbar)
        v.addLayout(body, 1)
        # docked browser windows follow the grid at once when it scrolls (their hosts are clipped by the viewport)
        self.scroll.verticalScrollBar().valueChanged.connect(self.on_scrolled)
        self.scroll.horizontalScrollBar().valueChanged.connect(self.on_scrolled)
        self.outer = None
        self.highlight = None           # TileHighlight (created on the first Focus / Show Profile)
        self.last_focus = None

        lay = self.qs.value("multiview/layout", DEFAULT_LAYOUT)
        self.layout_box.setCurrentText(lay if lay in LAYOUTS else DEFAULT_LAYOUT)
        self.zoom.setValue(int(self.qs.value("multiview/zoom", 100)))
        self.zoom_lbl.setText(f"{self.zoom.value()}%")
        self.layout_box.currentTextChanged.connect(self.change_layout)
        self.zoom.valueChanged.connect(self.change_zoom)

        self.tick = QTimer(self, interval=700, timeout=self._poll_tick)
        self.t_status = QTimer(self, interval=3000, timeout=self._status_tick)
        self._gens = {}                 # v1.0.48: upkeep running as steps (poll / settle / status), see _steps
        ctl.changed.connect(self.refresh_status)
        ctl.getnote.changed.connect(lambda _tag: self.refresh_status())
        if getattr(ctl, "cover", None) is not None:
            ctl.cover.changed.connect(lambda _tag: self.refresh_status())
        self.cover_dialog = None
        self._save_t = QTimer(self, singleShot=True, interval=400, timeout=self.save_splits)
        self._clip_t = QTimer(self, singleShot=True, interval=150, timeout=self.clip_popups)
        # v1.0.45: per-window follow-up work (position check, WM_MOVE to the browsers, popup clipping, the 700 ms poll)
        # waits until the grid has been still for SETTLE_MS, then runs once
        self.scrolling = False
        self._settle_t = QTimer(self, singleShot=True, interval=self.SETTLE_MS, timeout=self.scroll_settled)
        # v1.0.48 scroll mode (snapshots while scrolling, real browsers when still), see begin_scroll_mode
        self.smode = False
        self.live = []                  # panes that stay real windows during this scroll (a dialog is open)
        self.snap_gen = 0
        self.mode_log = []              # (time, "enter" / "exit", detail) for tests / diagnostics
        self._last_pops = {}            # hwnd -> its bubbles at the last upkeep (hidden at once when scrolling starts)
        self._status_pending = False
        self._building = False
        self._reveal_q = []             # panes whose browser is drawn again one per event-loop pass after a scroll
        self._lazy = []                 # scroll mode: panes whose snapshot is shown when they come near the viewport
        self._lazy_heads = []
        self._snap_after = 0.0
        self.grabber = SnapGrabber()
        self.snap_t = QTimer(self, interval=self.SNAP_MS, timeout=self.snap_tick)
        self._veil_t = QTimer(self, singleShot=True, interval=30, timeout=self.sync_veils)
        # keyboard focus: a click in a pane's browser gives that browser the keys (EmbedFocus); the pane that had
        # them last gets them back when this window is activated again (Alt+Tab, taskbar) or after Expand/Collapse
        self.kb_hwnd = None
        EmbedFocus.install().listeners.append(self.on_embed_focus)
        # Ctrl+L / Alt+D / F6 while the grid itself has the keys (a pane header, the top bar): the address bar of the
        # pane worked in last (or whose header was clicked), never another pane's and never the Manager
        for ks in ("Ctrl+L", "Alt+D", "F6"):
            sc = QShortcut(QKeySequence(ks), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(self.focus_address_bar)

    # ---------- open / close ----------
    def open(self):
        # activated again by Alt+Tab / the taskbar: the keys go back to the pane that had them (a click decides itself)
        EmbedFocus.install().activated[int(self.winId())] = self.focus_pane
        self.snap_t.start()
        if self.isVisible():
            self.showMaximized()
            self.raise_()
            self.activateWindow()
            return
        self.showMaximized()
        # saved layout, zoom, pane order and splitter sizes (Tile All is the one that resets sizes)
        QTimer.singleShot(150, lambda: self.build(self.open_dirs()))
        self.tick.start()
        self.t_status.start()

    def open_dirs(self):
        """Running Cent profiles (a window on the desktop, or one docked in the Manager), in the saved pane order."""
        self.ctl.refresh_windows()
        dirs = [p.directory for p in self.ctl.profiles if p.directory not in self.ctl.no_dock and
                (self.ctl.windows.get(p.directory) or p.directory in self.ctl.embedded)]
        order = self.saved_order()
        return sorted(dirs, key=lambda d: (order.index(d) if d in order else 10 ** 4, dirs.index(d)))

    def saved_order(self):
        try:
            return json.loads(self.qs.value("multiview/order", "[]"))
        except Exception:
            return []

    def save_order(self):
        cur = [p.dir for p in self.panes]
        rest = [d for d in self.saved_order() if d not in cur]
        self.qs.setValue("multiview/order", json.dumps(cur + rest))
        self.qs.sync()

    # ---------- keyboard focus ----------
    def on_embed_focus(self, hwnd, ok):
        if any(p.hwnd == hwnd for p in self.panes):
            self.kb_hwnd = hwnd

    def focus_address_bar(self):
        p = next((p for p in self.panes if p.hwnd and p.hwnd == self.kb_hwnd and p.isVisible()), None)
        if not p:
            p = next((p for p in self.panes if p.hwnd and p.isVisible()), None)
        if p and self.focus_pane(p):
            QTimer.singleShot(80, lambda: chrome.foreground() == p.hwnd and chrome.press_ctrl("L"))
            log(f"multiview Ctrl+L -> address bar of {p.dir}")

    def focus_pane(self, pane=None):
        """Keys to this pane's browser (default: the one that had them last), if it is shown in the grid."""
        h = pane.hwnd if pane else self.kb_hwnd
        p = next((p for p in self.panes if p.hwnd and p.hwnd == h), None)
        if p and p.isVisible() and chrome.focus_embedded(p.hwnd):
            self.kb_hwnd = p.hwnd
            return True
        return False

    def closeEvent(self, e):
        if self.highlight is not None:
            self.highlight.stop()
        self.end_scroll_mode()
        self.snap_t.stop()
        self.release_all()
        fn = getattr(self.ctl, "set_bot_dirs", None)
        if fn:
            fn(set())
        self.tick.stop()
        self.t_status.stop()
        super().closeEvent(e)

    def release_all(self):
        self.end_scroll_mode()
        for pane in self.panes:
            pane.set_veil(False)        # windows leaving the grid are drawn again wherever they go
        self.save_splits()
        chrome.unclip_popups()          # bubbles of windows leaving the grid get their whole area back
        for pane in self.panes:
            if pane.hwnd:
                self.dock.give_back(pane.hwnd)
                log(f"multiview released {pane.dir} hwnd={pane.hwnd} -> {'docked (hidden)' if self.dock.has(pane.hwnd) else 'desktop'}")
                pane.hwnd = None
        self.expanded = None
        self._clear_layout()
        QTimer.singleShot(300, self.ctl.refresh_windows)

    # ---------- building ----------
    def _clear_layout(self):
        self.end_scroll_mode()
        # Never detach a pane with setParent(None). Its Host is a native child window (WA_NativeWindow): taking its
        # ancestor out of the grid makes Qt turn that still-visible HWND into a top-level window with a caption and
        # the app's name as its title -> the blank "Hark Browser Manager" popup that flashed over the grid (and over
        # the hosted Hark chats / video previews) on every rebuild: background auto-add, a closed window dropped,
        # Refresh, Tile All, a layout change. Hide first (the native hosts go hidden with their pane), take the grid
        # out of the canvas layout, and let Qt delete it where it is.
        for pane in self.panes:
            if pane.hwnd and self.dock.has(pane.hwnd):
                chrome.reparent(pane.hwnd, self.dock.park_id)    # kept alive while the splitters are rebuilt
            pane.host.hide()
            pane.hide()
            pane.deleteLater()
        self.panes = []
        if self.outer:
            self.outer.hide()
            self.cv.removeWidget(self.outer)
            self.outer.deleteLater()
            self.outer = None
        self.rows = []

    def build(self, dirs, keep=None):
        """(Re)build panes for dirs. keep: {dir: hwnd} of windows already hosted, moved across via the park.
        v1.0.44: while a pane's browser has a Save As / Open / Print dialog open the grid is not rebuilt (that would
        re-dock its window under the dialog); the rebuild runs as soon as the dialog closes."""
        if self.panes and self.any_modal():
            self._pending_build = (list(dirs), dict(keep or {}))
            log(f"multiview: re-tile deferred - a profile's dialog is open ({len(dirs)} panes)")
            return
        self._pending_build = None
        self.end_scroll_mode()
        self._building = True
        try:
            self._build(dirs, keep)
        finally:
            self._building = False
        self._veil_t.start()

    def _build(self, dirs, keep):
        keep = keep or {}
        for p in self.panes:
            if p.hwnd:
                keep[p.dir] = p.hwnd
        # windows that drop out of the grid go back to where they were before it
        for d, h in list(keep.items()):
            if d not in dirs:
                self.dock.give_back(h)
                keep.pop(d)
        self._clear_layout()
        self.expanded = None
        lay = self.layout_box.currentText()
        cols, _, _ = grid_for(lay, len(dirs))
        self.outer = QSplitter(Qt.Vertical)
        self.outer.setHandleWidth(6)
        self.outer.setChildrenCollapsible(False)
        self.outer.splitterMoved.connect(lambda *_: (self._save_t.start(), self._veil_t.start()))
        for i in range(0, max(1, len(dirs)), cols):
            row = QSplitter(Qt.Horizontal)
            row.setHandleWidth(6)
            row.setChildrenCollapsible(False)
            row.splitterMoved.connect(lambda *_: (self._save_t.start(), self._veil_t.start()))
            for d in dirs[i:i + cols]:
                if d in self.ctl.embedded and d not in keep:
                    self.release_main(d)       # the single live view had it: take it over
                pane = Pane(self, d)
                self.panes.append(pane)
                row.addWidget(pane)
            self.rows.append(row)
            self.outer.addWidget(row)
        if not dirs:
            empty = QLabel("Koi open profile nahi. Profile launch karke Refresh dabayein.")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet("color:#C9CED6;font-size:17px;")
            self.outer.addWidget(empty)
        self.cv.addWidget(self.outer)
        self.size_canvas()
        self.restore_splits()
        QTimer.singleShot(400, lambda: self.expanded is None and self.restore_splits())   # again once the canvas has its real size
        QApplication.processEvents()
        for pane in self.panes:
            if pane.dir in keep:
                pane.take(keep[pane.dir])
        self.update_title()
        self.save_order()
        QTimer.singleShot(0, self.poll)

    def size_canvas(self):
        vw = self.scroll.viewport().width()
        vh = self.scroll.viewport().height()
        z = self.zoom.value() / 100
        if self.expanded:
            w, h = int(vw * z), int(vh * z)
        else:
            n = len(self.panes)
            cols, vcols, vrows = grid_for(self.layout_box.currentText(), n)
            rows = max(1, math.ceil(n / cols)) if n else 1
            w = int(vw * z * min(cols, max(1, n)) / vcols) if n else vw
            h = int(vh * z * rows / vrows)
        # never leave a strip of a pixel or two that only shows a scrollbar
        if abs(w - vw) < 4:
            w = vw
        if abs(h - vh) < 4:
            h = vh
        self.canvas.setFixedSize(max(200, w), max(150, h))
        self._veil_t.start()

    def resizeEvent(self, e):
        self.end_scroll_mode()           # v1.0.48: a resize / maximise re-lays the grid with the real browsers
        super().resizeEvent(e)
        QTimer.singleShot(0, self.size_canvas)
        self._veil_t.start()

    def on_scrolled(self, *_):
        """v1.0.48: a scroll step. The grid is in scroll mode (begin_scroll_mode ran just before Qt moved the canvas):
        the browsers are snapshots that move with their panes as plain Qt pixels, so nothing else has to happen here
        except for a pane kept live because its browser has a dialog open (moved in the same frame, v1.0.47 way)."""
        if not self.smode:
            self.begin_scroll_mode()
        self.scrolling = True
        self._clip_t.stop()
        if self.smode:
            self.show_near()
        if self.live:
            self.follow_hosts(self.live)
            self.canvas.update()          # no blit next to a live native window: repaint the visible grid
        self._settle_t.start()

    def begin_scroll_mode(self):
        """v1.0.48 scroll mode, entered on the first scroll step. Every docked browser on (or coming onto) the screen
        is replaced by its snapshot (SnapProxy, a plain Qt widget at exactly the browser's place) and its host window
        stops being drawn (chrome.veil: empty window region; the browser stays alive, shown and focused). Scrolling then
        moves only Qt pixels: no native window move, no browser repaint, no WM_MOVE, nothing that can lag behind its
        header. A pane whose browser has a Save As / Open / Print dialog open stays a real window (v1.0.44)."""
        if self.smode or self._building or not self.panes or not self.isVisible():
            return
        t0 = time.perf_counter()
        self.smode = True
        self.scrolling = True
        self.snap_gen += 1
        self.canvas.keep_opaque()
        # no background upkeep tick (window scans, bridge drain, ...) and no garbage-collection pass inside a scroll frame
        frame_guard.set_busy(True)
        self._reveal_q = []                # browsers not drawn back yet simply stay snapshots
        self._follow_rest = []
        if gc.isenabled():
            self._gc_off = True
            gc.disable()
        self.grabber.cancel()              # no new snapshot while the panes move (one already running is discarded)
        self._clip_t.stop()
        self.live, snaps = [], []
        for p in self.panes:
            if not p.hwnd or not p.isVisible() or not p.host.isVisible():
                continue
            if p.modal():
                self.live.append(p)
                if p.veiled:
                    p.set_veil(False)
            else:
                snaps.append(p)
        t1 = time.perf_counter()
        # snapshots (and the cached header pictures) only for panes on or near the screen now; the others get theirs
        # on the step that brings them near (show_near), so starting a scroll costs the same with 6 or 20 panes
        self._lazy = list(snaps)
        self._lazy_heads = [p for p in self.panes if p.isVisible()]
        self.show_near()
        t2 = time.perf_counter()
        # their bubbles (menus, extension popups) are top-level windows: hidden until the browsers are back
        pops = [w for p in snaps for w in self._last_pops.get(p.hwnd, [])]
        if pops:
            chrome.clip_popups(pops, None)
        on = [p for p in snaps if not p.veiled]
        for p in on:
            p.set_veil(True)
        if on:
            # paint the snapshots where the browsers were, now (not on the next event loop pass)
            vp = self.scroll.viewport()
            reg = QRegion()
            for p in on:
                reg = reg.united(QRect(p.proxy.mapTo(vp, QPoint(0, 0)), p.proxy.size()).intersected(vp.rect()))
            if not reg.isEmpty():
                vp.repaint(reg)               # only the snapshot rects (not the headers between them)
        t3 = time.perf_counter()
        self.mode_log.append((time.time(), "enter", f"{len(snaps)} snapshot, {len(self.live)} live, "
                                                   f"{(t3 - t0) * 1000:.1f} ms (setup {(t1 - t0) * 1000:.1f}, "
                                                   f"proxies {(t2 - t1) * 1000:.1f}, veil+paint {(t3 - t2) * 1000:.1f})"))
        del self.mode_log[:-40]

    def show_near(self):
        """Scroll mode: show the snapshot / cached header of every pane within one screen height of the viewport."""
        if not self._lazy and not self._lazy_heads:
            return
        vp = self.scroll.viewport()
        h = vp.height()
        near = vp.rect().adjusted(0, -h, 0, h)

        def close(p):
            return QRect(p.mapTo(vp, QPoint(0, 0)), p.size()).intersects(near)
        keep = []
        for p in self._lazy:
            if p in self.panes and close(p):
                p.proxy.setGeometry(p.browser_rect())
                p.proxy.show()
                p.proxy.raise_()
            elif p in self.panes:
                keep.append(p)
        self._lazy = keep
        keep = []
        for p in self._lazy_heads:
            if p not in self.panes:
                continue
            if not close(p):
                keep.append(p)
                continue
            top = p.browser_rect().top()
            if p.head_pix is not None and p.head_key == (p.width(), top):
                p.headp.setGeometry(0, 0, p.width(), top)
                p.headp.show()
                p.headp.raise_()
        self._lazy_heads = keep

    def end_scroll_mode(self, immediate=True):
        """Back to the real browsers (scroll idle, a click on a snapshot, resize, re-tile, close): every host is put where
        its pane is now in ONE batched move while still undrawn, then the ones on screen are drawn again (the browser's
        own last frame shows at once) and the snapshots go away underneath them. At scroll idle (immediate False) the
        browsers come back one per event-loop pass (~3 ms each), so the return never shows up as a hitch."""
        if not self.smode:
            if immediate and (self._reveal_q or getattr(self, "_follow_rest", None)):
                while self._reveal_q:
                    self._reveal_one()
                rest, self._follow_rest = [p for p in self._follow_rest if p in self.panes], []
                if rest:
                    self.follow_hosts(rest)
            return
        t0 = time.perf_counter()
        self.smode = False
        self._settle_t.stop()
        self._lazy, self._lazy_heads = [], []
        q, rest = [], []
        for p in self.panes:
            if p.proxy.isVisible() or p.veiled:
                if p.hwnd and p.host.isVisible() and p.on_screen():
                    q.append(p)
                    continue
                if p.proxy.isVisible():
                    p.proxy.hide()             # off screen: stays undrawn (sync_veils), nothing to show
            rest.append(p)
        for p in self.panes:
            if p.headp.isVisible():
                p._expose_until = time.time() + 0.08
                p.headp.hide()                 # the live header / cover again (same pixels)
        if immediate:
            self.follow_hosts()                # every host where its pane is now, one batch
            self._follow_rest = []
        else:
            # the on-screen hosts first (each moved right before it is drawn again), the off-screen ones afterwards
            self._follow_rest = rest
        self.live = []
        self._snap_after = time.time() + 0.35        # let the browsers draw at their new place before a snapshot
        self._reveal_q = q
        self._reveal_one()
        if immediate:
            while self._reveal_q:
                self._reveal_one()
        self.mode_log.append((time.time(), "exit", f"{len(q)} shown, {(time.perf_counter() - t0) * 1000:.1f} ms"
                                                  + ("" if immediate else " (first, rest one per pass)")))
        del self.mode_log[:-40]

    def _reveal_one(self):
        """Draw the next browser of the queue again and drop its snapshot; when the queue is empty, normal upkeep resumes."""
        while self._reveal_q:
            p = self._reveal_q.pop(0)
            if p not in self.panes:
                continue
            self.follow_hosts([p])             # moved while still undrawn, then drawn
            p.set_veil(False)
            p.proxy.hide()
            p.snap_due = True
            break
        if self._reveal_q:
            QTimer.singleShot(0, self._reveal_one)
            return
        if self.smode:
            return
        rest = [p for p in getattr(self, "_follow_rest", []) if p in self.panes]
        if rest:
            self._follow_rest = rest[3:]
            self.follow_hosts(rest[:3])        # off-screen hosts: three per pass
            QTimer.singleShot(0, self._reveal_one)
            return
        if getattr(self, "_gc_off", False):
            self._gc_off = False
            gc.enable()
        frame_guard.set_busy(False)                  # held upkeep ticks run now, one after another

    def sync_veils(self):
        """Idle: a host whose pane is entirely outside the grid viewport stays undrawn (it is clipped away anyway), so a
        scroll start only has to switch the few browsers that are on screen. Any host on screen is always drawn."""
        if self.smode or self._reveal_q:
            return
        for p in self.panes:
            if p.hwnd and p.host.isVisible():
                p.set_veil(not p.on_screen(margin=2))
            elif p.veiled:
                p.set_veil(False)

    def follow_hosts(self, panes=None):
        """Put every pane's native host window where Qt's layout has it now (viewport client px), all in one batch."""
        try:
            import win32gui
            vp = self.scroll.viewport()
            vh = vp.internalWinId()
            if not vh:
                return
            vh = int(vh)
            k = vp.devicePixelRatioF()
            moves = []
            for p in (self.panes if panes is None else panes):
                hid = p.host.internalWinId()
                if not hid or not p.host.isVisible():
                    continue
                hid = int(hid)
                pt = p.mapTo(vp, p.browser_rect().topLeft())
                x, y = int(round(pt.x() * k)), int(round(pt.y() * k))
                l, t, _, _ = win32gui.GetWindowRect(hid)
                cx, cy = win32gui.ScreenToClient(vh, (l, t))
                if abs(cx - x) > 1 or abs(cy - y) > 1:
                    moves.append((hid, x, y))
            if moves:
                chrome.move_children(moves)
            for p in (self.panes if panes is None else panes):
                if p.hwnd and p.host.isVisible() and not p.veiled:
                    chrome.notify_moved(p.hwnd)     # posted (async): the browser re-syncs its surface to the new place
        except Exception as e:
            log(f"multiview follow_hosts: {e}")

    def scroll_settled(self):
        """The grid stopped scrolling: real browsers back (end_scroll_mode), check each docked window once, let the
        browsers re-anchor their bubbles to where they are now (WM_MOVE), and clip / place popups and dialogs once."""
        self.end_scroll_mode(immediate=False)
        self.scrolling = False
        self._steps("settle", self._settle_steps())

    def _settle_steps(self):
        """After a scroll, a few panes per event-loop pass (v1.0.48: in one go it was a 20 ms hitch right when the grid
        stops)."""
        panes = list(self.panes)
        for i, p in enumerate(panes):
            if p in self.panes and p.hwnd:
                p.keep_in_place()
                if not p.veiled:
                    chrome.notify_moved(p.hwnd)     # its own bubbles re-anchor to where it is now
            if i % 4 == 3:
                yield
        yield
        self.sync_veils()
        self.clip_popups()
        if self._status_pending:
            self._status_pending = False
            yield
            self._status_tick()

    # ---------- v1.0.48 snapshots (worker thread) ----------
    def snap_tick(self):
        for r in self.grabber.take():
            self.merge_snap(r)
        if self.smode or self.scrolling or not self.isVisible() or self.isMinimized() or time.time() < self._snap_after:
            return
        for p in self.panes:
            if p.head_pix is None and p.isVisible():
                p.cache_head()                 # one header picture per tick (~2-4 ms)
                break
        if not self.grabber.idle():
            return
        import win32gui
        now = time.time()
        due = []
        for p in self.panes:
            if not p.hwnd or p.veiled or not p.isVisible() or not p.host.isVisible() or p.modal():
                continue
            flag = getattr(p, "snap_due", False)
            age = now - p.snap_t
            if age < self.SNAP_MAX_AGE and not flag:
                continue
            vr = p.visible_rect()
            if vr:
                due.append((age + (1000 if flag else 0) + (5000 if p.snap is None else 0), p, vr))
        for _, p, vr in sorted(due, key=lambda x: -x[0]):
            try:
                l, t, r, b = win32gui.GetWindowRect(p.hwnd)
            except Exception:
                continue
            self.grabber.submit({"pane": p, "hwnd": p.hwnd, "w": r - l, "h": b - t, "band": (vr[1] - t, vr[3] - t),
                                 "gen": self.snap_gen})

    def merge_snap(self, r):
        p = r["pane"]
        if p not in self.panes or r["gen"] != self.snap_gen or self.smode:
            return
        w, h = p.host_size()
        if (w, h) != (r["w"], r["h"]):
            return                          # resized meanwhile
        img = p.snap
        if img is None or img.width() != w or img.height() != h:
            img = QImage(w, h, QImage.Format_RGB32)
            img.fill(QColor("#1E2430"))
        q = QPainter(img)
        q.drawImage(0, r["top"], r["band"])
        q.end()
        img.setDevicePixelRatio(p.host.devicePixelRatioF())
        p.snap = img
        p.snap_pm = QPixmap.fromImage(img)
        p.snap_t = time.time()
        p.snap_due = False

    def clip_popups(self):
        """Chrome's bubbles of the docked windows are top-level windows: keep each inside its pane's visible area."""
        live = [p for p in self.panes if p.hwnd]
        owners = [p.hwnd for p in live]
        # v1.0.45: one EnumWindows pass for both lists (it was two per tick)
        pops, dlgs = chrome.owned_popups_and_dialogs(owners)   # bubbles (clipped) / dialogs (never clipped, v1.0.44)
        self._last_pops = pops
        for p in live:
            p.set_dialogs(dlgs.get(p.hwnd, []))
            p.clip_popups(pops.get(p.hwnd, []))
        for p in self.panes:
            if not p.hwnd and p.dialogs:
                p.dialogs = []

    # ---------- splitter sizes ----------
    def _split_key(self):
        return f"multiview/splits/{self.layout_box.currentText()}/{len(self.panes)}"

    def save_splits(self):
        if not self.outer or self.expanded or not self.panes:
            return
        def frac(s):
            t = sum(s.sizes()) or 1
            return [round(x / t, 4) for x in s.sizes()]
        data = {"outer": frac(self.outer), "rows": [frac(r) for r in self.rows]}
        self.qs.setValue(self._split_key(), json.dumps(data))
        self.qs.sync()

    def restore_splits(self):
        try:
            data = json.loads(self.qs.value(self._split_key(), ""))
        except Exception:
            data = None
        def apply(s, fr):
            n = s.count()
            if not n:
                return          # empty grid (last window closed): nothing to size
            if not fr or len(fr) != n:
                fr = [1 / n] * n
            tot = (s.height() if s.orientation() == Qt.Vertical else s.width()) or 1000
            s.setSizes([max(40, int(f * tot)) for f in fr])
        self.canvas.layout().activate()
        apply(self.outer, (data or {}).get("outer"))
        for i, r in enumerate(self.rows):
            rr = (data or {}).get("rows") or []
            apply(r, rr[i] if i < len(rr) else None)

    # ---------- top bar ----------
    def change_layout(self, lay):
        self.qs.setValue("multiview/layout", lay)
        self.qs.sync()
        self.build([p.dir for p in self.panes])

    def change_zoom(self, z):
        self.zoom_lbl.setText(f"{z}%")
        self.qs.setValue("multiview/zoom", z)
        self.qs.sync()
        self.size_canvas()

    def tile_all(self):
        """Every open Hark profile in a pane, panes in equal sizes."""
        dirs = self.open_dirs()
        self.qs.remove(f"multiview/splits/{self.layout_box.currentText()}/{len(dirs)}")
        self.build(dirs)
        log(f"multiview tile all: {len(dirs)} panes ({self.layout_box.currentText()}, {self.zoom.value()}%)")

    def refresh_all(self):
        """Profile list + windows + status + VPN, then add newly opened profiles and drop closed ones."""
        self.ctl.reload_profiles()
        dirs = self.open_dirs()
        cur = [p.dir for p in self.panes]
        alive = [d for d in cur if d in dirs]
        new = alive + [d for d in dirs if d not in alive]
        for p in self.ctl.profiles:
            if p.directory in new:
                self.ctl.vpn_check(p)
        for pane in self.panes:
            pane.hark_tries = 0
            pane.ask_hark()
        if new != cur:
            self.build(new)
        self.refresh_status()
        log(f"multiview refresh: {len(new)} panes")

    def get_notes(self):
        dlg = GetNotesDialog(self)
        if dlg.exec() == QDialog.Accepted:
            ps = [self.ctl.profile(d) for d in dlg.selected()]
            self.ctl.getnote.request_many([p for p in ps if p])
            self.refresh_status()

    def get_covers(self):
        """v1.0.43 Get Covers…: checklist of the open profiles (all ticked), then each one's own Get Cover."""
        if getattr(self.ctl, "cover", None) is None:
            return None
        dlg = GetCoversDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return None
        return self.run_get_covers(dlg.selected())

    def run_get_covers(self, dirs):
        """One Get Cover per profile, through the tile's own get_cover (the strip button's path). A profile that
        is not ready (no live bridge, active tab not a Hark chat), already generating, gone, or raises is skipped
        and reported; it never stops the others. Progress shows on each tile's cover strip."""
        started, skipped = [], []
        for d in dirs:
            p = self.ctl.profile(d)
            name = p.name if p else str(d)
            pane = self.pane_for(d)
            if p is None or pane is None:
                skipped.append((name, "not open"))
                continue
            try:
                res = pane.get_cover()
            except Exception as e:          # one bad profile never blocks the rest
                log(f"get covers {name}: error {e!r}")
                skipped.append((name, f"error: {e}"))
                continue
            rec, err = res if isinstance(res, tuple) and len(res) == 2 else (None, "")
            if err == "duplicate":
                skipped.append((name, "already generating"))
            elif err:
                skipped.append((name, err))
            else:
                started.append(name)
        self.covers_result = {"started": started, "skipped": skipped}
        log(f"get covers: started {started}, skipped {skipped}")
        self.refresh_status()
        tip = f"Last run: {len(started)} started" + (f", {len(skipped)} skipped" if skipped else "")
        self.b_covers.setToolTip("Get Cover for all open profiles at once (each tile shows its own progress)\n" + tip)
        if skipped:
            self.show_covers_report()
        return self.covers_result

    def show_covers_report(self):
        """Non-modal summary of the profiles Get Covers… skipped (the started ones show progress on their tiles)."""
        r = self.covers_result or {"started": [], "skipped": []}
        if self.covers_box is not None:
            self.covers_box.close()
        box = QMessageBox(self)
        box.setWindowTitle("Get Covers")
        box.setIcon(QMessageBox.Warning if not r["started"] else QMessageBox.Information)
        box.setText(f"Get Covers: {len(r['started'])} started, {len(r['skipped'])} skipped")
        box.setInformativeText("\n".join(f"{n}: {why}" for n, why in r["skipped"]))
        box.setStandardButtons(QMessageBox.Ok)
        box.setModal(False)
        box.setWindowModality(Qt.NonModal)
        box.setAttribute(Qt.WA_DeleteOnClose, True)
        box.destroyed.connect(lambda *_: setattr(self, "covers_box", None))
        self.covers_box = box
        box.show()                      # show(), not open(): open() would make it window-modal
        return box

    # ---------- Focus / Show Profile: scroll the tile into view (same size) + highlight it ----------
    def pane_for(self, directory):
        return next((p for p in self.panes if p.dir == directory), None)

    def focus_tile(self, directory):
        """Bring the Multi-View up and highlight THIS profile's tile. A tile off-screen is scrolled into view; nothing
        is resized or re-laid out (an expanded other tile is collapsed back first, the grid as it was). Pressing it
        again restarts the highlight. Returns True when the tile was found."""
        pane = self.pane_for(directory)
        if pane is None:
            log(f"multiview focus {directory}: no tile")
            return False
        if self.expanded is not None and self.expanded is not pane:
            self.toggle_expand(self.expanded)
        if not self.isVisible():
            self.open()
        elif self.isMinimized():
            self.showMaximized()
        if not self.testAttribute(Qt.WA_DontShowOnScreen):
            self.raise_()
            self.activateWindow()
            try:
                chrome.focus_hwnd(int(self.winId()))
            except Exception:
                pass
        before = QRect(pane.mapTo(self.canvas, QPoint(0, 0)), pane.size())
        v0, h0 = self.scroll.verticalScrollBar().value(), self.scroll.horizontalScrollBar().value()
        self.scroll_to(pane)
        after = QRect(pane.mapTo(self.canvas, QPoint(0, 0)), pane.size())
        self.last_focus = {"dir": directory, "before": before, "after": after, "scroll": (v0, self.scroll.verticalScrollBar().value()),
                           "hscroll": (h0, self.scroll.horizontalScrollBar().value())}
        if self.highlight is None:
            self.highlight = TileHighlight(self)
        hl = self.highlight
        QTimer.singleShot(60, lambda: pane in self.panes and hl.start(pane))     # after the docked windows followed
        log(f"multiview focus {directory}: tile {before.width()}x{before.height()}, scroll {v0} -> "
            f"{self.scroll.verticalScrollBar().value()}")
        return True

    def scroll_to(self, pane):
        """Smallest grid scroll that shows the whole tile (its top when it is taller than the view)."""
        vb, hb = self.scroll.verticalScrollBar(), self.scroll.horizontalScrollBar()
        r = QRect(pane.mapTo(self.canvas, QPoint(0, 0)), pane.size())
        vw, vh = self.scroll.viewport().width(), self.scroll.viewport().height()
        y = vb.value()
        if r.top() < y or r.height() > vh:
            y = r.top()
        elif r.bottom() + 1 > y + vh:
            y = r.bottom() + 1 - vh
        x = hb.value()
        if r.left() < x or r.width() > vw:
            x = r.left()
        elif r.right() + 1 > x + vw:
            x = r.right() + 1 - vw
        vb.setValue(max(vb.minimum(), min(vb.maximum(), y)))
        hb.setValue(max(hb.minimum(), min(hb.maximum(), x)))

    def update_title(self):
        n = len(self.panes)
        self.title.setText(f"Live Multi-View Grid ({n} Open Profile{'s' if n != 1 else ''})")

    def refresh_status(self):
        if self.scrolling:
            self._status_pending = True      # v1.0.48: header updates wait until the grid is still (runs at settle)
            return
        for p in self.panes:
            p.refresh()

    # ---------- expand / swap ----------
    def toggle_expand(self, pane):
        self.end_scroll_mode()
        self.expanded = None if self.expanded is pane else pane
        for r in self.rows:
            show_row = self.expanded is None or self.expanded.parent() is r
            r.setVisible(show_row)
        for p in self.panes:
            p.setVisible(self.expanded is None or p is self.expanded)
            p.set_expanded(p is self.expanded)
        self.size_canvas()
        if self.expanded is None:
            self.restore_splits()
        QTimer.singleShot(50, lambda: [p.fit() for p in self.panes])
        self._veil_t.start()
        # the keys go to the pane just expanded / collapsed (its browser was hidden or moved meanwhile)
        QTimer.singleShot(120, lambda: self.focus_pane(pane) if pane in self.panes else None)

    def pane_at(self, g):
        for p in self.panes:
            if p.isVisible() and QRect(p.mapToGlobal(QPoint(0, 0)), p.size()).contains(g):
                return p
        return None

    def drag_hover(self, src, g):
        t = self.pane_at(g)
        for p in self.panes:
            if p is not src:
                p.set_drop_target(p is t)

    def drag_drop(self, src, g):
        for p in self.panes:
            p.set_drop_target(False)
        t = self.pane_at(g) if g is not None else None
        if not t or t is src:
            return
        self.swap(src, t)

    def swap(self, a, b):
        """Swap two panes: their browser windows trade hosts (no window is closed or re-created)."""
        self.end_scroll_mode()
        ha, hb = a.hwnd, b.hwnd
        if ha:
            chrome.reparent(ha, self.dock.park_id)
        if hb:
            chrome.reparent(hb, self.dock.park_id)
        a.dir, b.dir = b.dir, a.dir
        a.hwnd = b.hwnd = None
        a.deadline = b.deadline = time.time() + 25
        if hb:
            a.take(hb)
        if ha:
            b.take(ha)
        a.refresh()
        b.refresh()
        self.save_order()
        log(f"multiview swap: {b.dir} <-> {a.dir}")

    # ---------- upkeep ----------
    def poll(self):
        if self.scrolling:
            return            # v1.0.45: nothing touches the panes mid-scroll; scroll_settled runs the checks once after
        for _ in self._poll_steps():
            pass

    def _poll_steps(self):
        """The grid's upkeep, as steps: v1.0.48 the 700 ms timer runs them a few panes per event-loop pass (the whole
        upkeep took 20-35 ms in one go with 12 panes - a hitch every 700 ms); poll() runs them all at once."""
        panes = list(self.panes)
        for i, p in enumerate(panes):
            if p in self.panes:
                p.poll()
            if i % 4 == 3:
                yield
        pend = getattr(self, "_pending_build", None)
        if pend and not self.any_modal():
            log("multiview: dialog closed, running the deferred re-tile")
            self.build(*pend)
            return
        if self.drop_closed():
            return
        fg = chrome.foreground()
        if fg and any(p.hwnd == fg for p in self.panes):
            self.kb_hwnd = fg            # the pane the user is working in (activated by a click in it)
        yield
        self.clip_popups()
        yield
        self.sync_veils()
        self.sync_bot()
        if time.time() - getattr(self, "_auto_t", 0) > 2 and not self.any_modal():
            self._auto_t = time.time()
            yield
            self.auto_add()

    def _steps(self, name, gen):
        """v1.0.48: run a step generator one step per event-loop pass (dropped when scrolling starts or it is restarted)."""
        self._gens[name] = gen
        self._step(name, gen)

    def _step(self, name, gen):
        if self._gens.get(name) is not gen:
            return
        if self.scrolling:
            self._gens.pop(name, None)
            if name == "status":
                self._status_pending = True
            return
        try:
            next(gen)
        except StopIteration:
            self._gens.pop(name, None)
            return
        except Exception as e:
            self._gens.pop(name, None)
            log(f"multiview {name}: {e}")
            return
        QTimer.singleShot(0, lambda: self._step(name, gen))

    def _poll_tick(self):
        if self.scrolling or "poll" in self._gens:
            return
        self._steps("poll", self._poll_steps())

    def _status_tick(self):
        """t_status / after a scroll: header refresh three panes per event-loop pass (12 panes in one go took ~13 ms)."""
        if self.scrolling:
            self._status_pending = True
            return

        def steps():
            panes = list(self.panes)
            for i in range(0, len(panes), 3):
                for p in panes[i:i + 3]:
                    if p in self.panes:
                        p.refresh()
                yield
        self._steps("status", steps())

    def sync_bot(self):
        """v1.0.18: the running bot is enabled for exactly the profiles shown as tiles right now."""
        try:
            fn = getattr(self.ctl, "set_bot_dirs", None)
            if fn:
                fn({p.dir for p in self.panes if p.hwnd} if self.isVisible() else set())
        except Exception as e:
            log(f"multiview bot sync: {e}")

    def any_modal(self):
        return any(p.modal() for p in self.panes if p.hwnd)

    def drop_closed(self):
        """Panes whose Cent window was closed go at once; the rest re-tile, and the counts update."""
        gone = [p.dir for p in self.panes if p.gone]
        if not gone or self.any_modal():
            return False              # v1.0.44: no re-tiling while a pane's Save As / Open dialog is open
        left = [p.dir for p in self.panes if not p.gone]
        log(f"multiview: closed window(s) dropped {gone}, {len(left)} pane(s) left")
        self.build(left)                       # grid re-arranged for the new count + title "(N Open Profiles)"
        self.ctl.refresh_windows()             # main window Open Profiles count / cards follow
        return True

    def auto_add(self):
        """A Cent profile launched (or a docked one) while the grid is open gets its own pane automatically."""
        cur = [p.dir for p in self.panes]
        new = [p.directory for p in self.ctl.profiles if p.directory not in cur and p.directory not in self.ctl.no_dock
               and (any(not self.dock.has(w[0]) and w[0] not in self.dock.released and chrome.is_window(w[0]) for w in self.ctl.windows.get(p.directory) or [])
                    or self.dock.window_of(p.directory, "park"))]
        if new:
            log(f"multiview auto-add: {new}")
            self.build(cur + new)
