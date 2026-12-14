"""Phone Link (v1.0.26; English text since v1.0.27) in Settings: the toggle, the PIN, Show QR, Logout all phones, and the QR dialog.
v1.0.29: Link type (Quick link via cloudflared / Fixed link via ngrok: authtoken in Credential Manager, shown masked,
static domain), clear fixed-link errors with "Use Quick link instead"."""
from PySide6.QtCore import Qt, QRegularExpression
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QVBoxLayout, QWidget)

from .. import ngrok_link, phone_link
from .widgets import Toggle, button, label

STATE_TEXT = {
    "off": ("OFF", "#6B7280"),
    "downloading": ("Downloading cloudflared…", "#B45309"),
    "starting": ("Starting…", "#B45309"),
    "connecting": ("Connecting to Cloudflare…", "#B45309"),
    "live": ("● Live", "#16A34A"),
    "error": ("Error", "#DC2626"),
    "verifying": ("Checking the link…", "#B45309"),
}
FIXED_NOTE = ("Fixed link: it stays the same after restarts, so the Home-screen shortcut keeps working. "
              "The first visit may show ngrok's \"You are about to visit\" page once: tap Visit Site.")
QUICK_NOTE = "The link changes when the Manager restarts. Scan the new QR here."
CONTROL_NOTE = ("Screens + Control (v1.0.32): after the PIN, the phone can watch your monitors and tiles. It can click, scroll, "
                "type and send messages on this PC only while Allow phone control is ON; turn it OFF to keep the phone view-only "
                "(applies at once, no restart). Video goes straight from this PC to the phone (WebRTC) when it can, else as "
                "pictures over the link.")
CONTROL_TIP = ("ON: after the PIN the phone can click, scroll and type on this PC, use tile Control, Focus on PC and send\n"
               "messages / voice notes to the agents. OFF: view-only. The phone still sees the live grid, Screens and usage,\n"
               "but every tap, key and message is refused and shows \"Control is turned off on the PC\".")
NGROK_HELP = ("Free at dashboard.ngrok.com: sign up, copy Your Authtoken, and under Domains copy your free static domain "
              "(xyz.ngrok-free.app). The token is kept in Windows Credential Manager.")


def state_text(ph):
    """(text, colour) of the Phone Link state, naming the link type's service."""
    fixed = getattr(ph, "link", "quick") == ngrok_link.LINK_NGROK
    if ph.state == "downloading":
        return (f"Downloading {getattr(ph, 'dl_tool', 'cloudflared')}…", "#B45309")
    if ph.state == "connecting":
        return ("Connecting to ngrok…" if fixed else "Connecting to Cloudflare…", "#B45309")
    if ph.state == "live" and getattr(ph, "warn", ""):
        return ("● Live (check on phone)", "#B45309")
    return STATE_TEXT.get(ph.state, (ph.state, "#111418"))


