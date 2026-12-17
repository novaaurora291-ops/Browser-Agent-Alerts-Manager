from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
import re

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (QDialog, QInputDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame, QWidget,
                               QButtonGroup, QComboBox, QPlainTextEdit, QScrollArea, QSizePolicy, QCheckBox)

from . import icons
from .widgets import label, button
from .style import LIME, LIME_SOFT, LIME_BORDER, BORDER, MUTED, GREEN
from .. import config
from .. import chrome as chrome_mod
from ..setup import ProfileSetup, parse_dob
from .. import referral as referral_mod
from ..setup_state import STEP_NAMES, pick_next

DLG_QSS = f"""
QDialog {{ background: white; }}
QWidget#formw {{ background: white; }}
QLabel#flabel {{ font-size: 14px; font-weight: 700; }}
QLineEdit {{ min-height: 26px; font-size: 14px; }}
QLineEdit:read-only {{ background: #EEF0F2; }}
QPushButton#mode {{ background: white; border: 1.5px solid #D6DADF; border-radius: 9px; padding: 7px 12px; font-size: 14px; text-align: left; }}
QPushButton#mode:checked {{ background: {LIME_SOFT}; border-color: {LIME_BORDER}; font-weight: 600; }}
QFrame#steps {{ background: #FAFBFB; border: 1px solid {BORDER}; border-radius: 12px; }}
QPlainTextEdit {{ background: white; border: 1px solid #CDD1D6; border-radius: 9px; padding: 6px; font-family: Consolas; font-size: 13px; }}
QPushButton#tab {{ background: white; border: 1.5px solid #D6DADF; padding: 7px 18px; font-size: 14px; min-width: 120px; }}
QPushButton#primary:disabled {{ background: #DDE3D3; color: #8A9081; }}
QPushButton#tab:checked {{ background: {LIME}; border-color: {LIME}; font-weight: 700; }}
QPushButton#cnt {{ background: #F3F4F5; border: 1px solid #CDD1D6; min-width: 34px; min-height: 30px; font-size: 16px; font-weight: 700; }}
QFrame#prow {{ background: white; border: 1px solid #E3E6EA; border-radius: 9px; }}
QPushButton#mini {{ background: white; border: 1px solid #CDD1D6; border-radius: 7px; padding: 2px 9px; font-size: 12px; }}
QPushButton#mini:hover {{ border-color: #8A9099; }}
QLabel#num {{ border: 1.5px solid #CDD1D6; border-radius: 13px; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; font-weight: 700; qproperty-alignment: AlignCenter; background: white; }}
"""

COLORS = {"wait": MUTED, "run": "#1f6feb", "ok": GREEN, "user": "#B26A00", "net": "#8A5A00", "fail": "#C62828", "skip": MUTED}
MARK = {"ok": "✓", "fail": "!", "user": "…", "net": "~", "run": "", "wait": "", "skip": "–"}


class StepRow(QWidget):
    def __init__(self, n, title, sub):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 3, 0, 3)
        h.setSpacing(10)
        self.n = n
        self.num = QLabel(str(n))
        self.num.setObjectName("num")
        h.addWidget(self.num, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(2)
        v.addWidget(label(title, size=14, bold=True))
        self.sub = label(sub, wrap=True, color=MUTED)
        self.sub.setStyleSheet(f"font-size:12px;color:{MUTED}")
        v.addWidget(self.sub)
        h.addLayout(v, 1)

    def set_state(self, state, text):
        c = COLORS.get(state, MUTED)
        self.sub.setText(text)
        self.sub.setStyleSheet(f"font-size:12px;color:{c}")
        mk = MARK.get(state, "")
        self.num.setText(mk or str(self.n))
        bg = {"ok": LIME, "fail": "#FFD9D9", "user": "#FFF1D6", "net": "#FFF1D6", "run": "#E6F0FF"}.get(state, "white")
        self.num.setStyleSheet(f"background:{bg};border-color:{c}")


BULLET = "•"
EMAIL_RE = re.compile(r"^[^@\s|]+@[^@\s|]+\.[^@\s|]+$")


class ProgressRow(QFrame):
    """One setup job in the side progress panel: name, account, current step, its own Stop."""
    STEP_NAMES = STEP_NAMES

    def __init__(self, dlg, idx, name, email):
        super().__init__()
        self.dlg, self.idx, self.p, self.job = dlg, idx, None, None
        self.setObjectName("prow")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 7, 10, 8)
        v.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.num = QLabel(str(idx + 1))
        self.num.setObjectName("num")
        top.addWidget(self.num)
        self.name = label(name, size=13, bold=True)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name.setToolTip(name)
        top.addWidget(self.name, 1)
        self.stopb = QPushButton("Stop")
        self.stopb.setObjectName("mini")
        self.stopb.setCursor(Qt.PointingHandCursor)
        self.stopb.setAccessibleName(f"Stop {name}")
        self.stopb.clicked.connect(lambda: self.dlg.stop_job(self.job))
        top.addWidget(self.stopb)
        v.addLayout(top)
        self.sub = label(email or "Manual sign-in", color=MUTED)
        self.sub.setStyleSheet(f"font-size:11px;color:{MUTED}")
        self.sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        v.addWidget(self.sub)
        self.state = label("Queue mein", wrap=True, color=MUTED)
        self.state.setStyleSheet(f"font-size:12px;color:{MUTED}")
        self.state.setAccessibleName(f"Status {name}")
        v.addWidget(self.state)
        self.retryb = QPushButton("Retry")
        self.retryb.setObjectName("mini")
        self.retryb.setCursor(Qt.PointingHandCursor)
        self.retryb.setAccessibleName(f"Retry {name}")
        self.retryb.setVisible(False)
        self.retry_cb = None
        self.retryb.clicked.connect(lambda: self.retry_cb and self.retry_cb())
        v.addWidget(self.retryb, 0, Qt.AlignLeft)
        self.focus = QPushButton("Open window")
        self.focus.setObjectName("mini")
        self.focus.setVisible(False)
        self.focus.clicked.connect(self.open_window)
        v.addWidget(self.focus, 0, Qt.AlignLeft)

    def show_retry(self, on):
        self.retryb.setVisible(bool(on))

    def set(self, step, state, text):
        c = COLORS.get(state, MUTED)
        prefix = {"user": "Action required: ", "fail": "FAIL: ", "net": ""}.get(state, "")
        if state == "user" and text.startswith("Action required: "):
            text = text[len("Action required: "):]
        total = 5 if (self.job or {}).get("referral") else 4
        self.state.setText(f"{step}/{total} {self.STEP_NAMES.get(step, '')} · {prefix}{text}")
        self.state.setAccessibleName(self.state.text())
        self.state.setStyleSheet(f"font-size:12px;color:{c};" + ("font-weight:700;" if state in ("user", "fail") else ""))
        bg = {"ok": LIME, "fail": "#FFD9D9", "user": "#FFF1D6", "net": "#FFF1D6", "run": "#E6F0FF"}.get(state, "white")
        self.num.setStyleSheet(f"background:{bg};border-color:{c}")
        self.focus.setVisible(state == "user" and self.p is not None)
        self.last = (step, state, text)

    def queued(self, text="Queue mein"):
        self.state.setText(text)
        self.state.setAccessibleName(text)
        self.state.setStyleSheet(f"font-size:12px;color:{MUTED}")
        self.num.setText(str(self.idx + 1))
        self.num.setStyleSheet("")
        self.stopb.setVisible(True)
        self.stopb.setEnabled(True)
        self.retryb.setVisible(False)

    def failed(self, step, reason):
        """FAIL with the step it stopped at, the reason and Retry (resumes that step in the same profile)."""
        total = 5 if (self.job or {}).get("referral") else 4
        txt = f"FAIL · {step}/{total} {self.STEP_NAMES.get(step, '')}: {reason}"
        self.state.setText(txt)
        self.state.setAccessibleName(txt)
        self.state.setStyleSheet("font-size:12px;font-weight:700;color:#C62828")
        self.num.setText("!")
        self.num.setStyleSheet("background:#FFD9D9;border-color:#C62828")
        self.focus.setVisible(self.p is not None)
        self.stopb.setVisible(False)
        self.retryb.setVisible(True)

    def finish(self, ok, msg, cancelled=False):
        col = MUTED if cancelled else (GREEN if ok else "#C62828")
        self.state.setText(("Stopped · " if cancelled else ("PASS · " if ok else "FAIL · ")) + msg)
        self.state.setAccessibleName(self.state.text())
        self.state.setStyleSheet(f"font-size:12px;font-weight:700;color:{col}")
        self.num.setText("–" if cancelled else ("✓" if ok else "!"))
        self.num.setStyleSheet(f"background:{'white' if cancelled else (LIME if ok else '#FFD9D9')};border-color:{col}")
        self.focus.setVisible(False)
        self.stopb.setVisible(False)

    def open_window(self):
        if self.p:
            chrome_mod.focus_profile(self.p)


