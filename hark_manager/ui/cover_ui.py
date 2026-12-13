"""Project Cover UI (v1.0.32): the slim 6:1 cover strip under each Live Multi-View tile header and its Full View popup.

Strip: the cover saved for the chat this profile's active Hark tab is on (profile ID + chat URL), the short project
title on the left, the visual centred, "Get Cover" and "⤢" (Full View) on the right. While a Get Cover runs the
button is busy and the strip says "Generating cover…" (over the old cover, which stays). A failed Get Cover shows its
reason and Retry in the same strip; the old cover stays.
Full View: the whole cover on top with its title and × Close; below, left "Project ka khulasa" (Hark's two Roman Urdu
lines), right "Current UI" at its own aspect ratio with its capture time, or "Current UI unavailable"."""
import os

from PySide6.QtCore import Qt, QRectF, QSize, Signal
from PySide6.QtGui import QPainter, QPixmap, QColor, QLinearGradient, QFont, QPainterPath, QPen, QIcon
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QWidget, QDialog,
                               QSizePolicy, QApplication)

from . import icons
from ..cover import capture_text

STRIP_RATIO = 6.0
MSG_CSS = ("QLabel#coverMsg{{color:#FFFFFF;background:{bg};border-radius:7px;padding:3px 9px;font-size:13px;}}")
MSG_DARK, MSG_RED = MSG_CSS.format(bg="rgba(10,16,28,170)"), MSG_CSS.format(bg="rgba(150,24,24,215)")
STRIP_MIN, STRIP_MAX = 54, 150


def _pix(path):
    if not path or not os.path.exists(path):
        return QPixmap()
    return QPixmap(path)


