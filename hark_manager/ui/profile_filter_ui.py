"""v1.0.46 Profiles page Filter UI: the 'Filter' button's popup (checkboxes per section, Sort by radios, Manage
groups…, Clear all), the chips row under the search box and the Manage groups dialog. Logic: ..profile_filter."""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QCheckBox,
                               QRadioButton, QButtonGroup, QFrame, QDialog, QListWidget, QListWidgetItem,
                               QInputDialog, QMessageBox, QGraphicsDropShadowEffect)

from . import icons
from .. import profile_filter as pf

GREEN = "#7BD21A"
LIME = "#9BEA2C"

CHECK_CSS = (
    "QCheckBox, QRadioButton{font-size:15px;color:#111418;spacing:9px;padding:3px 2px;background:transparent;}"
    "QCheckBox::indicator{width:18px;height:18px;border:1.5px solid #B9BFC7;border-radius:5px;background:white;}"
    "QCheckBox::indicator:hover{border-color:#7BD21A;}"
    "QCheckBox::indicator:checked{background:#9BEA2C;border-color:#7BD21A;image:url(%CHECK%);}"
    "QRadioButton::indicator{width:16px;height:16px;border:1.5px solid #B9BFC7;border-radius:9px;background:white;}"
    "QRadioButton::indicator:checked{background:qradialgradient(cx:.5,cy:.5,radius:.5,fx:.5,fy:.5,"
    "stop:0 #111418,stop:.42 #111418,stop:.5 #9BEA2C,stop:1 #9BEA2C);border-color:#7BD21A;}"
)


_CHECK_PNG = None


def check_css():
    """CHECK_CSS with the tick drawn by icons (saved once as a small PNG; Qt style sheets need a file)."""
    global _CHECK_PNG
    if _CHECK_PNG is None:
        import os, tempfile
        _CHECK_PNG = os.path.join(tempfile.gettempdir(), "hbm_filter_check.png").replace("\\", "/")
        try:
            icons.pixmap("check", 16, "#111418").save(_CHECK_PNG, "PNG")
        except Exception:
            pass
    return CHECK_CSS.replace("%CHECK%", _CHECK_PNG)


def _head(text):
    l = QLabel(text)
    l.setStyleSheet("font-size:13px;font-weight:700;color:#5F6670;letter-spacing:0.5px;background:transparent;padding-top:4px;")
    return l


