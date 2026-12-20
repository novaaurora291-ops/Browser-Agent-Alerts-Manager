import os
import time

import threading

from PySide6.QtCore import Qt, Signal, QTimer, QEvent, QRect, QRectF, QObject, QPointF, QPoint, QSize
from PySide6.QtGui import QPainter, QPainterPath, QPen, QColor, QBrush, QGuiApplication, QCursor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QComboBox, QPushButton,
                               QScrollArea, QFrame, QMenu, QInputDialog, QButtonGroup, QLineEdit, QMessageBox,
                               QSizePolicy, QFileDialog, QRubberBand, QDialog, QGraphicsDropShadowEffect)

from .. import frame_guard
from . import icons
from .widgets import card, label, button, StatusLabel, Toggle, SearchBox, Preview, IconLabel, Dot, VpnBadge, AlertPulse, clear_layout_widgets, UsageBadge, VpnRefreshButton
from .widgets import RecoveryButton, RecoveryToast, open_recovery_log
from .style import ORANGE, GREEN, GRAY
from .. import config, notify, multiselect
from .. import profile_filter as pf
from ..project_notes import last_used_text
from ..usage import usage_colors
from ..core import EXT_VERSION as EXT_VER
from .. import chrome as chrome_mod


def ago(ts):
    d = time.time() - ts
    if d < 60:
        return "Just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        h = int(d // 3600)
        return f"{h} hr ago"
    if d < 172800:
        return "Yesterday"
    return time.strftime("%b %d", time.localtime(ts))


# ======================= Profiles =======================
BADGE = {   # result pill on a card: (background, text colour)
    "limit": ("#FDE2E0", "#C62828"), "ready": ("#DDF5D0", "#1E7B1E"), "ok": ("#EAF8D2", "#2E6B00"),
    "run": ("#E6F0FF", "#1F5FBF"), "fail": ("#FDE2E0", "#C62828"), "info": ("#EEF0F2", "#4A5058"),
}


RECOVERY_WAIT = 60       # Refresh recovery: seconds to wait for the fresh bridge heartbeat after the toggle

def name_tip(p, extra=""):
    """v1.0.40: a profile name's tooltip ('C3 · was <old name> · email'); plain name for objects without it."""
    f = getattr(p, "name_tip", None)
    return f(extra) if callable(f) else (getattr(p, "name", "") + (f" \u00b7 {extra}" if extra else ""))


class Selectable:
    """Drag-select / click-select / right-click for a profile card or row (the page owns the selection)."""

    def _make_result_row(self):
        self.res = QWidget()
        rh = QHBoxLayout(self.res)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setSpacing(8)
        self.badge = QLabel()
        self.badge_sub = QLabel()
        self.badge_sub.setStyleSheet("font-size:13px;color:#5B616B")
        self.badge_sub.setMinimumWidth(0)
        self.badge_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        rh.addWidget(self.badge)
        rh.addWidget(self.badge_sub, 1)
        self.res.setVisible(False)
        return self.res

    def show_result(self):
        r = self.page.results.get(self.p.directory)
        if not r:
            self.res.setVisible(False)
            return
        kind, text, sub = r
        bg, fg = BADGE.get(kind, BADGE["info"])
        self.badge.setText(text)
        self.badge.setAccessibleName(f"Result {self.p.name}: {text}")
        self.badge.setStyleSheet(f"background:{bg};color:{fg};border-radius:7px;padding:3px 9px;font-size:14px;font-weight:600")
        self.badge_sub.setText(sub)
        self.badge_sub.setAccessibleName(f"Result detail {self.p.name}: {sub}")
        self.badge.setToolTip(f"{text}: {sub}" if sub else text)        # the exact reason, also when the card cuts it
        self.badge_sub.setToolTip(f"{text}: {sub}" if sub else text)
        self.res.setVisible(True)

    def selected(self):
        return self.p.directory in getattr(self.page, "selected", ())

    def _a11y(self):
        self.setAccessibleName(f"Profile card {self.p.name}" + (" (selected)" if self.selected() else ""))

    def _make_sel_cells(self):
        """Checkbox + row number (1-based, the visible order) at the start of a row / card."""
        self.cb = CheckBox()
        self.num = QLabel("")
        self.num.setObjectName("rowNum")
        self.num.setStyleSheet("QLabel#rowNum{font-size:16px;color:#8A9099;background:transparent;}")
        self.num.setFixedWidth(26)
        self.num.setAlignment(Qt.AlignCenter)
        return self.cb, self.num

    def update_sel(self):
        sel = self.selected()
        if getattr(self, "cb", None) is not None:
            self.cb.set_state(sel)
            self.cb.setAccessibleName(f"Select {self.p.name}" + (" (checked)" if sel else ""))
            n = self.page.sel.number(self.p.directory) if hasattr(self.page, "sel") else 0
            self.num.setText(str(n) if n else "")

    def _on_cb(self, pos):
        cb = getattr(self, "cb", None)
        if cb is None or not cb.isVisible():
            return False
        r = QRect(cb.mapTo(self, QPoint(0, 0)), cb.size()).adjusted(-10, -10, 10, 10)
        return r.contains(pos)

    # the card takes the press itself: if it fell through to the page, the page would treat it as a
    # click on empty space (clearing the selection / losing Ctrl+click). Buttons on it (Play, star, •••)
    # take their own press, so they never start a drag.
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and hasattr(self.page, "drag_press"):
            self.page.drag_press(e.globalPosition().toPoint(), self, e.modifiers(), self._on_cb(e.position().toPoint()))
            e.accept()
            return
        if e.button() == Qt.RightButton:
            e.accept()          # right-click never changes a group selection that includes this card
            return
        QFrame.mousePressEvent(self, e)

    def mouseMoveEvent(self, e):
        if getattr(self.page, "_drag", None):
            self.page.drag_move(e.globalPosition().toPoint())
            e.accept()
            return
        QFrame.mouseMoveEvent(self, e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and hasattr(self.page, "drag_release"):
            self.page.drag_release(e.globalPosition().toPoint())
            e.accept()
            return
        QFrame.mouseReleaseEvent(self, e)

    def contextMenuEvent(self, e):
        if not hasattr(self.page, "selection_menu"):
            return
        if not self.selected():
            self.page.set_selection({self.p.directory}, anchor=self.p.directory)
        e.accept()
        self.page.selection_menu(e.globalPos())


LIME_SEL = "#F4FCE8"     # a selected row / card (soft lime)


class CheckBox(QWidget):
    """Row / master checkbox drawn like the mock-up: white box, lime box with a check, lime box with '–' (some
    rows selected). A row checkbox never takes the mouse itself: the row sees the press, so a drag may start on it."""
    clicked = Signal()

    def __init__(self, master=False, size=22):
        super().__init__()
        self.state = "none"
        self.master = master
        self.setFixedSize(size, size)
        if master:
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def set_state(self, st):
        st = {True: "all", False: "none"}.get(st, st)
        if st != self.state:
            self.state = st
            self.update()

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if self.master and e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(2, 2, -2, -2)
        if self.state == "none":
            p.setPen(QPen(QColor("#9AA0A8"), 1.6))
            p.setBrush(QColor("white"))
            p.drawRoundedRect(QRectF(r), 4, 4)
            return
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#9BEA2C"))
        p.drawRoundedRect(QRectF(r), 4, 4)
        pen = QPen(QColor("#111418"), 2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        w, h = r.width(), r.height()
        x0, y0 = r.x(), r.y()
        if self.state == "partial":
            p.drawLine(QPointF(x0 + w * 0.27, y0 + h / 2), QPointF(x0 + w * 0.73, y0 + h / 2))
        else:
            path = QPainterPath(QPointF(x0 + w * 0.24, y0 + h * 0.52))
            path.lineTo(QPointF(x0 + w * 0.43, y0 + h * 0.71))
            path.lineTo(QPointF(x0 + w * 0.77, y0 + h * 0.31))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)


class UsagePill(QFrame):
    """Closed tab 'Usage left', compact like the mock-up: sun 'D 96%' + calendar 'M 0%' (left %), coloured by the
    same rule as the Open card's badge; '—' without a saved reading."""

    def __init__(self):
        super().__init__()
        self.setObjectName("closedUsage")
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 3, 9, 3)
        h.setSpacing(4)
        self.i_d, self.t_d, self.i_m, self.t_m = QLabel(), QLabel(), QLabel(), QLabel()
        self.dash = QLabel("\u2014")
        for x in (self.i_d, self.t_d):
            h.addWidget(x)
        h.addSpacing(8)
        for x in (self.i_m, self.t_m, self.dash):
            h.addWidget(x)
        self._text = "\u2014"

    def text(self):
        return self._text

    def set_values(self, d, m, bg, fg):
        self._text = f"D {d}% \u00b7 M {m}%"
        self.setStyleSheet(f"QFrame#closedUsage{{background:{bg};border-radius:9px;}}"
                           f"QLabel{{background:transparent;color:{fg};font-size:16px;font-weight:600;}}")
        self.i_d.setPixmap(icons.pixmap("sun", 16, fg))
        self.i_m.setPixmap(icons.pixmap("calendar", 16, fg))
        self.t_d.setText(f"D {d}%")
        self.t_m.setText(f"M {m}%")
        for x in (self.i_d, self.t_d, self.i_m, self.t_m):
            x.show()
        self.dash.hide()
        self.layout().setContentsMargins(8, 3, 9, 3)

    def set_empty(self):
        self._text = "\u2014"
        self.setStyleSheet("QFrame#closedUsage{background:transparent;}"
                           "QLabel{background:transparent;color:#9AA0A8;font-size:17px;}")
        for x in (self.i_d, self.t_d, self.i_m, self.t_m):
            x.hide()
        self.dash.show()
        self.layout().setContentsMargins(0, 0, 0, 0)


class SelectionMenu(QWidget):
    """The right-click menu of the Profiles page: white, rounded, soft shadow, icon + text items in the order
    multiselect.menu_items gives. Select All / Unselect All keep it open, so 'Delete Profile (n)' and
    'Stop Browser (n)' follow the live selection count."""
    picked = Signal(str)

    def __init__(self, page):
        super().__init__(page, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.page = page
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setAccessibleName("Profiles menu")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 18)
        self.box = QFrame()
        self.box.setObjectName("selMenu")
        self.box.setStyleSheet(
            "QFrame#selMenu{background:white;border:1px solid #E3E6EA;border-radius:12px;}"
            "QPushButton#selItem{background:transparent;border:none;border-radius:8px;text-align:left;"
            "padding:7px 14px 7px 10px;font-size:17px;color:#111418;}"
            "QPushButton#selItem:hover{background:#F3F4F5;}"
            "QPushButton#selItem:disabled{color:#A8AEB6;}"
            "QFrame#selSep{background:#E3E6EA;border:none;}")
        sh = QGraphicsDropShadowEffect(self.box)
        sh.setBlurRadius(26)
        sh.setOffset(0, 5)
        sh.setColor(QColor(0, 0, 0, 55))
        self.box.setGraphicsEffect(sh)
        outer.addWidget(self.box)
        self.v = QVBoxLayout(self.box)
        self.v.setContentsMargins(8, 8, 8, 8)
        self.v.setSpacing(1)
        self.items = {}
        self.order = []
        self.build()
        page.selection_changed.connect(self.update_counts)

    def build(self):
        clear_layout_widgets(self.v)
        self.items, self.order = {}, []
        for it in self.page.menu_entries():
            if it is None:
                s = QFrame()
                s.setObjectName("selSep")
                s.setFixedHeight(1)
                wrap = QWidget()
                wl = QVBoxLayout(wrap)
                wl.setContentsMargins(6, 5, 6, 5)
                wl.addWidget(s)
                self.v.addWidget(wrap)
                self.order.append(None)
                continue
            key, text, ic = it
            b = QPushButton("  " + text)
            b.setObjectName("selItem")
            b.setIcon(icons.icon(ic, 22, "#111418"))
            b.setIconSize(QSize(22, 22))
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumWidth(240)
            b.setAccessibleName(text)
            b.clicked.connect(lambda _=False, k=key: self.pick(k))
            self.v.addWidget(b)
            self.items[key] = b
            self.order.append(key)
        self.update_counts()
        self.adjustSize()

    def update_counts(self):
        try:
            ents = {it[0]: it for it in self.page.menu_entries() if it}
        except RuntimeError:
            return
        if [k for k in self.order if k] != list(ents):
            return self.build()
        n = self.page.sel.count()
        for k, b in self.items.items():
            b.setText("  " + ents[k][1])
            b.setAccessibleName(ents[k][1])
            if k not in ("select_all", "unselect_all"):
                b.setEnabled(n > 0 and (k != "stop" or bool(self.page.open_selected())))
        self.adjustSize()

    def labels(self):
        return [None if k is None else self.items[k].accessibleName() for k in self.order]

    def pick(self, k):
        if k in ("select_all", "unselect_all"):
            self.picked.emit(k)        # the menu stays: the counts below update live
            return
        pg = self.page                 # the menu deletes itself on close: call the page directly
        self.close()
        QTimer.singleShot(0, lambda: pg.on_menu(k))

    def popup(self, gpos):
        self.adjustSize()
        scr = QGuiApplication.screenAt(gpos) or QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        x = min(gpos.x() - 14, g.right() - self.width())
        y = min(gpos.y() - 10, g.bottom() - self.height())
        self.move(max(g.left(), x), max(g.top(), y))
        self.show()


class DeleteDialog(QDialog):
    """Confirm Delete Profile: lists the selected names; profiles that cannot be deleted are listed with why."""

    def __init__(self, page, ok, refused):
        super().__init__(page)
        self.setWindowTitle("Delete profiles")
        self.setModal(True)
        self.ok_items, self.refused = ok, refused
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(12)
        n = len(ok)
        v.addWidget(label(f"Delete {n} profile{'s' if n != 1 else ''}?" if n else "Nothing can be deleted", size=21, bold=True))
        if n:
            v.addWidget(label("Ye profiles list se hatenge aur unka browser data folder disk se delete hoga "
                              "(cookies, sign-in, history). Ye wapas nahi aayega.", wrap=True, size=14, color="#5B616B"))
        self.names = QLabel("\n".join("\u2022  " + it["name"] for it in ok))
        self.names.setObjectName("delNames")
        self.names.setStyleSheet("QLabel#delNames{background:#F6F7F8;border:1px solid #E3E6EA;border-radius:10px;"
                                 "padding:10px 14px;font-size:16px;font-weight:600;}")
        self.names.setAccessibleName("Profiles to delete: " + ", ".join(it["name"] for it in ok))
        v.addWidget(self.names)            # parented first: a parentless setVisible(True) would flash a window
        self.names.setVisible(bool(ok))
        bg = [it for it in ok if it.get("background")]
        self.bg_note = None
        if bg:              # v1.0.20: closed, only its own leftover background Cent processes: ended on Delete
            self.bg_note = label("\n".join(f"\u2022  {it['name']}: {it.get('note') or multiselect.BG_NOTE}" for it in bg),
                                 wrap=True, size=13, color="#5B616B")
            self.bg_note.setAccessibleName("Background: " + "; ".join(it["name"] for it in bg))
            v.addWidget(self.bg_note)
        self.refused_lbl = self.help_lbl = None
        if refused:
            r = label("Delete nahi honge:\n" + "\n".join(f"\u2022  {it['name']}: {it['why']}" for it in refused),
                      wrap=True, size=14, color="#C62828")
            r.setAccessibleName("Not deleted: " + "; ".join(f"{it['name']}: {it['why']}" for it in refused))
            v.addWidget(r)
            self.refused_lbl = r
            tips = multiselect.refused_help(refused)
            if tips:
                self.help_lbl = label("\n".join(tips), wrap=True, size=13, color="#5B616B")
                self.help_lbl.setAccessibleName("How to fix: " + " ".join(tips))
                v.addWidget(self.help_lbl)
        h = QHBoxLayout()
        h.addStretch(1)
        self.cancel = button("Cancel", "plain")
        self.cancel.clicked.connect(self.reject)
        h.addWidget(self.cancel)
        self.delete = QPushButton(f"Delete ({n})" if n else "Delete")
        self.delete.setObjectName("danger")
        self.delete.setCursor(Qt.PointingHandCursor)
        self.delete.setStyleSheet("QPushButton#danger{background:#D93025;color:white;border:none;border-radius:9px;"
                                  "padding:9px 20px;font-size:15px;font-weight:600;}"
                                  "QPushButton#danger:disabled{background:#F2B8B3;}")
        self.delete.setEnabled(bool(n))
        self.delete.clicked.connect(self.accept)
        h.addWidget(self.delete)
        v.addLayout(h)
        self.cancel.setDefault(True)
        self.setMinimumWidth(440)


