"""Low Usage Sound popup (v1.0.17): 'ref 2 · Daily 14% left' + Focus Profile (brings THAT profile's browser to the
front: a docked one is shown inside the Manager, an undocked one is raised on the desktop) + Close. Non-modal, stays
on top, one popup per profile (a newer alert for the same profile replaces its text)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout

from .widgets import label, button
from ..config import log


class LowUsagePopup(QDialog):
    def __init__(self, ctl, directory, info, on_focus=None, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.directory = directory
        self.info = dict(info)
        self.on_focus = on_focus           # main window hook: raise the Manager for a docked profile
        self.focused = None                # test hook: result of the last Focus Profile press
        self.setWindowTitle("Low Usage")
        self.setObjectName("lowUsagePopup")
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 16)
        v.setSpacing(10)
        v.addWidget(label("Low usage", size=19, bold=True))
        self.msg = label("", size=17)
        self.msg.setAccessibleName("Low usage message")
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.msg)
        h = QHBoxLayout()
        h.addStretch(1)
        self.close_b = button("Close", "plain")
        self.close_b.setMinimumHeight(38)
        self.close_b.clicked.connect(self.close)
        self.focus_b = button("Focus Profile", "primary")
        self.focus_b.setAccessibleName("Focus Profile")
        self.focus_b.setMinimumHeight(38)
        self.focus_b.clicked.connect(self.focus_profile)
        h.addWidget(self.close_b)
        h.addWidget(self.focus_b)
        v.addLayout(h)
        self.set_info(info)
        self.setMinimumWidth(340)

    def set_info(self, info):
        self.info = dict(info)
        self.msg.setText(self.info.get("text") or "")

    def text(self):
        return self.msg.text()

    def focus_profile(self):
        p = self.ctl.profile(self.directory)
        ok = False
        if p is not None:
            docked = p.directory in self.ctl.embedded
            ok = bool(self.ctl.focus_profile(p))
            if docked and self.on_focus:
                self.on_focus(p.directory)
            log(f"low usage popup: Focus Profile {p.tag} ({'docked' if docked else 'desktop'}) -> {ok}")
        self.focused = ok
        self.close()
        return ok