def _cover_paint(p, rect, pix, title, radius=10.0, title_px=None, dim=False, title_right=None):
    """Paint the cover pixmap filling rect (centre crop, the visual stays centred), a dark left fade and the title."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.setClipPath(path)
    if not pix.isNull():
        s = pix.size().scaled(rect.size().toSize(), Qt.KeepAspectRatioByExpanding)
        x = rect.x() + (rect.width() - s.width()) / 2
        y = rect.y() + (rect.height() - s.height()) / 2
        p.drawPixmap(QRectF(x, y, s.width(), s.height()).toRect(), pix)
    else:
        g = QLinearGradient(rect.topLeft(), rect.bottomRight())
        g.setColorAt(0, QColor("#16263F"))
        g.setColorAt(1, QColor("#22324D"))
        p.fillRect(rect, g)
    if title:
        fade = QLinearGradient(rect.left(), 0, rect.left() + rect.width() * 0.55, 0)
        fade.setColorAt(0, QColor(8, 14, 26, 200))
        fade.setColorAt(1, QColor(8, 14, 26, 0))
        p.fillRect(rect, fade)
    if dim:
        p.fillRect(rect, QColor(8, 14, 26, 120))
    if title:
        f = QFont(p.font())
        f.setBold(True)
        f.setPixelSize(int(title_px or max(15, min(30, rect.height() * 0.30))))
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        left = rect.left() + rect.height() * 0.28
        right = min(rect.left() + rect.width() * 0.5, title_right) if title_right else rect.left() + rect.width() * 0.5
        tr = QRectF(left, rect.top(), max(40.0, right - left), rect.height())
        el = p.fontMetrics().elidedText(title, Qt.ElideRight, int(tr.width()))
        p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft, el)
    p.setClipping(False)


class StripButton(QPushButton):
    def __init__(self, text, name):
        super().__init__(text)
        self.setObjectName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(
            f"QPushButton#{name}{{color:#FFFFFF;background:rgba(10,16,28,190);border:1.5px solid rgba(255,255,255,90);"
            f"border-radius:8px;padding:4px 10px;font-size:14px;font-weight:600;}}"
            f"QPushButton#{name}:hover{{border-color:#9BEA2C;}}"
            f"QPushButton#{name}:disabled{{color:#C9CED6;border-color:rgba(255,255,255,50);}}")


class CoverStrip(QFrame):
    """6:1 strip; the pane sets its height from its width (heightForWidth is not honoured inside the splitter)."""
    get_cover = Signal()
    full_view = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("coverStrip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("QFrame#coverStrip{background:#1E2430;}")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.pix = QPixmap()
        self.pix_path = ""
        self.title = ""
        self.state = "empty"           # empty | cover | busy | failed
        self.busy_text = ""
        self.fail_text = ""
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 8, 12, 8)
        h.setSpacing(8)
        self.msg = QLabel("")
        self.msg.setObjectName("coverMsg")
        self.msg.setWordWrap(False)
        self.msg_full = ""
        self.msg.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.msg.setStyleSheet(MSG_DARK)
        self.msg.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        h.addStretch(1)
        h.addWidget(self.msg, 0, Qt.AlignVCenter)
        self.b_get = StripButton("Get Cover", "coverGet")
        self.b_get.setIcon(icons.icon("refresh", 16, "#FFFFFF"))
        self.b_get.setAccessibleName("Get Cover")
        self.b_get.setToolTip("Get Cover: is project chat se Hark se cover, title, khulasa aur Current UI lo")
        self.b_get.clicked.connect(self.get_cover.emit)
        h.addWidget(self.b_get, 0, Qt.AlignVCenter)
        self.b_full = StripButton("", "coverFull")
        self.b_full.setIcon(icons.icon("expand", 20, "#FFFFFF"))       # the \u2922 Full View button
        self.b_full.setIconSize(QSize(20, 20))
        self.b_full.setFixedWidth(42)
        self.b_full.setAccessibleName("\u2922 Full View")
        self.b_full.setToolTip("Full View")
        self.b_full.clicked.connect(self.full_view.emit)
        h.addWidget(self.b_full, 0, Qt.AlignVCenter)
        self.msg.hide()

    def fit_width(self, w):
        hh = int(max(STRIP_MIN, min(STRIP_MAX, round(w / STRIP_RATIO))))
        if self.height() != hh:
            self.setFixedHeight(hh)

    def resizeEvent(self, e):
        self.fit_width(e.size().width())
        super().resizeEvent(e)
        self._set_msg(self.msg_full)

    def _set_msg(self, text):
        """One line, at most ~45% of the strip, elided (the full text is its tooltip)."""
        self.msg_full = text or ""
        w = max(120, int(self.width() * 0.45))
        self.msg.setMaximumWidth(w)
        self.msg.setText(self.msg.fontMetrics().elidedText(self.msg_full, Qt.ElideRight, w - 22))
        self.msg.setToolTip(self.msg_full if self.msg.text() != self.msg_full else "")

    def set_cover(self, path, title, state, busy_text="", fail_text="", has_cover=None):
        if path != self.pix_path:
            self.pix_path = path
            self.pix = _pix(path)
        self.title = title or ""
        self.state = state
        self.busy_text, self.fail_text = busy_text, fail_text
        has = (not self.pix.isNull()) if has_cover is None else has_cover
        if state == "busy":
            self._set_msg(busy_text or "Generating cover\u2026")
            self.msg.setStyleSheet(MSG_DARK)
            self.msg.show()
        elif state == "failed":
            self._set_msg(fail_text)
            self.msg.setStyleSheet(MSG_RED)
            self.msg.show()
        elif not has:
            self._set_msg("Abhi cover nahi \u2014 Get Cover dabayein")
            self.msg.setStyleSheet(MSG_DARK)
            self.msg.show()
        else:
            self.msg.hide()
        if state == "failed":
            self.msg.setToolTip(fail_text)
        self.b_get.setEnabled(state != "busy")
        self.b_get.setText("Generating\u2026" if state == "busy" else "Retry" if state == "failed" else "Get Cover")
        self.b_get.setAccessibleName("Generating cover" if state == "busy" else "Retry Get Cover" if state == "failed" else "Get Cover")
        self.b_full.setEnabled(has)
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(6, 4, -6, -4)
        lim = (self.msg.geometry().left() if self.msg.isVisible() else self.b_get.geometry().left()) - 12
        _cover_paint(p, r, self.pix, self.title, radius=9.0, dim=self.state == "busy" and not self.pix.isNull(), title_right=lim)
        p.end()


class CoverFullView(QDialog):
    """Full View popup of one chat's saved cover."""

    def __init__(self, parent, name, rec, cover_path, ui_path):
        super().__init__(parent)
        self.setObjectName("coverFullView")
        self.setWindowTitle(f"Project Cover \u2014 {name}")
        self.setModal(True)
        self.setStyleSheet("QDialog#coverFullView{background:#FFFFFF;}")
        self.rec = rec or {}
        self.cover_pix = _pix(cover_path)
        self.ui_pix = _pix(ui_path)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(16)
        self.banner = CoverBanner(self.cover_pix, self.rec.get("title") or self.rec.get("chat_title") or "")
        v.addWidget(self.banner)
        self.b_close = QPushButton("\u00d7", self.banner)
        self.b_close.setObjectName("coverClose")
        self.b_close.setCursor(Qt.PointingHandCursor)
        self.b_close.setAccessibleName("Close Full View")
        self.b_close.setToolTip("Close")
        self.b_close.setFixedSize(40, 40)
        self.b_close.setStyleSheet("QPushButton#coverClose{color:#FFFFFF;background:rgba(10,16,28,150);border:none;"
                                   "border-radius:20px;font-size:28px;padding-bottom:4px;}"
                                   "QPushButton#coverClose:hover{background:rgba(10,16,28,220);}")
        self.b_close.clicked.connect(self.close)
        self.banner.close_btn = self.b_close
        body = QHBoxLayout()
        body.setSpacing(22)
        left = QVBoxLayout()
        left.setSpacing(18)
        h1 = QLabel("Project ka khulasa")
        h1.setObjectName("coverSumHead")
        h1.setStyleSheet("font-size:28px;font-weight:700;color:#14181F;")
        left.addWidget(h1)
        self.sum_labels = []
        for line in [x for x in (self.rec.get("lines") or []) if x] or ["\u2014"]:
            l = QLabel(line)
            l.setWordWrap(True)
            l.setObjectName("coverSumLine")
            l.setStyleSheet("font-size:24px;color:#22272E;")
            l.setTextInteractionFlags(Qt.TextSelectableByMouse)
            left.addWidget(l)
            self.sum_labels.append(l)
        left.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        lw.setMinimumWidth(260)
        body.addWidget(lw, 1)
        rf = QFrame()
        rf.setObjectName("coverUiBox")
        rf.setStyleSheet("QFrame#coverUiBox{border:1px solid #E1E5EA;border-radius:12px;background:#FAFBFC;}")
        rv = QVBoxLayout(rf)
        rv.setContentsMargins(16, 12, 16, 14)
        rv.setSpacing(8)
        hr = QHBoxLayout()
        h2 = QLabel("Current UI")
        h2.setStyleSheet("font-size:28px;font-weight:700;color:#14181F;border:none;background:transparent;")
        hr.addWidget(h2)
        hr.addStretch(1)
        self.cap = QLabel(capture_text(self.rec.get("ui_at")) if not self.ui_pix.isNull() else "")
        self.cap.setObjectName("coverUiTime")
        self.cap.setStyleSheet("font-size:15px;color:#6B7380;border:none;background:transparent;")
        hr.addWidget(self.cap)
        rv.addLayout(hr)
        self.ui_view = AspectImage(self.ui_pix)
        rv.addWidget(self.ui_view, 1)
        self.ui_na = QLabel("Current UI unavailable")
        self.ui_na.setObjectName("coverUiNa")
        self.ui_na.setAlignment(Qt.AlignCenter)
        self.ui_na.setStyleSheet("font-size:18px;color:#6B7380;border:none;background:transparent;")
        rv.addWidget(self.ui_na, 1)
        self.ui_view.setVisible(not self.ui_pix.isNull())
        self.ui_na.setVisible(self.ui_pix.isNull())
        body.addWidget(rf, 2)
        v.addLayout(body, 1)
        scr = (parent.screen() if parent is not None else QApplication.primaryScreen()).availableGeometry()
        self.resize(int(scr.width() * 0.78), int(scr.height() * 0.82))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)


class CoverBanner(QWidget):
    """The full cover on top of Full View (6:1, the whole width), title on its left, × Close in its corner."""

    def __init__(self, pix, title):
        super().__init__()
        self.pix, self.title = pix, title
        self.close_btn = None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(90)

    def resizeEvent(self, e):
        w = e.size().width()
        hh = int(max(90, min(260, round(w / STRIP_RATIO))))
        if self.height() != hh:
            self.setFixedHeight(hh)
        if self.close_btn is not None:
            self.close_btn.move(w - self.close_btn.width() - 12, 12)
        super().resizeEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        _cover_paint(p, r, self.pix, self.title, radius=14.0, title_px=max(22, min(56, r.height() * 0.32)))
        p.end()


class AspectImage(QWidget):
    """A picture drawn at its original aspect ratio, as large as the box allows (centred)."""

    def __init__(self, pix):
        super().__init__()
        self.pix = pix
        self.setMinimumSize(200, 140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def shown_rect(self):
        if self.pix.isNull():
            return QRectF()
        s = self.pix.size().scaled(self.size(), Qt.KeepAspectRatio)
        return QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2, s.width(), s.height())

    def paintEvent(self, e):
        if self.pix.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(self.shown_rect().toRect(), self.pix)
        p.end()