class ProfileCard(Selectable, AlertPulse, QFrame):
    def __init__(self, page, p):
        super().__init__()
        self.page, self.p = page, p
        self._pulse_init(14)
        self.setObjectName("card")
        self.setMinimumSize(260, 345)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(6)
        cb, num = self._make_sel_cells()
        top.addWidget(cb, 0, Qt.AlignVCenter)
        num.setFixedWidth(22)
        top.addWidget(num, 0, Qt.AlignVCenter)
        self.name = label(p.name, size=21, bold=True)
        self.name.setToolTip(f"{p.browser_name} • {p.email or 'not signed in'} • {p.data_dir if p.managed else p.directory}")
        top.addWidget(self.name, 1)
        self.vpn = VpnBadge(13)
        top.addWidget(self.vpn)
        self.vpn_ref = VpnRefreshButton(page.ctl, lambda: self.p, self.vpn, 13)
        top.addWidget(self.vpn_ref)
        # v1.0.37: no other VPN buttons here: the refresh icon runs the whole check + automatic fix
        self.dots = QPushButton("•••")
        self.dots.setObjectName("dots")
        self.dots.setCursor(Qt.PointingHandCursor)
        self.dots.clicked.connect(self.menu)
        top.addWidget(self.dots)
        v.addLayout(top)
        # Live Usage Monitor: 'Daily 55% • Monthly 81% left' across the whole card ('Usage —' without a reading)
        self.usage = UsageBadge()
        v.addWidget(self.usage)
        # one line: status, the Ready to work / Developer mode tag and its note
        sl = QHBoxLayout()
        sl.setSpacing(10)
        self.status = StatusLabel("Idle")
        self.status.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        sl.addWidget(self.status)
        sl.addWidget(self._make_result_row(), 1)
        v.addLayout(sl)
        self.role = QLabel("")
        self.role.setVisible(False)
        v.addWidget(self.role, 0, Qt.AlignLeft)
        self.preview = Preview()
        v.addWidget(self.preview, 1)
        self.action = button("Focus window", "outline", "window")
        self.action.setMinimumHeight(40)
        self.action.clicked.connect(self.act)
        # v1.0.38 the profile's own Refresh (master recovery: bridge, Hark, VPN, status - in front of the user)
        self.rec = RecoveryButton(page.ctl, lambda: self.p)
        ah = QHBoxLayout()
        ah.setSpacing(8)
        ah.addWidget(self.action, 1)
        ah.addWidget(self.rec)
        v.addLayout(ah)

    def refresh(self):
        c = self.page.ctl
        s = c.status(self.p)
        self.name.setText(self.p.name)
        self.name.setToolTip(name_tip(self.p, f"{getattr(self.p, 'browser_name', '')} \u00b7 {getattr(self.p, 'data_dir', '')}"))
        self.status.set_status(s)
        self.vpn.set_state(*c.vpn(self.p), who=self.p.name, meta=c.vpn_meta(self.p) if hasattr(c, "vpn_meta") else None)
        self.usage.set_usage(c.usage, self.p.tag, self.p.name)
        role = self.page.team_role(self.p)
        self.setObjectName("cardSel" if self.selected() else ("cardAlert" if s == "Needs reply" else ("cardTeam" if role else "card")))
        self.set_pulse(s == "Needs reply" and not self.selected())
        if role == "planner":
            self.role.setText("\U0001F9E0  Planner (ChatGPT)")
            self.role.setStyleSheet("background:#EAF8D2;border:1px solid #9BEA2C;border-radius:12px;padding:3px 12px;font-size:14px;font-weight:600")
            self.role.setAccessibleName(f"Team role {self.p.name}: Planner (ChatGPT)")
        elif role:
            self.role.setText(role)
            self.role.setStyleSheet("background:#F4FCE8;border:1px solid #C9EE95;border-radius:12px;padding:2px 10px;font-size:13px;font-weight:600;color:#2E6B00")
            self.role.setAccessibleName(f"Team role {self.p.name}: worker {role}")
        self.role.setVisible(bool(role))
        self.show_result()
        self.update_sel()
        hs = c.hello.status(self.p.tag)
        if hs in ("pending", "check", "sending", "failed"):
            # referral signup not complete until its 'Hi' is confirmed (Retry in the ••• menu when it failed)
            bg, fg = ("#FFF1D6", "#8A4B00") if hs != "failed" else BADGE["fail"]
            self.badge.setText("Setup pending")
            self.badge.setStyleSheet(f"background:{bg};color:{fg};border-radius:7px;padding:3px 9px;font-size:14px;font-weight:600")
            self.badge_sub.setText(c.hello.text(self.p.tag))
            self.badge.setToolTip(c.hello.text(self.p.tag))
            self.badge_sub.setToolTip(c.hello.text(self.p.tag))
            self.res.setVisible(True)
        self._a11y()
        self.style().unpolish(self)
        self.style().polish(self)
        open_ = bool(c.windows.get(self.p.directory))
        if open_:
            self.action.setText("Focus window")
            self.action.setIcon(icons.icon("window", 18))
            self.action.setProperty("hbm_icon", "window:18")
        else:
            self.action.setText("Launch")
            self.action.setIcon(icons.icon("play", 18))
            self.action.setProperty("hbm_icon", "play:18")
        show = c.settings["show_previews"]
        mini = open_ and all(w[3] for w in c.windows.get(self.p.directory, []))
        ph = "Closed" if not open_ else ("Minimized" if mini else ("Previews off" if not show else "Loading preview…"))
        self.preview.set_png(c.previews.get(self.p.directory) if (open_ and show) else None, ph)

    def paintEvent(self, e):
        QFrame.paintEvent(self, e)
        self._paint_pulse()

    def mouseDoubleClickEvent(self, e):
        # double-click: the profile's live Hark chat inside the Manager
        if e.button() == Qt.LeftButton:
            self.page.open_view.emit(self.p.directory)
            return
        QFrame.mouseDoubleClickEvent(self, e)

    def act(self):
        c = self.page.ctl
        if c.windows.get(self.p.directory):
            c.focus_profile(self.p)
        else:
            c.launch(self.p)

    def menu(self):
        c = self.page.ctl
        m = QMenu(self)
        info = m.addAction(name_tip(self.p))          # v1.0.40 profile details: short name + old name + email
        info.setEnabled(False)
        m.addSeparator()
        m.addAction("Refresh profile (check + fix all)", self.rec.start)
        m.addAction("Open recovery log", lambda: open_recovery_log(c, self.p))
        m.addSeparator()
        m.addAction("Launch new window", lambda: c.launch(self.p))
        m.addAction("Open in Manager", lambda: self.page.open_view.emit(self.p.directory))
        m.addAction("Focus window", lambda: c.focus_profile(self.p))
        m.addAction("Open Hark", lambda: c.open_in(self.p, "https://hark.com/chat"))
        m.addSeparator()
        m.addAction("Rename…", self.rename)
        m.addAction("Check Limit", lambda: self.page.run_check([self.p.directory]))
        m.addAction("Install Hark Bridge", lambda: self.page.run_install([self.p.directory]))
        m.addAction("Hide from list", self.hide_profile)
        if c.hello.status(self.p.tag) in ("failed", "pending", "check"):
            m.addSeparator()
            m.addAction("Retry 'Hi' (setup)", lambda: c.hello.retry(self.p.tag))
        m.exec(self.dots.mapToGlobal(self.dots.rect().bottomLeft()))

    def rename(self):
        c = self.page.ctl
        why = c.rename_blocked(self.p)
        if why:                 # v1.0.40: short names locked
            QMessageBox.information(self, "Rename profile", why)
            return
        name, ok = QInputDialog.getText(self, "Rename profile", "Profile name:", text=self.p.name)
        if ok:
            why = c.rename_blocked(self.p, name.strip())
            if why:
                QMessageBox.information(self, "Rename profile", why)
                return
            c.rename(self.p, name.strip())

    def hide_profile(self):
        c = self.page.ctl
        hid = list(c.settings["hidden_profiles"] or [])
        hid.append(self.p.directory)
        c.settings["hidden_profiles"] = hid
        c.settings.save()
        self.page.rebuild()


class ProfileRow(Selectable, AlertPulse, QFrame):
    def __init__(self, page, p):
        super().__init__()
        self.page, self.p = page, p
        self._pulse_init(14)
        self.setObjectName("card")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(16)
        cb, num = self._make_sel_cells()
        h.addWidget(cb)
        h.addWidget(num)
        self.prev = Preview()
        self.prev.setFixedSize(120, 72)
        self.prev.setMinimumHeight(72)
        h.addWidget(self.prev)
        col = QVBoxLayout()
        self.name = label(p.name, size=18, bold=True)
        nh = QHBoxLayout()
        nh.setSpacing(8)
        nh.addWidget(self.name)
        self.vpn = VpnBadge(13)
        nh.addWidget(self.vpn)
        self.vpn_ref = VpnRefreshButton(page.ctl, lambda: self.p, self.vpn, 13)
        nh.addWidget(self.vpn_ref)
        # v1.0.37: no other VPN buttons here: the refresh icon runs the whole check + automatic fix
        nh.addStretch(1)
        col.addLayout(nh)
        col.addWidget(label(p.email or "Not signed in", obj="muted"))
        col.addWidget(self._make_result_row())
        h.addLayout(col, 2)
        self.status = StatusLabel("Idle")
        h.addWidget(self.status, 1)
        self.rec = RecoveryButton(page.ctl, lambda: self.p)      # v1.0.38 the profile's own Refresh (master)
        h.addWidget(self.rec)
        self.action = button("Focus window", "outline", "window")
        self.action.setMinimumWidth(160)
        self.action.clicked.connect(lambda: ProfileCard.act(self))
        h.addWidget(self.action)

    mouseDoubleClickEvent = ProfileCard.mouseDoubleClickEvent
    paintEvent = ProfileCard.paintEvent

    def refresh(self):
        c = self.page.ctl
        s = c.status(self.p)
        self.name.setText(self.p.name)
        self.name.setToolTip(name_tip(self.p))
        self.status.set_status(s)
        self.vpn.set_state(*c.vpn(self.p), who=self.p.name, meta=c.vpn_meta(self.p) if hasattr(c, "vpn_meta") else None)
        self.setObjectName("cardSel" if self.selected() else ("cardAlert" if s == "Needs reply" else "card"))
        self.set_pulse(s == "Needs reply" and not self.selected())
        self.show_result()
        self.update_sel()
        self._a11y()
        self.style().unpolish(self)
        self.style().polish(self)
        open_ = bool(c.windows.get(self.p.directory))
        self.action.setText("Focus window" if open_ else "Launch")
        self.action.setIcon(icons.icon("window" if open_ else "play", 18))
        self.action.setProperty("hbm_icon", f"{'window' if open_ else 'play'}:18")
        self.prev.set_png(c.previews.get(self.p.directory) if open_ and c.settings["show_previews"] else None, "" if open_ else "")


def short_browser(name):
    return name


USAGE_W = 200           # Closed tab 'Usage left' column: fits the compact 'D 100%  M 100%' pill + 'Checked 11:52 PM · 10 Dec'
ACTION_W = 64           # Closed tab Action column: the small square lime Play button
NAME_W = 170


class TwoLineLabel(QLabel):
    """Closed tab 'Last Project': wraps to at most MAX_LINES lines; a longer text ends in '\u2026' (the full text is
    in the tooltip, set by the row)."""
    MAX_LINES = 2

    def __init__(self, size=16):
        super().__init__("")
        self._full = ""
        self._size = size
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(40)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._fix_h()

    def _fix_h(self):
        # a fixed 2-line height: the row height never depends on the column width (no relayout / scrollbar loop)
        self.setFixedHeight(self.fontMetrics().lineSpacing() * self.MAX_LINES + 4)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._fix_h()

    def setText(self, t):
        self._full = t or ""
        self._fit()

    def text(self):
        return self._full

    def shown(self):
        return QLabel.text(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def lines_for(self, text, w):
        """The text laid out at width w as display lines (word wrap, like the label)."""
        from PySide6.QtGui import QTextLayout
        lay = QTextLayout(text, self.font())
        lay.beginLayout()
        out = []
        while True:
            ln = lay.createLine()
            if not ln.isValid():
                break
            ln.setLineWidth(w)
            out.append(text[ln.textStart():ln.textStart() + ln.textLength()])
        lay.endLayout()
        return out

    def _fit(self):
        w = max(40, self.contentsRect().width())
        lines = self.lines_for(self._full, w)
        if len(lines) <= self.MAX_LINES:
            shown = self._full
        else:
            head = "".join(lines[:self.MAX_LINES - 1])
            rest = "".join(lines[self.MAX_LINES - 1:]).strip()
            last = self.fontMetrics().elidedText(rest, Qt.ElideRight, w)
            if not last.endswith("\u2026"):
                last = last.rstrip() + "\u2026"
            shown = head.rstrip() + "\n" + last
        if QLabel.text(self) != shown:
            QLabel.setText(self, shown)
SEL_W = 22 + 12 + 26    # checkbox + spacing + row number


class ClosedRow(Selectable, QFrame):
    """One row of the Closed tab: [checkbox] [row #] Profile, Last Project (max 2 lines + '\u2026'), Last Used, Usage left,
    Action (a small lime Play: opens the profile with its saved browser + data folder). v1.0.18: no avatar and no star
    here (their columns are gone too); a pinned profile still sorts first (pin data / sort unchanged)."""

    def __init__(self, page, p, last=False):
        super().__init__()
        self.page, self.p = page, p
        self._last = last
        self.setObjectName("closedRow")
        h = QHBoxLayout(self)
        h.setContentsMargins(18, 10, 22, 10)
        h.setSpacing(12)
        cb, num = self._make_sel_cells()
        h.addWidget(cb)
        h.addWidget(num)
        nv = QVBoxLayout()
        nv.setSpacing(2)
        self.name = label(p.name, size=18, bold=True)
        self.name.setToolTip(p.email or "")
        self.name.setFixedWidth(NAME_W)
        nv.addWidget(self.name)
        # result of a menu action on this closed profile (Check Usage / Limit: Closed, Install Hark Bridge progress)
        res = self._make_result_row()
        res.setFixedWidth(NAME_W)
        self.badge.setStyleSheet("font-size:12px")
        nv.addWidget(res)
        h.addLayout(nv)
        # Last Project: exactly the Get Note reply Live Multi-View shows for this profile (its newest valid saved
        # note, looked up by the profile ID: no browser / active tab needed); '—' when it has none
        self.proj = TwoLineLabel(16)
        self.proj.setObjectName("closedNote")
        h.addWidget(self.proj, 1)
        self._note = None
        self.refresh_note()
        # Last Used: when this profile's browser was last closed (saved by profile ID), '—' when never seen closing
        self.used = label("", size=17)
        self.used.setFixedWidth(150)
        self.used.setObjectName("closedUsed")
        h.addWidget(self.used)
        self._used = None
        self.refresh_used()
        # Usage left: the last saved bridge reading of THIS profile ID (usage.json), the same 'left' numbers the Open
        # card showed, compact pill (sun D / calendar M) coloured by the same rule; 'Checked <time>' below
        self.uwrap = QWidget()
        self.uwrap.setFixedWidth(USAGE_W)
        uv = QVBoxLayout(self.uwrap)
        uv.setContentsMargins(0, 0, 0, 0)
        uv.setSpacing(3)
        self.upill = UsagePill()
        self.uchk = QLabel()
        self.uchk.setObjectName("closedUsageChecked")
        self.uchk.setStyleSheet("font-size:14px;color:#8A9099;background:transparent;")
        for x in (self.upill, self.uchk):
            x.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)     # a tall row (wrapped Last Project) never stretches the pill
            uv.addWidget(x, 0, Qt.AlignLeft)
        self.uwrap.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        h.addWidget(self.uwrap, 0, Qt.AlignVCenter)
        self._usage = None
        self.refresh_usage()
        # Action: a small square lime Play (the existing Launch path)
        aw = QWidget()
        aw.setFixedWidth(ACTION_W)
        al = QHBoxLayout(aw)
        al.setContentsMargins(0, 0, 0, 0)
        self.action = QPushButton()
        self.action.setObjectName("playBtn")
        self.action.setIcon(icons.icon("playfill", 18, "#111418"))
        self.action.setIconSize(QSize(18, 18))
        self.action.setFixedSize(46, 40)
        self.action.setCursor(Qt.PointingHandCursor)
        self.action.setStyleSheet("QPushButton#playBtn{background:#9BEA2C;border:none;border-radius:8px;}"
                                  "QPushButton#playBtn:hover{background:#8FE01F;}"
                                  "QPushButton#playBtn:pressed{background:#7ccc12;}"
                                  "QPushButton#playBtn:disabled{background:#EAF8D2;}")
        self.action.setToolTip(f"Play: {p.name} kholein")
        self.action.setAccessibleName(f"Play {p.name}")
        self.action.clicked.connect(self.launch)
        al.addWidget(self.action, 0, Qt.AlignCenter)
        h.addWidget(aw)
        self.update_sel()

    mouseDoubleClickEvent = ProfileCard.mouseDoubleClickEvent

    def _a11y(self):
        self.setAccessibleName(f"Closed row {self.p.name}" + (" (selected)" if self.selected() else ""))

    def update_sel(self):
        Selectable.update_sel(self)
        sel = self.selected()
        self.setStyleSheet("QFrame#closedRow{background:" + (LIME_SEL if sel else "white") + ";border:none;"
                           + ("" if self._last else "border-bottom:1px solid #E3E6EA;") + "}")
        self._a11y()

    def launch(self):
        self._launch_t = time.time()
        self.action.setEnabled(False)
        self.action.setAccessibleName(f"Opening {self.p.name}\u2026")
        self.action.setToolTip("Opening\u2026")
        self.page.ctl.launch(self.p)

    def refresh(self):
        self.name.setText(self.p.name)
        self.name.setToolTip(name_tip(self.p))
        self.refresh_note()
        self.refresh_used()
        self.refresh_usage()
        self.update_sel()
        if not self.action.isEnabled() and time.time() - getattr(self, "_launch_t", 0) > 20:
            self.action.setEnabled(True)
            self.action.setAccessibleName(f"Play {self.p.name}")
            self.action.setToolTip(f"Play: {self.p.name} kholein")

    def refresh_used(self):
        ts, src = self.page.ctl.notes.closed(self.p.tag)
        if (ts, src) == self._used:
            return
        self._used = (ts, src)
        text = last_used_text(ts)
        self.used.setText(text)
        self.used.setStyleSheet("font-size:17px;" + ("" if ts else "color:#9AA0A8;"))
        if ts:
            tip = "Browser band hua: " + time.strftime("%Y-%m-%d %I:%M:%S %p", time.localtime(ts))
            if src == "snapshot":
                tip += "\n(Manager us waqt band tha: bridge ki aakhri report ka time)"
        else:
            tip = "\u2014  Is profile ka close time save nahi hai (ye version aane ke baad band hone par save hoga)."
        self.used.setToolTip(tip + f"\nBrowser: {self.p.browser_name}\nProfile ID: {self.p.tag}")
        self.used.setAccessibleName(f"Last Used {self.p.name}: {text}")

    def refresh_usage(self):
        u = self.page.ctl.usage
        r = u.get(self.p.tag)
        key = (self.p.name, u.has(self.p.tag), r.get("daily_used"), r.get("monthly_used"), r.get("checked"))
        if key == self._usage:
            return
        self._usage = key
        text, chk = u.closed_text(self.p.tag), u.checked_text(self.p.tag)
        if u.has(self.p.tag):
            d, m = u.left(self.p.tag)
            bg, fg = usage_colors(d, m)
            self.upill.set_values(d, m, bg, fg)
            tip = "\n".join(f"{a}: {b}" for a, b in u.details(self.p.tag))
        else:
            self.upill.set_empty()
            tip = "\u2014  Is profile ki koi usage reading save nahi hai (browser khol kar usage check hone par save hogi)."
        self.uchk.setText(chk)
        self.uchk.setVisible(bool(chk))
        self.uwrap.setToolTip(tip + f"\nProfile ID: {self.p.tag}")
        self.upill.setAccessibleName(f"Usage left {self.p.name}: {text}" + (f" ({self.upill.text()})" if u.has(self.p.tag) else "")
                                     + (f", {chk}" if chk else ""))

    def refresh_note(self):
        n = self.page.ctl.notes.latest(self.p.tag)
        key = (n.get("purpose"), n.get("at"), n.get("title"))
        if key == self._note:
            return
        self._note = key
        text = n.get("purpose") or "\u2014"
        self.proj.setText(text)
        self.proj.setStyleSheet("font-size:16px;" + ("" if n else "color:#9AA0A8;"))
        tip = [text]
        if not n:
            r = self.page.ctl.notes.rec(self.p.tag)
            k = len(r.get("chats") or {})
            tip = ["\u2014  Is profile ka koi Get Note save nahi hua." if not k else
                   f"\u2014  {k} saved note(s), koi valid reply nahi (khaali / prompt / error text)",
                   "Live Multi-View mein is profile par Get Note lein; reply yahan aa jayega.",
                   f"Profile ID: {self.p.tag}"]
        if n:
            if n.get("title"):
                tip.append(n["title"])
            tip.append("Get Note: " + time.strftime("%Y-%m-%d %H:%M", time.localtime(n["at"])))
        self.proj.setToolTip("\n".join(tip))
        self.proj.setAccessibleName(f"Last Project {self.p.name}: {text}")

    def toggle_pin(self):
        n = self.page.ctl.notes
        n.set_pinned(self.p.tag, not n.pinned(self.p.tag))
        self.page.rebuild()


