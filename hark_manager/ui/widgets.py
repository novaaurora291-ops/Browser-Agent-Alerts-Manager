import math

from PySide6.QtCore import Qt, QSize, QPropertyAnimation, QEasingCurve, Property, QRectF, QVariantAnimation, QTimer
from PySide6.QtGui import QPainter, QColor, QPixmap, QPainterPath, QPen, QMovie
from PySide6.QtWidgets import (QFrame, QLabel, QHBoxLayout, QPushButton, QWidget, QLineEdit,
                               QAbstractButton, QSizePolicy, QVBoxLayout)

from . import icons
from ..usage import usage_colors
from .style import LIME, ORANGE, GREEN, GRAY, BORDER


def card(alert=False):
    f = QFrame()
    f.setObjectName("cardAlert" if alert else "card")
    return f


def label(text="", obj=None, wrap=False, size=None, bold=False, color=None):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    l.setWordWrap(wrap)
    css = []
    if size:
        css.append(f"font-size:{size}px")
    if bold:
        css.append("font-weight:700")
    if color:
        css.append(f"color:{color}")
    if css:
        l.setStyleSheet(";".join(css))
    return l


def button(text, kind="outline", icon_name=None, icon_size=18):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if icon_name:
        b.setIcon(icons.icon(icon_name, icon_size))
        b.setIconSize(QSize(icon_size, icon_size))
        b.setProperty("hbm_icon", f"{icon_name}:{icon_size}")    # re-drawn in the theme's ink on a switch
    return b


class Dot(QWidget):
    def __init__(self, color=GREEN, d=12):
        super().__init__()
        self.c = QColor(color)
        self.d = d
        self.setFixedSize(d + 2, d + 2)

    def set_color(self, c):
        self.c = QColor(c)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.c)
        p.drawEllipse(1, 1, self.d, self.d)


STATUS_COLORS = {"Running": GREEN, "Needs reply": ORANGE, "Idle": GRAY, "Closed": GRAY, "Unknown": "#B8BDC4"}

_ROBOT = None


def robot_movie():
    """One shared 24x24 looping working-robot GIF (transparent) for every Running status."""
    global _ROBOT
    if _ROBOT is None:
        from ..config import resource_path
        _ROBOT = QMovie(resource_path("hark_manager", "ui", "assets", "working-robot.gif"))
        _ROBOT.setScaledSize(QSize(24, 24))
        _ROBOT.setCacheMode(QMovie.CacheAll)
        _ROBOT.start()
    return _ROBOT


class AlertPulse:
    """Soft pulsing orange border for a card/row whose profile Needs reply. Call _pulse_init() once,
    set_pulse(on) on every refresh, and _paint_pulse() at the end of paintEvent."""
    PULSE_MS = 1600

    def _pulse_init(self, radius=14):
        self._pulse = None
        self._pulse_v = 0.0
        self._pulse_r = radius

    def set_pulse(self, on):
        if on and self._pulse is None:
            a = QVariantAnimation(self)
            a.setStartValue(0.0)
            a.setEndValue(1.0)
            a.setDuration(self.PULSE_MS)
            a.setLoopCount(-1)
            a.valueChanged.connect(self._pulse_tick)
            self._pulse = a
            a.start()
        elif not on and self._pulse is not None:
            self._pulse.stop()
            self._pulse.deleteLater()
            self._pulse = None
            self._pulse_v = 0.0
            self.update()

    def _pulse_tick(self, v):
        self._pulse_v = float(v)
        self.update()

    def _paint_pulse(self):
        if self._pulse is None:
            return
        t = (1 - math.cos(2 * math.pi * self._pulse_v)) / 2      # 0 -> 1 -> 0, smooth
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        r = self._pulse_r
        # faint glow inside the border, strongest at the peak of the pulse
        glow = QColor(ORANGE)
        glow.setAlpha(int(70 * t))
        p.setPen(QPen(glow, 6))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(4, 4, -4, -4), r - 3, r - 3)
        # the border itself breathes between soft and full orange
        c = QColor(ORANGE)
        c.setAlpha(int(110 + 145 * t))
        p.setPen(QPen(c, 2.5))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1.25, 1.25, -1.25, -1.25), r, r)
        p.end()


