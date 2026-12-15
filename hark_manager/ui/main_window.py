import time
from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, QStackedWidget,
                               QScrollArea, QSystemTrayIcon, QMenu, QApplication, QMessageBox)

from . import icons
from .pages import ProfilesPage, AlertsPage, SettingsPage
from .widgets import card, label, button, IconLabel, Dot, clear_layout_widgets
from .style import build_qss, ORANGE, GREEN, GRAY
from .. import config
from ..config import APP_TITLE
from ..version import version_text


class NavButton(QPushButton):
    def __init__(self, text, ic):
        super().__init__("  " + text)
        self.setObjectName("nav")
        self.setCheckable(True)
        self.setIcon(icons.icon(ic, 24))
        self.setProperty("hbm_icon", f"{ic}:24")
        self.setIconSize(QSize(24, 24))
        self.setMinimumHeight(52)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("font-size:19px")


class NeedsReplyPanel(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("rightPanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(340)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 22, 16, 18)
        v.setSpacing(14)
        v.addWidget(label("Needs reply", obj="h1"))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self.body = QWidget()
        self.list = QVBoxLayout(self.body)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(14)
        sc.setWidget(self.body)
        v.addWidget(sc, 1)
        foot = QHBoxLayout()
        self.dot = Dot(GRAY, 14)
        self.tg = label("Telegram not set up", size=17)
        foot.addSpacing(8)
        foot.addWidget(self.dot)
        foot.addSpacing(6)
        foot.addWidget(self.tg)
        foot.addStretch(1)
        v.addLayout(foot)
        ctl.changed.connect(self.rebuild)
        ctl.telegram_status.connect(self.on_tg)
        self.rebuild()

    def on_tg(self, ok, msg):
        self.dot.set_color(GREEN if ok else (ORANGE if "error" in msg.lower() else GRAY))
        self.tg.setText(msg if len(msg) < 34 else msg[:32] + "…")
        self.tg.setToolTip(msg)

    def rebuild(self):
        clear_layout_widgets(self.list)   # never setParent(None): see widgets.clear_layout_widgets
        al = sorted(self.ctl.alerts.open_alerts(), key=lambda a: -a["received"])
        for a in al:
            c = card()
            h = QHBoxLayout(c)
            h.setContentsMargins(16, 16, 16, 16)
            h.setSpacing(12)
            ic = IconLabel("chat", 34, ORANGE)
            ic.setAlignment(Qt.AlignTop)
            col0 = QVBoxLayout()
            col0.addWidget(ic)
            col0.addStretch(1)
            h.addLayout(col0)
            col = QVBoxLayout()
            col.setSpacing(6)
            col.addWidget(label(a["profile_name"], size=21, bold=True))
            q = label(a["question"], size=16, wrap=True)
            q.setToolTip(a["conv_title"])
            col.addWidget(q)
            p = self.ctl.profile(a["profile_dir"])
            if p and self.ctl.status(p) == "Unknown":
                # the last Refresh got no fresh answer from this profile: the question may be answered by now
                u = label("Status: Unknown (last Refresh: no fresh answer)", obj="muted", wrap=True)
                u.setAccessibleName(f"Needs reply status {a['profile_name']}: Unknown")
                col.addWidget(u)
            b = button("Open task", "outline")
            b.setMinimumHeight(42)
            b.setStyleSheet("font-size:17px")
            b.clicked.connect(lambda _=False, a=a: self.ctl.open_task(a))
            col.addSpacing(4)
            col.addWidget(b)
            h.addLayout(col, 1)
            self.list.addWidget(c)
        if not al:
            e = label("Sab clear hai. Jab koi Hark agent jawab maangega, yahan dikhega.", obj="muted", wrap=True)
            e.setContentsMargins(6, 4, 6, 4)
            self.list.addWidget(e)
        self.list.addStretch(1)


class MainWindow(QMainWindow):
    def __init__(self, ctl, start_minimized=False, staged=False):
        """staged=True (v1.0.28 startup splash): only the frame is built here; the splash runs build_steps() one per
        event-loop turn so it never freezes. staged=False builds everything at once (tests, older callers)."""
        super().__init__()
        self.ctl = ctl
        self.quitting = False
        self._steps = [("Building Profiles…", self._build_shell), ("Building Profiles…", self._build_profiles),
                       ("Building Alerts…", self._build_alerts), ("Building Settings…", self._build_settings),
                       ("Building live view…", self._build_view), ("Building side panels…", self._build_side),
                       ("Connecting the window…", self._build_wiring), ("Starting tray…", self._build_tray)]
        if not staged:
            for _label, f in self._steps:
                f()

    def build_steps(self):
        """[(status line, step, False)] the startup splash runs in order on the UI thread (staged=True)."""
        return [(t, f, False) for t, f in self._steps]

    def _build_shell(self):
        ctl = self.ctl
        self.version = version_text()          # e.g. v1.0.4 (0ce8437): which code is running
        self.setWindowTitle(f"{APP_TITLE}  {self.version}")
        self.setWindowIcon(icons.icon("logo", 32))
        self.resize(1680, 980)
        self.setMinimumSize(1180, 720)
        self.setStyleSheet(build_qss())
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        h = self._root_h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = self.side = QWidget()
        side.setObjectName("sidebar")
        side.setAttribute(Qt.WA_StyledBackground, True)
        side.setFixedWidth(228)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 40, 14, 14)
        sv.setSpacing(8)
        self.navs = [NavButton("Profiles", "grid"), NavButton("Alerts", "bell"), NavButton("Settings", "gear")]
        for i, b in enumerate(self.navs):
            b.clicked.connect(lambda _=False, i=i: self.go(i))
            sv.addWidget(b)
        self.badge = QLabel("0", self.navs[1])
        self.badge.setObjectName("badge")
        self.badge.move(160, 15)
        sv.addStretch(1)
        # v1.0.29: "New update available: vX" / "Updating… building the EXE" (opens Settings > Updates)
        self.upd_btn = button("", "primary")
        self.upd_btn.setAccessibleName("Update notice")
        self.upd_btn.setMinimumHeight(40)
        self.upd_btn.setStyleSheet("font-size:13px;text-align:left;padding:6px 8px;")
        self.upd_btn.hide()
        self.upd_btn.clicked.connect(lambda: self.go(2))
        sv.addWidget(self.upd_btn)
        self.ver_lbl = label(self.version, obj="muted")
        self.ver_lbl.setAccessibleName("App version")
        self.ver_lbl.setToolTip("App version aur commit (GitHub par yahi SHA hona chahiye)")
        sv.addWidget(self.ver_lbl)
        h.addWidget(side)

        self.stack = QStackedWidget()
        self.stack.setObjectName("content")
        h.addWidget(self.stack, 1)

    def _build_profiles(self):
        self.profiles = ProfilesPage(self.ctl)
        self.stack.addWidget(self.profiles)          # index 0

    def _build_alerts(self):
        self.alerts = AlertsPage(self.ctl)
        self.stack.addWidget(self.alerts)            # index 1

    def _build_settings(self):
        self.settings = SettingsPage(self.ctl)
        self.stack.addWidget(self.settings)          # index 2

    def _build_view(self):
        from .browser_view import BrowserView
        self.view = BrowserView(self.ctl)
        self.stack.addWidget(self.view)              # index 3

    def _build_side(self):
        self.right = self._build_right(self.ctl)
        self._root_h.addWidget(self.right)

    def _build_wiring(self):
        ctl = self.ctl
        self.mv = None
        if getattr(ctl, "phone", None) is not None:
            ctl.phone.mv_getter = lambda: self.mv          # Phone Link reads / focuses the Live Multi-View's tiles
        ctl.request_quit = self.quit                       # v1.0.29: the updater asks the Manager to close cleanly
        if getattr(ctl, "updates", None) is not None:
            ctl.updates.changed.connect(self._update_notice)
            self._update_notice()
        from .dock import Dock
        self.dock = Dock(ctl, self)
        self.dock.mv_open = lambda: self.mv is not None and self.mv.isVisible()
        # a blank 'Hark Browser Manager' window must never float over the grid / chats: caught, logged, hidden
        from .stray_guard import StrayWindowGuard
        StrayWindowGuard.install()
        self.view.dock = self.dock
        QApplication.instance().aboutToQuit.connect(self.dock.release_all)
        self.profiles.open_multiview.connect(self.open_multiview)
        self.profiles.install_bridge.connect(self.install_bridge)
        self.profiles.open_view.connect(lambda d: ctl.view_profile(ctl.profile(d)) if ctl.profile(d) else None)
        ctl.view_request.connect(self.show_view)
        self.view.back.connect(lambda: self.go(0))
        self.view.expand_toggled.connect(self.set_expanded)
        ctl.changed.connect(self.update_badge)
        ctl.new_alert.connect(self.on_new_alert)
        ctl.need_telegram_setup.connect(self.open_secure_input)
        self.low_popups = {}       # profile dir -> its Low Usage popup (one per profile)
        ctl.low_usage_alert.connect(self.on_low_usage)
        ctl.vpn_alert_sig.connect(self.on_vpn_alert)      # v1.0.36 "Fallback VPN failed"
        self.update_badge()

    def _build_tray(self):
        ctl = self.ctl
        # tray
        self.tray = QSystemTrayIcon(icons.icon("logo", 32), self)
        self.tray.setToolTip(APP_TITLE)
        m = QMenu()
        m.addAction("Open Hark Browser Manager", self.show_normal)
        m.addAction("Alerts", lambda: (self.show_normal(), self.go(1)))
        m.addSeparator()
        m.addAction("Quit", self.quit)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.show_normal() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.tray.messageClicked.connect(self.on_message_clicked)
        self.tray.show()
        self.last_alert = None

        s = ctl.settings
        self.go(int(s["last_view"]) if s["restore_last_view"] else 0)
        if not ctl.bridge_ok:
            QTimer.singleShot(800, lambda: QMessageBox.warning(self, APP_TITLE, f"Bridge port {config.BRIDGE_PORT} busy hai: {ctl.bridge.error}\nKya app pehle se chal rahi hai?"))

    def _build_right(self, ctl):
        """Right panel: Needs reply, and the Team Plan & Safe Dispatch drawer (switch with the two tabs on top)."""
        from .team_dispatch import TeamDispatchPanel
        box = QWidget()
        box.setObjectName("rightPanel")
        box.setAttribute(Qt.WA_StyledBackground, True)
        box.setFixedWidth(390)
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 10, 10, 0)
        v.setSpacing(0)
        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.rt_needs = QPushButton("Needs reply")
        self.rt_team = QPushButton("Team Dispatch")
        for b, rad in ((self.rt_needs, "border-top-left-radius:9px;border-bottom-left-radius:9px;"),
                       (self.rt_team, "border-top-right-radius:9px;border-bottom-right-radius:9px;")):
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(36)
            b.setStyleSheet("font-size:15px;" + rad)
            tabs.addWidget(b, 1)
        self.rt_needs.setAccessibleName("Needs reply tab")
        self.rt_team.setAccessibleName("Team Dispatch tab")
        v.addLayout(tabs)
        self.right_stack = QStackedWidget()
        self.needs = NeedsReplyPanel(ctl)
        self.needs.setMinimumWidth(0)
        self.needs.setMaximumWidth(16777215)
        self.team = TeamDispatchPanel(ctl)
        self.right_stack.addWidget(self.needs)
        self.right_stack.addWidget(self.team)
        v.addWidget(self.right_stack, 1)

        def show(i):
            self.right_stack.setCurrentIndex(i)
            self.rt_needs.setChecked(i == 0)
            self.rt_team.setChecked(i == 1)
            ctl.settings["right_drawer"] = i
            ctl.settings.save()
        self.rt_needs.clicked.connect(lambda: show(0))
        self.rt_team.clicked.connect(lambda: show(1))
        i = int(ctl.settings.get("right_drawer", 0) or 0)
        self.right_stack.setCurrentIndex(i)
        self.rt_needs.setChecked(i == 0)
        self.rt_team.setChecked(i == 1)
        return box

    def go(self, i):
        if self.stack.currentIndex() == 3 and i != 3:
            # leaving the live view (Back or a nav click): the window stays docked and running, out of sight
            if self.view.expanded:
                self.view.toggle_expand()
            self.view.release()
            self.view.dir = None
        for j, b in enumerate(self.navs):
            b.setChecked(i == j or (i == 3 and j == 0))
        self.stack.setCurrentIndex(i)
        if i != 3:
            self.ctl.settings["last_view"] = i
            self.ctl.settings.save()

    def open_multiview(self):
        if self.mv is None:
            from .multiview import MultiView
            self.mv = MultiView(self.ctl, self._release_main, self.dock)
            QApplication.instance().aboutToQuit.connect(self.mv.release_all)
        self.mv.open()

    def _release_main(self, directory):
        """The Multi-View takes a profile the single live view is showing: hand it over."""
        if self.stack.currentIndex() == 3 and self.view.dir == directory:
            self.go(0)

    def show_view(self, directory, prefer=""):
        f = getattr(self, "_mv_focus", None)
        if f and f.get("dir") == directory and time.time() < f.get("until", 0):
            return                    # Focus Profile is bringing it up in the Live Multi-View (focus_docked) already
        if self.mv is not None and self.mv.isVisible():
            for pane in self.mv.panes:
                if pane.dir == directory and pane.hwnd:
                    # already live in the Multi-View: scroll its tile into view (same size) and highlight it
                    self.mv.focus_tile(directory)
                    return
        if not self.isVisible() or self.isMinimized():
            self.show_normal()
        self.go(3)
        self.view.show_profile(directory, prefer)

    def set_expanded(self, on):
        self.side.setVisible(not on)
        self.right.setVisible(not on)

    def update_badge(self):
        n = self.ctl.needs_reply_count()
        self.badge.setText(str(n))
        self.badge.setVisible(n > 0)
        self.tray.setToolTip(f"{APP_TITLE} — {n} needs reply") if hasattr(self, "tray") else None

    def on_new_alert(self, a):
        s = self.ctl.settings
        self.last_alert = a
        if s["desktop_alerts"]:
            self.tray.showMessage(f"Hark: {a['profile_name']} jawab maang raha hai", a["question"][:240], icons.icon("chat", 32, ORANGE), 15000)
            a["desktop"] = True
            self.ctl.alerts.save()
        if s["play_sound"]:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                QApplication.beep()

    def on_vpn_alert(self, directory, text):
        """v1.0.36: the automatic VPN fallback failed in a profile (also in the Manager log)."""
        try:
            self.tray.showMessage("Hark Browser Manager: VPN", text[:240], icons.icon("logo", 32), 15000)
        except Exception:
            pass

    def on_low_usage(self, directory, info):
        """Low Usage Voice Alert: the voice line was already played by the controller; show the popup with the profile name and
        its remaining daily usage, e.g. 'ref 2 \u00b7 Daily 14% left', and a Focus Profile button."""
        from .low_usage_popup import LowUsagePopup
        pop = self.low_popups.get(directory)
        if pop is None:
            pop = LowUsagePopup(self.ctl, directory, info, on_focus=self._front_for_docked)
            # its own popup per profile, cascaded so a second profile's alert never covers / replaces the first
            open_n = sum(1 for d, x in self.low_popups.items() if x.isVisible())
            scr = (self.screen() or QApplication.primaryScreen()).availableGeometry()
            x = scr.center().x() - pop.width() // 2 + 40 * open_n
            y = scr.center().y() - pop.height() // 2 + 40 * open_n
            pop.move(max(scr.left(), x), max(scr.top(), y))
            self.low_popups[directory] = pop
        else:
            pop.set_info(info)
        pop.show()
        pop.raise_()
        pop.activateWindow()
        config.log(f"low usage popup: {info.get('text')}")

    def _front_for_docked(self, directory):
        """Low Usage Alert > Focus Profile on a DOCKED profile: Live Multi-View opens (or comes up) and that profile's
        tile is scrolled into view and highlighted (Feature 2). Used by the popup's on_focus hook."""
        self.focus_docked(directory)

    def focus_docked(self, directory, timeout=20.0):
        if self.mv is not None and self.mv.isVisible() and any(pn.dir == directory and pn.hwnd for pn in self.mv.panes):
            # the popup's ctl.focus_profile() that follows asks show_view for the same profile: done here already
            self._mv_focus = {"dir": directory, "until": time.time() + 1.5}
            return self.mv.focus_tile(directory)
        # not in an open grid yet: open the Live Multi-View (it takes the docked window) and highlight the tile once
        # its pane holds the window
        self._mv_focus = {"dir": directory, "until": time.time() + timeout}
        self.open_multiview()

        def wait():
            f = getattr(self, "_mv_focus", None)
            if not f or f.get("dir") != directory:
                return
            if self.mv is not None and any(pn.dir == directory and pn.hwnd for pn in self.mv.panes):
                self._mv_focus = {"dir": directory, "until": time.time() + 1.5}
                QTimer.singleShot(250, lambda: self.mv.focus_tile(directory))
                return
            if time.time() > f["until"]:
                self._mv_focus = None
                config.log(f"focus docked {directory}: its Multi-View pane did not get the window in time")
                return
            QTimer.singleShot(200, wait)
        QTimer.singleShot(200, wait)
        return True

    def on_message_clicked(self):
        a = self.last_alert
        if a and self.ctl.settings["open_task_on_click"]:
            self.ctl.open_task(a)
        else:
            self.show_normal()
            self.go(1)

    def open_secure_input(self, msg):
        self.show_normal()
        self.go(2)
        self.settings.ask_secure(msg)

    def install_bridge(self, directory):
        self.profiles.run_install([directory])

    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.WindowStateChange and self.isMinimized() and self.ctl.settings["minimize_to_tray"]:
            if self.stack.currentIndex() == 3:
                self.go(0)
            QTimer.singleShot(0, self.hide)
        super().changeEvent(e)

    def closeEvent(self, e):
        if self.stack.currentIndex() == 3:
            self.go(0)  # never let a hosted browser window close with the Manager
        if not self.quitting and self.ctl.settings["minimize_to_tray"]:
            e.ignore()
            self.hide()
            self.tray.showMessage(APP_TITLE, "Tray mein chal raha hai — alerts aate rahenge.", icons.icon("logo", 32), 3000)
            return
        self.quitting = True
        if self.mv is not None and self.mv.isVisible():
            self.mv.close()
        self.dock.release_all()  # every docked Cent window back to the desktop: Windows would close it with us
        self.tray.hide()
        self.ctl.bridge.stop()
        e.accept()
        QApplication.quit()

    def quit(self):
        self.quitting = True
        self.close()

    def _update_notice(self):
        from .update_ui import notice_text
        try:
            i = self.ctl.updates.info()
            t, full = notice_text(i, short=True), notice_text(i)
        except Exception:
            t = full = ""
        self.upd_btn.setText(t)
        self.upd_btn.setToolTip(full + ("\nOpen Settings > Updates" if full else ""))
        self.upd_btn.setVisible(bool(t))