def qr_pixmap(text, size=380, quiet=4):
    m = phone_link.qr_matrix(text)
    n = len(m) + 2 * quiet
    k = max(1, size // n)
    img = QImage(n * k, n * k, QImage.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("black"))
    for y, r in enumerate(m):
        for x, on in enumerate(r):
            if on:
                p.drawRect((x + quiet) * k, (y + quiet) * k, k, k)
    p.end()
    return QPixmap.fromImage(img)


class QrDialog(QDialog):
    """Big QR + link + PIN + steps in plain English; follows the link when it changes (every restart)."""

    def __init__(self, phone, parent=None):
        super().__init__(parent)
        self.phone = phone
        self.setWindowTitle("Phone Link")
        self.setModal(False)
        self.setStyleSheet("QDialog{background:#FFFFFF;} QLabel{color:#111418;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(30, 24, 30, 24)
        v.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(label("📱  Phone Link", size=30, bold=True))
        head.addStretch(1)
        self.state = label("", size=22, bold=True)
        head.addWidget(self.state)
        v.addLayout(head)
        body = QHBoxLayout()
        body.setSpacing(28)
        self.qr = QLabel()
        self.qr.setFixedSize(400, 400)
        self.qr.setAlignment(Qt.AlignCenter)
        self.qr.setStyleSheet("background:#FFFFFF;border:3px solid #9BEA2C;border-radius:14px;")
        self.qr.setAccessibleName("Phone Link QR code")
        body.addWidget(self.qr)
        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(label("PIN", size=20, color="#5B616B"))
        self.pin = label("", size=56, bold=True)
        self.pin.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.pin.setAccessibleName("Phone Link PIN")
        right.addWidget(self.pin)
        right.addSpacing(8)
        right.addWidget(label("How:", size=22, bold=True))
        for i, s in enumerate(phone_link.STEPS, 1):
            st = label(f"{i}.  {s}", size=22)
            st.setWordWrap(True)
            right.addWidget(st)
        note = self.note = label(QUICK_NOTE, size=17, color="#5B616B")
        note.setWordWrap(True)
        right.addWidget(note)
        right.addStretch(1)
        body.addLayout(right, 1)
        v.addLayout(body)
        self.url = label("", size=20, bold=True, color="#1D4ED8")
        self.url.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.url.setWordWrap(True)
        self.url.setAccessibleName("Phone Link URL")
        v.addWidget(self.url)
        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.setMinimumHeight(28)
        self.bar.hide()
        v.addWidget(self.bar)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.b_copy = button("Copy link", "outline")
        self.b_copy.setMinimumHeight(44)
        self.b_copy.clicked.connect(self.copy)
        bb.addWidget(self.b_copy)
        b_close = button("Close", "primary")
        b_close.setMinimumHeight(44)
        b_close.clicked.connect(self.close)
        bb.addWidget(b_close)
        v.addLayout(bb)
        phone.changed.connect(self.refresh)
        phone.progress.connect(self.on_progress)
        self.refresh()
        self.resize(940, 640)

    def copy(self):
        from PySide6.QtWidgets import QApplication
        if self.phone.url:
            QApplication.clipboard().setText(self.phone.url)

    def on_progress(self, done, total):
        self.bar.show()
        if total > 0:
            self.bar.setRange(0, 100)
            self.bar.setValue(int(100 * done / total))
            self.bar.setFormat(f"{getattr(self.phone, 'dl_tool', 'cloudflared')} download: {done / 1048576:.1f} / {total / 1048576:.1f} MB  (%p%)")
        else:
            self.bar.setRange(0, 0)
            self.bar.setFormat(f"{getattr(self.phone, 'dl_tool', 'cloudflared')} download: {done / 1048576:.1f} MB")

    def refresh(self):
        ph = self.phone
        t, c = state_text(ph)
        self.state.setText(t)
        self.state.setStyleSheet(f"font-size:22px;font-weight:700;color:{c};")
        lt = getattr(ph, "link", "quick")
        if ph.state == "off" and hasattr(ph, "link_type"):
            lt = ph.link_type()
        fixed = lt == ngrok_link.LINK_NGROK
        self.note.setText(FIXED_NOTE if fixed else QUICK_NOTE)
        self.pin.setText(" ".join(ph.pin[:3]) + "   " + " ".join(ph.pin[3:]))
        if ph.state != "downloading":
            self.bar.hide()
        qr = None
        if ph.url:
            try:
                qr = qr_pixmap(ph.url, 380)
            except Exception as e:             # no QR library: the link below still works when typed / copied
                from ..config import log
                log(f"phone link: QR failed: {e!r}")
        if ph.url and qr is not None:
            self.qr.setPixmap(qr)
            self.url.setText(ph.url)
        else:
            self.qr.clear()
            self.qr.setText("Can't make the QR: type the link below on your phone" if ph.url else
                            "Making the link…" if ph.state in ("starting", "connecting", "downloading", "verifying") else
                            (ph.error or "Phone Link is OFF"))
            self.qr.setWordWrap(True)
            self.qr.setStyleSheet("background:#F6F7F8;border:3px dashed #CDD1D6;border-radius:14px;font-size:22px;color:#5B616B;padding:20px;")
            self.url.setText(ph.url or (ph.error if ph.state == "error" else ""))
        if ph.url and qr is not None:
            self.qr.setStyleSheet("background:#FFFFFF;border:3px solid #9BEA2C;border-radius:14px;")
        self.b_copy.setEnabled(bool(ph.url))


class PhoneLinkSection(QWidget):
    """Settings > Phone Link: toggle (saved at once), Allow phone control (v1.0.32-phone, saved at once), PIN (6 digits; change + New PIN), Show QR, Logout all phones."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.phone = ctl.phone
        self.dlg = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        r1 = QHBoxLayout()
        r1.addWidget(label("Phone Link", size=18))
        r1.addStretch(1)
        self.status = label("", size=16, bold=True)
        r1.addWidget(self.status)
        r1.addSpacing(12)
        self.toggle = Toggle()
        self.toggle.setAccessibleName("Phone Link")
        self.toggle.setToolTip("ON: see the Multi-View tiles live, check usage and send voice notes from your phone\n"
                               "(PIN-protected, over a Cloudflare https link). OFF: server and tunnel stopped.")
        self.toggle.toggled.connect(self.on_toggle)
        r1.addWidget(self.toggle)
        v.addLayout(r1)
        # v1.0.32-phone: Allow phone control (default ON, saved as phone_control; the server reads it on every request)
        rc = QHBoxLayout()
        rc.addWidget(label("Allow phone control", size=18))
        rc.addStretch(1)
        self.ctl_state = label("", size=14, color="#5B616B")
        rc.addWidget(self.ctl_state)
        rc.addSpacing(12)
        self.control = Toggle()
        self.control.setAccessibleName("Allow phone control")
        self.control.setToolTip(CONTROL_TIP)
        self.control.toggled.connect(self.on_control)
        rc.addWidget(self.control)
        v.addLayout(rc)
        r2 = QHBoxLayout()
        r2.addWidget(label("PIN", size=18))
        r2.addStretch(1)
        self.pin = QLineEdit()
        self.pin.setAccessibleName("Phone Link PIN")
        self.pin.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,6}"), self.pin))
        self.pin.setMaxLength(6)
        self.pin.setFixedWidth(150)
        self.pin.setMinimumHeight(40)
        self.pin.setAlignment(Qt.AlignCenter)
        self.pin.setStyleSheet("font-size:22px;font-weight:700;letter-spacing:4px;")
        self.pin.setToolTip("6 digits. Changing it signs every phone out.")
        self.pin.editingFinished.connect(self.on_pin)
        r2.addWidget(self.pin)
        self.b_new = button("New PIN", "outline")
        self.b_new.setMinimumHeight(40)
        self.b_new.clicked.connect(self.new_pin)
        r2.addWidget(self.b_new)
        v.addLayout(r2)
        r3 = QHBoxLayout()
        self.b_qr = button("Show QR", "primary")
        self.b_qr.setMinimumHeight(44)
        self.b_qr.setAccessibleName("Show QR")
        self.b_qr.clicked.connect(self.show_qr)
        r3.addWidget(self.b_qr)
        self.b_out = button("Logout all phones", "outline")
        self.b_out.setMinimumHeight(44)
        self.b_out.setAccessibleName("Logout all phones")
        self.b_out.clicked.connect(self.logout_all)
        r3.addWidget(self.b_out)
        r3.addStretch(1)
        v.addLayout(r3)
        self.msg = label("", size=14, color="#5B616B")
        self.msg.setWordWrap(True)
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.msg)
        ctl_note = label(CONTROL_NOTE, size=13, color="#5B616B")
        ctl_note.setWordWrap(True)
        v.addWidget(ctl_note)
        # ---- v1.0.29 link type ----
        r4 = QHBoxLayout()
        r4.addWidget(label("Link type", size=18))
        r4.addStretch(1)
        self.ltype = QComboBox()
        self.ltype.setAccessibleName("Phone Link type")
        for k, t in ngrok_link.LINK_TYPES:
            self.ltype.addItem(t, k)
        self.ltype.setMinimumHeight(38)
        self.ltype.setMinimumWidth(300)
        self.ltype.currentIndexChanged.connect(self._type_shown)
        r4.addWidget(self.ltype)
        v.addLayout(r4)
        self.fixed_box = QWidget()
        fv = QVBoxLayout(self.fixed_box)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(6)
        r5 = QHBoxLayout()
        r5.addWidget(label("ngrok authtoken", size=16))
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setAccessibleName("ngrok authtoken")
        self.token.setMinimumHeight(38)
        r5.addWidget(self.token, 1)
        fv.addLayout(r5)
        r6 = QHBoxLayout()
        r6.addWidget(label("Static domain", size=16))
        self.domain = QLineEdit()
        self.domain.setAccessibleName("ngrok static domain")
        self.domain.setPlaceholderText("xyz.ngrok-free.app")
        self.domain.setMinimumHeight(38)
        r6.addWidget(self.domain, 1)
        fv.addLayout(r6)
        help_ = label(NGROK_HELP, size=13, color="#5B616B")
        help_.setWordWrap(True)
        fv.addWidget(help_)
        v.addWidget(self.fixed_box)
        r7 = QHBoxLayout()
        self.b_save = button("Save link settings", "primary")
        self.b_save.setMinimumHeight(40)
        self.b_save.setAccessibleName("Save link settings")
        self.b_save.clicked.connect(self.save_link)
        r7.addWidget(self.b_save)
        self.b_quick = button("Use Quick link instead", "outline")
        self.b_quick.setMinimumHeight(40)
        self.b_quick.setAccessibleName("Use Quick link instead")
        self.b_quick.clicked.connect(self.use_quick)
        r7.addWidget(self.b_quick)
        r7.addStretch(1)
        v.addLayout(r7)
        self.phone.changed.connect(self.refresh)
        self.load()

    def _type_shown(self, *_):
        self.fixed_box.setVisible(self.ltype.currentData() == ngrok_link.LINK_NGROK)

    def _load_link(self):
        ph = self.phone
        self.ltype.blockSignals(True)
        self.ltype.setCurrentIndex(max(0, self.ltype.findData(ph.link_type())))
        self.ltype.blockSignals(False)
        self.domain.setText(ph.ngrok_domain())
        m = ph.token_mask()
        self.token.clear()
        self.token.setPlaceholderText(f"Saved: {m} (paste a new one to replace it)" if m else "Paste your ngrok authtoken")
        self._type_shown()

    def save_link(self):
        ok, msg = self.phone.apply_link(self.ltype.currentData(), self.domain.text(), self.token.text().strip() or None)
        self._load_link()
        if ok and self.ltype.currentData() == ngrok_link.LINK_NGROK:
            msg = ("Fixed link saved: https://" + self.phone.ngrok_domain() +
                   ("" if self.phone.enabled() else ". Turn Phone Link ON to start it."))
        elif ok:
            msg = "Quick link saved." + ("" if self.phone.enabled() else " Turn Phone Link ON to start it.")
        self.msg.setText(msg)

    def use_quick(self):
        ok, msg = self.phone.use_quick()
        self._load_link()
        self.msg.setText("Using the Quick link (it changes when the Manager restarts)." if ok else msg)

    def load(self):
        self.toggle.blockSignals(True)
        self.toggle.setChecked(self.phone.enabled())
        self.toggle.blockSignals(False)
        self.control.blockSignals(True)
        self.control.setChecked(self.phone.control_allowed())
        self.control.blockSignals(False)
        self._control_text()
        self._load_link()
        self.refresh()

    def refresh(self):
        ph = self.phone
        t, c = state_text(ph)
        self.status.setText(t)
        self.status.setStyleSheet(f"font-size:16px;font-weight:700;color:{c};")
        if not self.pin.hasFocus():
            self.pin.setText(ph.pin)
        self.msg.setText((ph.url + (("\n" + ph.warn) if ph.warn else "")) if ph.state == "live" else
                         (ph.error if ph.state == "error" else ""))
        self.b_qr.setEnabled(self.phone.enabled())
        self.b_quick.setVisible(ph.link_type() == ngrok_link.LINK_NGROK and ph.state == "error")

    def _control_text(self):
        self.ctl_state.setText("Tap, type and send" if self.phone.control_allowed() else "View only")

    def on_control(self, on):
        self.phone.set_control_allowed(on)
        self._control_text()

    def on_toggle(self, on):
        self.phone.set_enabled(on)
        self.refresh()
        if on:
            self.show_qr()

    def on_pin(self):
        p = self.pin.text().strip()
        if p == self.phone.pin:
            return
        if not phone_link.valid_pin(p):
            self.pin.setText(self.phone.pin)
            self.msg.setText("The PIN must be 6 digits: old PIN kept.")
            return
        self.phone.set_pin(p)
        self.msg.setText("New PIN saved. Phones must enter it again.")

    def new_pin(self):
        self.phone.new_pin()
        self.pin.setText(self.phone.pin)
        self.msg.setText("New PIN made. Phones must enter it again.")

    def logout_all(self):
        self.phone.logout_all()
        self.msg.setText("All phones logged out: they must enter the PIN again.")

    def show_qr(self):
        if self.dlg is None:
            self.dlg = QrDialog(self.phone, self.window())
        self.dlg.refresh()
        self.dlg.show()
        self.dlg.raise_()
        self.dlg.activateWindow()
