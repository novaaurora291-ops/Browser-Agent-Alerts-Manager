"""Live Multi-View tile header note (v1.0.19): the 'Project · Goal' note after the profile name is elided with '…'
to the header width (re-elided on resize, the header never grows or shifts) and hovering the note TEXT opens a
wrapped, HTML-escaped tooltip with THAT profile's FULL saved note (read from the note store, not the elided label),
hidden as soon as the mouse leaves; no tooltip for an empty note.
Fully isolated: temp APPDATA / LOCALAPPDATA, temp project_notes.json / usage.json, Multi-View QSettings forced into a
temp .ini (HBM_QSETTINGS_INI) and the HKCU\\Software\\Hark\\HarkBrowserManager registry key is snapshotted before /
after (read only) to prove nothing was written there.
usage: python tests/test_header_note_tooltip.py [code_root]"""
import json, os, sys, tempfile, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="hbm_hnt_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(TMP, "multiview_qsettings.ini")
os.environ["HBM_MUTE_SOUND"] = "1"
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def reg_snapshot():
    try:
        import winreg
    except ImportError:
        return None
    out = {}

    def walk(path):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            out[path] = "<missing>"
            return
        i = 0
        while True:
            try:
                n, v, _t = winreg.EnumValue(k, i)
                out[path + "|" + n] = repr(v)
                i += 1
            except OSError:
                break
        subs, i = [], 0
        while True:
            try:
                subs.append(winreg.EnumKey(k, i))
                i += 1
            except OSError:
                break
        winreg.CloseKey(k)
        for s in subs:
            walk(path + "\\" + s)
    walk(r"Software\Hark\HarkBrowserManager")
    return out


REG0 = reg_snapshot()

from PySide6.QtCore import Qt, QPoint, QEvent, QPointF, QSettings
from PySide6.QtGui import QHelpEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QToolTip
app = QApplication.instance() or QApplication([])
from hark_manager.project_notes import ProjectNotes
from hark_manager.usage import UsageStore
from hark_manager.ui import multiview
from hark_manager.ui.multiview import ElideLabel, NoteTip, NOTE_TIP_MAX_W, note_tip_html

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


def pump(s=0.15):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.01)


P1 = "https://hark.com/project/0f6a3c3e-1111-2222-3333-444455556666"
P2 = "https://hark.com/project/0f6a3c3e-1111-2222-3333-777788889999"
NOTE_A = ("Creator Manager · Build Creator Manager desktop app that schedules uploads, writes titles, tracks "
          "analytics and replies to comments across six YouTube channels automatically every single day.")
NOTE_B = ("Silk Road · Write a long historical essay on Silk Road trade routes, caravans, cities, goods and the "
          "cultural exchange between China, Persia and Rome, with sources.")
NOTE_HTML = "Hack <b>bold</b> & <script>alert(1)</script> \"quoted\" · Goal"
SHORT = "Clipro · Captions"
notes = ProjectNotes(os.path.join(TMP, "project_notes.json"))
notes.save_purpose("t1", P1, "Creator Manager", NOTE_A, "r1")
notes.save_purpose("t2", P2, "Silk Road", NOTE_B, "r2")
notes.set_current("t3", P1, "Imperios")            # chat seen, never a Get Note -> empty note
usage = UsageStore(os.path.join(TMP, "usage.json"))


class P:
    def __init__(s, name, tag): s.name, s.tag = name, tag


class GN:
    def __init__(s): s.busy, s.st = set(), {}
    def active_for(s, t): return t in s.busy
    def status_text(s, t): return s.st.get(t, "")
    def request(s, p): pass


class Ctl:
    def __init__(s):
        s.notes, s.getnote, s.usage = notes, GN(), usage
        s.ps = {"d1": P("ref 1", "t1"), "d2": P("ref 2", "t2"), "d3": P("ref 3", "t3"), "d4": P("ref 4", "t4")}
    def profile(s, d): return s.ps.get(d)
    def vpn(s, p): return ("on", "US")


class MV:
    def __init__(s): s.ctl, s.expanded, s.drops, s.dock = Ctl(), None, [], None
    def drag_drop(s, pane, g): s.drops.append(pane)
    def toggle_expand(s, pane): pass


