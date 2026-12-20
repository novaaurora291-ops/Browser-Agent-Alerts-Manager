"""Low Usage Alert popup (v1.0.18; v1.0.17 was the one-line 'Low usage' popup).

  [bell] Low Usage Alert                         [x]
  ref 2
  (Daily 14% left) (Monthly 81% left)              amber at <= 15 % left (usage.usage_colors, the same rule as the cards)
  [ Usage | Prompt ]                               the active tab is lime
  Usage:  profile, Daily / Monthly remaining, each reset time (this PC's local time, '\u2014' when the bridge gave none),
          Last checked, Auto Handoff status ('Auto Handoff sent 6:41 PM' / 'Auto Handoff OFF')
  Prompt: the FULL handoff prompt, read-only, scrollable
                               [Focus Profile] [copy Copy Prompt]

Copy Prompt puts low_usage_prompt.PROMPT on the Windows clipboard exactly (CF_UNICODETEXT, LF line breaks, the
'   \u2022' bullets, no trailing newline), whatever the preview's scroll position, and shows 'Copied' for a moment.
Focus Profile brings THAT profile's browser to the front: docked -> Live Multi-View + tile highlight (main window
hook on_focus), undocked -> its own Cent window on the desktop. Non-modal, stays on top, one popup per profile (the
main window keeps them by profile folder; a newer alert for the same profile updates it)."""
import time

from PySide6.QtCore import Qt, QTimer, QPoint, QSize
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFrame, QLabel, QPushButton, QStackedWidget,
                               QPlainTextEdit, QWidget, QGridLayout, QGraphicsDropShadowEffect)
from PySide6.QtGui import QColor

from .. import frame_guard
from .widgets import label, button
from . import icons
from .. import clipboard
from ..config import log
from ..low_usage_prompt import PROMPT
from ..usage import usage_colors

LIME = "#9BEA2C"


def pill_style(v):
    bg, fg = usage_colors(v, v)
    return f"background:{bg};color:{fg};border-radius:10px;padding:6px 14px;font-size:16px;font-weight:600;"