class TeamOverlay(QWidget):
    """Lime Bezier lines + connection dots between the Shared Repo Team's cards and the repo badge.
    A child of the scrolled cards widget, so it moves with the cards on scroll and is re-laid on every resize."""
    LIME = QColor("#7BD21A")

    def __init__(self, page, holder):
        super().__init__(holder)
        self.page = page
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.badge = QLabel(holder)
        self.badge.setObjectName("repoBadge")
        self.badge.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.badge.setStyleSheet("QLabel#repoBadge{background:white;border:2px solid #9BEA2C;border-radius:19px;"
                                 "padding:6px 18px;font-size:16px;font-weight:600;color:#111418;}")
        self.badge.hide()
        self.hide()
        self.links = None     # (planner card or None, [worker cards])

    def sync(self):
        """Recompute from the page's current cards; hide when no team card is visible."""
        page = self.page
        pid, wids = page.ctl.team_profile_ids()
        cards = {w.p.tag: w for w in page.items.values() if isinstance(w, ProfileCard)}
        planner = cards.get(pid)
        workers = [cards[t] for t in wids if t in cards]
        if page.tab != "open" or page.ctl.settings["view_mode"] != "grid" or (not workers and not planner) or not pid:
            self.links = None
            self.hide()
            self.badge.hide()
            return
        for c in ([planner] if planner else []) + workers:
            c.installEventFilter(self)
        self.links = (planner, workers)
        self.badge.setText(page.repo_badge_text())
        self.badge.setAccessibleName(page.repo_badge_text())
        self.badge.adjustSize()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.badge.show()
        self.raise_()
        self.badge.raise_()
        self.place_badge()
        self.update()

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide) and self.links:
            QTimer.singleShot(0, self.relayout)
        return False

    def relayout(self):
        if not self.links:
            return
        try:
            self.setGeometry(self.parentWidget().rect())
            self.place_badge()
            self.update()
        except RuntimeError:
            self.links = None

    def _anchor(self):
        planner, workers = self.links
        gs = [w.geometry() for w in workers if w.isVisible()]
        bw, bh = self.badge.width(), self.badge.height()
        if planner is not None and planner.isVisible():
            pg = planner.geometry()
            cx = pg.center().x()
            below = [g for g in gs if g.top() >= pg.bottom()]
            cy = (pg.bottom() + min(g.top() for g in below)) / 2 if below else pg.bottom() + bh / 2 + 10
        elif gs:
            cx = sum(g.center().x() for g in gs) / len(gs)
            cy = min(g.top() for g in gs) - bh / 2 - 10
        else:
            return None
        cx = max(bw / 2 + 4, min(self.width() - bw / 2 - 4, cx))
        return QPointF(cx, max(bh / 2 + 2, cy))

    def place_badge(self):
        a = self._anchor()
        if a is None:
            self.badge.hide()
            return
        self.badge.move(int(a.x() - self.badge.width() / 2), int(a.y() - self.badge.height() / 2))

    def paintEvent(self, e):
        if not self.links:
            return
        a = self._anchor()
        if a is None:
            return
        planner, workers = self.links
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        pen = QPen(self.LIME, 3)
        pen.setCapStyle(Qt.RoundCap)
        qp.setPen(pen)
        qp.setBrush(Qt.NoBrush)
        bh = self.badge.height()
        top, bot = QPointF(a.x(), a.y() - bh / 2), QPointF(a.x(), a.y() + bh / 2)
        dots = []
        if planner is not None and planner.isVisible():
            g = planner.geometry()
            d = QPointF(g.center().x(), g.bottom() + 1)
            path = QPainterPath(d)
            path.cubicTo(QPointF(d.x(), (d.y() + top.y()) / 2), QPointF(top.x(), (d.y() + top.y()) / 2), top)
            qp.drawPath(path)
            dots.append(d)
        for w in workers:
            if not w.isVisible():
                continue
            g = w.geometry()
            if g.top() >= a.y():
                d, s0 = QPointF(g.center().x(), g.top() - 1), bot
            else:
                d, s0 = QPointF(g.center().x(), g.bottom() + 1), top
            h = d.y() - s0.y()
            path = QPainterPath(s0)
            path.cubicTo(QPointF(s0.x(), s0.y() + h * 0.55), QPointF(d.x(), d.y() - h * 0.75), d)
            qp.drawPath(path)
            dots.append(d)
        qp.setPen(QPen(QColor("white"), 2))
        qp.setBrush(QBrush(self.LIME))
        for d in dots:
            qp.drawEllipse(d, 7, 7)
        qp.end()


class _Relay(QObject):
    result = Signal(str, str, str, str)     # profile dir, kind, text, detail (from worker threads)
    recovered = Signal()