class AddProfileDialog(QDialog):
    """Non-modal, resizable window: the dashboard stays usable while setup jobs run in the background."""
    busy = Signal(int, int)       # (finished jobs, total jobs) while running; (-1, -1) when the window is gone

    def __init__(self, page):
        super().__init__(None)
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.page, self.ctl = page, page.ctl
        self.setup = None
        self.running = False
        self.finished_all = False
        self._pws = {}          # email -> password, only while the dialog lives; each is dropped once used
        self._dobs = {}         # email -> birthday (YYYY-MM-DD) given on that account's own line (email|password|DOB)
        self._filled_dob_for = ()
        self.queue = []
        self.setWindowTitle("Add profile")
        from .style import build_qss
        self.setStyleSheet(build_qss() + DLG_QSS)   # own top-level window: bring the app look along
        self.resize(760, 560)
        self.setMinimumSize(620, 440)
        self.jobs = []
        exe = self.ctl.browser_exe()
        self.managed = bool(exe)
        self.bname = "Cent Browser"
        self.cent = "cent" in self.bname.lower()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 12, 20, 12)
        root.setSpacing(8)
        root.addWidget(label("Add profile", size=20, bold=True))

        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.t_single = QPushButton("Single profile")
        self.t_multi = QPushButton("Multiple profiles")
        tg = QButtonGroup(self)
        for b in (self.t_single, self.t_multi):
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            tg.addButton(b)
            tabs.addWidget(b)
        self.t_single.setStyleSheet("border-top-left-radius:9px;border-bottom-left-radius:9px;")
        self.t_multi.setStyleSheet("border-top-right-radius:9px;border-bottom-right-radius:9px;")
        self.t_single.setChecked(True)
        self.t_multi.setEnabled(self.managed)
        if not self.managed:
            self.t_multi.setToolTip("Multiple profiles ke liye Settings mein Cent Browser Path set karein")
        self.t_single.toggled.connect(self._mode)
        tabs.addStretch(1)
        root.addLayout(tabs)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.form_w = QWidget()
        self.form_w.setObjectName("formw")
        form = QVBoxLayout(self.form_w)
        form.setContentsMargins(0, 0, 8, 0)
        form.setSpacing(5)

        def fl(t):
            l = QLabel(t)
            l.setObjectName("flabel")
            return l
        self.l_name = fl("Profile name")
        form.addWidget(self.l_name)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Enter profile name")
        form.addWidget(self.name)

        bc = QHBoxLayout()
        bc.setSpacing(18)
        bcol = QVBoxLayout()
        bcol.addWidget(fl("Browser"))
        self.browser = QComboBox()
        self.browser.addItem(self.bname)     # the browser saved in Settings
        self.browser.setEnabled(False)
        self.browser.setMinimumHeight(32)
        self.browser.setToolTip(exe or "Settings mein Cent Browser Path set nahi")
        bcol.addWidget(self.browser)
        bc.addLayout(bcol, 3)
        self.cnt_box = QWidget()
        ccol = QVBoxLayout(self.cnt_box)
        ccol.setContentsMargins(0, 0, 0, 0)
        ccol.addWidget(fl("Profile count"))
        ch = QHBoxLayout()
        ch.setSpacing(0)
        self.minus = QPushButton("−")
        self.plus = QPushButton("+")
        self.count = QLineEdit("2")
        self.count.setAlignment(Qt.AlignCenter)
        self.count.setFixedWidth(56)
        self.count.setMinimumHeight(30)
        for b in (self.minus, self.plus):
            b.setObjectName("cnt")
            b.setCursor(Qt.PointingHandCursor)
        self.minus.setStyleSheet("border-top-left-radius:9px;border-bottom-left-radius:9px;")
        self.plus.setStyleSheet("border-top-right-radius:9px;border-bottom-right-radius:9px;")
        self.minus.clicked.connect(lambda: self._bump(-1))
        self.plus.clicked.connect(lambda: self._bump(1))
        self.count.textChanged.connect(self._validate)
        ch.addWidget(self.minus)
        ch.addWidget(self.count)
        ch.addWidget(self.plus)
        ch.addStretch(1)
        ccol.addLayout(ch)
        bc.addWidget(self.cnt_box, 2)
        form.addSpacing(4)
        form.addLayout(bc)
        # Parallel Setup (Multiple profiles): OFF = one profile at a time; ON = 2 at once (3 selectable), the rest
        # wait in the queue. Each profile keeps its own browser session, progress and Retry.
        self.par_box = QWidget()
        ph = QHBoxLayout(self.par_box)
        ph.setContentsMargins(0, 2, 0, 0)
        self.par = QCheckBox("Parallel Setup")
        self.par.setObjectName("parallel")
        self.par.setAccessibleName("Parallel Setup")
        self.par.setToolTip("OFF: profiles ek ek karke. ON: 2 (ya 3) profiles ek saath, baqi queue mein.")
        self.par_n = QComboBox()
        self.par_n.addItems(["2 at once", "3 at once"])
        self.par_n.setAccessibleName("Parallel count")
        self.par.setChecked(bool(self.ctl.settings.get("parallel_setup")))
        self.par_n.setCurrentIndex(1 if int(self.ctl.settings.get("parallel_count") or 2) >= 3 else 0)
        self.par_n.setEnabled(self.par.isChecked())
        self.par.toggled.connect(self.par_n.setEnabled)
        ph.addWidget(self.par)
        ph.addWidget(self.par_n)
        ph.addStretch(1)
        form.addWidget(self.par_box)
        form.addSpacing(4)
        # Referral link (optional): empty = the normal setup; a valid hark.com/r/<code> link = the signup in the NEW
        # profile starts from that link, then 'Hi' goes once in its Hark Chat before the setup counts as complete
        form.addWidget(fl("Referral link (optional)"))
        self.ref = QLineEdit()
        self.ref.setObjectName("refLink")
        self.ref.setPlaceholderText("hark.com/r/DZH3MW")
        self.ref.setAccessibleName("Referral link (optional)")
        self.ref.setToolTip("Khali chhorein to normal setup. Link dalein to naya profile isi referral link se sign up karega.")
        self.ref.textChanged.connect(self._validate)
        form.addWidget(self.ref)
        self.ref_err = label("", color="#C62828")
        self.ref_err.setStyleSheet("font-size:12px;color:#C62828")
        self.ref_err.setVisible(False)
        form.addWidget(self.ref_err)
        form.addSpacing(4)
        form.addWidget(fl("Sign-in mode"))
        mh = QHBoxLayout()
        self.b_auto = QPushButton("  Auto sign-in")
        self.b_manual = QPushButton("  Manual sign-in")
        grp = QButtonGroup(self)
        for b in (self.b_auto, self.b_manual):
            b.setObjectName("mode")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            grp.addButton(b)
            mh.addWidget(b)
        self.b_auto.setChecked(self.managed)
        self.b_manual.setChecked(not self.managed)
        self.b_auto.setEnabled(self.managed)
        if not self.managed:
            self.b_auto.setToolTip("Auto sign-in sirf Settings ke Cent Browser Path wale profiles ke liye")
        self.b_auto.toggled.connect(self._mode)
        form.addLayout(mh)
        form.addSpacing(4)
        self.l_email = fl("Email")
        form.addWidget(self.l_email)
        self.email = QLineEdit()
        self.email.setPlaceholderText("name@example.com")
        form.addWidget(self.email)
        self.l_pw = fl("Password")
        form.addWidget(self.l_pw)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText("Sirf is sign-in ke liye, save nahi hota")
        self.eye = QAction(icons.icon("eye", 18, "#3a3f45"), "Show", self.pw)
        self.eye.triggered.connect(lambda: self.pw.setEchoMode(
            QLineEdit.Normal if self.pw.echoMode() == QLineEdit.Password else QLineEdit.Password))
        self.pw.addAction(self.eye, QLineEdit.TrailingPosition)
        form.addWidget(self.pw)

        self.l_paste = fl("Paste accounts")
        form.addWidget(self.l_paste)
        self.l_paste_hint = label("One account per line · email|password  ya  email|password|YYYY-MM-DD (us account ki DOB)", color=MUTED)
        form.addWidget(self.l_paste_hint)
        self.paste = QPlainTextEdit()
        self.paste.setPlaceholderText("test1@example.com|password\ntest2@example.com|password|1999-12-08")
        self.paste.setMinimumHeight(96)
        self.paste.setAccessibleName("Paste accounts")
        self.paste.textChanged.connect(self._on_paste)
        form.addWidget(self.paste)
        self.ready = label("", bold=True)
        form.addWidget(self.ready)

        self.l_dob = fl("Birthday (agar Hark poochhe)")
        form.addWidget(self.l_dob)
        self.dob = QLineEdit()
        self.dob.setPlaceholderText("YYYY-MM-DD · Hark ke age check par khud fill hoga")
        self.dob.setAccessibleName("Birthday")
        self.dob.textChanged.connect(self._validate)
        self.dob.textEdited.connect(self._use_manual_dob)
        self.b_fill_dob = button("Auto-fill date", "outline")
        self.b_fill_dob.setAutoDefault(False)
        self.b_fill_dob.clicked.connect(self._fill_dob)
        dob_row = QHBoxLayout()
        dob_row.addWidget(self.dob, 1)
        dob_row.addWidget(self.b_fill_dob)
        form.addLayout(dob_row)

        self.l_manual = label("Manual: har profile mein Hark ka sign-in page khul jayega, login aap khud karenge.", wrap=True, color=MUTED)
        form.addWidget(self.l_manual)

        form.addStretch(1)
        fscroll = QScrollArea()
        fscroll.setWidgetResizable(True)
        fscroll.setFrameShape(QFrame.NoFrame)
        fscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        fscroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        fscroll.setWidget(self.form_w)
        body.addWidget(fscroll, 3)

        steps = QFrame()
        steps.setObjectName("steps")
        sv = QVBoxLayout(steps)
        sv.setContentsMargins(14, 10, 14, 10)
        self.steps_title = label("Setup order", size=15, bold=True)
        sv.addWidget(self.steps_title)
        sl = QFrame()
        sl.setFixedHeight(1)
        sl.setStyleSheet(f"background:{BORDER}")
        sv.addWidget(sl)
        na = "Sirf Cent Browser ke liye"
        self.rows = [StepRow(1, "Create profile", "Alag data folder"),
                     StepRow(2, "Install Browsec VPN", f"In {self.bname}" if self.cent else na),
                     StepRow(3, "Connect VPN", "United States" if self.cent else na),
                     StepRow(4, "Sign in to Hark", "Auto / Manual")]
        for r in self.rows:
            sv.addWidget(r)
        sv.addStretch(1)
        self.steps = steps
        side = QVBoxLayout()
        side.setSpacing(0)
        side.addWidget(steps, 0, Qt.AlignTop)

        # compact live progress panel, shown in place of "Setup order" once jobs start
        self.prog = QFrame()
        self.prog.setObjectName("steps")
        pv = QVBoxLayout(self.prog)
        pv.setContentsMargins(10, 10, 10, 10)
        pv.setSpacing(6)
        self.prog_title = label("Progress", size=15, bold=True)
        self.prog_title.setAccessibleName("Progress")
        pv.addWidget(self.prog_title)
        self.plist_box = QScrollArea()
        self.plist_box.setWidgetResizable(True)
        self.plist_box.setFrameShape(QFrame.NoFrame)
        self.plist_box.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plist_box.setStyleSheet("QScrollArea{border:none;background:transparent}")
        pw_ = QWidget()
        pw_.setStyleSheet("background:transparent")
        self.plist = QVBoxLayout(pw_)
        self.plist.setContentsMargins(0, 0, 0, 0)
        self.plist.setSpacing(6)
        self.plist.addStretch(1)
        self.plist_box.setWidget(pw_)
        pv.addWidget(self.plist_box, 1)
        self.prog.setVisible(False)
        side.addWidget(self.prog, 1)
        sidew = QWidget()
        sidew.setLayout(side)
        sidew.setMinimumWidth(240)
        sidew.setMaximumWidth(290)
        body.addWidget(sidew, 2)
        root.addLayout(body, 1)

        self.msg = label("", wrap=True)
        root.addWidget(self.msg)
        line2 = QFrame()
        line2.setFixedHeight(1)
        line2.setStyleSheet(f"background:{BORDER}")
        root.addWidget(line2)
        bh = QHBoxLayout()
        bh.addStretch(1)
        self.hideb = button("Hide", "plain")
        self.hideb.setMinimumHeight(38)
        self.hideb.setToolTip("Window chhupa dein; setup background mein chalta rahega. Add profile se wapas khulegi.")
        self.hideb.clicked.connect(self.hide)
        self.hideb.setVisible(False)
        self.cancel = button("Cancel", "plain")
        self.cancel.setMinimumHeight(38)
        self.cancel.clicked.connect(self.reject)
        self.create = button("Create profile", "primary")
        self.create.setMinimumHeight(38)
        self.create.setStyleSheet("font-size:15px;padding:6px 20px")
        self.create.clicked.connect(self.go)
        bh.addWidget(self.hideb)
        bh.addWidget(self.cancel)
        bh.addWidget(self.create)
        root.addLayout(bh)
        self.email.textChanged.connect(self._clear_stale_dob)
        self._mode()

    # ---------- form state ----------
    def multi(self):
        return self.t_multi.isChecked()

    def auto(self):
        return self.b_auto.isChecked()

    def _mode(self):
        if self.running or self.finished_all:
            return
        multi, auto = self.multi(), self.auto()
        for w in (self.l_name, self.name):
            w.setVisible(not multi)
        # v1.0.40 short names: a new profile gets the next free number; the field shows it (not editable)
        nxt = self.ctl.next_short_name() if hasattr(self.ctl, "next_short_name") else ""
        if nxt:
            self.name.setText(nxt)
            self.name.setReadOnly(True)
            self.name.setToolTip(f"New profiles get the next free short name ({nxt}). Prefix / lock: Settings > Profiles.")
        self.cnt_box.setVisible(multi)
        self.par_box.setVisible(multi)
        for w in (self.l_email, self.email, self.l_pw, self.pw):
            w.setVisible(auto and not multi)
        for w in (self.l_paste, self.l_paste_hint, self.paste, self.ready):
            w.setVisible(auto and multi)
        self.l_manual.setVisible(not auto)
        for w in (self.l_dob, self.dob, self.b_fill_dob):
            w.setVisible(auto)
        self._clear_stale_dob()
        self.b_auto.setIcon(icons.icon("radioon" if auto else "radio", 20))
        self.b_manual.setIcon(icons.icon("radio" if auto else "radioon", 20))
        self.steps_title.setText("Setup per profile" if multi else "Setup order")
        self._validate()

    def _n(self):
        try:
            return max(0, int(self.count.text().strip()))
        except ValueError:
            return 0

    def _bump(self, d):
        self.count.setText(str(min(50, max(1, self._n() + d))))

    def _on_paste(self):
        """Keep each password in memory only and show it as dots, whether pasted or typed."""
        text = self.paste.toPlainText()
        out, seen, dobs = [], {}, {}
        for line in text.split("\n"):
            if "|" not in line:
                out.append(line)
                continue
            em, pw = line.split("|", 1)
            key = em.strip().lower()
            dob = None
            if "|" in pw:                 # third column: this account's own birthday (shown, it is no secret)
                pw, dob = pw.rsplit("|", 1)
                dob = dob.strip()
                pw = pw.rstrip(" ")
            body = pw.lstrip(" ")
            nb = len(body) - len(body.lstrip(BULLET))
            old = self._pws.get(key, "")
            real = old[:nb] + body[nb:]
            seen[key] = real
            if dob is not None:
                dobs[key] = dob
            shown = f"{em.rstrip()} | " + BULLET * len(real) if real else f"{em.rstrip()} | "
            out.append(shown + (f" | {dob}" if dob is not None else ""))
        self._pws = seen
        self._dobs = dobs
        new = "\n".join(out)
        if new != text:
            cur = self.paste.textCursor()
            blk, col = cur.blockNumber(), cur.positionInBlock()
            self.paste.blockSignals(True)
            self.paste.setPlainText(new)
            self.paste.blockSignals(False)
            c = self.paste.textCursor()
            b = self.paste.document().findBlockByNumber(min(blk, self.paste.document().blockCount() - 1))
            c.setPosition(b.position() + min(len(b.text()), max(col, len(b.text()) if "|" in b.text() else col)))
            self.paste.setTextCursor(c)
        self._clear_stale_dob()
        self._validate()

    def accounts(self):
        """Valid email|password rows, in order, de-duplicated. Returns (valid, bad_line_count)."""
        good, bad, emails = [], 0, set()
        for line in self.paste.toPlainText().split("\n"):
            if not line.strip():
                continue
            if "|" not in line:
                bad += 1
                continue
            em = line.split("|", 1)[0].strip()
            pw = self._pws.get(em.lower(), "")
            dob = self._dobs.get(em.lower())
            if dob is not None and not parse_dob(dob):
                bad += 1                 # a DOB column that is not a real YYYY-MM-DD date
                continue
            if not EMAIL_RE.match(em) or not pw or em.lower() in emails:
                bad += 1
                continue
            emails.add(em.lower())
            good.append(em)
        return good, bad

    def _dob_accounts(self):
        if self.multi():
            emails, bad = self.accounts()
            return tuple(sorted(email.lower() for email in emails)) if not bad else ()
        email = self.email.text().strip().lower()
        return (email,) if EMAIL_RE.fullmatch(email) else ()

    def _use_manual_dob(self):
        self._filled_dob_for = ()

    def _clear_stale_dob(self):
        if self._filled_dob_for and self._filled_dob_for != self._dob_accounts():
            self._filled_dob_for = ()
            self.dob.clear()

    def _fill_dob(self):
        emails = self._dob_accounts()
        if not emails:
            self.msg.setText("Pehle valid account email enter karein.")
            return
        saved = {parse_dob(config.get_secret(f"signin_dob:{email}")) for email in emails}
        if len(saved - {None}) > 1:
            self.msg.setText("In accounts ki saved birthdays alag hain. Single profile se fill karein.")
            return
        if None in saved:
            current = self.dob.text().strip() or str(self.ctl.settings.get("signin_dob") or "")
            value, ok = QInputDialog.getText(
                self, "Confirm birthday", "Selected account(s) ki sahi DOB confirm karein (YYYY-MM-DD).",
                text=current if parse_dob(current) else "",
            )
            if not ok:
                return
            birthday = parse_dob(value)
            if not birthday:
                self.msg.setText("Sahi birthday YYYY-MM-DD format mein likhein.")
                return
        else:
            birthday = saved.pop()
        self._filled_dob_for = emails
        self.dob.setText(date(*birthday).isoformat())
        self.msg.clear()

    def _validate(self):
        if self.running or self.finished_all:
            return
        if hasattr(self, "ref"):
            url, err = referral_mod.parse(self.ref.text())
            self.ref.setStyleSheet("border:1px solid #C62828" if url is None else "")
            self.ref_err.setText(err if url is None else "")
            self.ref_err.setVisible(url is None)
            if url is None:
                self.create.setEnabled(False)
                return
        dob_bad = self.auto() and bool(self.dob.text().strip()) and not parse_dob(self.dob.text())
        self.dob.setStyleSheet("border:1px solid #C62828" if dob_bad else "")
        if dob_bad:
            self.create.setEnabled(False)
            return
        if not self.multi():
            self.create.setText("Create profile")
            self.create.setEnabled(True)
            return
        n = self._n()
        if not self.auto():
            self.create.setText(f"Create {n} profiles" if n > 1 else "Create profile")
            self.create.setEnabled(n >= 1)
            return
        good, bad = self.accounts()
        if not self.paste.toPlainText().strip():
            self.ready.setText("")
            self.create.setText(f"Create {n} profiles" if n > 1 else "Create profile")
            self.create.setEnabled(False)
            return
        ok = n >= 1 and len(good) == n and bad == 0
        if ok:
            self.ready.setText(f"✓  {n} account{'s' if n != 1 else ''} ready")
            self.ready.setStyleSheet(f"color:{GREEN};font-size:15px;font-weight:700")
        else:
            why = []
            if bad:
                why.append(f"{bad} line galat (email|password ya email|password|YYYY-MM-DD chahiye, email dobara na ho)")
            if len(good) != n:
                why.append(f"{len(good)} valid accounts, count {n}")
            self.ready.setText("  " + " · ".join(why) if why else "")
            self.ready.setStyleSheet("color:#C62828;font-size:14px;font-weight:600")
        self.create.setText(f"Create {n} profiles" if n > 1 else "Create profile")
        self.create.setEnabled(ok)

    # ---------- run ----------
    def unique_name(self, base, taken):
        base = base.strip() or self.bname
        name, i = base, 2
        while name.lower() in taken:
            name = f"{base} {i}"
            i += 1
        taken.add(name.lower())
        return name

    def go(self):
        if self.finished_all:
            return self.accept()
        if self.running:
            return
        self.msg.setStyleSheet("")
        url, err = referral_mod.parse(self.ref.text())
        if url is None:
            self.msg.setText(err)
            return
        self.referral = url
        if self.multi():
            return self.go_multi()
        name = self.name.text().strip()
        auto = self.auto()
        if not name:
            self.msg.setText("Profile ka naam likhein.")
            return
        if auto and (not self.email.text().strip() or not self.pw.text()):
            self.msg.setText("Auto sign-in ke liye email aur password dono chahiye.")
            return
        if not self.managed:
            self.msg.setText("Cent Browser nahi mila. Settings mein Cent Browser Path set karein (sirf Cent supported hai).")
            return
        email = self.email.text().strip() if auto else ""
        if auto:
            self._pws = {email.lower(): self.pw.text()}
        self.pw.clear()           # the window keeps no copy on screen; the worker drops its copy after typing it
        taken = {p.name.lower() for p in self.ctl.profiles}
        self._start_jobs([(self.unique_name(name, taken), email)], auto)

    def go_multi(self):
        auto = self.auto()
        n = self._n()
        if auto:
            emails, bad = self.accounts()
            if bad or len(emails) != n:
                return self._validate()
        else:
            emails = [""] * n
        taken = {p.name.lower() for p in self.ctl.profiles}
        start = len(self.ctl.settings["managed_profiles"] or []) + 1
        jobs = []
        for i, em in enumerate(emails):
            base = em.split("@")[0] if em else f"{self.bname.replace(' Browser', '')} {start + i}"
            jobs.append((self.unique_name(base, taken), em))
        self.paste.blockSignals(True)
        self.paste.clear()        # nothing left on screen; passwords stay only in _pws until each is used
        self.paste.blockSignals(False)
        self._start_jobs(jobs, auto)

    def parallel(self):
        """(on, count) chosen for this batch; Single profile is always one at a time."""
        if not self.multi():
            return False, 1
        return self.par.isChecked(), (3 if self.par_n.currentIndex() == 1 else 2)

    def _start_jobs(self, jobs, auto):
        """Queue the setup jobs and switch the side panel to live progress. Work runs off the GUI thread."""
        self.par_on, self.par_count = self.parallel()
        if self.multi():
            self.ctl.settings["parallel_setup"] = self.par_on
            self.ctl.settings["parallel_count"] = self.par_count
            self.ctl.settings.save()
        self.queue, self.jobs = [], []
        for nm, em in jobs:
            own = self._dobs.get(em.lower(), "") if em else ""
            self._add_job({"name": nm, "email": em, "state": "queued", "setup": None, "referral": getattr(self, "referral", ""),
                           "dob": date(*parse_dob(own)).isoformat() if parse_dob(own) else ""})
        self._enter_running(auto)
        QTimer.singleShot(100, self.next_profile)

    def _add_job(self, job):
        row = ProgressRow(self, len(self.jobs), job["name"], job.get("email", ""))
        job["row"] = row
        row.job = job
        row.p = job.get("p")
        self.plist.insertWidget(self.plist.count() - 1, row)
        self.jobs.append(job)
        if job["state"] == "queued":
            self.queue.append(job)
            row.queued(job.get("qtext") or "Queue mein")
        return job

    def _enter_running(self, auto):
        self.form_w.setEnabled(False)
        for w in (self.l_paste, self.l_paste_hint, self.paste, self.ready, self.pw, self.l_pw):
            w.setVisible(False)      # nothing about passwords stays on screen
        for w in (self.t_single, self.t_multi):
            w.setEnabled(False)
        self.steps.setVisible(False)
        self.prog.setVisible(True)
        self.running = True
        self.finished_all = False
        self.mode_str = "auto" if auto else "manual"
        if not hasattr(self, "dob_val"):
            self.dob_val = self._save_dob(j["email"] for j in self.jobs)
        self.create.setEnabled(False)
        self.create.setText("Setting up…")
        self.cancel.setVisible(False)
        self.hideb.setVisible(True)
        self._progress()

    def resume_saved(self, entries):
        """After a Manager restart: setups that were not finished (setup_state.json). Open ones resume by
        themselves from their saved step (verified steps are checked, not redone); failed ones wait for Retry."""
        self.par_on = bool(self.ctl.settings.get("parallel_setup"))
        self.par_count = int(self.ctl.settings.get("parallel_count") or 2)
        self.queue, self.jobs = [], []
        self.referral = ""
        modes = set()
        for tag, r in entries:
            p = self.ctl.by_tag.get(tag)
            if p is None:
                continue
            modes.add(r.get("mode") or "auto")
            st = r.get("status")
            nxt = int(r.get("verified") or 0) + 1
            job = {"name": r.get("name") or p.name, "email": r.get("email") or "", "p": p, "resume": True, "dob": r.get("dob") or "",
                   "referral": r.get("referral") or "", "mode": r.get("mode") or "auto", "setup": None,
                   "state": "queued" if st != "failed" else "failed",
                   "qtext": f"Manager restart: Resume step {min(nxt, 5)}/{5 if r.get('referral') else 4} se (queue mein)"}
            self.dob_val = r.get("dob") or getattr(self, "dob_val", "")
            self._add_job(job)
            if st == "failed":
                job["row"].failed(int(r.get("failed_step") or nxt), r.get("reason") or "")
                job["row"].retry_cb = lambda job=job: self.retry_job(job)
            config.log(f"setup resume after restart: {tag} status={st} verified={r.get('verified')}")
        if not self.jobs:
            return False
        self.t_multi.setChecked(len(self.jobs) > 1)
        self._enter_running(("auto" if "auto" in modes else "manual") == "auto")
        self.msg.setText("Manager restart: adhoore setups saved step se resume ho rahe hain (verified steps dobara nahi).")
        QTimer.singleShot(100, self.next_profile)
        return True

    def _progress(self):
        done = sum(1 for j in self.jobs if j["state"] in ("done", "cancelled", "failed", "hello_failed"))
        self.prog_title.setText(f"Progress · {done}/{len(self.jobs)}")
        self.msg.setText("Setup background mein chal raha hai. Dashboard use kar sakti hain; Hide se window chhup jayegi."
                         if self.running and not self.msg.text().startswith("Manager restart") else self.msg.text())
        self.busy.emit(done, len(self.jobs)) if self.running else None

    def _save_dob(self, emails):
        """The shared Birthday field (fallback) and each account's own DOB column are saved per account."""
        birthday = parse_dob(self.dob.text()) if self.auto() else None
        value = date(*birthday).isoformat() if birthday else ""
        for email in emails:
            if not EMAIL_RE.fullmatch(email or ""):
                continue
            own = parse_dob(self._dobs.get(email.lower(), "")) if self.auto() else None
            v = date(*own).isoformat() if own else value
            if not v:
                continue
            try:
                config.set_secret(f"signin_dob:{email.lower()}", v)
            except Exception:
                config.log("Birthday could not be saved in Credential Manager")
        return value

    def stop_job(self, job):
        """Cancel only this job: a queued one is dropped, a running one stops at its next step."""
        if not job or job["state"] in ("done", "cancelled"):
            return
        if job["state"] == "queued":
            if job in self.queue:
                self.queue.remove(job)
            self._pws.pop(job["email"].lower(), None)
            job["state"] = "cancelled"
            job["ok"] = None
            job["row"].finish(False, "Shuru hone se pehle rok diya", cancelled=True)
            if job.get("p") is not None:
                self.ctl.setup_state.finish(job["p"].tag, False, "Shuru hone se pehle rok diya", stopped=True)
            self._progress()
            self._maybe_all_done()
            return
        job["stopping"] = True
        job["row"].stopb.setEnabled(False)
        job["row"].state.setText("Rok raha hoon…")
        if job.get("setup"):
            job["setup"].stop()

    def next_profile(self):
        """Start as many queued jobs as the parallel limit allows (OFF = 1, ON = 2 or 3)."""
        if not self.running:
            return
        start = pick_next(self.jobs, getattr(self, "par_on", False), getattr(self, "par_count", 2))
        for job in start:
            if job in self.queue:
                self.queue.remove(job)
            self._start_job(job)
        self._maybe_all_done()

    def active_count(self):
        return sum(1 for j in self.jobs if j["state"] == "running")

    def _start_job(self, job):
        job["state"] = "running"
        self.cur = job
        row = job["row"]
        row.stopb.setVisible(True)
        row.stopb.setEnabled(True)
        row.retryb.setVisible(False)
        p = job.get("p")
        if p is None:
            row.set(1, "run", "Data folder ban raha hai…")
            try:
                r = self.ctl.add_profile(job["name"], launch=False)
            except Exception as e:
                job["state"], job["ok"] = "failed", False
                row.finish(False, f"Profile nahi bana: {e}")
                self._pws.pop(job["email"].lower(), None)
                self._progress()
                return QTimer.singleShot(100, self.next_profile)
            self.page.rebuild()
            p = self.ctl.profile("hbm:" + r["tag"])
            if r.get("name") and r["name"] != job["name"]:     # v1.0.40: the short name it really got (C<N>)
                job["name"] = r["name"]
                try:
                    row.name.setText(r["name"])
                    row.name.setToolTip(r["name"] + (f" \u00b7 {job['email']}" if job.get("email") else ""))
                except Exception:
                    pass
            job["p"] = p
            row.p = p
            self.ctl.setup_state.begin(p.tag, name=job["name"], email=job["email"], mode=self.mode_str,
                                       referral=job.get("referral", ""), dob=job.get("dob") or self.dob_val or "")
            self.ctl.setup_state.step(p.tag, 1, "ok", "Profile ban gaya")
            row.set(1, "ok", "Profile ban gaya")
        else:
            row.p = p
            self.ctl.setup_state.begin(p.tag, name=job["name"], email=job["email"], mode=job.get("mode") or self.mode_str,
                                       referral=job.get("referral", ""), dob=job.get("dob") or self.dob_val or "")
            rec = self.ctl.setup_state.get(p.tag)
            nxt = int(rec.get("verified") or 1) + 1
            row.set(min(nxt, 4), "run", f"Resume: step {min(nxt, 4)} se, pehle browser ki asal halat check…")
        # the password stays in this window's memory until the setup has typed it into Google's form (then it is
        # dropped): a Retry of a step BEFORE the sign-in (e.g. VPN) still has it
        pw = self._pws.get(job["email"].lower(), "") if job["email"] else ""
        st = ProfileSetup(self.ctl, p, job.get("mode") or self.mode_str, job["email"], pw, job.get("dob") or self.dob_val,
                          referral=job.get("referral", ""), resume=bool(job.get("resume")))
        del pw
        job["setup"] = st
        st.step.connect(lambda n, stt, t, row=row: row.set(n + 1, stt, t))
        st.field.connect(self.on_field)
        st.finished.connect(lambda ok, m, job=job: self.one_done(job, ok, m))
        self.setup = st
        st.start()
        self._progress()

    def one_done(self, job, ok, msg):
        job["setup"] = None
        self.setup = None
        if ok and job.get("referral") and job["row"].p is not None:
            # referral signup: signed in, but complete only once 'Hi' is confirmed in this profile's own chat
            self._hello_wait(job)
            self.ctl.refresh_windows()
            self._progress()
            QTimer.singleShot(300, self.next_profile)
            return
        cancelled = bool(job.get("stopping")) and not ok
        job["stopping"] = False
        row = job["row"]
        if ok or cancelled:
            job["state"] = "cancelled" if cancelled else "done"
            job["ok"] = None if cancelled else True
            row.finish(ok, msg, cancelled=cancelled)
        else:
            job["state"], job["ok"] = "failed", False
            rec = self.ctl.setup_state.get(row.p.tag) if row.p is not None else {}
            step = int(rec.get("failed_step") or (row.last[0] if getattr(row, "last", None) else 1))
            reason = msg[len("Setup ruk gaya: "):] if msg.startswith("Setup ruk gaya: ") else msg
            row.failed(step, reason)
            row.retry_cb = lambda job=job: self.retry_job(job)
        self._progress()
        self.ctl.refresh_windows()
        QTimer.singleShot(300, self.next_profile)

    def retry_job(self, job):
        """Retry a failed profile: resumes the failed step in the SAME profile (its open window / DevTools port, or
        a relaunch of that profile), after checking what is already done. Other profiles keep going."""
        if job["state"] == "hello_failed":
            p = job["row"].p
            self.ctl.hello.retry(p.tag)
            return
        if job["state"] != "failed" or job.get("p") is None:
            return
        job["state"], job["resume"], job["ok"] = "queued", True, None
        rec = self.ctl.setup_state.get(job["p"].tag)
        job["row"].queued(f"Retry: step {rec.get('failed_step') or int(rec.get('verified') or 1) + 1} se (queue mein)")
        config.log(f"setup {job['p'].tag}: Retry from step {rec.get('failed_step')} (verified {rec.get('verified')})")
        self.queue.insert(0, job)
        self.jobs.remove(job)
        # a retried job goes before the jobs still waiting, so it gets the next free slot
        first_q = next((i for i, j in enumerate(self.jobs) if j["state"] == "queued"), len(self.jobs))
        self.jobs.insert(first_q, job)
        if not self.running:
            self.running, self.finished_all = True, False
            self.create.setEnabled(False)
            self.create.setText("Setting up…")
            self.hideb.setVisible(True)
        self._progress()
        QTimer.singleShot(50, self.next_profile)

    def _hello_wait(self, job):
        p = job["row"].p
        job["state"] = "hello"
        job["row"].stopb.setVisible(False)
        hs = self.ctl.hello
        hs.start(p, job.get("referral", ""))
        job["row"].retry_cb = lambda: hs.retry(p.tag)
        if not job.get("_hello_conn"):
            job["_hello_conn"] = True
            hs.changed.connect(lambda tag, job=job: self._hello_update(job, tag))
        self._hello_update(job, p.tag)

    def _hello_update(self, job, tag):
        p = job["row"].p
        if p is None or tag != p.tag or job["state"] not in ("hello", "hello_failed"):
            return
        hs = self.ctl.hello
        st = hs.status(tag)
        row = job["row"]
        if st == "sent":
            job["state"], job["ok"] = "done", True
            row.show_retry(False)
            row.finish(True, "Setup mukammal")
            self._progress()
            self._maybe_all_done()
        elif st == "failed":
            job["state"] = "hello_failed"
            row.set(5, "fail", hs.text(tag))
            row.show_retry(True)
            self._progress()
            self._maybe_all_done()
        else:
            job["state"] = "hello"
            row.show_retry(False)
            row.set(5, "run", hs.text(tag) or "Setup pending")

    def _maybe_all_done(self):
        if self.running and not any(j["state"] in ("queued", "running", "hello") for j in self.jobs):
            self.all_done()

    def all_done(self):
        self.running = False
        self.finished_all = True
        # passwords of failed jobs that never reached Google stay in memory (Retry) until this window closes
        keep = {j["email"].lower() for j in self.jobs if j["state"] == "failed" and j.get("email")}
        self._pws = {k: v for k, v in self._pws.items() if k in keep}
        n_ok = sum(1 for j in self.jobs if j.get("ok") is True)
        n_fail = sum(1 for j in self.jobs if j["state"] in ("failed", "hello_failed"))
        stopped = sum(1 for j in self.jobs if j["state"] == "cancelled")
        self.create.setEnabled(True)
        self.create.setText("Done")
        self.hideb.setVisible(False)
        self.prog_title.setText(f"Progress · {len(self.jobs)}/{len(self.jobs)}")
        self.msg.setText(f"{n_ok}/{len(self.jobs)} profiles tayyar" + (f" · {stopped} roke gaye" if stopped else "")
                         + (f" · {n_fail} FAIL (Retry dabayein)" if n_fail else ""))
        col = GREEN if n_ok and not n_fail else (MUTED if not n_ok and not n_fail else "#C62828")
        self.msg.setStyleSheet(f"color:{col};font-weight:700")
        self.busy.emit(-2, len(self.jobs))
        self.page.rebuild()

    def on_field(self, tag, key, value):
        if key == "_pw_used":            # typed into Google's form: this window forgets it now
            for j in self.jobs:
                if j.get("p") is not None and j["p"].tag == tag and j.get("email"):
                    self._pws.pop(j["email"].lower(), None)
            return
        self.ctl.set_managed_field(tag, key, value)
        self.ctl.reload_profiles()

    def _cleanup(self):
        if getattr(self, "_gone", False):
            return
        self._gone = True
        self._pws = {}
        self.busy.emit(-1, -1)

    def reject(self):
        # Esc / Cancel / title-bar X: while jobs run, only hide (they keep going); otherwise close for good
        if self.running:
            self.hide()
            return
        self._cleanup()
        super().reject()          # done(): hides and, with WA_DeleteOnClose, deletes the window

    def accept(self):
        self._cleanup()
        super().accept()

    def closeEvent(self, e):
        if self.running:          # closing the window never kills running setups; it just hides
            e.ignore()
            self.hide()
            return
        self._cleanup()
        super().closeEvent(e)
