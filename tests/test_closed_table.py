"""v1.0.18 Closed table: no grey avatar and no star (their columns / header spacers gone too), a row reads
Checkbox -> Row # -> Profile name, the 'Profile' header text lines up with the names, the freed width goes to
'Last Project', a long note wraps to at most 2 lines ending in '\u2026' with the full text as tooltip; checkbox select,
master, drag, right-click menu and the Play (Launch) still work; a pinned profile still sorts first (data unchanged).
Isolated APPDATA + bridge port 47986; the page is rendered off screen. Nothing is launched (launch is spied).
usage: python tests/test_closed_table.py [code_root] [out_dir]"""
import json, os, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.environ.get("TEMP", "/tmp"), "hbm_closed_ut")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
R = []


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:400]}", flush=True)


from hark_manager import config
PORT = 47986
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
TROOT = os.path.join(OUT, "BrowserProfiles")
config.browser_profiles_dir = lambda: (os.makedirs(TROOT, exist_ok=True), TROOT)[1]
cent = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
names = ["alpha", "bravo", "charlie", "delta"]
recs = []
for i, nm in enumerate(names):
    dd = os.path.join(TROOT, f"{nm}_{i:06d}")
    os.makedirs(os.path.join(dd, "Default"))
    recs.append({"id": f"{i:06d}", "name": nm, "exe": cent, "data_dir": dd, "created": time.time(), "tagged": True})
os.makedirs(config.APPDATA, exist_ok=True)
stt = dict(config.DEFAULTS)
stt.update(browser_exe=cent, telegram_enabled=False, desktop_alerts=False, show_previews=False, managed_profiles=recs)
json.dump(stt, open(config.SETTINGS_PATH, "w"))
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from PySide6.QtCore import Qt, QPoint
app = QApplication(sys.argv)
from hark_manager import core
from hark_manager.ui import style, pages
ctl = core.Controller(); style.apply_theme("light")
ctl.t_windows.stop()
LONG = ("Clipro \u00b7 Downloads videos in batches, generates AI captions automatically, uploads them to five channels, "
        "tracks every upload and retries failed ones overnight without asking anyone for help at all")
SHORT = "Spanish History \u00b7 Monetize YouTube Channel"
ctl.notes.save_purpose("000000", "https://hark.com/chat/a1", "Clipro", LONG, "r1")
ctl.notes.save_purpose("000001", "https://hark.com/chat/b1", "Chat", SHORT, "r2")
ctl.notes.set_pinned("000003", True)
page = pages.ProfilesPage(ctl)
page.setAttribute(Qt.WA_DontShowOnScreen, True)
page.resize(1250, 900); page.show()


def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.02)


page.set_tab("closed"); pump(0.6)
order = list(page.sel.order)
rows = [page.items[k] for k in order]
tagof = {r.p.tag: r for r in rows}
check("Closed table built (4 rows)", len(rows) == 4 and all(isinstance(r, pages.ClosedRow) for r in rows))
check("pinned profile still sorts first (pin data / sort unchanged)", rows[0].p.tag == "000003", [r.p.tag for r in rows])
# no avatar, no star
def avatars(w):
    return [x for x in w.findChildren(QLabel) if x.pixmap() is not None and not x.pixmap().isNull() and x.width() == 38]
check("no grey avatar in any row", not any(avatars(r) for r in rows))
check("no star / pin button in any row", not any(hasattr(r, "pin") for r in rows) and
      not any(b.text() in ("\u2606", "\U0001F4CC") for r in rows for b in r.findChildren(pages.QPushButton)))
