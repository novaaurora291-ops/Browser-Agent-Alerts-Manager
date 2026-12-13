"""Update from GitHub (v1.0.29) on the PC: Settings > Updates (current / latest, Check now, Update now with a
confirmation, progress, the error with the end of update.log) and the sidebar notice "Update available: vX".
v1.0.31: Update mode (Auto / Source: sync + restart, no build); a source run shows the steps Pull / Install / Restart."""
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget

from .. import updater
from .widgets import button, label


def _short(v):
    return str(v or "").split("-")[0]


def _nsteps(i):
    return len(i.get("steps") or updater.steps_for(i.get("mode") or "exe"))


def notice_text(i, short=False):
    """The sidebar notice ('' = hidden): the same news the phone gets. short: fits the 200 px sidebar."""
    st = i.get("state")
    if st in ("starting", "pulling", "installing", "building", "closing", "restarting"):
        return f"Updating… step {i.get('step') or 1}/{_nsteps(i)}" if short else f"Updating… {i.get('step_text', '')}"
    if st == "error":
        return "Update failed: see Settings"
    if st == "done" and i.get("msg"):
        return f"Updated to v{_short(i.get('current'))} ✓" if short else i["msg"]
    if i.get("available"):
        return f"⬆ Update: v{_short(i.get('latest'))}" if short else f"New update available: v{i.get('latest')}"
    return ""


def confirm_text(i):
    if i.get("mode") == "source":
        how = ("The PC pulls the update from GitHub, installs packages and restarts the Manager from source "
               "(Source mode: no EXE build, about 1 min).")
    else:
        how = "The PC pulls the update from GitHub, installs packages, builds the new EXE and restarts the Manager (about 2-5 min)."
    t = (f"Update Hark Browser Manager from v{i.get('current')} to v{i.get('latest')} now?\n\n" + how +
         " Your profiles and settings are not touched. If anything fails, this version keeps running.")
    if i.get("link_type") != "ngrok":
        t += "\n\nPhone Link uses the Quick link: after the restart the link changes, so scan the new QR."
    return t


class UpdateSection(QWidget):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.upd = ctl.updates
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.head = label("", size=17, bold=True)
        self.head.setWordWrap(True)
        self.head.setAccessibleName("Update status")
        v.addWidget(self.head)
        self.sub = label("", size=14, color="#5B616B")
        self.sub.setWordWrap(True)
        self.sub.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.sub)
        r = QHBoxLayout()
        self.b_check = button("Check now", "outline")
        self.b_check.setMinimumHeight(40)
        self.b_check.setAccessibleName("Check for updates now")
        self.b_check.clicked.connect(self.upd.check_now)
        r.addWidget(self.b_check)
        self.b_go = button("Update now", "primary")
        self.b_go.setMinimumHeight(40)
        self.b_go.setAccessibleName("Update now")
        self.b_go.clicked.connect(self.update_now)
        r.addWidget(self.b_go)
        r.addStretch(1)
        v.addLayout(r)
        # v1.0.31 Update mode
        rm = QHBoxLayout()
        rm.addWidget(label("Update mode", size=16))
        rm.addStretch(1)
        self.mode = QComboBox()
        self.mode.setAccessibleName("Update mode")
        for k, t in updater.UPDATE_MODES:
            self.mode.addItem(t, k)
        self.mode.setMinimumHeight(38)
        self.mode.setMinimumWidth(320)
        self.mode.currentIndexChanged.connect(self._mode_picked)
        rm.addWidget(self.mode)
        v.addLayout(rm)
        self.mode_lbl = label("", size=13, color="#5B616B")
        self.mode_lbl.setWordWrap(True)
        self.mode_lbl.setAccessibleName("Update mode now")
        v.addWidget(self.mode_lbl)
        self.tail = QPlainTextEdit()
        self.tail.setReadOnly(True)
        self.tail.setMaximumHeight(160)
        self.tail.setAccessibleName("Update log")
        self.tail.setStyleSheet("font-family:Consolas,monospace;font-size:12px;")
        self.tail.hide()
        v.addWidget(self.tail)
        self.upd.changed.connect(self.refresh)
        self.refresh()

    def _mode_picked(self, idx):
        v = self.mode.itemData(idx)
        if v and hasattr(self.upd, "set_mode"):
            self.upd.set_mode(v)

    def refresh(self):
        i = self.upd.info()
        st = i["state"]
        busy = st in ("starting", "pulling", "installing", "building", "closing", "restarting")
        want = i.get("mode_setting") or updater.MODE_AUTO
        if self.mode.currentData() != want:
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(max(0, self.mode.findData(want)))
            self.mode.blockSignals(False)
        self.mode.setEnabled(not busy)
        steps = " / ".join(i.get("steps") or [])
        self.mode_lbl.setText(f"{'Running from source' if not i.get('frozen') else 'Running the EXE'} → "
                              f"{i.get('mode_text', '')}. Steps: {steps}.")
        if busy:
            head = f"Updating to v{i.get('to')}… {i.get('step_text')} (step {i.get('step')} of {_nsteps(i)})"
        elif st == "error":
            head = "Update failed: " + (i.get("msg") or "")
        elif st == "done":
            head = i.get("msg") or f"Updated to v{i['current']} ✓"
        elif i["available"]:
            head = f"New update available: v{i['latest']}  (this is v{i['current']})"
        else:
            head = f"v{i['current']}" + (" is the latest version" if i.get("latest") else "")
        self.head.setText(head)
        self.head.setStyleSheet("font-size:17px;font-weight:700;color:" +
                                ("#DC2626" if st == "error" else "#16A34A" if (i["available"] or st == "done") else "#111418") + ";")
        sub = []
        if i.get("checking"):
            sub.append("Checking GitHub…")
        elif i.get("check_error"):
            sub.append(i["check_error"])
        elif i.get("checked_at"):
            sub.append("Checked " + time.strftime("%H:%M", time.localtime(i["checked_at"])) + " (every 30 min)")
        if not i.get("can_update"):
            sub.append("Updates need the EXE inside the synced Hark Browser Manager folder (next to BrowserProfiles)." if i.get("frozen")
                       else "Updates need the synced GitHub folder (a git clone with run.py).")
        self.sub.setText("  ·  ".join(sub))
        self.b_check.setEnabled(not busy and not i.get("checking"))
        self.b_go.setEnabled(bool(i["available"]) and not busy and bool(i.get("can_update")))
        tail = i.get("tail") or []
        self.tail.setVisible(st == "error" and bool(tail))
        if tail:
            self.tail.setPlainText("\n".join(tail))

    def update_now(self):
        i = self.upd.info()
        if QMessageBox.question(self, "Update now", confirm_text(i), QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        ok, msg = self.upd.start_update(i.get("latest", ""))
        if not ok:
            QMessageBox.warning(self, "Update", msg)
        self.refresh()