class FilterPopup(QWidget):
    """White rounded popup under the Filter button. Every tick applies at once (page.set_filter)."""
    manage = Signal()

    def __init__(self, page):
        super().__init__(page, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.page = page
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setAccessibleName("Profile filter")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 18)
        self.box = QFrame()
        self.box.setObjectName("filterBox")
        self.box.setStyleSheet("QFrame#filterBox{background:white;border:1px solid #E3E6EA;border-radius:12px;}" + check_css())
        sh = QGraphicsDropShadowEffect(self.box)
        sh.setBlurRadius(26)
        sh.setOffset(0, 5)
        sh.setColor(QColor(0, 0, 0, 55))
        self.box.setGraphicsEffect(sh)
        outer.addWidget(self.box)
        self.checks, self.radios = {}, {}
        self.build()

    def build(self):
        sel, sort = set(self.page.fsel), self.page.fsort
        v = QVBoxLayout(self.box)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(4)
        top = QHBoxLayout()
        t = QLabel("Filter profiles")
        t.setStyleSheet("font-size:17px;font-weight:700;background:transparent;")
        top.addWidget(t)
        top.addStretch(1)
        self.clear_btn = QPushButton("Clear all")
        self.clear_btn.setObjectName("filterClear")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setStyleSheet("QPushButton#filterClear{background:transparent;border:none;color:#3E8E0B;font-size:15px;font-weight:600;}"
                                     "QPushButton#filterClear:hover{text-decoration:underline;}")
        self.clear_btn.clicked.connect(self.clear_all)
        top.addWidget(self.clear_btn)
        v.addLayout(top)
        cols = QHBoxLayout()
        cols.setSpacing(30)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(1)
        right.setSpacing(1)
        for i, (sec, items) in enumerate(pf.SECTIONS):
            col = left if i < 2 else right
            col.addWidget(_head(sec.upper()))
            for k, lab in items:
                cb = QCheckBox(lab)
                cb.setCursor(Qt.PointingHandCursor)
                cb.setChecked(k in sel)
                cb.setAccessibleName(f"Filter {sec}: {lab}")
                cb.toggled.connect(self.changed)
                self.checks[k] = cb
                col.addWidget(cb)
            col.addSpacing(6)
        right.addWidget(_head("GROUPS"))
        gs = pf.groups(self.page.ctl.settings)
        for g in gs:
            k = f"group:{g['id']}"
            cb = QCheckBox(f"{g['name']}  ({len(g.get('members') or [])})")
            cb.setCursor(Qt.PointingHandCursor)
            cb.setChecked(k in sel)
            cb.setAccessibleName(f"Filter group: {g['name']}")
            cb.toggled.connect(self.changed)
            self.checks[k] = cb
            right.addWidget(cb)
        if not gs:
            e = QLabel("No groups yet")
            e.setStyleSheet("font-size:14px;color:#8A9099;background:transparent;padding:3px 2px;")
            right.addWidget(e)
        mg = QPushButton("  Manage groups\u2026")
        mg.setObjectName("filterManage")
        mg.setIcon(icons.icon("folder", 18, "#3E8E0B"))
        mg.setIconSize(QSize(18, 18))
        mg.setCursor(Qt.PointingHandCursor)
        mg.setStyleSheet("QPushButton#filterManage{background:transparent;border:none;color:#3E8E0B;font-size:15px;font-weight:600;text-align:left;padding:4px 0;}"
                         "QPushButton#filterManage:hover{text-decoration:underline;}")
        mg.clicked.connect(self._manage)
        self.manage_btn = mg
        right.addWidget(mg)
        right.addSpacing(6)
        right.addWidget(_head("SORT BY"))
        bg = QButtonGroup(self)
        for k, lab in pf.SORTS:
            rb = QRadioButton(lab)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setChecked(k == sort)
            rb.setAccessibleName(f"Sort by {lab}")
            rb.toggled.connect(self.changed)
            bg.addButton(rb)
            self.radios[k] = rb
            right.addWidget(rb)
        left.addStretch(1)
        right.addStretch(1)
        cols.addLayout(left)
        cols.addLayout(right)
        v.addLayout(cols)
        self.adjustSize()

    def state(self):
        sel = [k for k, cb in self.checks.items() if cb.isChecked()]
        sort = next((k for k, rb in self.radios.items() if rb.isChecked()), pf.DEFAULT_SORT)
        return sel, sort

    def changed(self, *_):
        self.page.set_filter(*self.state())

    def clear_all(self):
        for cb in self.checks.values():
            cb.blockSignals(True)
            cb.setChecked(False)
            cb.blockSignals(False)
        self.radios[pf.DEFAULT_SORT].blockSignals(True)
        self.radios[pf.DEFAULT_SORT].setChecked(True)
        self.radios[pf.DEFAULT_SORT].blockSignals(False)
        self.page.set_filter([], pf.DEFAULT_SORT)

    def _manage(self):
        self.close()
        self.page.manage_groups()


class Chip(QFrame):
    removed = Signal(str)

    def __init__(self, key, text):
        super().__init__()
        self.key = key
        self.setObjectName("filterChip")
        self.setStyleSheet("QFrame#filterChip{background:#F4FCE8;border:1px solid #CDEFA0;border-radius:13px;}"
                           "QLabel{font-size:13px;color:#1F2A12;background:transparent;}"
                           "QPushButton{background:transparent;border:none;padding:0;}")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 2, 4, 2)
        h.setSpacing(4)
        self.lab = QLabel(text)
        h.addWidget(self.lab)
        x = QPushButton()
        x.setIcon(icons.icon("close", 12, "#3E5A1A"))
        x.setIconSize(QSize(12, 12))
        x.setFixedSize(20, 20)
        x.setCursor(Qt.PointingHandCursor)
        x.setToolTip("Remove this filter")
        x.setAccessibleName(f"Remove filter {text}")
        x.clicked.connect(lambda: self.removed.emit(self.key))
        self.x = x
        h.addWidget(x)
        self.setAccessibleName(f"Filter chip {text}")