# order of cells: checkbox -> row # -> name
r0 = rows[1]
xs = (r0.cb.mapTo(r0, QPoint(0, 0)).x(), r0.num.mapTo(r0, QPoint(0, 0)).x(), r0.name.mapTo(r0, QPoint(0, 0)).x())
check("row reads Checkbox -> Row # -> Profile name (nothing in between)", xs[0] < xs[1] < xs[2] and xs[2] - (xs[1] + r0.num.width()) <= 14, xs)
head = page.findChild(QWidget, "closedHead")
hp = head.findChild(QLabel, "closedHeadProfile")
hl = head.findChild(QLabel, "closedHeadProject")
gx = lambda w: w.mapToGlobal(QPoint(0, 0)).x()
check("header has no avatar / star spacers (only checkbox + # spacer before 'Profile')",
      hp is not None and not [x for x in head.findChildren(QLabel) if x.width() in (38, 30) and not x.text()], [x.width() for x in head.findChildren(QLabel)])
check("'Profile' header text aligned with the names (same x)", abs(gx(hp) - gx(r0.name)) <= 1, (gx(hp), gx(r0.name)))
check("'Last Project' header aligned with the Last Project cells", abs(gx(hl) - gx(r0.proj)) <= 1, (gx(hl), gx(r0.proj)))
gap = gx(r0.proj) - (gx(r0.name) + r0.name.width())
check("Last Project starts right after the name column (the freed avatar + star width went to it)", 0 <= gap <= 14, gap)
lr = tagof["000000"].proj
shown = lr.shown()
check("long Last Project: wrapped to exactly 2 lines, ends with '\u2026'", shown.count("\n") == 1 and shown.endswith("\u2026") and len(shown) < len(LONG), shown)
check("long note: full text in the tooltip", LONG in lr.toolTip())
check("long note: row height fits 2 lines (no 3rd line)", lr.height() <= lr.fontMetrics().lineSpacing() * 2 + 6, (lr.height(), lr.fontMetrics().lineSpacing()))
sr = tagof["000001"].proj
check("short Last Project: shown as is (no '\u2026')", sr.shown() == SHORT and "\u2026" not in sr.shown(), sr.shown())
# selection + master + drag + right-click + launch
def click(w, on_cb=True, mods=Qt.NoModifier):
    gp = w.cb.mapToGlobal(w.cb.rect().center()) if on_cb else w.name.mapToGlobal(w.name.rect().center())
    page.drag_press(gp, w, mods, on_cb); page.drag_release(gp)
click(rows[0]); click(rows[2])
check("checkbox multi-select still works", page.selected == {order[0], order[2]} and rows[0].cb.state == "all", page.selected)
check("master indeterminate on partial", page.master_closed.state == "partial")
page.master_click(); pump(0.1)
check("master selects all", page.selected == set(order))
page.master_click(); pump(0.1)
a, b = rows[1], rows[3]
page.drag_press(a.name.mapToGlobal(QPoint(5, 5)), a, Qt.NoModifier, False)
page.drag_move(b.name.mapToGlobal(QPoint(5, 5)))
page.drag_release(b.name.mapToGlobal(QPoint(5, 5)))
check("drag-select rows 2..4", page.selected == set(order[1:4]))
shown_menu = []
_sm = page.selection_menu
page.selection_menu = lambda pos: shown_menu.append(sorted(page.selected))
from PySide6.QtGui import QContextMenuEvent
ev = QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), rows[2].mapToGlobal(QPoint(5, 5)))
rows[2].contextMenuEvent(ev)
check("right-click on a selected row opens the selection menu for the group", shown_menu == [sorted(order[1:4])], shown_menu)
page.selection_menu = _sm
page.set_selection({order[2]}); pump(0.1)
launched = []
_l = ctl.launch
ctl.launch = lambda p: launched.append((p.tag, p.data_dir))
from PySide6.QtTest import QTest
QTest.mouseClick(rows[2].action, Qt.LeftButton); pump(0.1)
check("Play (Launch) on the selected row opens THAT profile only", launched == [(rows[2].p.tag, rows[2].p.data_dir)], launched)
ctl.launch = _l
page.grab().save(os.path.join(OUT, "closed_table.png"))
ctl.bridge.stop()
print(f"\n{sum(R)}/{len(R)} PASS", flush=True)
os._exit(0 if all(R) else 1)