class ProfilesPage(QWidget):
    install_bridge = Signal(str)
    open_view = Signal(str)   # profile dir -> show its live browser window inside the Manager
    open_multiview = Signal()
    selection_changed = Signal()

    @property
    def selected(self):
        """Profile dirs selected (checkbox / drag / click / right-click) among the visible rows."""
        return self.sel.keys

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.items = {}
        self.sel = multiselect.Selection()   # visible order + selected keys (current tab + search filter only)
        self._menu = None
        self._usage_wait = {}      # profile dir -> time its Check Usage was queued (menu)
        self._stopping = set()     # profile dirs whose Stop Browser is running
        self.results = {}          # profile dir -> (kind, text, detail) shown on its card
        self._drag = None
        self._checks = {}          # check id -> profile dir (waiting for the bridge)
        self._cid = 0
        self.relay = _Relay()
        self.relay.result.connect(self.set_result)
        self.relay.recovered.connect(self._start_fresh)
        self.recovery_note = {}      # profile dir -> (kind, text, sub) from the last Refresh's recovery
        ctl.limit_result.connect(self.on_limit)
        ctl.refresh_progress.connect(self.on_refresh_progress)
        ctl.refresh_done.connect(self.on_refresh_done)
        ctl.stop_done.connect(self.on_stop_done)
        if hasattr(ctl, "recovery_changed"):
            ctl.recovery_changed.connect(self.on_recovery)       # v1.0.38 a Refresh recovery step changed
        self._all = None
        ctl.delete_done.connect(self.on_delete_done)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 10)
        v.setSpacing(18)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(label("Browser profiles", obj="h1"))
        head.addStretch(1)
        self.refresh_btn = button("  Refresh", "outline", "refresh", 18)
        self.refresh_btn.setMinimumHeight(40)
        self.refresh_btn.setStyleSheet("font-size:15px; padding: 6px 16px;")
        self.refresh_btn.setToolTip("Refresh all open profiles: check + fix each one in front of you (bridge, Hark, VPN, status), "
                                    "one at a time, then fresh VPN, Hark activity and Check Limit; a summary at the end")
        self.refresh_btn.setAccessibleName("Refresh profile statuses")
        self.refresh_btn.clicked.connect(self.recheck_status)
        head.addWidget(self.refresh_btn, 0, Qt.AlignRight | Qt.AlignVCenter)
        v.addLayout(head)
        self.cent_banner = QLabel()
        self.cent_banner.setObjectName("banner")
        self.cent_banner.setWordWrap(True)
        self.cent_banner.setAccessibleName("Cent Browser error")
        self.cent_banner.hide()
        v.addWidget(self.cent_banner)
        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.t_open = QPushButton("Open")
        self.t_closed = QPushButton("Closed")
        tg = QButtonGroup(self)
        for b in (self.t_open, self.t_closed):
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumSize(126, 40)
            tg.addButton(b)
            tabs.addWidget(b)
        self.t_open.setStyleSheet("font-size:17px;border-top-left-radius:9px;border-bottom-left-radius:9px;")
        self.t_closed.setStyleSheet("font-size:17px;border-top-right-radius:9px;border-bottom-right-radius:9px;")
        self.tab = "open"
        self.t_open.setChecked(True)
        self.t_open.clicked.connect(lambda: self.set_tab("open"))
        self.t_closed.clicked.connect(lambda: self.set_tab("closed"))
        tabs.addStretch(1)
        v.addLayout(tabs)
        self.bar = QGridLayout()
        self.bar.setHorizontalSpacing(18)
        self.bar.setVerticalSpacing(12)
        self.search = SearchBox("Search profiles")
        self.search.textChanged.connect(self.rebuild)
        self.search.setMinimumWidth(160)
        # v1.0.46 Filter (funnel) next to the search box: popup with checkboxes + Sort by; chips row under the bar
        try:
            self.fsel, self.fsort = pf.load_state(ctl.settings)
        except Exception as e:
            config.log(f"profile filter state: {e}")
            self.fsel, self.fsort = [], pf.DEFAULT_SORT
        self._fpop = None
        self.fbtn = button("  Filter", "outline", "filter", 20)
        self.fbtn.setObjectName("filterBtn")
        self.fbtn.setMinimumHeight(42)
        self.fbtn.setAccessibleName("Filter")
        self.fbtn.setToolTip("Filter + sort profiles (usage, last used, project, groups)")
        self.fbtn.clicked.connect(self.open_filter)
        self.searchwrap = QWidget()
        swl = QHBoxLayout(self.searchwrap)
        swl.setContentsMargins(0, 0, 0, 0)
        swl.setSpacing(10)
        swl.addWidget(self.search, 1)
        swl.addWidget(self.fbtn, 0)
        from .profile_filter_ui import ChipsRow
        self.chips = ChipsRow()
        self.chips.removed.connect(self.remove_filter)
        self.chips.clear.connect(lambda: self.set_filter([], pf.DEFAULT_SORT))
        self.bfilter = QComboBox()
        self.bfilter.addItem("All browsers")
        self.bfilter.setMinimumHeight(42)
        self.bfilter.setMinimumWidth(170)
        self.bfilter.currentIndexChanged.connect(self.rebuild)
        self.bfilter.hide()        # Cent Browser only: no browser picker
        self.filter = QComboBox()
        self.filter.addItems(["All statuses", "Running", "Needs reply", "Idle", "Closed"])
        self.filter.setMinimumHeight(42)
        self.filter.setMinimumWidth(150)
        self.filter.currentIndexChanged.connect(self.rebuild)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.bgrid = QPushButton()
        self.blist = QPushButton()
        for b, ic in ((self.bgrid, "grid"), (self.blist, "list")):
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setIcon(icons.icon(ic, 22))
            b.setProperty("hbm_icon", f"{ic}:22")
            b.setFixedSize(64, 42)
            b.setCursor(Qt.PointingHandCursor)
            seg.addWidget(b)
        self.bgrid.setStyleSheet("border-top-left-radius:9px;border-bottom-left-radius:9px;")
        self.blist.setStyleSheet("border-top-right-radius:9px;border-bottom-right-radius:9px;")
        grp = QButtonGroup(self)
        grp.addButton(self.bgrid)
        grp.addButton(self.blist)
        (self.blist if ctl.settings["view_mode"] == "list" else self.bgrid).setChecked(True)
        self.bgrid.clicked.connect(lambda: self.set_mode("grid"))
        self.blist.clicked.connect(lambda: self.set_mode("list"))
        self.seg = QWidget()
        self.seg.setLayout(seg)
        seg.setContentsMargins(0, 0, 0, 0)
        add = button("  Add profile", "primary", "plus", 20)
        add.setMinimumHeight(46)
        add.setStyleSheet("font-size:17px; padding: 8px 26px;")
        add.clicked.connect(self.add_profile)
        self.addbtn = add
        QTimer.singleShot(3000, self.resume_setups)   # unfinished setups from the last run come back (Resume)
        mv = button("  Live Multi-View", "outline", "tile", 20)
        mv.setMinimumHeight(46)
        mv.setMinimumWidth(205)
        mv.setStyleSheet("font-size:16px; padding: 8px 18px;")
        mv.setToolTip("Sab open profiles ki live Hark chats ek alag window mein")
        mv.clicked.connect(self.open_multiview.emit)
        self.mvbtn = mv
        self.sel_label = label("", size=16)
        self.sel_label.setAccessibleName("Selection count")
        # Open tab: master checkbox (the Closed tab has it in its table header)
        self.master_open = CheckBox(master=True)
        self.master_open.setToolTip("Sab visible profiles select / unselect")
        self.master_open.setAccessibleName("Select all visible profiles")
        self.master_open.clicked.connect(self.master_click)
        self.selbox = QWidget()
        sbl = QHBoxLayout(self.selbox)
        sbl.setContentsMargins(4, 0, 0, 0)
        sbl.setSpacing(10)
        sbl.addWidget(self.master_open)
        sbl.addWidget(self.sel_label, 1)
        self.master_closed = None
        self._bar_narrow = None
        self._layout_bar(False)
        v.addLayout(self.bar)
        v.addWidget(self.chips)
        self._filter_ui()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.holder = QWidget()
        self.grid = QGridLayout(self.holder)
        self.grid.setContentsMargins(0, 0, 6, 10)
        self.grid.setSpacing(18)
        self.scroll.setWidget(self.holder)
        self.holder.installEventFilter(self)       # drag starting on empty space between cards
        self.band = QRubberBand(QRubberBand.Rectangle, self.holder)
        self.band.setStyleSheet("QRubberBand{border:2px solid #7BD21A;background:rgba(155,234,44,45);}")
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.viewport().installEventFilter(self)
        v.addWidget(self.scroll, 1)
        self.overlay = TeamOverlay(self, self.holder)
        self.cols = 3
        ctl.changed.connect(self.refresh)
        ctl.team_changed.connect(self.rebuild)
        ctl.previews_changed.connect(self.refresh)
        self.rebuild()

    def team_role(self, p):
        """'planner', the worker's @alias, or '' for a profile outside the Shared Repo Team."""
        from .. import repo_team
        t = self.ctl.team()
        if not repo_team.is_configured(t):
            return ""
        if (t.get("planner") or {}).get("profile_id") == p.tag:
            return "planner"
        for w in t.get("workers") or []:
            if w.get("profile_id") == p.tag:
                return w.get("alias") or "worker"
        return ""

    def repo_badge_text(self):
        from .. import repo_team
        t = self.ctl.team()
        n = len(t.get("workers") or []) + (1 if (t.get("planner") or {}).get("profile_id") else 0)
        name = repo_team.repo_name(t.get("repo_path"))
        res = self.ctl.worktrees_ok
        if self.ctl.worktrees_ready():
            state = "Worktrees Ready"
        elif not res:
            state = "Worktrees not verified"
        else:
            state = f"{sum(1 for r in res.values() if not r[0])} Worktree(s) Blocked"
        return f"\U0001F517 Repo: {name} ({n} Linked \u2022 {state})"

    def recheck_status(self):
        """Refresh button: for every open Cent profile get a FRESH VPN status, Hark activity (Needs reply / Running /
        Idle) and the read-only Check Limit result, then sync the cards and the Needs reply panel. A check with
        no fresh answer in this refresh shows Unknown. Read-only: nothing is typed or clicked in Hark."""
        b = self.refresh_btn
        if not b.isEnabled():
            return
        if self.ctl.fr.get("running"):
            return
        self.recovery_note = {}
        rec = getattr(self.ctl, "recovery", None)
        if rec is not None:
            # v1.0.38: the master recovery for EVERY open managed profile, one at a time and in front of the user
            # (bridge, Hark, VPN, usage + status), then the existing fresh refresh of all of them; summary at the end
            ps = [p for p in self.ctl.profiles if getattr(p, "managed", False)
                  and (self.ctl.windows.get(p.directory) or p.directory in self.ctl.embedded)]
            if ps:
                b.setEnabled(False)
                b.setText(f"  Recovering 1/{len(ps)}…")
                for p in ps:
                    self.set_result(p.directory, "info", "Waiting…", "Refresh all: one profile at a time")
                self._all = rec.start_all(ps, visible=True, after=self._after_all)
                RecoveryToast.show_for(self.ctl, None, all_run=True)
                return
        need = []
        for p in self.ctl.profiles:
            k = p.directory
            if not getattr(p, "managed", False) or not (self.ctl.windows.get(k) or k in self.ctl.embedded):
                continue
            if self.ctl.bridge_live(p):
                continue              # already live: normal refresh
            try:
                s = chrome_mod.bridge_devmode_state(p)
            except Exception as e:
                config.log(f"refresh recovery {k}: {e}")
                continue
            config.log(f"refresh recovery {k}: not live, bridge records={s['records']} developer_mode={s['dev_mode']}")
            if not s["installed"]:
                self.recovery_note[k] = ("fail", "Bridge missing", "Install Hark Bridge chalayein")
            elif s["dev_mode"] is not True:
                need.append(p)
        if need:
            b.setEnabled(False)
            b.setText("  Recovering\u2026")
            for p in need:
                self.set_result(p.directory, "run", "Developer mode\u2026", "Extensions page par ON kar raha hoon")
            threading.Thread(target=self._recover, args=(need,), daemon=True).start()
            return
        self._start_fresh()

    def _after_all(self):
        """The header Refresh's recovery of every profile is over: failed / fixed steps stay on the cards, then the
        existing fresh refresh (VPN, activity, limit) of all open profiles."""
        ar = self._all
        if ar is not None:
            for d, r in ar.runs.items():
                o = r.overall()
                if o == "FAILED":
                    self.recovery_note[d] = ("fail", "Refresh: " + r.status_text(), r.status_full())
                elif o == "WARN":
                    self.recovery_note[d] = ("info", "Refresh: needs you", r.status_full())
                elif o == "FIXED":
                    self.recovery_note[d] = ("ok", "Refresh: fixed", r.status_full())
        self._start_fresh()

    def on_recovery(self, d):
        """v1.0.38: a Refresh recovery step changed: the profile's card says where it stands."""
        rec = getattr(self.ctl, "recovery", None)
        if rec is None:
            return
        ar = self._all
        if ar is not None and not ar.done and not self.refresh_btn.isEnabled():
            i = (ar.dirs.index(ar.cur) + 1) if ar.cur in ar.dirs else len(ar.runs)
            self.refresh_btn.setText(f"  Recovering {max(1, i)}/{len(ar.dirs)}…")
        r = rec.run_for(d) if d else None
        if r is None:
            return
        if not r.done:
            row = r.rows[max(r.cur, 0)]
            self.set_result(d, "run", f"Refresh {max(r.cur, 0) + 1}/{len(r.rows)}…", f"{row['title']}" + (f": {row['detail']}" if row["detail"] else ""))
            return
        o = r.overall()
        kind = {"FAILED": "fail", "WARN": "info", "FIXED": "ok", "OK": "ok"}.get(o, "info")
        text = {"FAILED": "Refresh failed", "WARN": "Refresh: needs you", "FIXED": "Refresh: fixed", "OK": "Refresh: all OK"}.get(o, o)
        if o == "FAILED":
            i = r.steps.index(r.failed) if r.failed in r.steps else 0
            text = f"Step {i + 1} failed"
        if r.kind != "all":          # the header run puts its notes on the cards after its own refresh
            self.set_result(d, kind, text, r.status_text())

    def _start_fresh(self):
        b = self.refresh_btn
        if not self.ctl.fresh_refresh():
            b.setText("  Refresh")
            b.setEnabled(True)
            return
        b.setEnabled(False)
        b.setText("  Checking…")
        for k in self.ctl.fr.get("res", {}):
            if k in self.recovery_note:
                self.set_result(k, *self.recovery_note[k])
                continue
            self.set_result(k, "run", "Refreshing…", "VPN · activity · limit")

    def _recover(self, ps):
        from .. import installer
        emit = self.relay.result.emit
        for p in ps:
            k = p.directory
            self.ctl.no_dock.add(k)      # the temporary Extensions window is driven on the desktop
            try:
                t0 = time.time()
                res, msg = installer.enable_developer_mode(p, self.ctl.exe_for(p))
                config.log(f"refresh recovery {k}: developer mode {res} ({msg})")
                if res == "blocked":
                    self.recovery_note[k] = ("fail", "Developer mode blocked by policy", msg)
                    emit(k, *self.recovery_note[k])
                    continue
                if res not in ("on", "already"):
                    self.recovery_note[k] = ("fail", "Developer mode ON nahi hua", msg)
                    emit(k, *self.recovery_note[k])
                    continue
                emit(k, "run", "Bridge\u2026", "Fresh heartbeat ka intezar")
                live, paired, end = False, False, time.time() + RECOVERY_WAIT
                while time.time() < end:
                    st = self.ctl.state.get(k)
                    if st and st["t"] > t0:
                        live = True
                        break
                    if not paired and time.time() - t0 > 12:
                        paired = True    # enabled but not reporting under this profile yet: pair it
                        self.ctl.pair_bridge(p)
                    time.sleep(1)
                st = self.ctl.state.get(k) or {}
                config.log(f"refresh recovery {k}: fresh heartbeat {'seen ' + str(round(st.get('t', 0) - t0, 1)) + 's after toggle' if live else f'NOT seen in {RECOVERY_WAIT}s'}")
                if not live:
                    self.recovery_note[k] = ("fail", "Bridge live nahi", f"Developer mode ON, {RECOVERY_WAIT}s mein heartbeat nahi aaya (timeout)")
                    emit(k, *self.recovery_note[k])
                else:
                    emit(k, "ok", "Bridge live", "Developer mode ON kiya")
            except Exception as e:
                config.log(f"refresh recovery {k}: {e}")
                self.recovery_note[k] = ("fail", "Recovery fail", str(e)[:60])
                emit(k, *self.recovery_note[k])
            finally:
                self.ctl.no_dock.discard(k)
        self.relay.recovered.emit()

    def on_refresh_progress(self, n, total):
        if not self.refresh_btn.isEnabled():
            self.refresh_btn.setText(f"  Checking… {n}/{total}")

    def on_refresh_done(self, out):
        b = self.refresh_btn
        if self.ctl.fr.get("only") is not None:
            # v1.0.38: one profile's own Refresh (master recovery step 5): only its card, the header stays as it is
            for k, r in out.items():
                if r["limit"] == "unknown":
                    self.set_result(k, "info", "Limit: Unknown", "No answer in this Refresh")
            self.rebuild()
            return
        b.setText("  Refresh")
        b.setEnabled(True)
        unk = 0
        for k, r in out.items():
            if r["limit"] == "unknown":
                self.set_result(k, "info", "Limit: Unknown", "Is Refresh mein jawab nahi aaya")
            elif isinstance(r["limit"], dict) and r["limit"].get("planner"):
                self.set_result(k, "info", "Planner (ChatGPT)", "Hark limit check skip")
            if "unknown" in (r["vpn"], r["activity"], r["limit"]):
                unk += 1
        counts = {}
        for k, r in out.items():
            counts[r["activity"]] = counts.get(r["activity"], 0) + 1
        summary = ", ".join(f"{a} {n}" for a, n in counts.items()) or "no open profiles"
        rec_sum = ""
        ar = self._all
        if ar is not None and ar.done and not (self.ctl.fr.get("only")):
            rec_sum = "\n" + "\n".join(f"{n}: {st}" + (f" — {t}" if t else "") for n, st, t in ar.summary())
        b.setToolTip(f"Last refresh {time.strftime('%H:%M:%S')}: {summary}" + (f" · {unk} with Unknown" if unk else "") + rec_sum)
        for k, v in self.recovery_note.items():
            self.set_result(k, *v)
        self.rebuild()
        # what each card shows now (names + results only, no secrets): for checking the Refresh by hand / tests
        try:
            import json
            rows = {}
            for k, r in out.items():
                p = self.ctl.profile(k)
                res = self.results.get(k) or ("", "", "")
                rows[r["name"]] = {"vpn": r["vpn"], "activity": r["activity"],
                                   "card_status": self.ctl.status(p) if p else "",
                                   "card_vpn": " ".join(x for x in self.ctl.vpn(p) if x) if p else "",
                                   "limit": f"{res[1]} {res[2]}".strip(),
                                   "recovery": " ".join(self.recovery_note.get(k, ("", "", ""))[1:]).strip()}
            with open(os.path.join(config.APPDATA, "last_refresh.json"), "w", encoding="utf-8") as f:
                json.dump({"t": time.time(), "profiles": rows,
                           "needs_reply": [a["profile_name"] for a in self.ctl.alerts.open_alerts()],
                           "recovery_only": {(self.ctl.profile(k).name if self.ctl.profile(k) else k): " ".join(v[1:])
                                             for k, v in self.recovery_note.items() if k not in out}}, f, indent=1)
        except Exception as e:
            config.log(f"last_refresh.json: {e}")

    def set_tab(self, t):
        self.tab = t
        (self.t_open if t == "open" else self.t_closed).setChecked(True)
        self.filter.setVisible(t == "open")
        self.seg.setVisible(t == "open")
        self.mvbtn.setVisible(t == "open")
        self.master_open.setVisible(t == "open")
        if self._menu is not None:
            self._close_menu()
        self.rebuild()

    def is_open(self, p):
        # any window of the profile counts, minimized ones too
        return bool(self.ctl.windows.get(p.directory))

    def set_mode(self, m):
        self.ctl.settings["view_mode"] = m
        self.ctl.settings.save()
        self.cols = self._calc_cols()
        self.rebuild()

    def update_browser_filter(self):
        pass                       # Cent Browser only

    def visible_profiles(self):
        q = self.search.text().strip().lower()
        f = self.filter.currentText()
        hid = set(self.ctl.settings["hidden_profiles"] or [])
        out = []
        for p in self.ctl.profiles:
            if p.directory in hid:
                continue
            if q and q not in (p.name + " " + p.email + " " + p.chrome_name + " " + p.gaia + " " + getattr(p, "old_name", "")).lower():
                continue
            if (self.tab == "open") != self.is_open(p):
                continue
            if self.tab == "open" and f != "All statuses" and self.ctl.status(p) != f:
                continue
            out.append(p)
        if self.fsel or self.fsort != pf.DEFAULT_SORT:
            now = time.time()
            infos = {p.directory: self.filter_info(p, now) for p in out}
            if self.fsel:
                out = [p for p in out if pf.matches(self.fsel, infos[p.directory], now)]
            if self.fsort != pf.DEFAULT_SORT:
                # v1.0.46 Sort by (Usage left / Name / Last checked); the default 'Last used' keeps the existing order
                return sorted(out, key=lambda p: pf.sort_key(self.fsort, infos[p.directory], p.name))
        # profiles needing a reply / open first, like the mock-up
        if self.tab == "closed":
            # pinned (continue tomorrow) first, then the most recently worked / noted, then by name
            n = self.ctl.notes
            # pinned first, then the most recently closed (Last Used), then the most recently noted, then by name
            return sorted(out, key=lambda p: (not n.pinned(p.tag), -n.closed(p.tag)[0], -n.updated(p.tag), p.name.lower()))
        rank = {"Needs reply": 0, "Running": 1, "Idle": 2, "Closed": 3}
        _, wids = self.ctl.team_profile_ids()
        # team workers go last, in team order, so their linked cards sit together under the planner
        return sorted(out, key=lambda p: (1, wids.index(p.tag), 0) if p.tag in wids else (0, 0, rank.get(self.ctl.status(p), 9)))

    def update_counts(self):
        hid = set(self.ctl.settings["hidden_profiles"] or [])
        ps = [p for p in self.ctl.profiles if p.directory not in hid]
        n = sum(1 for p in ps if self.is_open(p))
        if not self.fsel:
            self.t_open.setText(f"Open ({n})")
            self.t_closed.setText(f"Closed ({len(ps) - n})")
            return
        # v1.0.46 a filter is on: 'Open (5/12)' = profiles matching the filter / all of that tab
        now = time.time()
        fo = fc = 0
        for p in ps:
            if pf.matches(self.fsel, self.filter_info(p, now), now):
                if self.is_open(p):
                    fo += 1
                else:
                    fc += 1
        self.t_open.setText(f"Open ({fo}/{n})")
        self.t_closed.setText(f"Closed ({fc}/{len(ps) - n})")

    # ---------- v1.0.46 Filter ----------
    def filter_info(self, p, now=None):
        """What the filter / sort look at for one profile (all by its profile ID; nothing is asked from a browser)."""
        now = now or time.time()
        tag = p.tag
        d = m = None
        checked = 0
        u = getattr(self.ctl, "usage", None)
        try:
            if u is not None and u.has(tag):
                d, m = u.left(tag)
                checked = u.get(tag).get("checked") or 0
        except Exception:
            pass
        n = self.ctl.notes
        closed_ts = st = 0
        src = ""
        try:
            closed_ts = n.closed(tag)[0] or 0
            if hasattr(n, "started"):
                st, src = n.started(tag)
        except Exception:
            pass
        last = now if self.is_open(p) else max(closed_ts, st or 0)
        try:
            proj = bool(n.latest(tag))
        except Exception:
            proj = False
        try:
            gr = pf.groups_of(self.ctl.settings, tag)
        except Exception:
            gr = set()
        return {"d": d, "m": m, "checked": checked, "last_used": last, "last_src": src, "has_project": proj, "groups": gr}

    def set_filter(self, sel, sort):
        sel = list(dict.fromkeys(sel))
        if (sel, sort) == (list(self.fsel), self.fsort):
            return
        self.fsel, self.fsort = sel, sort
        pf.save_state(self.ctl.settings, sel, sort)
        self._filter_ui()
        self.rebuild()

    def remove_filter(self, key):
        self.set_filter([k for k in self.fsel if k != key], self.fsort)
        pop = self._fpop
        try:
            if pop is not None and key in pop.checks:
                pop.checks[key].blockSignals(True)
                pop.checks[key].setChecked(False)
                pop.checks[key].blockSignals(False)
        except RuntimeError:
            pass

    def _filter_ui(self):
        n = len(self.fsel)
        self.fbtn.setText(f"  Filter ({n})" if n else "  Filter")
        self.fbtn.setAccessibleName(f"Filter ({n})" if n else "Filter")
        self.fbtn.setStyleSheet("QPushButton#filterBtn{font-size:15px;padding:6px 16px;" +
                                ("background:#F4FCE8;border:1.5px solid #7BD21A;color:#1F2A12;font-weight:600;}" if n else "}"))
        items = [(k, pf.chip_text(self.ctl.settings, k)) for k in self.fsel]
        if self.fsort != pf.DEFAULT_SORT:
            items.append(("sort:" + self.fsort, "Sort: " + dict(pf.SORTS)[self.fsort]))
        self.chips.set_items(items)
        for k, c in self.chips.chips.items():
            if k.startswith("sort:"):
                try:
                    c.removed.disconnect()
                except Exception:
                    pass
                c.removed.connect(lambda *_: self.set_filter(self.fsel, pf.DEFAULT_SORT))

    def open_filter(self):
        from .profile_filter_ui import FilterPopup
        try:
            if self._fpop is not None:
                self._fpop.close()
        except RuntimeError:
            pass
        pop = FilterPopup(self)
        pop.destroyed.connect(lambda *_: setattr(self, "_fpop", None))
        self._fpop = pop
        g = self.fbtn.mapToGlobal(QPoint(0, self.fbtn.height() + 2))
        pop.adjustSize()
        scr = QGuiApplication.screenAt(g) or QGuiApplication.primaryScreen()
        if scr is not None:
            a = scr.availableGeometry()
            g.setX(max(a.left(), min(g.x() - 14, a.right() - pop.width())))
        pop.move(g)
        pop.show()
        return pop

    def manage_groups(self):
        from .profile_filter_ui import GroupsDialog
        dlg = GroupsDialog(self)
        self._gdlg = dlg
        dlg.setAttribute(Qt.WA_DeleteOnClose, True)
        dlg.open()
        return dlg

    def filter_groups_changed(self):
        """A group was made / renamed / deleted / (un)assigned: chips, counts and rows follow."""
        try:
            gids = {g["id"] for g in pf.groups(self.ctl.settings)}
        except Exception:
            gids = set()
        sel = [k for k in self.fsel if not k.startswith("group:") or k[6:] in gids]
        if sel != list(self.fsel):
            self.fsel = sel
            pf.save_state(self.ctl.settings, sel, self.fsort)
        self._filter_ui()
        self.rebuild()

    def add_to_group(self, gid, dirs=None):
        dirs = dirs if dirs is not None else [k for k in self.sel.order if k in self.selected]
        tags = [self.ctl.profile(k).tag for k in dirs if self.ctl.profile(k)]
        ok = pf.add_members(self.ctl.settings, gid, tags)
        self.filter_groups_changed()
        return ok

    def remove_from_group(self, gid, dirs=None):
        dirs = dirs if dirs is not None else [k for k in self.sel.order if k in self.selected]
        tags = [self.ctl.profile(k).tag for k in dirs if self.ctl.profile(k)]
        ok = pf.remove_members(self.ctl.settings, gid, tags)
        self.filter_groups_changed()
        return ok

    def group_menu(self, mode, gpos=None):
        """'Add to group…' / 'Remove from group' from the right-click menu: a small menu of the groups."""
        dirs = [k for k in self.sel.order if k in self.selected]
        if not dirs:
            return None
        m = QMenu(self)
        m.setStyleSheet("QMenu{background:white;border:1px solid #E3E6EA;border-radius:10px;padding:6px;font-size:15px;}"
                        "QMenu::item{padding:6px 18px;border-radius:6px;}QMenu::item:selected{background:#F4FCE8;color:#111418;}")
        gs = pf.groups(self.ctl.settings)
        tags = {self.ctl.profile(k).tag for k in dirs if self.ctl.profile(k)}
        if mode == "add":
            for g in gs:
                m.addAction(g["name"], lambda gid=g["id"]: self.add_to_group(gid, dirs))
            if gs:
                m.addSeparator()

            def new():
                name, ok = QInputDialog.getText(self, "New group", "Group name:")
                if ok and name.strip():
                    gid = pf.create_group(self.ctl.settings, name)
                    self.add_to_group(gid, dirs)
            m.addAction("New group…", new)
        else:
            mine = [g for g in gs if tags & set(g.get("members") or [])]
            for g in mine:
                m.addAction(g["name"], lambda gid=g["id"]: self.remove_from_group(gid, dirs))
            if len(mine) > 1:
                m.addSeparator()
                m.addAction("All groups", lambda: self.remove_from_group(None, dirs))
            if not mine:
                a = m.addAction("Not in any group")
                a.setEnabled(False)
        self._gmenu = m
        m.popup(gpos or QCursor.pos())
        return m

    def rebuild(self):
        clear_layout_widgets(self.grid)   # never setParent(None): see widgets.clear_layout_widgets
        self.items = {}
        mode = self.ctl.settings["view_mode"]
        self.update_browser_filter()
        ps = self.visible_profiles()
        self._sig = (self.tab, [p.directory for p in ps])
        self.update_counts()
        self.sel.set_visible([p.directory for p in ps])     # selection = visible rows of this tab + filter only
        self._shown_sel = set(self.selected)                 # the new rows are drawn with it
        self.master_closed = None
        self._sel_text()
        self._cent_banner()
        if self.tab == "closed":
            self.overlay.sync()
            return self._build_closed(ps)
        cells = self._team_cells(ps) if mode == "grid" else None
        for i, p in enumerate(ps):
            if mode == "list":
                w = ProfileRow(self, p)
                self.grid.addWidget(w, i, 0)
            else:
                w = ProfileCard(self, p)
                r, c = cells[p.directory] if cells else (i // self.cols, i % self.cols)
                self.grid.addWidget(w, r, c)
            self.items[p.directory] = w
            w.refresh()
        self._sel_text()
        if not ps:
            self.grid.addWidget(label("Koi profile khula nahi. Closed tab se Launch karein." if self.tab == "open" and not self.search.text().strip() and not self.fsel else "Koi profile nahi mila.", obj="muted"), 0, 0)
        ncols = self.cols if mode == "grid" else 1
        for c in range(8):
            # only real columns stretch (equal widths); empty columns must not eat space
            self.grid.setColumnStretch(c, 1 if c < ncols else 0)
        self.grid.setRowStretch(self.grid.rowCount(), 1)
        pid, wids = self.ctl.team_profile_ids()
        team_here = mode == "grid" and any(getattr(w, "p", None) is not None and w.p.tag in wids + [pid] for w in self.items.values())
        self.grid.setVerticalSpacing(74 if team_here else 18)   # room for the repo badge between rows
        # no Planner card in view (closed / filtered): the badge sits above the first worker row, so that row
        # needs room above it too, otherwise the badge covers the top cards' names
        planner_here = any(getattr(w, "p", None) is not None and w.p.tag == pid for w in self.items.values())
        m = self.grid.contentsMargins()
        self.grid.setContentsMargins(m.left(), 64 if team_here and not planner_here else 0, m.right(), m.bottom())
        QTimer.singleShot(0, self.overlay.sync)

    def _team_cells(self, ps):
        """Grid cells when a Shared Repo Team is visible: the Planner in the middle of the row right above its
        workers (like the mock-up), the workers together on the next row(s), every other profile around them."""
        pid, wids = self.ctl.team_profile_ids()
        workers = [p for p in ps if p.tag in wids]
        planner = next((p for p in ps if p.tag == pid), None)
        if not workers and not planner:
            return None
        cols = max(1, self.cols)
        others = [p for p in ps if p not in workers and p is not planner]
        cells, row = {}, 0
        if planner is not None:
            mid = cols // 2
            free = [c for c in range(cols) if c != mid]
            cells[planner.directory] = (0, mid)
            for c in free:
                if others:
                    cells[others.pop(0).directory] = (0, c)
            row = 1
        for i, p in enumerate(workers):
            cells[p.directory] = (row + i // cols, i % cols)
        row += (len(workers) + cols - 1) // cols
        for i, p in enumerate(others):
            cells[p.directory] = (row + i // cols, i % cols)
        return cells

    def _cent_banner(self):
        err = self.ctl.cent_error
        self.cent_banner.setText("\u26A0 " + err if err else "")
        self.cent_banner.setVisible(bool(err))

    def _build_closed(self, ps):
        for c in range(8):
            self.grid.setColumnStretch(c, 1 if c == 0 else 0)
        tbl = QFrame()
        tbl.setObjectName("closedTbl")
        tbl.setStyleSheet("QFrame#closedTbl{background:white;border:1px solid #E3E6EA;border-radius:14px;}")
        tv = QVBoxLayout(tbl)
        tv.setContentsMargins(1, 1, 1, 1)
        tv.setSpacing(0)
        head = QFrame()
        head.setObjectName("closedHead")
        head.setStyleSheet("QFrame#closedHead{background:#F3F4F5;border:none;border-bottom:1px solid #E3E6EA;border-top-left-radius:13px;border-top-right-radius:13px;}")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(18, 12, 22, 12)
        hh.setSpacing(12)
        self.master_closed = CheckBox(master=True)
        self.master_closed.setToolTip("Sab visible (search filter ke mutabiq) profiles select / unselect")
        self.master_closed.setAccessibleName("Select all visible closed profiles")
        self.master_closed.clicked.connect(self.master_click)
        hh.addWidget(self.master_closed)
        num_sp = QLabel()
        num_sp.setFixedWidth(26)
        hh.addWidget(num_sp)
        l_prof = label("Profile", size=17, bold=True)
        l_prof.setObjectName("closedHeadProfile")
        l_prof.setFixedWidth(NAME_W)
        hh.addWidget(l_prof)
        l_lp = label("Last Project", size=17, bold=True)
        l_lp.setObjectName("closedHeadProject")
        l_lp.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hh.addWidget(l_lp, 1)
        l_br = label("Last Used", size=17, bold=True)
        l_br.setFixedWidth(150)
        hh.addWidget(l_br)
        l_us = label("Usage left", size=17, bold=True)
        l_us.setFixedWidth(USAGE_W)
        hh.addWidget(l_us)
        l_act = label("Action", size=17, bold=True)
        l_act.setFixedWidth(ACTION_W)
        l_act.setAlignment(Qt.AlignCenter)
        hh.addWidget(l_act)
        tv.addWidget(head)
        for i, p in enumerate(ps):
            r = ClosedRow(self, p, last=(i == len(ps) - 1))
            tv.addWidget(r)
            self.items[p.directory] = r
        if not ps:
            e = label("Koi band profile nahi mila." if self.search.text().strip() or self.fsel else "Sab profiles khule hain.", obj="muted")
            e.setContentsMargins(26, 16, 26, 16)
            tv.addWidget(e)
        self.grid.addWidget(tbl, 0, 0)
        self.grid.setRowStretch(self.grid.rowCount(), 1)
        self._sel_text()

    def refresh(self):
        if (self.tab, [p.directory for p in self.visible_profiles()]) != getattr(self, "_sig", None):
            return self.rebuild()
        self.update_counts()
        for w in self.items.values():
            w.refresh()
        if self.overlay.links:
            t = self.repo_badge_text()
            if self.overlay.badge.text() != t:
                self.overlay.sync()

    CARD_MIN = 260
    GAP = 18

    def _calc_cols(self):
        w = self.scroll.viewport().width() - 6  # grid right margin
        return max(1, min(4, (w + self.GAP) // (self.CARD_MIN + self.GAP)))

    def _layout_bar(self, narrow):
        if narrow == self._bar_narrow:
            return
        self._bar_narrow = narrow
        for w in (self.searchwrap, self.bfilter, self.filter, self.seg, self.addbtn, self.selbox, self.mvbtn):
            self.bar.removeWidget(w)
        for c in range(7):
            self.bar.setColumnStretch(c, 0)
        if narrow:  # two rows: search, then status + view + add
            self.bar.addWidget(self.searchwrap, 0, 0, 1, 5)
            self.bar.addWidget(self.filter, 1, 0)
            self.bar.addWidget(self.seg, 1, 1)
            self.bar.addWidget(self.selbox, 1, 2)
            self.bar.addWidget(self.mvbtn, 1, 3)
            self.bar.addWidget(self.addbtn, 1, 4)
            self.bar.setColumnStretch(0, 1)
            self.bar.setColumnStretch(2, 1)
        else:
            self.bar.addWidget(self.searchwrap, 0, 0, 1, 2)
            self.bar.addWidget(self.filter, 0, 2)
            self.bar.addWidget(self.seg, 0, 3)
            self.bar.addWidget(self.selbox, 0, 4)
            self.bar.addWidget(self.mvbtn, 0, 5)
            self.bar.addWidget(self.addbtn, 0, 6)
            self.bar.setColumnStretch(0, 3)
            self.bar.setColumnStretch(1, 2)
            self.bar.setColumnStretch(2, 2)
            self.bar.setColumnStretch(4, 1)

    def _update_cols(self):
        self._layout_bar(self.width() < 1060)
        cols = self._calc_cols()
        if cols != self.cols:
            self.cols = cols
            if self.ctl.settings["view_mode"] == "grid" and self.tab != "closed":
                self.rebuild()            # the Closed table does not depend on the card columns (no needless rebuild)

    def eventFilter(self, obj, e):
        if obj is self.scroll.viewport() and e.type() == QEvent.Resize:
            self._update_cols()
        if obj is self.holder and e.type() in (QEvent.Resize, QEvent.LayoutRequest) and getattr(self, "overlay", None):
            QTimer.singleShot(0, self.overlay.relayout)
        if obj is self.holder:
            t = e.type()
            if t == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
                self.drag_press(e.globalPosition().toPoint(), None, e.modifiers())
                return True
            if t == QEvent.MouseMove and self._drag:
                self.drag_move(e.globalPosition().toPoint())
                return True
            if t == QEvent.MouseButtonRelease and e.button() == Qt.LeftButton:
                self.drag_release(e.globalPosition().toPoint())
                return True
        return super().eventFilter(obj, e)

    # a drag may also start in the page margin next to the cards
    def _in_cards_area(self, e):
        return e.position().y() >= self.scroll.geometry().top()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._in_cards_area(e):
            self.drag_press(e.globalPosition().toPoint(), None, e.modifiers())
            return e.accept()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag:
            self.drag_move(e.globalPosition().toPoint())
            return e.accept()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drag:
            self.drag_release(e.globalPosition().toPoint())
            return e.accept()
        super().mouseReleaseEvent(e)

    # ---------- selection (v1.0.16: checkboxes, master tri-state, drag range, Ctrl / Shift click) ----------
    def _row_rect(self, w):
        return QRect(w.mapTo(self.holder, QPoint(0, 0)), w.size())

    def _row_at(self, pt):
        """The visible row / card under a holder point; for a table row (Closed) the nearest row by height."""
        rows = [(k, self._row_rect(self.items[k])) for k in self.sel.order if k in self.items]
        for k, r in rows:
            if r.contains(pt):
                return k
        if self.tab == "closed" and rows:
            if pt.y() < rows[0][1].top():
                return rows[0][0]
            if pt.y() > rows[-1][1].bottom():
                return rows[-1][0]
        return None

    def drag_press(self, gpos, item, mods, on_cb=False):
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)
        o = self.holder.mapFromGlobal(gpos)
        start = item.p.directory if item is not None else (self._row_at(o) if self.tab == "closed" else None)
        self._drag = {"o": o, "item": item, "ctrl": ctrl, "shift": shift, "cb": on_cb, "moved": False, "start": start,
                      "base": set(self.selected) if (ctrl or on_cb) else set()}

    def drag_move(self, gpos):
        d = self._drag
        if not d:
            return
        pt = self.holder.mapFromGlobal(gpos)
        if not d["moved"] and (pt - d["o"]).manhattanLength() < 8:
            return
        d["moved"] = True
        if self.tab == "closed":
            # table rows: everything between the row the drag started on and the row under the mouse
            cur = self._row_at(pt)
            if d["start"] and cur:
                self.set_selection(self.sel.drag(d["base"], d["start"], cur))
            return
        r = QRect(d["o"], pt).normalized()
        self.band.setGeometry(r.intersected(self.holder.rect()))
        self.band.show()
        self.band.raise_()
        hit = {k for k, w in self.items.items() if isinstance(w, (ProfileCard, ProfileRow)) and self._row_rect(w).intersects(r)}
        self.set_selection(d["base"] | hit)

    def drag_release(self, gpos):
        d, self._drag = self._drag, None
        self.band.hide()
        if not d:
            return
        if d["moved"]:
            if d["start"]:
                self.sel.anchor = d["start"]
            return
        it = d["item"]
        if it is None:
            if not d["ctrl"]:
                self.set_selection(set())
            return
        k = it.p.directory
        if d["shift"]:
            self.set_selection(self.sel.shift_to(k, add=d["ctrl"] or d["cb"]))
        elif d["ctrl"] or d["cb"]:
            self.set_selection(self.selected ^ {k}, anchor=k)
        else:
            self.set_selection({k}, anchor=k)

    def set_selection(self, dirs, anchor=None):
        dirs = {k for k in dirs if k in self.items and isinstance(self.items[k], (ProfileCard, ProfileRow, ClosedRow))}
        if anchor is not None:
            self.sel.anchor = anchor
        self.sel.set(dirs)
        if self.selected == getattr(self, "_shown_sel", None):
            return
        self._shown_sel = set(self.selected)
        for k, w in self.items.items():
            if isinstance(w, (ProfileCard, ProfileRow)):
                w.refresh()
            elif isinstance(w, ClosedRow):
                w.update_sel()
        self._sel_text()
        self.selection_changed.emit()

    def master_click(self):
        self.set_selection(set() if self.sel.state() == multiselect.ALL else set(self.sel.order))

    def select_all_visible(self):
        self.set_selection(set(self.sel.order))

    def _sel_text(self):
        n = len(self.selected)
        self.sel_label.setText(f"{n} selected" if n else "")
        st = self.sel.state()
        for m in (self.master_open, self.master_closed):
            try:
                if m is not None:
                    m.set_state(st)
                    m.setAccessibleName(f"Select all visible profiles ({st})")
            except RuntimeError:      # the old table header was deleted by a rebuild
                pass

    # ---------- right-click menu ----------
    def open_selected(self):
        """Selected profiles whose browser runs (Stop Browser applies to these)."""
        return [k for k in sorted(self.selected) if self.ctl.windows.get(k) or k in self.ctl.embedded]

    def menu_entries(self):
        items = multiselect.menu_items(len(self.selected), self.tab, len(self.open_selected()))
        # v1.0.46 profile groups (Filter): just above Delete
        return items[:-1] + [("group_add", "Add to group…", "folder"), ("group_remove", "Remove from group", "folder"), None] + items[-1:]

    def selection_menu(self, gpos):
        if not self.selected:
            return
        self._close_menu()
        m = SelectionMenu(self)
        m.picked.connect(self.on_menu)
        m.destroyed.connect(lambda *_: setattr(self, "_menu", None))
        self._menu = m
        m.popup(gpos)

    def _close_menu(self):
        try:
            if self._menu is not None:
                self._menu.close()
        except RuntimeError:
            pass
        self._menu = None

    def on_menu(self, key):
        dirs = [k for k in self.sel.order if k in self.selected]
        if key == "select_all":
            self.select_all_visible()
        elif key == "unselect_all":
            self.set_selection(set())
        elif key == "usage":
            self.run_usage(dirs)
        elif key == "limit":
            self.run_check(dirs)
        elif key == "install":
            self.run_install(dirs)
        elif key == "stop":
            self.stop_browsers(dirs)
        elif key == "delete":
            self.confirm_delete(dirs)
        elif key in ("group_add", "group_remove"):
            self._close_menu()
            self.group_menu("add" if key == "group_add" else "remove")

    # ---------- Check Usage (the existing read-only usage check, per selected profile) ----------
    def run_usage(self, dirs):
        for k in dirs:
            p = self.ctl.profile(k)
            if not p:
                continue
            if not (self.ctl.windows.get(k) or k in self.ctl.embedded):
                self.set_result(k, "info", "Closed", "Check Usage: Not checked")
                continue
            if self.ctl.is_planner(p):
                self.set_result(k, "info", "Planner (ChatGPT)", "Hark usage check skip")
                continue
            self._usage_wait[k] = time.time()
            self.ctl.usage_check(p, "menu Check Usage")
            self.set_result(k, "run", "Checking usage\u2026", "Bridge se reading")
        if self._usage_wait:
            QTimer.singleShot(1000, self._usage_tick)

    def _usage_tick(self):
        now = time.time()
        for k, t0 in list(self._usage_wait.items()):
            p = self.ctl.profile(k)
            if not p:
                self._usage_wait.pop(k, None)
                continue
            r = self.ctl.usage.get(p.tag)
            if (r.get("checked") or 0) >= t0 and self.ctl.usage.has(p.tag):
                d, m = self.ctl.usage.left(p.tag)
                self._usage_wait.pop(k, None)
                self.set_result(k, "ok", "Usage updated", f"D {d}% \u00b7 M {m}% left")
            elif (r.get("failed") or 0) >= t0:
                self._usage_wait.pop(k, None)
                self.set_result(k, "fail", "No usage reading", r.get("fail_why") or "")
            elif now - t0 > 75:
                self._usage_wait.pop(k, None)
                self.set_result(k, "fail", "No answer", "Check Usage: bridge ne jawab nahi diya")
        if self._usage_wait:
            QTimer.singleShot(1000, self._usage_tick)

    # ---------- Stop Browser (Open tab menu): only that profile's own Cent ----------
    def stop_browsers(self, dirs):
        for k in dirs:
            p = self.ctl.profile(k)
            if not p or k in self._stopping:
                continue
            if not (self.ctl.windows.get(k) or k in self.ctl.embedded):
                continue
            self._stopping.add(k)
            self.set_result(k, "run", "Stopping\u2026", "Sirf is profile ka browser band ho raha hai")
            self.ctl.stop_profile(p)

    def on_stop_done(self, k, ok, msg):
        self._stopping.discard(k)
        self.ctl.refresh_windows()        # the last window is gone: Last Used saved, the row moves to Closed
        if ok:
            self.results.pop(k, None)     # a closed row starts clean
            config.log(f"stop browser {k}: {msg}")
        else:
            self.set_result(k, "fail", "Stop failed", msg)
        self.refresh()

    # ---------- Delete Profile ----------
    def confirm_delete(self, dirs):
        ok, refused = self.ctl.plan_delete(dirs)
        dlg = DeleteDialog(self, ok, refused)
        self._del_dlg = dlg
        dlg.accepted.connect(lambda: self._do_delete([it["key"] for it in ok]))
        dlg.finished.connect(lambda *_: setattr(self, "_del_dlg", None))
        dlg.open()
        return dlg

    def _do_delete(self, keys):
        if not keys:
            return
        self.sel_label.setText(f"Deleting {len(keys)}\u2026")
        self.ctl.delete_profiles(keys)

    def on_delete_done(self, done, refused):
        for it in done:
            self.results.pop(it["key"], None)
        for it in refused:
            self.set_result(it["key"], "fail", "Not deleted", it["why"])
        self.rebuild()
        msg = f"Deleted {len(done)}" + (f" \u00b7 {len(refused)} not deleted" if refused else "")
        self.sel_label.setText(msg)
        self.last_delete = {"done": done, "refused": refused}

    def set_result(self, k, kind, text, sub):
        self.results[k] = (kind, text, sub)
        w = self.items.get(k)
        if w is not None and hasattr(w, "show_result"):
            w.show_result()

    # ---------- Check Limit (read only) ----------
    def run_check(self, dirs):
        for k in dirs:
            p = self.ctl.profile(k)
            if not p:
                continue
            if not self.ctl.windows.get(k):
                self.set_result(k, "info", "Closed", "Check Limit: Not checked")
                continue
            self._cid += 1
            cid = self._cid
            self._checks[cid] = k
            if self.ctl.bridge_seen(p, 10) and self.ctl.bridge_ver(p) == EXT_VER:
                self._send_check(p, cid)
                continue
            # bridge silent: is it installed + enabled here? then pair it with this profile and wait for it
            if not chrome_mod.bridge_installed(p, True):
                self._checks.pop(cid, None)
                self.set_result(k, "fail", "Bridge disconnected", "Bridge install nahi · Check Limit: Not checked")
                config.log(f"check limit {k}: bridge not installed/enabled")
                continue
            self.set_result(k, "run", "Connecting…", "Bridge ko is profile se jod raha hoon")
            self.ctl.pair_bridge(p)
            self._wait_live(p, cid, time.time() + 35)

    def _wait_live(self, p, cid, end):
        if cid not in self._checks:
            return
        if self.ctl.bridge_seen(p, 15):
            ver = self.ctl.bridge_ver(p)
            if ver and ver != EXT_VER:
                # an old bridge copy is running: let it reload to the current files first (it reports again on reload)
                if not getattr(self, "_reload_sent", {}).get(cid):
                    self._reload_sent = getattr(self, "_reload_sent", {}) | {cid: True}
                    config.log(f"check limit {p.directory}: bridge {ver} -> reload to {EXT_VER}")
                    self.set_result(p.directory, "run", "Updating bridge…", f"v{ver} → v{EXT_VER}")
                    self.ctl.reload_bridge(p)
                QTimer.singleShot(700, lambda: self._wait_live(p, cid, end))
                return
            config.log(f"check limit {p.directory}: bridge connected (v{ver})")
            return self._send_check(p, cid)
        if time.time() > end:
            self._checks.pop(cid, None)
            config.log(f"check limit {p.directory}: bridge disconnected")
            return self.set_result(p.directory, "fail", "Bridge disconnected", "Check Limit: Not checked")
        QTimer.singleShot(700, lambda: self._wait_live(p, cid, end))

    def _send_check(self, p, cid):
        k = p.directory
        ver = self.ctl.bridge_ver(p)
        if ver and tuple(int(x) for x in ver.split(".")[:3]) < (1, 0, 7):
            # this browser still runs an old bridge copy that has no Check Limit (it updates when the browser restarts)
            self._checks.pop(cid, None)
            config.log(f"check limit {k}: bridge {ver} too old")
            return self.set_result(k, "fail", "Bridge update needed", f"v{ver} · browser restart karein · Not checked")
        self.set_result(k, "run", "Checking…", "Hark tab dekh raha hoon")
        self.ctl.check_limit(p, cid)
        QTimer.singleShot(45000, lambda: self._check_timeout(cid, k))

    def _check_timeout(self, cid, k):
        if self._checks.pop(cid, None):
            p = self.ctl.profile(k)
            if p and self.ctl.bridge_seen(p):
                self.set_result(k, "fail", "No answer", "Check Limit: Not checked")
            else:
                self.set_result(k, "fail", "Bridge disconnected", "Check Limit: Not checked")

    def on_limit(self, k, res):
        cid = res.get("id")
        fr = self.ctl.fr
        late = isinstance(cid, str) and cid in (fr.get("cid") or {}) and not fr.get("running")
        if cid in self._checks:
            self._checks.pop(cid, None)
        tabs = [t for t in (res.get("tabs") or []) if t and not t.get("err")]
        lim = [t for t in tabs if t.get("reached")]
        if lim:
            reset = next((t["reset"] for t in lim if t.get("reset")), "")
            if reset[:5].lower() in ("today", "tomor"):
                reset = reset[0].lower() + reset[1:]
            out = ("limit", "Limit reached", f"Resets {reset}" if reset else "Reset time nahi dikha")
        elif any(t.get("loaded") and t.get("active") for t in tabs):
            out = ("ready", "Ready to work", "")
        elif any(t.get("signin") for t in tabs):
            out = ("fail", "Not signed in", "Hark sign-in page khula hai")
        elif any(t.get("loaded") for t in tabs):
            out = ("fail", "Not ready", "Message box active nahi")
        elif not tabs:
            out = ("fail", "Not ready", "Hark tab nahi mila")
        else:
            out = ("fail", "Not ready", "Hark chat load nahi hui")
        if late:
            out = (out[0], out[1], (out[2] + " · " if out[2] else "") + "late answer, after Refresh")
        config.log(f"check limit {k}: {out[1]} {out[2]} tabs={[(t.get('url','')[:40], t.get('reached'), t.get('loaded'), t.get('active')) for t in tabs]}")
        self.set_result(k, *out)

    # ---------- Install Hark Bridge ----------
    def run_install(self, dirs):
        ps = [p for p in (self.ctl.profile(k) for k in dirs) if p]
        if not ps:
            return
        for p in ps:
            self.set_result(p.directory, "info", "Queued", "Bridge install")
        threading.Thread(target=self._install_all, args=(ps,), daemon=True).start()

    def _install_all(self, ps):
        from .. import installer
        emit = self.relay.result.emit
        for p in ps:
            k = p.directory
            self.ctl.no_dock.add(k)      # the Extensions window is driven on the desktop, docked again afterwards
            try:
                running = bool(self.ctl.windows.get(k))
                emit(k, "run", "Checking…", "Bridge dhoond raha hoon")
                if self.ctl.bridge_live(p) or chrome_mod.bridge_installed(p, running):
                    config.log(f"bridge install {k}: already installed, skipped")
                    emit(k, "ok", "Already installed", "Skip kiya")
                    continue
                ext = config.ensure_profile_extension(p.data_dir, p.tag)     # Cent managed profiles only
                t0 = time.time()
                emit(k, "run", "Installing…", "Extensions · Load unpacked")
                ok, msg = installer.install_bridge(p, ext, self.ctl.exe_for(p))
                if not ok:
                    emit(k, "fail", "Install failed", msg)
                    continue
                emit(k, "run", "Verifying…", "Bridge report ka intezar")
                verified = ""
                end = time.time() + 40
                paired = False
                while time.time() < end and not verified:
                    st = self.ctl.state.get(k)
                    if st and st["t"] > t0:
                        verified = "bridge connected"
                    else:
                        if not paired and time.time() - t0 > 6 and chrome_mod.bridge_installed(p, True):
                            paired = True       # installed but not reporting under this profile yet: pair it
                            self.ctl.pair_bridge(p)
                        time.sleep(1)
                if not verified and chrome_mod.bridge_installed(p, True):
                    verified = "installed (connection pending)"
                config.log(f"bridge install {k}: {msg}; verify={verified or 'FAILED'}")
                emit(k, "ok" if verified else "fail", "Bridge installed" if verified else "Not verified",
                     f"Verified: {verified}" if verified else "Bridge ne report nahi kiya")
            except Exception as e:
                config.log(f"bridge install {k}: {e}")
                emit(k, "fail", "Install failed", str(e)[:60])
            finally:
                self.ctl.no_dock.discard(k)

    def showEvent(self, e):
        super().showEvent(e)
        self._update_cols()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_cols()

    def add_profile(self):
        """Non-modal: one Add profile window at a time; if setup is running (even hidden) bring it back."""
        from .add_profile import AddProfileDialog
        d = getattr(self, "_add_dlg", None)
        if d is not None:
            try:
                d.showNormal()
                d.raise_()
                d.activateWindow()
                return
            except RuntimeError:      # already deleted
                self._add_dlg = None
        d = AddProfileDialog(self)
        d.busy.connect(self._add_busy)
        self._add_dlg = d
        open_ = [(t, r) for t, r in self.ctl.setup_state.unfinished() if r.get("status") != "failed"]
        if open_:
            d.resume_saved(open_)     # unfinished setups (e.g. window closed mid-run): continue them first
        d.show()

    def resume_setups(self):
        """Manager start: setups left unfinished by the last run (setup_state.json) come back in the Add profile
        window. Open ones resume by themselves from their saved step; failed ones show the reason + Retry."""
        from .add_profile import AddProfileDialog
        if getattr(self, "_add_dlg", None) is not None:
            return
        entries = [(t, r) for t, r in self.ctl.setup_state.unfinished() if t in self.ctl.by_tag]
        if not entries:
            return
        d = AddProfileDialog(self)
        d.busy.connect(self._add_busy)
        self._add_dlg = d
        if d.resume_saved(entries):
            d.show()
        else:
            self._add_dlg = None
            d.deleteLater()

    def _add_busy(self, done, total):
        if done == -1:                # window closed
            self._add_dlg = None
            self.addbtn.setText("  Add profile")
            self.rebuild()
        elif done == -2:              # all jobs finished, window still open
            self.addbtn.setText("  Add profile · done")
        else:
            self.addbtn.setText(f"  Setup {done}/{total}…")
            self.addbtn.setToolTip("Add profile window: setup background mein chal raha hai")


# ======================= Alerts =======================
class AlertRow(QFrame):
    def __init__(self, page, a):
        super().__init__()
        self.page, self.a = page, a
        h = QHBoxLayout(self)
        h.setContentsMargins(24, 10, 18, 10)
        h.setSpacing(12)
        needs = a["status"] == "needs_reply"
        ic = IconLabel("chat", 30, ORANGE) if needs else IconLabel("checkcircle", 30, GREEN)
        h.addWidget(ic)
        name = label(a["profile_name"], size=18, bold=True)
        name.setFixedWidth(180)
        name.setToolTip(a.get("email", ""))
        h.addWidget(name)
        msg = label(a["question"], size=15, wrap=True)
        msg.setToolTip(f"{a['conv_title']}\n{a['question']}")
        msg.setMinimumWidth(200)
        h.addWidget(msg, 1)
        self.when = label(ago(a["received"]), size=15)
        self.when.setFixedWidth(110)
        h.addWidget(self.when)
        pill = QLabel()
        if needs:
            pill.setObjectName("pillNeeds")
            pill.setText("  Needs reply")
            ic2 = icons.pixmap("alertcircle", 18, "#B87500")
        else:
            pill.setObjectName("pillDone")
            pill.setText("  Resolved")
            ic2 = icons.pixmap("check", 18, GREEN)
        box = QHBoxLayout()
        box.setSpacing(0)
        wrap = QFrame()
        wrap.setObjectName("pillNeeds" if needs else "pillDone")
        wrap.setStyleSheet(f"#{wrap.objectName()}{{border-radius:8px;}}")
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(10, 5, 12, 5)
        icl = QLabel()
        icl.setPixmap(ic2)
        wl.addWidget(icl)
        t = QLabel("Needs reply" if needs else "Resolved")
        t.setStyleSheet("font-size:15px; background:transparent")
        wl.addWidget(t)
        wrap.setFixedWidth(150)
        h.addWidget(wrap)
        act = button("Open task", "outline") if needs else button("View task", "link")
        act.setFixedWidth(130)
        act.clicked.connect(lambda: page.ctl.open_task(a))
        h.addWidget(act)


class AlertsPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 10)
        v.setSpacing(18)
        v.addWidget(label("Alerts", obj="h1"))
        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.chips = []
        grp = QButtonGroup(self)
        for i, t in enumerate(["All alerts", "Needs reply", "Resolved"]):
            b = QPushButton(t)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setMinimumHeight(46)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("font-size:17px; padding: 8px 22px")
            grp.addButton(b, i)
            bar.addWidget(b)
            self.chips.append(b)
            b.clicked.connect(self.rebuild)
        self.chips[0].setChecked(True)
        bar.addStretch(1)
        self.search = SearchBox("Search alerts")
        self.search.setMinimumWidth(340)
        self.search.setMinimumHeight(48)
        self.search.textChanged.connect(self.rebuild)
        bar.addWidget(self.search)
        v.addLayout(bar)
        self.table = card()
        tv = QVBoxLayout(self.table)
        tv.setContentsMargins(0, 8, 0, 8)
        tv.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(30, 10, 18, 12)
        for txt, w in (("Profile", 222), ("Message", 0), ("Received", 110), ("Status", 150), ("Action", 130)):
            l = label(txt, size=18, bold=True)
            if w:
                l.setFixedWidth(w)
            head.addWidget(l, 0 if w else 1)
        tv.addLayout(head)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#E3E6EA")
        tv.addWidget(line)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        self.scroll.setWidget(self.body)
        tv.addWidget(self.scroll, 1)
        v.addWidget(self.table, 1)
        ctl.changed.connect(self.rebuild)
        self.t = QTimer(self, timeout=frame_guard.later(self.rebuild, "pages_rebuild"), interval=30000)
        self.t.start()
        self.rebuild()

    def select(self, idx):
        self.chips[idx].setChecked(True)
        self.rebuild()

    def rebuild(self):
        clear_layout_widgets(self.rows)   # never setParent(None): see widgets.clear_layout_widgets
        f = [b.isChecked() for b in self.chips].index(True)
        q = self.search.text().strip().lower()
        al = sorted(self.ctl.alerts.alerts, key=lambda a: (a["status"] != "needs_reply", -a["received"]))
        n = 0
        for a in al:
            if f == 1 and a["status"] != "needs_reply":
                continue
            if f == 2 and a["status"] != "resolved":
                continue
            if q and q not in (a["profile_name"] + " " + a["question"] + " " + a.get("conv_title", "")).lower():
                continue
            if n:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet("background:#ECEEF0; margin: 0 22px")
                self.rows.addWidget(line)
            self.rows.addWidget(AlertRow(self, a))
            n += 1
        if not n:
            e = label("Abhi koi alert nahi.", obj="muted")
            e.setContentsMargins(30, 20, 0, 20)
            self.rows.addWidget(e)
        self.rows.addStretch(1)


# ======================= Settings =======================
LOW_VOICE_LABEL = "Low Usage Voice Alert"   # Settings > Live Usage Monitor (v1.0.21; was "Low Usage Sound")
TEST_VOICE_LABEL = "Test Voice"             # plays the same voice line once


def row(text, widget, line=True):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 10, 0, 10)
    l = label(text, size=18)
    l.setMinimumWidth(110)
    h.addWidget(l)
    h.addSpacing(12)
    if isinstance(widget, (QLineEdit, QComboBox)) or widget.property("expand"):
        widget.setMinimumWidth(150)
        widget.setMaximumWidth(16777215)
        widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        h.addWidget(widget, 1)
    else:
        h.addStretch(1)
        h.addWidget(widget)
    if line:
        w.setStyleSheet("QWidget#r{border-bottom:1px solid #ECEEF0}")
    return w


def section(title, sub=None):
    c = card()
    v = QVBoxLayout(c)
    v.setContentsMargins(24, 18, 24, 18)
    v.setSpacing(4)
    v.addWidget(label(title, size=25, bold=True))
    if sub:
        v.addWidget(label(sub, size=16, color="#5B616B"))
    return c, v


def hline():
    l = QFrame()
    l.setFixedHeight(1)
    l.setStyleSheet("background:#ECEEF0")
    return l


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 18)
        outer.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(label("Settings", obj="h1"))
        head.addStretch(1)
        head.addWidget(label("Theme", size=18))
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.th_light = QPushButton("\u263C  Light")
        self.th_dark = QPushButton("\u263E  Dark")
        tg = QButtonGroup(self)
        for b, rad in ((self.th_light, "border-top-left-radius:9px;border-bottom-left-radius:9px;"),
                       (self.th_dark, "border-top-right-radius:9px;border-bottom-right-radius:9px;")):
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumSize(104, 40)
            b.setStyleSheet("font-size:16px;font-weight:600;" + rad)
            tg.addButton(b)
            seg.addWidget(b)
        self.th_light.setAccessibleName("Theme Light")
        self.th_dark.setAccessibleName("Theme Dark")
        self.th_light.setToolTip("Light theme (Save changes se save hota hai)")
        self.th_dark.setToolTip("Dark theme: charcoal, safed text, lime controls (Save changes se save hota hai)")
        # shown at once across the whole Manager; Save changes keeps it, Cancel goes back to the saved one
        self.th_light.clicked.connect(lambda: self.preview_theme("light"))
        self.th_dark.clicked.connect(lambda: self.preview_theme("dark"))
        head.addLayout(seg)
        outer.addLayout(head)
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        outer.addWidget(self.banner)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setMinimumWidth(0)
        g = QGridLayout(body)
        g.setContentsMargins(0, 0, 4, 0)
        g.setSpacing(18)
        sc.setWidget(body)
        outer.addWidget(sc, 1)

        # Browser & previews
        c1, v1 = section("Browser & previews")
        self.exe = QLineEdit()
        self.exe.setPlaceholderText("Cent Browser ki chrome.exe (khali = khud dhoondo)")
        self.exe.setMinimumHeight(38)
        self.exe.textChanged.connect(self._exe_hint)
        self.browse = button("Browse…", "outline")
        self.browse.setMinimumHeight(38)
        self.browse.clicked.connect(self.pick_exe)
        exe_w = QWidget()
        eh = QHBoxLayout(exe_w)
        eh.setContentsMargins(0, 0, 0, 0)
        eh.setSpacing(8)
        eh.addWidget(self.exe, 1)
        eh.addWidget(self.browse)
        exe_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.exe_hint = label("", size=13, color="#5B616B")
        self.exe_hint.setWordWrap(True)
        self.refresh_cb = QComboBox()
        self.refresh_cb.addItems(["2 seconds", "5 seconds", "10 seconds", "30 seconds", "60 seconds"])
        self.refresh_cb.setMinimumWidth(150)
        self.t_prev = Toggle()
        v1.addSpacing(8)
        exe_w.setProperty("expand", True)
        v1.addWidget(row("Cent Browser Path", exe_w))
        v1.addWidget(self.exe_hint); v1.addWidget(hline())
        v1.addWidget(row("Preview refresh", self.refresh_cb)); v1.addWidget(hline())
        v1.addWidget(row("Show browser previews", self.t_prev)); v1.addWidget(hline())
        # Live Usage Monitor: saved at once (restored after a restart); ON checks now, then every 60 s
        self.t_usage = Toggle()
        self.t_usage.setAccessibleName("Live Usage Monitor")
        self.t_usage.setToolTip("ON: har open profile ki Hark usage abhi aur phir har 60 seconds mein check hogi.\n"
                                "OFF: usage sirf Profiles page ke Refresh se check hogi.")
        v1.addWidget(row("Live Usage Monitor", self.t_usage))
        self.t_usage.toggled.connect(lambda on: self.ctl.set_usage_monitor(on) if not getattr(self, "_loading", False) else None)
        # Low Usage Voice Alert (v1.0.21, replaces the v1.0.17 horn): one calm voice line + popup when a Running
        # profile's fresh reading shows Daily or Monthly left at 15 % or below (same settings key low_usage_sound)
        v1.addWidget(hline())
        self.t_lowsound = Toggle()
        self.t_lowsound.setAccessibleName(LOW_VOICE_LABEL)
        self.t_lowsound.setToolTip("ON: jab kisi Running profile ki fresh usage reading mein Daily ya Monthly left 15% ya kam ho,\n"
                                   "ek dafa awaaz aayegi \"Some profiles are nearing their usage limits.\" aur popup (profile + remaining usage).\n"
                                   "Har profile ke liye sirf ek dafa: reset ya 15% se upar wapas aane ke baad hi dobara.\n"
                                   "OFF: koi awaaz nahi.")
        self.t_lowsound.toggled.connect(lambda on: self.ctl.set_low_usage_sound(on) if not getattr(self, "_loading", False) else None)
        self.test_voice_b = button(TEST_VOICE_LABEL, "outline")
        self.test_voice_b.setAccessibleName(TEST_VOICE_LABEL)
        self.test_voice_b.setToolTip("Wohi awaaz ek dafa sunayein (toggle ON ho ya OFF); koi popup nahi.")
        self.test_voice_b.setMinimumHeight(36)
        self.test_voice_b.clicked.connect(self.test_low_voice)
        ls_w = QWidget()
        lsh = QHBoxLayout(ls_w)
        lsh.setContentsMargins(0, 0, 0, 0)
        lsh.setSpacing(12)
        lsh.addWidget(self.test_voice_b)
        lsh.addWidget(self.t_lowsound)
        self.low_voice_row = row(LOW_VOICE_LABEL, ls_w)
        v1.addWidget(self.low_voice_row)
        # Auto Handoff (v1.0.18): its own toggle, independent of the sound
        v1.addWidget(hline())
        self.t_handoff = Toggle()
        self.t_handoff.setAccessibleName("Auto Handoff")
        self.t_handoff.setToolTip("ON: jab kisi Running profile ki fresh usage reading mein Daily ya Monthly left 15% se kam ho,\n"
                                  "us profile ki ACTIVE Hark chat mein handoff prompt (Copy Prompt wala) EK dafa khud bhej diya jayega.\n"
                                  "Har low episode mein sirf ek dafa: daily/monthly reset ya 15%+ par wapas aane ke baad hi dobara.")
        self.t_handoff.toggled.connect(lambda on: self.ctl.set_auto_handoff(on) if not getattr(self, "_loading", False) else None)
        v1.addWidget(row("Auto Handoff", self.t_handoff))
        v1.addStretch(1)
        g.addWidget(c1, 0, 0)

        # Telegram
        c2, v2 = section("Telegram", config.BOT_USERNAME)
        self.t_tg = Toggle()
        st = QWidget()
        sh = QHBoxLayout(st)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.addWidget(self.t_tg)
        sh.addSpacing(14)
        self.tg_dot = Dot(GRAY, 12)
        self.tg_lbl = label("Not set up", size=16)
        sh.addWidget(self.tg_dot)
        sh.addWidget(self.tg_lbl)
        v2.addWidget(row("Telegram alerts", st)); v2.addWidget(hline())
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText("Bot token paste karein")
        self.token.setMinimumWidth(150)
        self.token.setMinimumHeight(38)
        self.chat = QLineEdit()
        self.chat.setPlaceholderText("Chat ID")
        self.chat.setMinimumWidth(150)
        self.chat.setMinimumHeight(38)
        v2.addWidget(row("Bot token", self.token)); v2.addWidget(hline())
        v2.addWidget(row("Chat ID", self.chat)); v2.addWidget(hline())
        self.proxy_type = QComboBox()
        self.proxy_type.addItems(["Auto", "HTTP/HTTPS", "SOCKS5"])
        v2.addWidget(row("Proxy type", self.proxy_type)); v2.addWidget(hline())
        self.proxy = QLineEdit()
        self.proxy.setEchoMode(QLineEdit.Password)
        self.proxy.setPlaceholderText("IP:PORT:USERNAME:PASSWORD (sirf Telegram ke liye)")
        self.proxy.setMinimumHeight(38)
        v2.addWidget(row("Proxy", self.proxy))

        tb = QHBoxLayout()
        self.test_btn = button("Send test alert", "outline")
        self.test_btn.setMinimumSize(200, 44)
        self.test_btn.setStyleSheet("font-size:17px")
        self.test_btn.clicked.connect(self.send_test)
        tb.addStretch(1); tb.addWidget(self.test_btn); tb.addStretch(1)
        v2.addLayout(tb)
        self.test_res = label("", size=13, color="#5B616B")
        self.test_res.setAlignment(Qt.AlignCenter)
        self.test_res.setWordWrap(True)
        self.test_res.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v2.addWidget(self.test_res)
        g.addWidget(c2, 0, 1)

        # Startup & taskbar
        c3, v3 = section("Startup & taskbar")
        self.t_start, self.t_tray, self.t_restore = Toggle(), Toggle(), Toggle()
        self.t_dock = Toggle()
        self.t_dock.setAccessibleName("Keep Cent windows docked")
        v3.addSpacing(8)
        v3.addWidget(row("Start with Windows", self.t_start)); v3.addWidget(hline())
        v3.addWidget(row("Minimize to tray", self.t_tray)); v3.addWidget(hline())
        v3.addWidget(row("Restore last view", self.t_restore)); v3.addWidget(hline())
        v3.addWidget(row("Keep Cent windows docked", self.t_dock))
        g.addWidget(c3, 1, 0)

        # Desktop notifications
        c4, v4 = section("Desktop notifications")
        self.t_desk, self.t_click, self.t_sound = Toggle(), Toggle(), Toggle()
        v4.addSpacing(8)
        v4.addWidget(row("Needs reply alerts", self.t_desk)); v4.addWidget(hline())
        v4.addWidget(row("Open task on alert click", self.t_click)); v4.addWidget(hline())
        v4.addWidget(row("Play alert sound", self.t_sound))
        g.addWidget(c4, 1, 1)

        # Shared Repo Team
        c5, v5 = section("Shared Repo Team", "Planner + workers on one local git repo, a worktree per worker")
        self.team_lbl = label("", size=14, color="#5B616B")
        self.team_lbl.setWordWrap(True)
        self.team_lbl.setAccessibleName("Shared Repo Team summary")
        v5.addWidget(self.team_lbl)
        tb5 = QHBoxLayout()
        self.team_btn = button("Edit team…", "outline")
        self.team_btn.setMinimumHeight(40)
        self.team_btn.setAccessibleName("Edit Shared Repo Team")
        self.team_btn.clicked.connect(self.edit_team)
        tb5.addWidget(self.team_btn)
        tb5.addStretch(1)
        v5.addLayout(tb5)
        # Phone Link (v1.0.26): the user's own phone controls this Manager (live tiles, usage, voice notes)
        c6, v6 = section("Phone Link", "See the Multi-View tiles live, check usage and send voice notes from your phone (PIN, https)")
        if getattr(ctl, "phone", None) is not None:
            from .phone_ui import PhoneLinkSection
            self.phone_sec = PhoneLinkSection(ctl)
            v6.addWidget(self.phone_sec)
        g.addWidget(c6, 2, 0, 1, 2)
        g.addWidget(c5, 3, 0, 1, 2)
        # Updates (v1.0.29): GitHub check every 30 min, Update now (pull, install, build, restart; v1.0.31 source: no build)
        c7, v7 = section("Updates", "Get the newest version from GitHub in one step: pull, install and restart "
                         "(the EXE is rebuilt only when you run the EXE)")
        if getattr(ctl, "updates", None) is not None:
            from .update_ui import UpdateSection
            self.update_sec = UpdateSection(ctl)
            v7.addWidget(self.update_sec)
        g.addWidget(c7, 4, 0, 1, 2)
        # VPN (v1.0.36): automatic fallback to hide.me when Browsec has no internet (his request: ON by default)
        c8, v8 = section("VPN", "When Browsec says connected but a profile has no internet")
        self.t_vpnfb = Toggle()
        self.t_vpnfb.setAccessibleName("Auto fallback VPN (hide.me)")
        self.t_vpnfb.setToolTip("ON (v1.0.39 fast): a profile whose VPN badge shows no internet, VPN ? or Not US gets ONE quick\n"
                                "real page-load test; if it fails, Browsec is switched off and hide.me USA connected at once (no\n"
                                "Browsec off/on retry loop; the profile restarts once the first time, to load hide.me). Kill switch:\n"
                                "from before Browsec goes off until hide.me USA is proven, the profile's traffic is blocked (never\n"
                                "direct from your real IP); Hark tabs are paused meanwhile. hide.me fails -> Browsec only if it passes\n"
                                "the US + internet test, else red 'VPN failed · traffic blocked'. At most one automatic try per\n"
                                "profile per 10 minutes; every step (time-stamped) is in the recovery log. The ↻ icon runs the same\n"
                                "check now (on hide.me it tries Browsec first and stays on Browsec when it works).\n"
                                "OFF: nothing is switched; the badge just reports (a switched-off Browsec is still switched on by Refresh).\n"
                                "The location is locked to United States: hide.me always connects to USA (never\n"
                                "Netherlands / Switzerland); an exit that is not in the US is fixed like no internet.")
        v8.addSpacing(8)
        # v1.0.39 US lock (no toggle: the user's requirement holds always): shown so it is clear what recovery keeps
        self.vpn_loc = label("Location: United States (locked)", size=16)
        self.vpn_loc.setAccessibleName("VPN location: United States (locked)")
        self.vpn_loc.setToolTip("Every VPN recovery (Refresh, the VPN ↻ icon, the automatic fallback, Refresh all) keeps this\n"
                                "profile's exit in the United States: Browsec must be on United States, hide.me always uses USA.\n"
                                "An exit in another country shows 'VPN · Not US' (red) and is fixed back to US.")
        v8.addWidget(self.vpn_loc)
        # v1.0.39 kill switch (no toggle: no real-IP leak is the user's requirement)
        self.vpn_ks = label("Kill switch: on during every VPN switch (no real-IP leak)", size=14)
        self.vpn_ks.setAccessibleName("VPN kill switch: on during every VPN switch")
        self.vpn_ks.setToolTip("While a profile's VPN changes (Browsec -> hide.me USA, or back), its Hark Bridge blocks every page\n"
                               "request and holds a blackhole proxy, so nothing goes out directly from your real IP. It is released\n"
                               "only when the new VPN holds the proxy and a test page loads with a US exit. If no VPN works, the\n"
                               "profile stays blocked: 'VPN failed · traffic blocked' (red); press ↻ to try again.")
        v8.addWidget(self.vpn_ks)
        v8.addWidget(row("Auto fallback VPN (hide.me)", self.t_vpnfb))
        self.t_vpnfb.toggled.connect(self._vpnfb_toggled)
        g.addWidget(c8, 5, 0, 1, 2)
        # v1.0.40 short profile names (C1, C2, C3): prefix, lock, Restore old names (Undo); applied at once
        c9, v9 = section("Profiles", "Short sequential names (C1, C2, C3 ...). Only the shown name changes: profile IDs, "
                         "folders and data stay the same; the old name stays in each profile's tooltip")
        self.sn_prefix = QLineEdit()
        self.sn_prefix.setMaxLength(8)
        self.sn_prefix.setFixedWidth(110)
        self.sn_prefix.setMinimumHeight(36)
        self.sn_prefix.setAccessibleName("Profile name prefix")
        self.sn_prefix.setToolTip("Profiles are named <prefix><number>: C1, C2, C3 ... (no spaces, max 8 characters,\n"
                                  "must not end with a digit). Applied to every profile at once, open ones included.")
        self.sn_apply = button("Apply", "outline")
        self.sn_apply.setMinimumHeight(36)
        self.sn_apply.setAccessibleName("Apply profile name prefix")
        self.sn_apply.clicked.connect(self._sn_apply_prefix)
        self.sn_prefix.returnPressed.connect(self._sn_apply_prefix)
        pw = QWidget()
        pwh = QHBoxLayout(pw)
        pwh.setContentsMargins(0, 0, 0, 0)
        pwh.setSpacing(8)
        pwh.addWidget(self.sn_prefix)
        pwh.addWidget(self.sn_apply)
        v9.addSpacing(8)
        v9.addWidget(row("Name prefix", pw)); v9.addWidget(hline())
        self.t_snlock = Toggle()
        self.t_snlock.setAccessibleName("Lock short names")
        self.t_snlock.setToolTip("ON: every profile is always shown as <prefix><number>; Rename is off.\n"
                                 "OFF: Rename can give a profile its own name (it must not equal another profile's name).\n"
                                 "New profiles always get the next free number (the smallest one not in use).")
        self.t_snlock.toggled.connect(self._sn_lock_toggled)
        v9.addWidget(row("Lock short names", self.t_snlock)); v9.addWidget(hline())
        self.sn_undo = button("Restore old names", "outline")
        self.sn_undo.setMinimumHeight(36)
        self.sn_undo.setAccessibleName("Restore old names")
        self.sn_undo.clicked.connect(self._sn_undo)
        self.sn_state = label("", size=14, color="#5B616B")
        self.sn_state.setWordWrap(True)
        uw = QWidget()
        uwh = QHBoxLayout(uw)
        uwh.setContentsMargins(0, 0, 0, 0)
        uwh.setSpacing(10)
        uwh.addWidget(self.sn_state, 1)
        uwh.addWidget(self.sn_undo)
        uw.setProperty("expand", True)
        v9.addWidget(row("Short names", uw))
        g.addWidget(c9, 6, 0, 1, 2)
        ctl.team_changed.connect(self._team_summary)
        for c in (c1, c2, c3, c4, c5, c6, c7, c8, c9):
            c.setMinimumWidth(0)
            c.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.cancel = button("Cancel", "plain")
        self.cancel.setMinimumSize(170, 48)
        self.cancel.setStyleSheet("font-size:18px")
        self.save_b = button("Save changes", "primary")
        self.save_b.setMinimumSize(210, 48)
        self.save_b.setStyleSheet("font-size:18px")
        self.cancel.clicked.connect(self.load)
        self.save_b.clicked.connect(self.save)
        btns.addWidget(self.cancel)
        btns.addSpacing(10)
        btns.addWidget(self.save_b)
        outer.addLayout(btns)
        ctl.telegram_status.connect(self.on_tg)
        self.load()

    # ---------- v1.0.40 short names ----------
    def _sn_load(self):
        info = self.ctl.short_names_info() if hasattr(self.ctl, "short_names_info") else None
        if not info:
            return
        self._loading_sn = True
        self.sn_prefix.setText(info["prefix"])
        self.t_snlock.setChecked(bool(info["lock"]))
        self._loading_sn = False
        on = info["enabled"]
        pfx = info["prefix"]
        self.sn_undo.setText("Restore old names" if on else "Use short names")
        self.sn_undo.setAccessibleName(self.sn_undo.text())
        self.sn_undo.setToolTip("Every profile shows its old name again (IDs and folders were never changed).\n"
                                "'Use short names' gives each profile the same number again." if on else
                                f"Name every profile {pfx}1, {pfx}2, {pfx}3 ... again (the same numbers as before).")
        for w in (self.sn_prefix, self.sn_apply, self.t_snlock):
            w.setEnabled(on)
        self.sn_state.setText(f"On: {pfx}1, {pfx}2, {pfx}3 ... ({info['count']} profiles)" if on else
                              "Off: profiles show their old names")

    def _sn_apply_prefix(self):
        ok, msg = self.ctl.set_short_prefix(self.sn_prefix.text())
        self._sn_load()
        if not ok:
            self.sn_state.setText(msg)
        config.log(f"settings: short names prefix '{self.sn_prefix.text()}' -> {ok} {msg}")

    def _sn_lock_toggled(self, on):
        if getattr(self, "_loading_sn", False):
            return
        self.ctl.set_short_lock(on)
        self._sn_load()

    def _sn_undo(self):
        if self.ctl.short_names_info()["enabled"]:
            self.ctl.restore_old_names()
        else:
            self.ctl.use_short_names()
        self._sn_load()

    def _vpnfb_toggled(self, on):
        """v1.0.36: saved at once (like Live Usage Monitor)."""
        if getattr(self, "_loading", False):
            return
        self.ctl.settings["vpn_auto_fallback"] = bool(on)
        self.ctl.settings.save()
        config.log(f"settings: Auto fallback VPN (hide.me) {'ON' if on else 'OFF'}")
        if on and getattr(self.ctl, "vpnfb", None):
            self.ctl.vpnfb.prefetch()

    def test_low_voice(self):
        """Test Voice: speaks the Low Usage line once (toggle ON or OFF); no popup, nothing saved."""
        from .. import low_usage
        low_usage.play_voice(TEST_VOICE_LABEL)

    def preview_theme(self, name):
        from . import style
        self.th_light.setChecked(name == "light")
        self.th_dark.setChecked(name == "dark")
        style.apply_theme(name)
        config.log(f"theme: {name} (shown, not saved yet)")

    def load(self):
        s = self.ctl.settings
        saved = s["theme"] if s["theme"] in ("light", "dark") else "light"
        self.th_light.setChecked(saved == "light")
        self.th_dark.setChecked(saved == "dark")
        from . import style
        if style.theme() != saved:
            style.apply_theme(saved)          # Cancel: back to the saved theme
            config.log(f"theme: back to saved {saved}")
        self.exe.setText(s["browser_exe"] or "")
        self._exe_hint()
        self.refresh_cb.setCurrentText(f"{s['preview_refresh']} seconds")
        self.t_prev.setChecked(bool(s["show_previews"]))
        self._loading = True
        self.t_usage.setChecked(bool(s["usage_monitor"]))
        v_fb = s["vpn_auto_fallback"]
        self.t_vpnfb.setChecked(True if v_fb is None else bool(v_fb))
        self.t_lowsound.setChecked(bool(s["low_usage_sound"]))
        self.t_handoff.setChecked(bool(s["auto_handoff"]))
        self._loading = False
        self.t_tg.setChecked(bool(s["telegram_enabled"]))
        tok = config.get_bot_token()
        self._token_saved = bool(tok)
        self.token.clear()
        self.token.setPlaceholderText("•••••••• (saved)" if tok else "Bot token paste karein")
        self.chat.setText(str(s["telegram_chat_id"] or config.DEFAULT_CHAT_ID))
        self.proxy_type.setCurrentText(s["telegram_proxy_type"] or "Auto")
        self.proxy.clear()
        try:
            px = config.load_proxy(s)
        except Exception:
            px = None
        self.proxy.setPlaceholderText(("•••• saved: " + notify.mask_proxy(px)) if px else "IP:PORT:USERNAME:PASSWORD (sirf Telegram ke liye)")
        try:
            self.t_start.setChecked(config.get_start_with_windows())
        except Exception:
            self.t_start.setChecked(bool(s["start_with_windows"]))
        self.t_tray.setChecked(bool(s["minimize_to_tray"]))
        self.t_restore.setChecked(bool(s["restore_last_view"]))
        self.t_dock.setChecked(bool(s["keep_docked"]))
        self.t_desk.setChecked(bool(s["desktop_alerts"]))
        self.t_click.setChecked(bool(s["open_task_on_click"]))
        self.t_sound.setChecked(bool(s["play_sound"]))
        self.test_res.setText("")
        self.on_tg(self.ctl.tg_ok, self.ctl.tg_msg)
        ok, err = self.ctl.cent_status()
        if not ok:
            self.banner.setText("\u26A0 Cent Browser: " + err)
            self.banner.setAccessibleName("Cent Browser error")
            self.banner.show()
        self._team_summary()
        self._sn_load()

    def _team_summary(self):
        from .. import repo_team
        t = self.ctl.team()
        if not repo_team.is_configured(t):
            self.team_lbl.setText("Team set nahi. Edit team… se repo, Planner aur workers chunein.")
            return
        names = {p.tag: p.name for p in self.ctl.profiles}
        pl = t.get("planner") or {}
        ws = ", ".join(f"{w['alias']} = {names.get(w.get('profile_id'), w.get('profile_id'))}" for w in t["workers"])
        self.team_lbl.setText(f"Repo: {t['repo_path']}  •  base {t.get('base_ref')} ({(t.get('base_sha') or '')[:10]})\n"
                              f"Planner: {names.get(pl.get('profile_id'), '-')}  •  Workers: {ws}")

    def edit_team(self):
        from .team_dispatch import open_team_dialog
        open_team_dialog(self.ctl, self)

    def pick_exe(self):
        start = os.path.dirname(self.exe.text().strip()) or chrome_mod.detect_cent() or os.environ.get("LOCALAPPDATA", "C:\\")
        f, _ = QFileDialog.getOpenFileName(self, "Cent Browser chrome.exe chunein", start, "Cent Browser (chrome.exe)")
        if f:
            self.exe.setText(os.path.normpath(f))

    def _exe_hint(self):
        exe = self.exe.text().strip().strip('"')
        if not exe:
            found = chrome_mod.detect_cent()
            self.exe_hint.setText(f"Khud mila: {found}" if found else "\u26A0 Cent Browser nahi mila. Browse karke Cent ki chrome.exe chunein.")
        elif not os.path.isfile(exe):
            self.exe_hint.setText("\u26A0 Cent Browser exe nahi mili (file missing). Sahi Cent chrome.exe chunein.")
        elif not chrome_mod.is_cent_exe(exe):
            self.exe_hint.setText("\u26A0 Yeh Cent Browser nahi hai. Sirf Cent Browser supported hai (Chrome, Edge, Brave nahi).")
        else:
            self.exe_hint.setText(f"Cent Browser. Har profile ka alag folder: {config.browser_profiles_dir()}")

    def current_token(self):
        return self.token.text().strip() or config.get_bot_token()

    def save(self):
        s = self.ctl.settings
        exe = self.exe.text().strip().strip('"')
        if exe and not chrome_mod.is_cent_exe(exe):
            QMessageBox.warning(self, "Cent Browser Path", "Yeh Cent Browser ki chrome.exe nahi hai. Sirf Cent Browser supported hai.")
            return
        s["browser_exe"] = exe
        s["default_browser"] = "Cent Browser"
        s["preview_refresh"] = int(self.refresh_cb.currentText().split()[0])
        s["show_previews"] = self.t_prev.isChecked()
        s["telegram_enabled"] = self.t_tg.isChecked()
        s["telegram_chat_id"] = self.chat.text().strip()
        if not self._apply_proxy():
            return
        if self.token.text().strip():
            config.set_bot_token(self.token.text().strip())
        s["start_with_windows"] = self.t_start.isChecked()
        try:
            config.set_start_with_windows(self.t_start.isChecked())
        except Exception as e:
            QMessageBox.warning(self, "Startup", f"Windows startup set nahi ho saka: {e}")
        s["minimize_to_tray"] = self.t_tray.isChecked()
        s["restore_last_view"] = self.t_restore.isChecked()
        s["keep_docked"] = self.t_dock.isChecked()
        s["desktop_alerts"] = self.t_desk.isChecked()
        s["open_task_on_click"] = self.t_click.isChecked()
        s["play_sound"] = self.t_sound.isChecked()
        s["theme"] = "dark" if self.th_dark.isChecked() else "light"
        s.save()
        config.log(f"theme saved: {s['theme']}")
        self.ctl.reload_profiles()        # Cent path may have changed: only profiles of that Cent are listed
        ok, err = self.ctl.cent_status()
        if not ok:
            QMessageBox.warning(self, "Cent Browser Path", err)
        self.ctl.apply_preview_interval()
        self.banner.hide()
        self.load()
        self.ctl.check_telegram()
        self.saved.emit()
        self.test_res.setText("Settings save ho gayin.")

    def send_test(self):
        tok, chat = self.current_token(), self.chat.text().strip()
        if not tok or not chat:
            self.ask_secure("Test alert ke liye Bot Token aur Chat ID dono chahiye.")
            return
        # keep what was typed: token to Credential Manager, chat id to settings
        if self.token.text().strip():
            config.set_bot_token(self.token.text().strip())
            self.token.clear()
            self.token.setPlaceholderText("•••••••• (saved)")
        if not self._apply_proxy():
            self.test_btn.setEnabled(True)
            return
        if True:
            self.ctl.settings["telegram_chat_id"] = chat
            self.ctl.settings.save()
        tok = config.get_bot_token()
        self.banner.hide()
        self.test_btn.setEnabled(False)
        self.test_res.setText("getMe check kar raha hoon, phir test bhej raha hoon…")

        def done(ok, info):
            self.test_btn.setEnabled(True)
            self.test_res.setText(("✓ " + info) if ok else ("✗ Nahi gaya: " + info))
            self.on_tg(ok, "Telegram connected" if ok else "Telegram error: " + info)
        self.ctl.send_test(tok, chat, done)

    def _apply_proxy(self):
        """Validates the proxy field, stores it in Credential Manager and applies it to Telegram calls only."""
        s = self.ctl.settings
        s["telegram_proxy_type"] = self.proxy_type.currentText()
        txt = self.proxy.text().strip()
        try:
            if txt:
                px = notify.parse_proxy(txt, s["telegram_proxy_type"])
                if px["type"] == "auto":
                    px["type"] = notify.detect_type(px)
                    s["telegram_proxy_type"] = "SOCKS5" if px["type"] == "socks5" else "HTTP/HTTPS"
                    self.proxy_type.setCurrentText(s["telegram_proxy_type"])
                config.set_proxy_text(txt)
                self.proxy.clear()
                config.log(f"telegram proxy saved: {notify.mask_proxy(px)}")
            s.save()
            px = config.load_proxy(s)
            self.proxy.setPlaceholderText(("•••• saved: " + notify.mask_proxy(px)) if px else "IP:PORT:USERNAME:PASSWORD (sirf Telegram ke liye)")
            return True
        except Exception as e:
            self.test_res.setText("✗ Proxy: " + notify.scrub(e))
            return False

    def clear_proxy(self):
        config.set_proxy_text("")
        config.load_proxy(self.ctl.settings)
        self.load()

    def ask_secure(self, msg):
        self.banner.setText("🔒 " + msg + " Neeche secure field mein paste karke Save changes dabayein. Token Windows Credential Manager mein save hota hai.")
        self.banner.show()
        if not self.current_token():
            self.token.setFocus()
        elif not self.chat.text().strip():
            self.chat.setFocus()

    def on_tg(self, ok, msg):
        self.tg_dot.set_color(GREEN if ok else (ORANGE if "error" in msg.lower() else GRAY))
        self.tg_lbl.setText("Connected" if ok else ("Error" if "error" in msg.lower() else "Not set up"))
        self.tg_lbl.setToolTip(msg)
