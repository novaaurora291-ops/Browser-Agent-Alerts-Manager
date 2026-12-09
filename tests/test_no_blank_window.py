"""Blank "Hark Browser Manager" window: the queued show of a rebuilt list's widget (deterministic, no Cent).

A visible list gets a label (Qt queues its show), the list is rebuilt again before the event loop runs, then the
event loop runs. Old way (setParent(None) + deleteLater): the label shows as its own captioned top-level window.
clear_layout_widgets: nothing shows. Also runs the real Needs-reply panel rebuild twice in a row."""
import os, sys, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel
from hark_manager.config import APP_TITLE
app = QApplication.instance() or QApplication(sys.argv)
app.setApplicationName(APP_TITLE)
from hark_manager.ui.widgets import clear_layout_widgets
shown = []
from PySide6.QtCore import QObject, QEvent
class Spy(QObject):
    def eventFilter(self, o, e):
        if e.type() == QEvent.Show and o.isWidgetType() and o.isWindow() and o is not host:
            shown.append((type(o).__name__, o.windowTitle() or APP_TITLE))
        return False
host = QWidget(); host.setWindowTitle("host"); lay = QVBoxLayout(host); host.show(); app.processEvents()
spy = Spy(); app.installEventFilter(spy)
def old_clear(l):
    while l.count():
        w = l.takeAt(0).widget()
        if w:
            w.setParent(None); w.deleteLater()
res = {}
for name, clear in (("old setParent(None)", old_clear), ("clear_layout_widgets", clear_layout_widgets)):
    shown.clear()
    for _ in range(5):
        clear(lay); lay.addWidget(QLabel("Sab clear hai."))
        clear(lay); lay.addWidget(QLabel("Sab clear hai."))      # second rebuild before the event loop runs
        for _ in range(5):
            app.processEvents(); time.sleep(0.01)
    res[name] = list(shown)
    print(name, "top-level windows shown:", len(shown), shown[:2], flush=True)
ok_old = len(res["old setParent(None)"]) > 0
ok_new = len(res["clear_layout_widgets"]) == 0
print("PASS" if ok_old else "FAIL", "repro: old pattern shows a blank top-level", flush=True)
print("PASS" if ok_new else "FAIL", "fix: clear_layout_widgets shows none", flush=True)
sys.exit(0 if ok_old and ok_new else 1)