class StatusLabel(QWidget):
    def __init__(self, status="Idle"):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.dot = Dot(STATUS_COLORS.get(status, GRAY), 13)
        self.robot = QLabel()                  # Running: animated robot in place of the green dot
        self.robot.setFixedSize(24, 24)
        self.robot.setAttribute(Qt.WA_TranslucentBackground, True)
        self.robot.setStyleSheet("background:transparent;")
        self.robot.setToolTip("Running")
        self.robot.hide()
        self.text = QLabel(status)
        self.text.setStyleSheet("font-size:16px")
        h.addWidget(self.dot)
        h.addWidget(self.robot)
        h.addWidget(self.text)
        h.addStretch()
        self._s = None
        self.set_status(status)

    def set_status(self, s):
        if s == self._s:
            return
        self._s = s
        running = s == "Running"
        if running:
            if self.robot.movie() is None:
                self.robot.setMovie(robot_movie())
            self.dot.hide()
            self.robot.show()
        else:
            self.robot.hide()
            self.dot.show()
        self.dot.set_color(STATUS_COLORS.get(s, GRAY))
        self.text.setText(s)
        self.text.setStyleSheet("font-size:16px;" + ("color:#7a4b00;" if s == "Needs reply" else ""))


class Toggle(QAbstractButton):
    """iOS-style switch in the lime theme."""

    def __init__(self, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(66, 34)
        self._pos = 1.0 if checked else 0.0
        self.anim = QPropertyAnimation(self, b"knob", self)
        self.anim.setDuration(140)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self.anim.stop()
        self.anim.setStartValue(self._pos)
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def getpos(self):
        return self._pos

    def setpos(self, v):
        self._pos = v
        self.update()

    knob = Property(float, getpos, setpos)

    def setChecked(self, v):
        super().setChecked(v)
        self._pos = 1.0 if v else 0.0
        self.update()

    def sizeHint(self):
        return QSize(66, 34)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(2, 3, 62, 28)
        from .style import is_dark
        on = QColor(LIME)
        off = QColor("#3A3F46" if is_dark() else "#D5D8DC")
        c = QColor(int(off.red() + (on.red() - off.red()) * self._pos), int(off.green() + (on.green() - off.green()) * self._pos), int(off.blue() + (on.blue() - off.blue()) * self._pos))
        p.setPen(QColor("#4A515B" if is_dark() else "#C4C8CD") if self._pos < .5 else Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(r, 14, 14)
        x = 5 + self._pos * 32
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, 6, 22, 22))


class SearchBox(QLineEdit):
    def __init__(self, placeholder):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self._ic = self.addAction(icons.icon("search", 20), QLineEdit.LeadingPosition)
        self.setMinimumHeight(42)
        self.setStyleSheet("font-size:15px; padding-left:4px")

    def on_theme(self):
        self._ic.setIcon(icons.icon("search", 20))


