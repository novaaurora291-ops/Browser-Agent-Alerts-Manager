"""Live Multi-View header: after the profile name only the newest saved Get Note reply (no project title, no extra
prefix), the profile's own reply, empty when none, full reply in the hover tooltip; clicks still reach the header."""
import os, sys, tempfile, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_T = tempfile.mkdtemp(prefix="hbm_hn_")          # isolated: never the live %APPDATA% / registry Multi-View settings
os.environ["APPDATA"] = os.path.join(_T, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(_T, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(_T, "multiview_qsettings.ini")
from PySide6.QtCore import Qt, QPoint, QEvent
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QToolTip
from PySide6.QtTest import QTest
app = QApplication.instance() or QApplication([])
from hark_manager.project_notes import ProjectNotes
from hark_manager.usage import UsageStore
from hark_manager.ui import multiview

R = []
def check(name, ok, info=""):
    R.append(ok); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"))

P1 = "https://hark.com/project/0f6a3c3e-1111-2222-3333-444455556666"
P2 = "https://hark.com/project/0f6a3c3e-1111-2222-3333-777788889999"
OLD = "Grow a new Spanish history YouTube channel organically to monetization."
NEW = "Build a Spanish history YouTube channel to YPP monetization, organically."
B_REPLY = "Downloads videos in batches and generates AI captions automatically."
path = os.path.join(tempfile.mkdtemp(), "project_notes.json")
n = ProjectNotes(path)
n.save_purpose("t1", P1, "YouTube \u091a\u0948\u0928\u0932 7 \u0926\u093f\u0928 \u091a\u0948\u0932\u0947\u0902\u091c", OLD, "r1")
time.sleep(0.02)
n.save_purpose("t1", P1, "YouTube \u091a\u0948\u0928\u0932 7 \u0926\u093f\u0928 \u091a\u0948\u0932\u0947\u0902\u091c", NEW, "r2")
n.set_current("t1", P2, "Some other project")          # now on another chat with no note
n.save_purpose("t2", P2, "Clipro", B_REPLY, "r3")
n.set_current("t3", P1, "Imperios Cotidianos")          # chat seen, never a Get Note
n = ProjectNotes(path)                                  # reloaded from disk (Manager restart)

class P:
    def __init__(s, name, tag): s.name, s.tag = name, tag
class GN:
    def __init__(s): s.busy, s.st = set(), {}
    def active_for(s, t): return t in s.busy
    def status_text(s, t): return s.st.get(t, "")
    def request(s, p): pass
class Ctl:
    def __init__(s):
        s.notes, s.getnote, s.usage = n, GN(), UsageStore(os.path.join(_T, "usage.json"))
        s.ps = {"d1": P("ref 1", "t1"), "d2": P("ref 2", "t2"), "d3": P("ref 3", "t3")}
    def profile(s, d): return s.ps.get(d)
    def vpn(s, p): return ("on", "US")
class MV:
    def __init__(s): s.ctl, s.expanded, s.drops = Ctl(), None, []
    def drag_drop(s, pane, g): s.drops.append(pane)
mv = MV()
panes = {d: multiview.Pane(mv, d) for d in ("d1", "d2", "d3")}
for p in panes.values():
    p.resize(1100, 400); p.show()
app.processEvents()
a, b, c = panes["d1"], panes["d2"], panes["d3"]

check("ref 1 header = name + newest saved reply only", a.name.text() == "ref 1" and a.proj.text() == "|  " + NEW, a.proj.text())
check("no project title / '\u00b7' prefix in header", "\u091a\u0948\u0928\u0932" not in a.proj.text() and "\u00b7" not in a.proj.text() and "Some other" not in a.proj.text(), a.proj.text())
check("reply shown exactly as saved", n.latest_reply("t1") == NEW, n.latest_reply("t1"))
check("each profile shows its own reply", b.proj.text() == "|  " + B_REPLY, b.proj.text())
check("no saved note -> context empty", c.proj.text() == "" and c.proj.full_note() == "", (c.proj.text(), c.proj.full_note()))
a.resize(700, 400); app.processEvents()      # room left for the note beside usage pill + VPN badge
shown = super(multiview.ElideLabel, a.proj).text()
check("narrow tile: header elided", shown.endswith("\u2026") and len(shown) < len(a.proj.text()), shown)
check("tooltip = full reply", a.proj.full_note() == NEW, a.proj.full_note())
QApplication.sendEvent(a.proj, QHelpEvent(QEvent.ToolTip, QPoint(10, 5), a.proj.mapToGlobal(QPoint(10, 5))))
app.processEvents()
_tip = multiview.NoteTip._inst                         # v1.0.19: own wrapped top-level tip instead of QToolTip
check("hover raises the full-reply tooltip", _tip is not None and _tip.isVisible() and _tip.note == NEW, _tip and _tip.note)
QApplication.sendEvent(a.proj, QEvent(QEvent.Leave)); app.processEvents()
hits = []
orig = multiview.PaneHeader.mousePressEvent
def spy(self, e): hits.append(self); orig(self, e)
multiview.PaneHeader.mousePressEvent = spy
QTest.mousePress(a.proj, Qt.LeftButton, Qt.NoModifier, QPoint(10, 5)); QTest.mouseRelease(a.proj, Qt.LeftButton, Qt.NoModifier, QPoint(10, 5))
multiview.PaneHeader.mousePressEvent = orig
check("click on the note still reaches the header (drag/swap)", bool(hits) and hits[0] is a.head and mv.drops == [a], (hits, mv.drops))
mv.ctl.getnote.st["t3"] = "Bridge live nahi"; c.refresh()
check("status text never fills an empty context", c.proj.text() == "", c.proj.text())
mv.ctl.getnote.busy.add("t1"); a.refresh()
check("while Get Note runs the header keeps the saved reply, the note icon spins (disabled)",
      a.proj.text() == "|  " + NEW and a.b_note.spinning() and not a.b_note.isEnabled(), (a.proj.text(), a.b_note.spinning()))
pil = r"D:\hbm_pilot\appdata\Roaming\HarkBrowserManager\project_notes.json"
if os.path.exists(pil):
    pn = ProjectNotes(pil)
    check("pilot gnpb01 = its real saved Hark reply", pn.latest_reply("gnpb01") == "Build Hark Browser Manager on your PC, synced through GitHub.", pn.latest_reply("gnpb01"))
print(f"{sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
