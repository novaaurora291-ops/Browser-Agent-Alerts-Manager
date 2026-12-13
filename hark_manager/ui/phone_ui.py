"""Phone Link (v1.0.26) in Settings: the toggle, the PIN, Show QR, Logout all phones, and the QR dialog."""
from PySide6.QtCore import Qt, QRegularExpression
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QVBoxLayout, QWidget)

from .. import phone_link
from .widgets import Toggle, button, label

STATE_TEXT = {
    "off": ("OFF", "#6B7280"),
    "downloading": ("cloudflared download ho raha hai…", "#B45309"),
    "starting": ("Start ho raha hai…", "#B45309"),
    "connecting": ("Cloudflare se link ban raha hai…", "#B45309"),
    "live": ("● Live", "#16A34A"),
    "error": ("Masla", "#DC2626"),
}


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
    """Big QR + link + PIN + steps in plain Roman Urdu; follows the link when it changes (every restart)."""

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
        right.addWidget(label("Kaise:", size=22, bold=True))
        for i, s in enumerate(phone_link.STEPS, 1):
            st = label(f"{i}.  {s}", size=22)
            st.setWordWrap(True)
            right.addWidget(st)
        note = label("Manager restart hone par link badal jata hai: yahan naya QR dobara scan karein.", size=17, color="#5B616B")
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
        self.b_copy = button("Link copy karein", "outline")
        self.b_copy.setMinimumHeight(44)
        self.b_copy.clicked.connect(self.copy)
        bb.addWidget(self.b_copy)
        b_close = button("Band karein", "primary")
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
            self.bar.setFormat(f"cloudflared download: {done / 1048576:.1f} / {total / 1048576:.1f} MB  (%p%)")
        else:
            self.bar.setRange(0, 0)
            self.bar.setFormat(f"cloudflared download: {done / 1048576:.1f} MB")

    def refresh(self):
        ph = self.phone
        t, c = STATE_TEXT.get(ph.state, (ph.state, "#111418"))
        self.state.setText(t)
        self.state.setStyleSheet(f"font-size:22px;font-weight:700;color:{c};")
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
            self.qr.setText("QR nahi ban saka: neeche wala link phone mein likhein" if ph.url else
                            "Link ban raha hai…" if ph.state in ("starting", "connecting", "downloading") else
                            (ph.error or "Phone Link OFF hai"))
            self.qr.setWordWrap(True)
            self.qr.setStyleSheet("background:#F6F7F8;border:3px dashed #CDD1D6;border-radius:14px;font-size:22px;color:#5B616B;padding:20px;")
            self.url.setText(ph.url or (ph.error if ph.state == "error" else ""))
        if ph.url and qr is not None:
            self.qr.setStyleSheet("background:#FFFFFF;border:3px solid #9BEA2C;border-radius:14px;")
        self.b_copy.setEnabled(bool(ph.url))


class PhoneLinkSection(QWidget):
    """Settings > Phone Link: toggle (saved at once), PIN (6 digits; change + New PIN), Show QR, Logout all phones."""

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
        self.toggle.setToolTip("ON: phone se Multi-View tiles live dekhein, usage dekhein aur voice note bhejein\n"
                               "(PIN se, Cloudflare ke https link par). OFF: server aur tunnel band.")
        self.toggle.toggled.connect(self.on_toggle)
        r1.addWidget(self.toggle)
        v.addLayout(r1)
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
        self.pin.setToolTip("6 number. Badalne par sab phones dobara PIN mangenge.")
        self.pin.editingFinished.connect(self.on_pin)
        r2.addWidget(self.pin)
        self.b_new = button("Naya PIN", "outline")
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
        self.phone.changed.connect(self.refresh)
        self.load()

    def load(self):
        self.toggle.blockSignals(True)
        self.toggle.setChecked(self.phone.enabled())
        self.toggle.blockSignals(False)
        self.refresh()

    def refresh(self):
        ph = self.phone
        t, c = STATE_TEXT.get(ph.state, (ph.state, "#111418"))
        self.status.setText(t)
        self.status.setStyleSheet(f"font-size:16px;font-weight:700;color:{c};")
        if not self.pin.hasFocus():
            self.pin.setText(ph.pin)
        self.msg.setText(ph.url if ph.state == "live" else (ph.error if ph.state == "error" else ""))
        self.b_qr.setEnabled(self.phone.enabled())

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
            self.msg.setText("PIN 6 number ka hona chahiye: purana PIN wapas.")
            return
        self.phone.set_pin(p)
        self.msg.setText("Naya PIN save ho gaya. Phones dobara PIN mangenge.")

    def new_pin(self):
        self.phone.new_pin()
        self.pin.setText(self.phone.pin)
        self.msg.setText("Naya PIN ban gaya. Phones dobara PIN mangenge.")

    def logout_all(self):
        self.phone.logout_all()
        self.msg.setText("Sab phones logout ho gaye: dobara PIN dalna hoga.")

    def show_qr(self):
        if self.dlg is None:
            self.dlg = QrDialog(self.phone, self.window())
        self.dlg.refresh()
        self.dlg.show()
        self.dlg.raise_()
        self.dlg.activateWindow()