class Preview(QLabel):
    """Rounded browser preview; shows the live window capture or a placeholder."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.pm = None
        self.placeholder = "Closed"

    def set_png(self, data, placeholder="Closed"):
        self.placeholder = placeholder
        if data:
            pm = QPixmap()
            pm.loadFromData(data)
            self.pm = pm
        else:
            self.pm = None
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 9, 9)
        p.setClipPath(path)
        from .style import is_dark
        dk = is_dark()
        p.fillRect(r, QColor("#23282E" if dk else "#EEF0F2"))
        if self.pm and not self.pm.isNull():
            s = self.pm.scaled(int(r.width()), int(r.height()), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap(int(r.x()), int(r.y()), s, 0, 0, int(r.width()), int(r.height()))
        else:
            # browser chrome placeholder like the mock-up
            p.fillRect(QRectF(r.x(), r.y(), r.width(), 26), QColor("#2F353D" if dk else "#E2E5E8"))
            for i in range(3):
                p.setBrush(QColor("#9AA0A6"))
                p.setPen(Qt.NoPen)
                p.drawEllipse(QRectF(r.x() + 10 + i * 11, r.y() + 9, 7, 7))
            pm = icons.pixmap("browser", 64, "#A9AFB6")
            p.drawPixmap(int(r.center().x() - 32), int(r.center().y() - 26), pm)
            p.setPen(QColor("#A8AFB8" if dk else "#7d838b"))
            p.drawText(QRectF(r.x(), r.center().y() + 40, r.width(), 22), Qt.AlignCenter, self.placeholder)
        p.setClipping(False)
        p.setPen(QColor("#2F353D" if dk else BORDER))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 9, 9)


class IconLabel(QLabel):
    def __init__(self, name, size=26, color=None):
        super().__init__()
        self.setPixmap(icons.pixmap(name, size, color))
        self.setFixedSize(size + 4, size + 4)


class VpnBadge(QFrame):
    """One badge for a profile's VPN, read by its own bridge: 'VPN on · US' (green) / 'VPN off' / 'VPN unknown'.
    v1.0.37: the badge has ONE fixed width (the width of 'VPN on · US (hide.me)'); a longer text ends in '…' and the full
    text is the first line of the tooltip. So the header (Open card, list row, Multi-View tile) never grows, shrinks
    or shifts when the VPN state changes."""
    STYLES = {"on": ("#EAF8D2", "#1F7A1F", "#1F7A1F"), "off": ("#F0F2F4", "#2B3036", "#2B3036"),
              "unknown": ("#F0F2F4", "#2B3036", "#5B616B"), "noinet": ("#FDE8E8", "#B42318", "#B42318"),
              # v1.0.36 VPN fallback: running (amber) / failed (red)
              "fbrun": ("#FFF4DB", "#8A5300", "#B26A00"), "fbfail": ("#FDE8E8", "#B42318", "#B42318"),
              # v1.0.39 US lock: the exit country is not United States (red, like no internet)
              "notus": ("#FDE8E8", "#B42318", "#B42318"),
              # v1.0.39 kill switch: every VPN failed, traffic blocked on purpose (red)
              "blocked": ("#FDE8E8", "#B42318", "#B42318")}
    BLOCKED_TEXT = "VPN failed · traffic blocked"
    BLOCKED_TIP = ("Kill switch ON: the VPN could not be switched to a proven United States connection (hide.me USA failed and "
                   "Browsec did not pass the US + internet test), so this profile's traffic is BLOCKED on purpose - nothing is "
                   "sent from your real IP. The Hark tabs are paused (blank) and come back as soon as a VPN works. WebRTC is "
                   "limited to the proxy. Press ↻ to try again now (hide.me USA, then Browsec); the automatic retry runs every 10 minutes.")
    NOINET_TIP = "Browsec says connected, but nothing loads through its server."
    WIDTH_TEXT = "VPN on · US (hide.me)"        # v1.0.37: the badge text area is always exactly this wide
    WIDTH_ALSO = ("Reconnecting Browsec…", "Fallback VPN failed", "VPN failed · traffic blocked")   # ...or the widest of these (each fits uncut)
    REFRESH_HINT = "Press ↻ to check again (it fixes the VPN automatically if needed)."

    # v1.0.34: what each short reason means (tooltip)
    WHY = {"Proxy not answering": "A VPN proxy is set in this profile, but the IP check through it got no answer (VPN server slow or not connected).",
           "Check timed out": "This profile's Hark Bridge extension did not answer the VPN check in time.",
           "Extension not connected": "No VPN report from this profile's Hark Bridge extension in the last 90 s (not running yet, or the profile needs Stop + Play).",
           "Extension updating": "This profile still runs an older bridge script; it is reloading itself.",
           "Proxy API error": "Cent did not let the extension read the proxy setting.",
           "Browser closed": "This profile's browser is not running.",
           "Check failed": "The VPN check in the extension failed.",
           "Not verified": "The extension could not verify the VPN.",
           "No Hark tab to check": "The extension's own proxy check failed and no hark.com tab is open in this profile to test real page traffic. Open Hark in this profile, then press ↻."}

    def __init__(self, size=14):
        super().__init__()
        self.setObjectName("vpnBadge")
        h = QHBoxLayout(self)
        h.setContentsMargins(9, 3, 11, 3)
        h.setSpacing(5)
        self.ic = QLabel()
        self.tx = QLabel()
        self.tx.setTextFormat(Qt.PlainText)
        self.tx.setWordWrap(False)
        self.sz = size
        from PySide6.QtGui import QFont, QFontMetrics
        f = QFont(self.tx.font())
        f.setPixelSize(size)
        f.setWeight(QFont.DemiBold)
        self._fm = QFontMetrics(f)
        self.text_w = max(self._fm.horizontalAdvance(t) for t in (self.WIDTH_TEXT,) + self.WIDTH_ALSO) + 4
        self.tx.setFixedWidth(self.text_w)
        self.ic.setFixedSize(size + 4, size + 4)
        h.addWidget(self.ic)
        h.addWidget(self.tx)
        self.state = None
        self.full_text = ""
        self.listeners = []                   # called with (state, info) on every change
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.set_state("unknown", "")

    def text(self):
        """The badge's full text (the label shows it elided to the fixed width)."""
        return self.full_text

    def _set_text(self, text):
        self.full_text = text
        shown = self._fm.elidedText(text, Qt.ElideRight, self.text_w - 2)
        self.tx.setText(shown)
        return shown != text

    def set_checking(self, on, text="VPN checking…"):
        """v1.0.34: while its refresh icon checks the VPN the badge says so; the answer replaces it."""
        self._checking = bool(on)
        if on:
            self.state = None
            self.setStyleSheet(f"QFrame#vpnBadge{{background:#F0F2F4;border-radius:12px;}}"
                               f"QLabel{{color:#2B3036;font-size:{self.sz}px;font-weight:600;background:transparent;}}")
            self._set_text(text)
            self.setToolTip("Checking this profile's VPN (a real page load; fixes it automatically if needed)")
        else:
            self.set_state(*getattr(self, "_last", ("unknown", "", "")))

    def set_state(self, state, info, who=""):
        if getattr(self, "_checking", False):
            self._last = (state, info, who)           # shown when the check ends
            return
        text = {"on": f"VPN on · {info}" if info else "VPN on", "off": "VPN off",
                "noinet": "VPN · No internet",
                "notus": "VPN · Not US",
                "blocked": self.BLOCKED_TEXT,
                "fbrun": info or "Switching VPN…",           # v1.0.37: the step alone (the shield says VPN)
                "fbfail": info if (info or "").startswith("Fallback VPN failed (") else "Fallback VPN failed"}.get(state, f"VPN ? · {info}" if info else "VPN unknown")
        bg, fg, icol = self.STYLES.get(state, self.STYLES["unknown"])
        if (state, text) != self.state:
            self.state = (state, text)
            self.setStyleSheet(f"QFrame#vpnBadge{{background:{bg};border-radius:12px;}}"
                               f"QLabel{{color:{fg};font-size:{self.sz}px;font-weight:600;background:transparent;}}")
            from .style import is_dark, adapt_color
            self.ic.setPixmap(icons.pixmap("shield", self.sz + 2, adapt_color(icol, "text") if is_dark() else icol))
            self._set_text(text)
        self._last = (state, info, who)
        fb1 = state == "on" and "hide.me" in (info or "")
        tip = {"on": (f"Fallback VPN hide.me connected · {info.replace('(hide.me)', '').strip() or 'country ?'} "
                      "(Browsec had no internet). Press ↻ to try Browsec again: if Browsec works it stays on Browsec, "
                      "else hide.me comes back.") if fb1 else
               f"Browsec connected · public IP country {info} (checked from this profile)" if info else
               "Connected, country check blocked: pages load through the VPN in this profile, but the IP-country services did not answer. " + self.REFRESH_HINT,
               "noinet": self.NOINET_TIP + " " + self.REFRESH_HINT,
               "notus": (f"Exit country is {(info or '?').replace('(hide.me)', '').strip() or '?'}{' through hide.me' if 'hide.me' in (info or '') else ''}, "
                         "not United States (checked from this profile). The VPN location is locked to United States: "
                         "recovery switches it back (Browsec on United States, else hide.me USA). " + self.REFRESH_HINT),
               "off": "No VPN proxy is on in this profile (confirmed)",
               "blocked": self.BLOCKED_TIP + (f"\nLast attempt: {info}" if info else ""),
               "fbrun": f"Automatic VPN fix running in this profile: {info}",
               "fbfail": (f"{info}: hide.me could not connect to USA (or did not exit in the US). The VPN location is locked to "
                          "United States, so no other country (Netherlands / Switzerland) is used. ") if "US unavailable" in (info or "") else
                         f"{info}: the VPN could not be fixed. See the profile's recovery log (••• > Open recovery log). "
                         "The next automatic try is after 10 minutes; press ↻ to try now."}.get(
            state, f"VPN status not verified: {info}. {self.WHY.get(info, '')} {self.REFRESH_HINT}".replace("  ", " "))
        self.setToolTip(text + "\n" + tip)
        self.setAccessibleName(f"VPN badge {who}: {text}".strip())
        for f in list(getattr(self, "listeners", [])):
            try:
                f(state, info)
            except Exception:
                pass

    def on_theme(self):
        self.state = None
        self.set_state(*getattr(self, "_last", ("unknown", "", "")))