mv = MV()
panes = {d: multiview.Pane(mv, d) for d in ("d1", "d2", "d3", "d4")}
for i, p in enumerate(panes.values()):
    p.resize(900, 300)
    p.move(40 + 30 * i, 40 + 30 * i)
    p.show()
pump(0.3)
a, b, c, d4 = panes["d1"], panes["d2"], panes["d3"], panes["d4"]
tip = None

# ---------- settings isolation ----------
qs = multiview.mv_settings()
check("Multi-View settings go to the isolated .ini (HBM_QSETTINGS_INI), not the registry",
      qs.format() == QSettings.IniFormat and os.path.normcase(qs.fileName()) == os.path.normcase(os.environ["HBM_QSETTINGS_INI"]),
      (qs.format(), qs.fileName()))

# ---------- label basics ----------
check("note label is plain text, single line (no rich-text / wrap in the header)",
      a.proj.textFormat() == Qt.PlainText and not a.proj.wordWrap(), (a.proj.textFormat(), a.proj.wordWrap()))
check("no Qt QToolTip set on the note label (custom top-level tip instead)", a.proj.toolTip() == "", a.proj.toolTip())

# ---------- 1. elide at several widths ----------
el = []
for w in (420, 560, 720, 900, 1100):
    a.resize(w, 300); pump(0.12)
    shown, avail = a.proj.shown_text(), a.proj.avail_width()
    adv = a.proj.fontMetrics().horizontalAdvance(shown)
    el.append((w, shown[-12:], adv, avail, a.proj.width()))
    check(f"elide @ tile {w}px: ends with '\u2026' and fits ({adv} <= {avail})",
          shown.endswith("\u2026") and adv <= avail and len(shown) < len(a.proj.text()), (shown, adv, avail))
a.resize(300, 300); pump(0.12)
_s, _av = a.proj.shown_text(), a.proj.avail_width()
check("very narrow tile (300px, no room left): note never overflows (shown text fits or is empty)",
      a.proj.fontMetrics().horizontalAdvance(_s) <= max(_av, 0), (_s, _av))
check("the long note adds nothing to the tile's minimum width (same as the empty-note tile)",
      a.head.minimumSizeHint().width() == c.head.minimumSizeHint().width(), (a.head.minimumSizeHint(), c.head.minimumSizeHint()))
a.resize(900, 300); pump(0.12)
check("elided text is a prefix of the full note text", a.proj.text().startswith(a.proj.shown_text()[:-1]),
      (a.proj.shown_text(), a.proj.text()))
widths = [x[2] for x in el]
check("re-elided on resize (wider tile shows more text)", widths == sorted(widths) and widths[0] < widths[-1], el)
a.resize(1900, 300); pump(0.12)
check("wide tile: short-enough note shown in full (no '\u2026')",
      not a.proj.shown_text().endswith("\u2026") and a.proj.shown_text() == a.proj.text() or
      a.proj.fontMetrics().horizontalAdvance(a.proj.text()) > a.proj.avail_width(), a.proj.shown_text())
a.resize(900, 300); pump(0.12)

# ---------- header does not grow or shift ----------
def geo(p):
    return {k: getattr(p, k).geometry().getRect() for k in ("b_note", "usage", "vpn", "b_exp", "name")} | {"head": p.head.height()}


notes.save_purpose("t4", P1, "Clipro", SHORT, "r4"); d4.resize(900, 300); d4.refresh(); pump(0.15)
g_short = geo(d4)
notes.save_purpose("t4", P1, "Clipro", NOTE_A + " " + NOTE_B, "r5"); d4.refresh(); pump(0.15)
g_long = geo(d4)
check("long note: D/M usage pill, VPN badge, buttons, name and header height do not move",
      g_short == g_long, (g_short, g_long))
check("header size hint does not grow with the note", d4.head.sizeHint().width() < 900, d4.head.sizeHint())
d4.resize(500, 300); pump(0.12)
check("narrow tile: right-side controls still inside the header, note elided",
      d4.b_exp.geometry().right() <= d4.head.width() and d4.proj.shown_text().endswith("\u2026"),
      (d4.b_exp.geometry(), d4.head.width(), d4.proj.shown_text()))