class ChipsRow(QWidget):
    removed = Signal(str)
    clear = Signal()

    def __init__(self):
        super().__init__()
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(2, 0, 0, 0)
        self.h.setSpacing(8)
        self.chips = {}
        self.hide()

    def set_items(self, items):
        """items: [(key, text)]"""
        while self.h.count():
            it = self.h.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.chips = {}
        for k, t in items:
            c = Chip(k, t)
            c.removed.connect(self.removed.emit)
            self.h.addWidget(c)
            self.chips[k] = c
        if items:
            cl = QPushButton("Clear all")
            cl.setObjectName("chipsClear")
            cl.setCursor(Qt.PointingHandCursor)
            cl.setStyleSheet("QPushButton#chipsClear{background:transparent;border:none;color:#3E8E0B;font-size:13px;font-weight:600;}"
                             "QPushButton#chipsClear:hover{text-decoration:underline;}")
            cl.clicked.connect(self.clear.emit)
            self.clear_btn = cl
            self.h.addWidget(cl)
        self.h.addStretch(1)
        self.setVisible(bool(items))


class GroupsDialog(QDialog):
    """Create / rename / delete profile groups (IDs stay stable; members are kept on rename)."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle("Manage groups")
        self.setMinimumWidth(420)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        t = QLabel("Profile groups")
        t.setStyleSheet("font-size:18px;font-weight:700;")
        v.addWidget(t)
        s = QLabel("Assign profiles: select rows, right-click \u203a Add to group\u2026")
        s.setStyleSheet("font-size:13px;color:#5F6670;")
        v.addWidget(s)
        self.lst = QListWidget()
        self.lst.setStyleSheet("QListWidget{font-size:15px;border:1px solid #E3E6EA;border-radius:8px;padding:4px;}"
                               "QListWidget::item{padding:6px;}QListWidget::item:selected{background:#F4FCE8;color:#111418;}")
        v.addWidget(self.lst, 1)
        h = QHBoxLayout()
        self.b_new = QPushButton("New group\u2026")
        self.b_ren = QPushButton("Rename\u2026")
        self.b_del = QPushButton("Delete")
        self.b_close = QPushButton("Done")
        self.b_close.setObjectName("primary")
        for b in (self.b_new, self.b_ren, self.b_del):
            b.setObjectName("outline")
            h.addWidget(b)
        h.addStretch(1)
        h.addWidget(self.b_close)
        v.addLayout(h)
        self.b_new.clicked.connect(self.new)
        self.b_ren.clicked.connect(self.rename)
        self.b_del.clicked.connect(self.delete)
        self.b_close.clicked.connect(self.accept)
        self.reload()

    def reload(self):
        self.lst.clear()
        for g in pf.groups(self.page.ctl.settings):
            it = QListWidgetItem(f"{g['name']}   ({len(g.get('members') or [])} profiles)")
            it.setData(Qt.UserRole, g["id"])
            self.lst.addItem(it)

    def _cur(self):
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else None

    def new(self, name=None):
        if name is None:
            name, ok = QInputDialog.getText(self, "New group", "Group name:")
            if not ok:
                return None
        gid = pf.create_group(self.page.ctl.settings, name)
        self.reload()
        self.page.filter_groups_changed()
        return gid

    def rename(self, gid=None, name=None):
        gid = gid or self._cur()
        if not gid:
            return False
        if name is None:
            old = next((g["name"] for g in pf.groups(self.page.ctl.settings) if g["id"] == gid), "")
            name, ok = QInputDialog.getText(self, "Rename group", "Group name:", text=old)
            if not ok:
                return False
        ok = pf.rename_group(self.page.ctl.settings, gid, name)
        self.reload()
        self.page.filter_groups_changed()
        return ok

    def delete(self, gid=None, confirm=True):
        gid = gid or self._cur()
        if not gid:
            return False
        if confirm:
            name = next((g["name"] for g in pf.groups(self.page.ctl.settings) if g["id"] == gid), gid)
            if QMessageBox.question(self, "Delete group", f"Delete group \u201c{name}\u201d?\nThe profiles themselves are not touched.") != QMessageBox.Yes:
                return False
        ok = pf.delete_group(self.page.ctl.settings, gid)
        self.page.fsel = [k for k in self.page.fsel if k != f"group:{gid}"]
        self.reload()
        self.page.filter_groups_changed()
        return ok