def clear_layout_widgets(lay):
    """Empty a layout that is rebuilt (cards, rows, the Needs reply list) without ever making a widget a window.

    Never w.setParent(None) here. A widget added to the layout of a visible parent is shown by Qt LATER, through a
    queued call (_q_showIfNotHidden). When the list is rebuilt twice before the event loop runs it (two bridge
    reports / ctl.changed in a row), the first rebuild's widget was already parentless when that queued show came:
    Qt showed it as a top-level window of its own, captioned with the app name -> the blank "Hark Browser Manager"
    window that flashed over the Live Multi-View and the hosted Hark chats / video previews, a new one each time.
    hide() first (an explicitly hidden widget is skipped by that queued show), keep the parent, delete later."""
    while lay.count():
        it = lay.takeAt(0)
        x = it.widget()
        if x is not None:
            x.hide()
            x.deleteLater()



class VpnRefreshButton(QPushButton):
    """The small refresh icon next to a VPN badge; v1.0.37: the ONLY VPN control in the header. A click runs the same
    logic as the automatic watcher, now (Controller.vpn_refresh -> Fallback.start_check): a fresh VPN look + a real
    internet test; no internet -> Browsec reconnect once, then hide.me (Settings > VPN > Auto fallback VPN; the
    10-minute limit does not apply to a click). On hide.me a click first tries Browsec again (stays on Browsec when it
    works, else back to hide.me). The icon spins until the run is over; the badge shows each step."""
    TIMEOUT = 60.0          # a read-only look (browser / bridge not reachable)
    RUN_TIMEOUT = 900.0     # a whole fix run (test, reconnect, hide.me, a profile restart) ends long before this
    TIP = "Check VPN (auto-fixes if needed)"

    def __init__(self, ctl, profile, badge, size=14):
        super().__init__()
        self.ctl, self._prof, self.badge, self.sz = ctl, profile, badge, size
        self.setObjectName("vpnRefresh")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size + 12, size + 12)
        self.setFlat(True)
        self.setStyleSheet("QPushButton#vpnRefresh{border:0;background:transparent;border-radius:6px;}"
                           "QPushButton#vpnRefresh:hover{background:#EAF8D2;}")
        self.setToolTip(self.TIP)
        self.setAccessibleName("Check VPN")
        self.t0 = 0.0
        self.angle = 0
        self.checks = 0                      # test hook: clicks that started (or joined) a check
        self._t = None                       # the spinner timer, made on the first click only (most buttons never spin)
        self._paint()
        self.clicked.connect(self.refresh)

    def profile(self):
        return self._prof() if callable(self._prof) else self._prof

    def busy(self):
        return self._t is not None and self._t.isActive()

    def _paint(self):
        from PySide6.QtGui import QIcon, QTransform
        pm = icons.pixmap("refresh", self.sz, "#5B616B")
        if self.angle:
            pm = pm.transformed(QTransform().rotate(self.angle), Qt.SmoothTransformation)
            pm = pm.copy((pm.width() - self.sz) // 2, (pm.height() - self.sz) // 2, self.sz, self.sz)
        self.setIcon(QIcon(pm))
        self.setIconSize(QSize(self.sz, self.sz))

    def refresh(self):
        p = self.profile()
        if p is None or self.busy():
            return
        self.run = None
        rec = getattr(self.ctl, "recover", None)
        if rec is not None and getattr(self.ctl, "recovery", None) is not None:
            # v1.0.38: a VISIBLE recovery of what the VPN needs: 1 bridge -> 2 Hark tab -> 3 VPN check + fix, each step in
            # front in that profile's window; the step list shows where it stands (RecoveryToast)
            import time as _time
            self.t0 = _time.time()
            self.run = rec(p, "vpn", True)
            RecoveryToast.show_for(self.ctl, p.directory)
        else:
            self.t0 = self.ctl.vpn_refresh(p)
        self.checks += 1
        self.badge.set_checking(True)
        self.setEnabled(False)
        self.setToolTip("Checking the VPN… (fixes it automatically if needed)")
        if self._t is None:
            self._t = QTimer(self)
            self._t.setInterval(60)
            self._t.timeout.connect(self._tick)
        self._t.start()

    def _done(self, p):
        import time as _time
        run = getattr(self, "run", None)
        if run is not None:
            return run.done or _time.time() - self.t0 > self.RUN_TIMEOUT
        f = getattr(self.ctl, "vpn_refresh_done", None)
        if f is not None:
            return f(p, self.t0, self.TIMEOUT) or _time.time() - self.t0 > self.RUN_TIMEOUT
        return self.ctl.vpn_answered(p, self.t0) or _time.time() - self.t0 > self.TIMEOUT

    def _tick(self):
        p = self.profile()
        self.angle = (self.angle + 30) % 360
        self._paint()
        if p is None or self._done(p):
            self._t.stop()
            self.angle = 0
            self._paint()
            self.setEnabled(True)
            self.setToolTip(self.TIP)
            self.badge.set_checking(False)
            if p is not None:
                self.badge.set_state(*self.ctl.vpn(p), who=p.name)
            return
        # a fix step is running (reconnect, hide.me, back to Browsec): the badge shows that step instead of "checking"
        step = getattr(self.ctl, "vpn_fix_step", None)
        if step is not None and getattr(self.badge, "_checking", False) and step(p):
            self.badge.set_checking(False)
            self.badge.set_state(*self.ctl.vpn(p), who=p.name)


class RecoveryButton(QPushButton):
    """v1.0.38 the profile's own Refresh = master recovery: ONE click checks the whole profile and fixes what it can,
    in front of the user (1 bridge -> 2 Hark -> 3 VPN -> 4 usage + status -> 5 refresh; Controller.recover). compact = the
    icon alone (Multi-View tile header, fixed size); else 'Refresh' with the icon (Open card / list row). A click while a
    run is going follows it (shows its step list)."""
    TIP = "Refresh profile: check + fix everything (bridge, Hark, VPN, status) in front of you"

    def __init__(self, ctl, profile, compact=False):
        super().__init__("" if compact else "  Refresh")
        self.ctl, self._prof, self.compact = ctl, profile, compact
        self.setObjectName("recBtn" if compact else "outline")
        self.setCursor(Qt.PointingHandCursor)
        self.sz = 20 if compact else 18
        if compact:
            self.setFixedSize(38, 34)
            self.setFlat(True)
            self.setStyleSheet("QPushButton#recBtn{border:0;background:transparent;border-radius:8px;}"
                               "QPushButton#recBtn:hover{background:#EAF8D2;}")
        else:
            self.setMinimumHeight(40)
            self.setFixedWidth(124)
        self.setToolTip(self.TIP)
        self.angle = 0
        self.run = None
        self.clicks = 0                     # test hook
        self._t = QTimer(self)
        self._t.setInterval(80)
        self._t.timeout.connect(self._tick)
        self._paint()
        p = self.profile()
        self.setAccessibleName(f"Refresh profile {p.name}" if p is not None else "Refresh profile")
        self.clicked.connect(self.start)

    def profile(self):
        return self._prof() if callable(self._prof) else self._prof

    def busy(self):
        return self.run is not None and not self.run.done

    def _paint(self):
        from PySide6.QtGui import QIcon, QTransform
        pm = icons.pixmap("recover", self.sz, "#2B3036")
        if self.angle:
            pm = pm.transformed(QTransform().rotate(self.angle), Qt.SmoothTransformation)
            pm = pm.copy((pm.width() - self.sz) // 2, (pm.height() - self.sz) // 2, self.sz, self.sz)
        self.setIcon(QIcon(pm))
        self.setIconSize(QSize(self.sz, self.sz))

    def start(self):
        p = self.profile()
        rec = getattr(self.ctl, "recover", None)
        if p is None or rec is None:
            return
        self.clicks += 1
        self.run = rec(p, "master", True)
        RecoveryToast.show_for(self.ctl, p.directory)
        self._t.start()
        self._tick()

    def _tick(self):
        r = self.run
        if r is None:
            self._t.stop()
            return
        if r.done:
            self._t.stop()
            self.angle = 0
            self._paint()
            if not self.compact:
                self.setText("  Refresh")
            self.setToolTip(f"Last Refresh {r.overall()}: {r.status_text()}\n{self.TIP}")
            return
        self.angle = (self.angle + 30) % 360
        self._paint()
        if not self.compact:
            self.setText(f"  {max(r.cur, 0) + 1}/{len(r.rows)}…")
        self.setToolTip(r.status_text())


class RecoveryToast(QFrame):
    """v1.0.38 the step list of a running Refresh recovery, readable while the profile's browser window is in front:
    a small always-on-top panel at the bottom right of the screen ('1/5 Checking bridge… OK', '3/5 Checking VPN…
    FAILED: …'). It closes itself a few seconds after a good run; after a failure it stays until closed. One panel
    for the whole Manager: it follows the run started last (or the header Refresh of all profiles)."""
    COLORS = {"OK": "#1F7A1F", "FIXED": "#1F7A1F", "FAILED": "#B42318", "WARN": "#8A5300", "WAIT": "#5B616B",
              "RUN": "#1F5FBF", "": "#1F5FBF", "SKIPPED": "#5B616B", "WAITING": "#5B616B"}
    _inst = None

    @classmethod
    def show_for(cls, ctl, directory=None, all_run=False):
        t = cls._inst
        try:
            if t is None:
                t = cls._inst = cls(ctl)
        except RuntimeError:
            t = cls._inst = cls(ctl)
        t.follow(directory, all_run)
        return t

    def __init__(self, ctl):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.ctl = ctl
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setObjectName("recToast")
        self.setStyleSheet("QFrame#recToast{background:white;border:2px solid #9BEA2C;border-radius:12px;}"
                           "QLabel{background:transparent;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 10, 12, 12)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.title = QLabel("")
        self.title.setStyleSheet("font-size:15px;font-weight:700;color:#14181D;")
        top.addWidget(self.title, 1)
        self.b_log = QPushButton("Open log")
        self.b_log.setObjectName("link")
        self.b_log.setCursor(Qt.PointingHandCursor)
        self.b_log.setStyleSheet("QPushButton{border:0;color:#1F5FBF;font-size:13px;background:transparent;}")
        self.b_log.clicked.connect(self.open_log)
        top.addWidget(self.b_log)
        self.b_x = QPushButton("✕")
        self.b_x.setFixedSize(26, 26)
        self.b_x.setCursor(Qt.PointingHandCursor)
        self.b_x.setStyleSheet("QPushButton{border:0;font-size:14px;color:#5B616B;background:transparent;}"
                               "QPushButton:hover{background:#F0F2F4;border-radius:6px;}")
        self.b_x.setAccessibleName("Close step list")
        self.b_x.clicked.connect(self.hide)
        top.addWidget(self.b_x)
        v.addLayout(top)
        self.body = QLabel("")
        self.body.setTextFormat(Qt.RichText)
        self.body.setWordWrap(True)
        self.body.setStyleSheet("font-size:13px;color:#2B3036;")
        self.body.setMinimumWidth(420)
        self.body.setMaximumWidth(520)
        v.addWidget(self.body)
        self.dir, self.all_run, self.done_at = None, False, 0.0
        self.texts = []
        self._t = QTimer(self)
        self._t.setInterval(300)
        self._t.timeout.connect(self.update_view)

    def follow(self, directory, all_run=False):
        self.dir, self.all_run, self.done_at = directory, all_run, 0.0
        self.update_view()
        self._place()
        self.show()
        self.raise_()
        self._t.start()

    def _place(self):
        from PySide6.QtGui import QGuiApplication
        self.adjustSize()
        scr = QGuiApplication.primaryScreen()
        if scr is None:
            return
        g = scr.availableGeometry()
        self.move(g.right() - self.width() - 24, g.bottom() - self.height() - 24)

    def _row_html(self, line, state):
        import html
        c = self.COLORS.get(state, "#2B3036")
        return f"<div style='color:{c};margin:1px 0'>{html.escape(line)}</div>"

    def update_view(self):
        import time as _time
        rec = getattr(self.ctl, "recovery", None)
        if rec is None:
            return
        rows, title, done, failed = [], "", True, False
        if self.all_run and rec.all is not None:
            ar = rec.all
            title = f"Refresh all profiles ({len(ar.dirs)})" + ("" if ar.done else "…")
            for name, state, text in ar.summary():
                rows.append((f"{name}: {state}" + (f" — {text}" if text else ""), state if state in self.COLORS else ""))
            cur = rec.run_for(ar.cur) if ar.cur else None
            if cur is not None and not cur.done:
                rows.append(("", ""))
                rows += [("   " + ln, cur.rows[i]["state"] or "RUN") for i, ln in
                         ((i, cur.line(i)) for i in range(len(cur.rows))) if cur.rows[i]["state"] or i == cur.cur]
            done = ar.done and not (self.ctl.fr or {}).get("running")
            failed = any(s == "FAILED" for _n, s, _t in ar.summary())
        else:
            r = rec.run_for(self.dir) if self.dir else None
            if r is None:
                return
            title = f"Refresh {r.name}" + (" (VPN)" if r.kind == "vpn" else "") + (f" — {r.overall()}" if r.done else "…")
            for i, row in enumerate(r.rows):
                if row["state"] or i == r.cur:
                    rows.append((r.line(i), row["state"] or "RUN"))
            done, failed = r.done, r.overall() == "FAILED"
        self.title.setText(title)
        self.texts = [title] + [ln for ln, _s in rows if ln]
        self.body.setText("".join(self._row_html(ln, s) if ln else "<div>&nbsp;</div>" for ln, s in rows))
        self.setAccessibleName("Refresh steps: " + "; ".join(self.texts))
        self._place()
        if done:
            if not self.done_at:
                self.done_at = _time.time()
            if not failed and _time.time() - self.done_at > 12:
                self._t.stop()
                self.hide()
        else:
            self.done_at = 0.0

    def open_log(self):
        rec = getattr(self.ctl, "recovery", None)
        d = self.dir
        if self.all_run and rec is not None and rec.all is not None:
            d = rec.all.cur or (rec.all.dirs[-1] if rec.all.dirs else None)
        p = self.ctl.profile(d) if d else None
        if p is not None:
            open_recovery_log(self.ctl, p)


def open_recovery_log(ctl, p):
    """Open this profile's recovery log (created empty when nothing ran yet) in the system's text viewer."""
    import os
    path = ctl.recover_log_path(p)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            with open(path, "a", encoding="utf-8") as f:
                f.write("")
        os.startfile(path)                       # Windows: the default .log / text viewer
    except Exception as e:
        from .. import config
        config.log(f"open recovery log {path}: {e}")
    return path


class UsagePopup(QFrame):
    """Click popup of a usage badge: 'Hark usage', daily / monthly remaining with their reset times, Last checked."""

    def __init__(self, lines, parent=None):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("usagePop")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setStyleSheet("QFrame#usagePop{background:white;border:1px solid #D5D9DE;border-radius:12px;}"
                           "QLabel{background:transparent;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 18, 14)
        v.setSpacing(2)
        t = QLabel("Hark usage")
        t.setStyleSheet("font-size:16px;font-weight:700;color:#14181D;")
        v.addWidget(t)
        self.texts = ["Hark usage"]
        for main, sub in lines:
            v.addSpacing(6)
            a = QLabel(main)
            a.setStyleSheet("font-size:16px;font-weight:600;color:#14181D;")
            b = QLabel(sub)
            b.setStyleSheet("font-size:14px;color:#5B616B;")
            v.addWidget(a)
            v.addWidget(b)
            self.texts += [main, sub]
        self.setAccessibleName("Hark usage: " + "; ".join(self.texts[1:]))


class UsageBadge(QPushButton):
    """A profile's Hark usage, read by its own bridge. full: 'Daily 55% • Monthly 81% left' (Profiles card, whole
    width); compact: 'D 55% • M 81% left' (Multi-View header). 'Usage —' when there is no reading.
    Click: popup with both remaining values, both reset times and Last checked."""

    def __init__(self, compact=False):
        super().__init__()
        self.compact = compact
        self.setObjectName("usageBadge")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.store, self.tag, self.who = None, "", ""
        self.popup = None
        if not compact:
            self.setIcon(icons.icon("gauge", 18, "#2B3036"))
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setMinimumHeight(32)
        else:
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.setFixedHeight(30)
        self.clicked.connect(self.show_popup)
        self._style = None

    def set_usage(self, store, tag, who=""):
        self.store, self.tag, self.who = store, tag, who
        text = store.compact_text(tag) if self.compact else store.card_text(tag)
        d, m = store.left(tag)
        bg, fg = usage_colors(d, m)
        style = (f"QPushButton#usageBadge{{background:{bg};color:{fg};border:none;border-radius:{12 if self.compact else 10}px;"
                 f"font-size:{14 if self.compact else 15}px;font-weight:700;padding:{'3px 12px' if self.compact else '4px 12px'};"
                 f"text-align:{'center' if self.compact else 'left'};}}QPushButton#usageBadge:hover{{border:1px solid #9BEA2C;}}")
        if style != self._style:
            self._style = style
            self.setStyleSheet(style)
        if self.text() != text:
            self.setText(text)
        lines = store.details(tag)
        self.setToolTip("\n".join(f"{a}: {b}" for a, b in lines))
        self.setAccessibleName(f"Usage {who}: {text}".strip())

    def on_theme(self):
        self._style = None
        if self.store:
            self.set_usage(self.store, self.tag, self.who)

    def show_popup(self, *_):
        if self.store is None:
            return
        try:
            self.popup = UsagePopup(self.store.details(self.tag), self.window())
            self.popup.adjustSize()
            g = self.mapToGlobal(self.rect().bottomLeft())
            self.popup.move(g.x(), g.y() + 4)
            self.popup.show()
        except Exception as e:
            from ..config import log
            log(f"usage popup: {e!r}")