d4.resize(900, 300); pump(0.1)

# ---------- 2. tooltip: full note of the right profile ----------
def hover(p, x=None):
    """Qt's own hover-delay event (QEvent.ToolTip) on the note text."""
    pt = QPoint(x if x is not None else 20, p.proj.height() // 2)
    QApplication.sendEvent(p.proj, QHelpEvent(QEvent.ToolTip, pt, p.proj.mapToGlobal(pt)))
    pump(0.15)


hover(a)
tip = NoteTip._inst
check("hover on note text opens the tip", tip is not None and tip.isVisible() and tip.owner is a.proj,
      (tip and tip.isVisible(), tip and tip.owner))
check("tip shows ref 1's FULL saved note (not the elided label)", tip.note == NOTE_A and tip.text() == note_tip_html(NOTE_A)
      and "\u2026" not in tip.note, (tip.note, a.proj.shown_text()))
hover(b)
check("hover on the other tile shows ITS full note (ref 2)", tip.isVisible() and tip.owner is b.proj and tip.note == NOTE_B,
      (tip.owner, tip.note))
check("only one tip window exists (shared, moved to the hovered tile)", NoteTip._inst is tip, NoteTip._inst)
check("tip is a frameless top-level Qt.ToolTip window (cannot sit under a docked native child)",
      tip.parent() is None and tip.isWindow() and bool(tip.windowFlags() & Qt.ToolTip)
      and bool(tip.windowFlags() & Qt.FramelessWindowHint), (tip.parent(), int(tip.windowFlags())))
check("tip never takes the mouse or focus (click-through, shown without activating)",
      tip.testAttribute(Qt.WA_TransparentForMouseEvents) and tip.testAttribute(Qt.WA_ShowWithoutActivating)
      and QApplication.activeWindow() is not tip, None)
check("Qt's own QToolTip stays closed", not QToolTip.isVisible(), QToolTip.text())

# ---------- wrap ----------
line_h = tip.fontMetrics().lineSpacing()
check(f"tip max width {NOTE_TIP_MAX_W}px and width within it", tip.maximumWidth() == NOTE_TIP_MAX_W == 420 and tip.width() <= 420,
      (tip.maximumWidth(), tip.width()))
check("long note wraps onto several lines (height >= 3 lines)", tip.wordWrap() and tip.height() >= 3 * line_h,
      (tip.height(), line_h))
check("tip sized to show all wrapped text (height >= heightForWidth)", tip.height() >= tip.heightForWidth(tip.width()) - 1,
      (tip.height(), tip.heightForWidth(tip.width())))
URL = "Docs · " + "https://hark.com/project/" + "x" * 90
notes.save_purpose("t4", P1, "Docs", URL, "r6"); d4.refresh(); hover(d4)
check("an unbroken 100+ char URL still wraps inside 420px", tip.width() <= 420 and tip.height() >= 2 * line_h
      and tip.note == URL, (tip.width(), tip.height()))

# ---------- hide on leave ----------
hover(a)
check("tip open before leave", tip.isVisible() and tip.owner is a.proj, tip.owner)
QApplication.sendEvent(a.proj, QEvent(QEvent.Leave)); pump(0.1)
check("mouse leaves the note label -> tip hidden at once", not tip.isVisible(), tip.isVisible())
hover(a)
far = QPointF(a.proj.width() - 3, a.proj.height() / 2)
if a.proj.text_rect().contains(far.toPoint()):
    a.resize(1900, 300); pump(0.12); hover(a); far = QPointF(a.proj.width() - 3, a.proj.height() / 2)
QApplication.sendEvent(a.proj, QMouseEvent(QEvent.MouseMove, far, a.proj.mapToGlobal(far), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
pump(0.1)
check("mouse moves off the text onto the empty header space -> tip hidden", not tip.isVisible(), (tip.isVisible(), far))
hover(a, x=a.proj.width() - 3)
check("hover on empty header space after the text opens no tip",
      not a.proj.text_rect().contains(QPoint(a.proj.width() - 3, 5)) and not tip.isVisible(),
      (tip.isVisible(), a.proj.text_rect(), a.proj.width()))
a.resize(900, 300); pump(0.1)
hover(a)
QApplication.sendEvent(a.proj, QMouseEvent(QEvent.MouseButtonPress, QPointF(20, 8), a.proj.mapToGlobal(QPointF(20, 8)),
                                           Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(a.proj, QMouseEvent(QEvent.MouseButtonRelease, QPointF(20, 8), a.proj.mapToGlobal(QPointF(20, 8)),
                                           Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
pump(0.1)
check("a click hides the tip and still reaches the header (drag/swap)", not tip.isVisible() and mv.drops[-1:] == [a],
      (tip.isVisible(), mv.drops))
hover(b); b.hide(); pump(0.1)
check("tile hidden while hovered -> tip hidden", not tip.isVisible(), tip.isVisible())
b.show(); pump(0.1)

# ---------- escaped HTML ----------
notes.save_purpose("t4", P1, "Hack", NOTE_HTML, "r7"); d4.refresh(); hover(d4)
check("HTML in the note is escaped in the tip", "&lt;b&gt;" in tip.text() and "&lt;script&gt;" in tip.text()
      and "<b>" not in tip.text() and "<script>" not in tip.text() and "&amp;" in tip.text(), tip.text())
check("HTML in the note shows literally in the header label (plain text)", "<b>bold</b>" in d4.proj.text()
      and d4.proj.textFormat() == Qt.PlainText, d4.proj.text())
QApplication.sendEvent(d4.proj, QEvent(QEvent.Leave)); pump(0.05)

# ---------- empty note ----------
hover(c)
check("empty note (ref 3): header empty and NO tooltip", c.proj.text() == "" and not (tip.isVisible() and tip.owner is c.proj),
      (c.proj.text(), tip.isVisible(), tip.owner))
check("empty note: show_tip() refuses", c.proj.show_tip(c.proj.mapToGlobal(QPoint(5, 5))) is False and not tip.isVisible(), None)
mv.ctl.getnote.st["t3"] = "Bridge live nahi"; c.refresh(); hover(c)
check("a status text never makes a tooltip for an empty note", not tip.isVisible(), tip.note)

# ---------- note updated while hovering ----------
hover(a)
NEW_A = "Creator Manager · UPDATED goal after Get Note saved a fresh reply for this profile, a long one again."
time.sleep(0.02)
notes.save_purpose("t1", P1, "Creator Manager", NEW_A, "r8"); a.refresh(); pump(0.1)
check("note saved while the tip is open -> open tip follows the new note", (not tip.isVisible()) or tip.note == NEW_A, tip.note)
QApplication.sendEvent(a.proj, QEvent(QEvent.Leave)); pump(0.05)
hover(a)
check("next hover shows the NEW full note", tip.isVisible() and tip.note == NEW_A, tip.note)
check("tooltip reads the stored note, not the label (label shows '|  ' prefix + '\u2026')",
      tip.note == notes.latest_reply("t1") and tip.note != a.proj.shown_text(), (tip.note, a.proj.shown_text()))
QApplication.sendEvent(a.proj, QEvent(QEvent.Leave)); pump(0.05)

# ---------- note cleared while open ----------
hover(b)
notes2_tag = "t2"
mv.ctl.ps["d2"] = P("ref 2", "t9")     # this tile now shows a profile with no note
b.refresh(); pump(0.1)
check("note gone while open -> tip hidden", not tip.isVisible() and b.proj.text() == "", (tip.isVisible(), b.proj.text()))
mv.ctl.ps["d2"] = P("ref 2", "t2"); b.refresh()

# ---------- registry untouched ----------
for p in panes.values():
    p.close()
pump(0.1)
REG1 = reg_snapshot()
if REG0 is None:
    print("NOT RUN registry snapshot (not Windows)")
else:
    diff = {k: (REG0.get(k), REG1.get(k)) for k in set(REG0) | set(REG1) if REG0.get(k) != REG1.get(k)}
    check("live registry Multi-View settings unchanged by this test (read-only snapshot before/after)", not diff,
          list(diff.items())[:5])
check("isolated APPDATA used (temp dir)", os.environ["APPDATA"].startswith(TMP), os.environ["APPDATA"])
print(f"{sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