class LowUsagePopup(QDialog):
    COPIED_MS = 1600

    def __init__(self, ctl, directory, info, on_focus=None, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.directory = directory
        self.info = dict(info)
        self.on_focus = on_focus           # main window hook: Live Multi-View + tile highlight for a docked profile
        self.focused = None                # test hook: result of the last Focus Profile press
        self.copied = None                 # test hook: True / False of the last Copy Prompt
        self._drag = None
        self.setWindowTitle("Low Usage Alert")
        self.setObjectName("lowUsagePopup")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        self.card = QFrame()
        self.card.setObjectName("luCard")
        self.card.setStyleSheet("QFrame#luCard{background:#FFFFFF;border:1px solid #D5D9DE;border-radius:16px;}")
        sh = QGraphicsDropShadowEffect(self.card)
        sh.setBlurRadius(28)
        sh.setOffset(0, 4)
        sh.setColor(QColor(0, 0, 0, 60))
        self.card.setGraphicsEffect(sh)
        outer.addWidget(self.card)
        v = QVBoxLayout(self.card)
        v.setContentsMargins(26, 20, 22, 20)
        v.setSpacing(12)
        # title row: bell + 'Low Usage Alert' + x
        hd = QHBoxLayout()
        hd.setSpacing(12)
        bell = QLabel()
        bell.setPixmap(icons.pixmap("bell", 30, "#111418"))
        bell.setStyleSheet("background:transparent;border:none;")
        hd.addWidget(bell)
        self.title = label("Low Usage Alert", size=24, bold=True)
        self.title.setStyleSheet("font-size:24px;font-weight:700;background:transparent;border:none;")
        hd.addWidget(self.title)
        hd.addStretch(1)
        self.close_b = QPushButton()
        self.close_b.setObjectName("luClose")
        self.close_b.setIcon(icons.icon("close", 22, "#3A4048"))
        self.close_b.setIconSize(QSize(22, 22))
        self.close_b.setFixedSize(36, 36)
        self.close_b.setCursor(Qt.PointingHandCursor)
        self.close_b.setToolTip("Close")
        self.close_b.setAccessibleName("Close")
        self.close_b.setStyleSheet("QPushButton#luClose{border:none;background:transparent;border-radius:8px;}"
                                   "QPushButton#luClose:hover{background:#F0F2F4;}")
        self.close_b.clicked.connect(self.close)
        hd.addWidget(self.close_b, 0, Qt.AlignTop)
        v.addLayout(hd)
        self.name = QLabel("")
        self.name.setObjectName("luName")
        self.name.setStyleSheet("font-size:22px;font-weight:700;background:transparent;border:none;")
        self.name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.name)
        pr = QHBoxLayout()
        pr.setSpacing(10)
        self.p_daily = QLabel("")
        self.p_daily.setObjectName("luDaily")
        self.p_month = QLabel("")
        self.p_month.setObjectName("luMonthly")
        pr.addWidget(self.p_daily)
        pr.addWidget(self.p_month)
        pr.addStretch(1)
        v.addLayout(pr)
        # tabs
        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.tab_usage = QPushButton("Usage")
        self.tab_prompt = QPushButton("Prompt")
        for b, rad in ((self.tab_usage, "border-top-left-radius:8px;border-bottom-left-radius:8px;"),
                       (self.tab_prompt, "border-top-right-radius:8px;border-bottom-right-radius:8px;border-left:none;")):
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumSize(130, 42)
            b.setStyleSheet("QPushButton{background:#FFFFFF;border:1px solid #CDD1D6;font-size:16px;color:#111418;padding:0 18px;" + rad + "}"
                            "QPushButton:checked{background:" + LIME + ";font-weight:700;border-color:" + LIME + ";}"
                            "QPushButton:hover:!checked{background:#F4FCE8;}")
            tabs.addWidget(b)
        tabs.addStretch(1)
        self.tab_usage.setAccessibleName("Usage tab")
        self.tab_prompt.setAccessibleName("Prompt tab")
        self.tab_usage.clicked.connect(lambda: self.set_tab(0))
        self.tab_prompt.clicked.connect(lambda: self.set_tab(1))
        v.addLayout(tabs)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#D5D9DE;border:none;")
        v.addWidget(line)
        self.stack = QStackedWidget()
        # Usage tab
        uw = QWidget()
        uw.setStyleSheet("background:transparent;")
        g = QGridLayout(uw)
        g.setContentsMargins(4, 6, 4, 6)
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(9)
        self.u = {}
        for i, (k, cap) in enumerate((("profile", "Profile"), ("daily", "Daily left"), ("daily_reset", "Daily reset"),
                                      ("monthly", "Monthly left"), ("monthly_reset", "Monthly reset"),
                                      ("checked", "Last checked"), ("handoff", "Auto Handoff"))):
            c = QLabel(cap)
            c.setStyleSheet("font-size:15px;color:#5B616B;")
            val = QLabel("")
            val.setObjectName("lu_" + k)
            val.setStyleSheet("font-size:16px;color:#111418;font-weight:600;")
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            g.addWidget(c, i, 0)
            g.addWidget(val, i, 1)
            self.u[k] = val
        g.setColumnStretch(1, 1)
        self.stack.addWidget(uw)
        # Prompt tab: the FULL text, read-only, scrollable
        self.preview = QPlainTextEdit()
        self.preview.setObjectName("luPrompt")
        self.preview.setReadOnly(True)
        self.preview.setPlainText(PROMPT)
        self.preview.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.preview.setAccessibleName("Prompt preview")
        self.preview.setMinimumHeight(250)
        self.preview.setStyleSheet("QPlainTextEdit#luPrompt{background:#FFFFFF;border:1px solid #CDD1D6;border-radius:10px;"
                                   "font-size:16px;color:#111418;padding:10px 12px;}")
        self.stack.addWidget(self.preview)
        v.addWidget(self.stack, 1)
        # buttons
        h = QHBoxLayout()
        h.setSpacing(14)
        h.addStretch(1)
        self.focus_b = QPushButton("Focus Profile")
        self.focus_b.setObjectName("luFocus")
        self.focus_b.setAccessibleName("Focus Profile")
        self.focus_b.setCursor(Qt.PointingHandCursor)
        self.focus_b.setMinimumSize(170, 46)
        self.focus_b.setStyleSheet("QPushButton#luFocus{background:#FFFFFF;border:1.5px solid #3A4048;border-radius:9px;"
                                   "font-size:16px;color:#111418;padding:0 18px;}QPushButton#luFocus:hover{background:#F4FCE8;}")
        self.focus_b.clicked.connect(self.focus_profile)
        self.copy_b = QPushButton("Copy Prompt")
        self.copy_b.setObjectName("luCopy")
        self.copy_b.setAccessibleName("Copy Prompt")
        self.copy_b.setIcon(icons.icon("copy", 22, "#111418"))
        self.copy_b.setIconSize(QSize(22, 22))
        self.copy_b.setCursor(Qt.PointingHandCursor)
        self.copy_b.setMinimumSize(200, 46)
        self.copy_b.setStyleSheet("QPushButton#luCopy{background:" + LIME + ";border:none;border-radius:9px;font-size:16px;"
                                  "font-weight:700;color:#111418;padding:0 18px;}QPushButton#luCopy:hover{background:#8FE01F;}")
        self.copy_b.clicked.connect(self.copy_prompt)
        h.addWidget(self.focus_b)
        h.addWidget(self.copy_b)
        v.addLayout(h)
        self._copied_t = QTimer(self, singleShot=True, interval=self.COPIED_MS, timeout=self._copy_reset)
        self._t = QTimer(self, interval=2000, timeout=frame_guard.later(self.refresh, "low_usage_popup"))       # Auto Handoff status / fresh reading
        self.set_tab(0)
        self.set_info(info)
        self.setMinimumWidth(640)
        self.resize(700, 600)

    # ---------- content ----------
    def set_tab(self, i):
        self.stack.setCurrentIndex(i)
        self.tab_usage.setChecked(i == 0)
        self.tab_prompt.setChecked(i == 1)

    def tab(self):
        return "Usage" if self.stack.currentIndex() == 0 else "Prompt"

    def set_info(self, info):
        self.info = dict(info)
        self.refresh()

    def _profile(self):
        try:
            return self.ctl.profile(self.directory)
        except Exception:
            return None

    def values(self):
        """(name, daily left, monthly left, daily reset, monthly reset, checked ts) from the saved reading of THIS
        profile ID (usage.json), the alert info as fallback."""
        from ..low_usage import local_time_text
        tag = self.info.get("tag") or getattr(self._profile(), "tag", "")
        p = self._profile()
        name = (p.name if p else "") or self.info.get("name") or ""
        r = {}
        try:
            r = self.ctl.usage.get(tag) if hasattr(self.ctl, "usage") else {}
        except Exception:
            r = {}
        d = (100 - int(r["daily_used"])) if r.get("daily_used") is not None else self.info.get("left")
        m = (100 - int(r["monthly_used"])) if r.get("monthly_used") is not None else self.info.get("monthly")
        return name, d, m, local_time_text(r.get("daily_reset")), local_time_text(r.get("monthly_reset")), r.get("checked")

    def refresh(self):
        name, d, m, dr, mr, chk = self.values()
        self.name.setText(name)
        self.p_daily.setText(f"Daily {d}% left" if d is not None else "Daily \u2014")
        self.p_month.setText(f"Monthly {m}% left" if m is not None else "Monthly \u2014")
        self.p_daily.setStyleSheet(pill_style(d))
        self.p_month.setStyleSheet(pill_style(m))
        self.p_daily.setAccessibleName("Daily pill " + self.p_daily.text())
        self.p_month.setAccessibleName("Monthly pill " + self.p_month.text())
        self.u["profile"].setText(name)
        self.u["daily"].setText(f"{d}% left ({100 - d}% used)" if d is not None else "\u2014")
        self.u["monthly"].setText(f"{m}% left ({100 - m}% used)" if m is not None else "\u2014")
        self.u["daily_reset"].setText(dr)
        self.u["monthly_reset"].setText(mr)
        self.u["checked"].setText(time.strftime("%I:%M:%S %p", time.localtime(chk)).lstrip("0") if chk else "\u2014")
        self.u["handoff"].setText(self.handoff_text())

    def handoff_text(self):
        h = getattr(self.ctl, "handoff", None)
        tag = self.info.get("tag") or getattr(self._profile(), "tag", "")
        if h is None:
            return "\u2014"
        try:
            return h.status_text(tag, bool(self.ctl.settings["auto_handoff"]))
        except Exception:
            return "\u2014"

    def text(self):
        """The alert line, e.g. 'ref 2 \u00b7 Daily 14% left' (log / tests)."""
        return self.info.get("text") or ""

    def showEvent(self, e):
        super().showEvent(e)
        self._t.start()

    def hideEvent(self, e):
        self._t.stop()
        super().hideEvent(e)

    # ---------- buttons ----------
    def copy_prompt(self):
        """The whole prompt, exactly, whatever is scrolled into view in the preview."""
        ok = clipboard.set_text(PROMPT)
        back = clipboard.get_text()
        self.copied = bool(ok and back == PROMPT)
        self.copy_b.setText("Copied" if self.copied else "Copy failed")
        self.copy_b.setIcon(icons.icon("check" if self.copied else "alertcircle", 22, "#111418"))
        self.copy_b.setAccessibleName("Copy Prompt (Copied)" if self.copied else "Copy Prompt (failed)")
        self._copied_t.start()
        log(f"low usage popup: Copy Prompt {self.info.get('tag') or ''} -> {'copied' if self.copied else 'FAILED'} "
            f"({len(PROMPT)} chars)")
        return self.copied

    def _copy_reset(self):
        self.copy_b.setText("Copy Prompt")
        self.copy_b.setIcon(icons.icon("copy", 22, "#111418"))
        self.copy_b.setAccessibleName("Copy Prompt")

    def focus_profile(self):
        p = self._profile()
        ok = False
        if p is not None:
            docked = p.directory in self.ctl.embedded
            if docked and self.on_focus:
                self.on_focus(p.directory)            # Live Multi-View opens / comes up and its tile is highlighted
            ok = bool(self.ctl.focus_profile(p))
            log(f"low usage popup: Focus Profile {p.tag} ({'docked' if docked else 'desktop'}) -> {ok}")
        self.focused = ok
        self.close()
        return ok

    # frameless: drag by the card
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)
