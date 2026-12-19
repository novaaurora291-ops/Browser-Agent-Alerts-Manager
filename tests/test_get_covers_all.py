"""v1.0.43 Get Covers... (Live Multi-View top bar): one click runs each open profile's own Get Cover.

Checks: the button sits right after Get Notes..., is green (primary) and no wider than its text needs; its checklist
lists every open profile ticked (a profile whose cover is already running is greyed out); OK runs the tile's own
get_cover -> CoverRequests.request ONCE per ticked pane (the per-pane call is mocked: nothing is sent); a profile
that fails, is not ready or raises is skipped and reported (non-modal summary) and never blocks the others; Cancel
runs nothing; the per-tile Get Cover button still uses the same call; Get Notes... is unchanged. A real Qt screenshot
of the top bar is saved (env HBM_SHOTS, default <root>/_gc_shots).
Isolated APPDATA / LOCALAPPDATA / QSettings, no browser, no bridge port, no Hark traffic.
usage: python tests/test_get_covers_all.py [code_root]"""
import os, sys, tempfile, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
os.environ["HBM_MUTE_SOUND"] = "1"
SHOTS = os.environ.get("HBM_SHOTS") or os.path.join(ROOT, "_gc_shots")
os.makedirs(SHOTS, exist_ok=True)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from PySide6.QtCore import Qt, QObject, Signal, QSettings
app = QApplication.instance() or QApplication([])
from hark_manager import get_note, cover as cover_mod, chrome
from hark_manager.project_notes import ProjectNotes
from hark_manager.usage import UsageStore
from hark_manager.ui import style
style.apply_theme("light")
from hark_manager.ui import multiview

R = []
def check(name, ok, info=""):
    R.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {str(info)[:500]}"), flush=True)

def pump(s):
    e = time.time() + s
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)

CHAT = "https://hark.com/chat/abc123"
d0 = tempfile.mkdtemp()

class Prof:
    def __init__(s, tag, name):
        s.tag, s.name, s.directory = tag, name, "hbm:" + tag
        s.data_dir = s.directory

class GCtl(QObject):
    verify_done = Signal(str, dict)
    dispatch_update = Signal(str, dict)
    changed = Signal()
    def __init__(s):
        super().__init__()
        s.state, s.windows, s.embedded, s.by_tag, s.profiles = {}, {}, set(), {}, []
        s.verifies, s.sent = [], []
        s.notes = ProjectNotes(os.path.join(d0, "notes.json"))
        s.usage = UsageStore(os.path.join(d0, "u.json"))
        s.no_dock = set()
    def profile(s, d): return next((p for p in s.profiles if p.directory == d), None)
    def bridge_seen(s, p, within=75):
        st = s.state.get(p.directory); return bool(st and time.time() - st["t"] < within)
    def verify_tab(s, tag, url):
        vid = f"v{len(s.verifies)}"; s.verifies.append((vid, tag, url)); return vid
    def send_prompt(s, *a, **k):
        rec = {"id": f"d{len(s.sent)}"}; s.sent.append(rec); return rec
    def chat_title(s, p, url, h=None): return "Chat"
    def vpn(s, p): return "unknown", "test"
    def is_planner(s, p): return False
    def bridge_key(s, p): return p.tag
    def refresh_windows(s): pass

def hark(p, ctl):
    ctl.state[p.directory] = {"t": time.time(), "tabs": [{"id": 7, "url": CHAT, "active": True}],
                              "hark": {7: {"url": CHAT, "hasList": True, "_t": time.time(), "userTexts": ["hi"],
                                           "lastReply": {"afterUserText": "hi"}}}}

gc = GCtl()
gc.getnote = get_note.NoteRequests(gc); gc.getnote.t.stop()
gc.cover = cover_mod.CoverRequests(gc, store=cover_mod.CoverStore(os.path.join(d0, "covers"))); gc.cover.t.stop()
TAGS = ("c1", "c2", "c3", "c4")
PS = {}
for t in TAGS:
    p = Prof(t, t.upper())
    PS[t] = p; gc.profiles.append(p); gc.by_tag[t] = p
    gc.windows[p.directory] = [(1, "Hark", "", False)]
    hark(p, gc)

chrome.windows_for = lambda p: []
class _Dock:
    def window_of(self, *a): return None
    def has(self, *a): return False
    def forget(self, *a): pass
    def __getattr__(self, k): return lambda *a, **kw: None
multiview.MultiView.poll = lambda self: None
_QS_INI = os.path.join(d0, "mv_qsettings.ini")
multiview.QSettings = lambda *a, **k: QSettings(_QS_INI, QSettings.IniFormat)
mv = multiview.MultiView(gc, dock=_Dock())
mv.setAttribute(Qt.WA_DontShowOnScreen, True)
mv.layout_box.setCurrentText("2 Columns (Portrait)")
mv.resize(1920, 1000)
mv.show()
mv.build([PS[t].directory for t in TAGS])
pump(0.6)
pane = {p.dir.split(":")[1]: p for p in mv.panes}
check("4 open profiles -> 4 panes with a cover strip", len(mv.panes) == 4 and all(not p.cover.isHidden() for p in mv.panes), len(mv.panes))

# ---------------- the button ----------------
bar = mv.b_notes.parentWidget()
lay = bar.layout()
b = getattr(mv, "b_covers", None)
check("Get Covers\u2026 button exists, English text, visible, enabled", b is not None and b.text() == "Get Covers\u2026" and b.isVisible() and b.isEnabled(),
      b and (b.text(), b.isVisible()))
check("it sits in the top bar RIGHT AFTER Get Notes\u2026 (Refresh after it)", b.parentWidget() is bar and lay.indexOf(b) == lay.indexOf(mv.b_notes) + 1
      and lay.indexOf(mv.b_ref) == lay.indexOf(b) + 1 and b.x() > mv.b_notes.x() and b.x() < mv.b_ref.x(),
      (lay.indexOf(mv.b_notes), lay.indexOf(b), lay.indexOf(mv.b_ref)))
check("it stands out like Tile All (green 'primary' style), Get Notes stays plain", b.objectName() == "primary" == mv.b_tile.objectName()
      and mv.b_notes.objectName() == "plain")
adv = b.fontMetrics().horizontalAdvance(b.text())
check("not wider than needed: width == its size hint == text + padding (<= text + 48 px), text never cut, height 40",
      b.width() == b.sizeHint().width() and adv < b.width() <= adv + 48 and b.height() >= 40,
      (b.width(), b.sizeHint().width(), b.height()))
check("whole top bar fits: Close stays inside the window", mv.b_close.geometry().right() <= bar.width(), (mv.b_close.geometry(), bar.width()))

# screenshot of the top bar (real Qt render)
pump(0.3)
shot_bar = os.path.join(SHOTS, "get_covers_topbar.png")
ok_bar = bar.grab().save(shot_bar, "PNG")
shot_win = os.path.join(SHOTS, "get_covers_window.png")
ok_win = mv.grab().save(shot_win, "PNG")
print("SIZES", {n: (w.width(), w.sizeHint().width(), w.minimumWidth()) for n, w in (("tile", mv.b_tile), ("notes", mv.b_notes), ("covers", b), ("ref", mv.b_ref))},
      b.fontMetrics().horizontalAdvance(b.text()), b.font().pointSizeF(), b.font().pixelSize(), flush=True)
check("screenshot of the top bar saved (win.grab)", ok_bar and os.path.getsize(shot_bar) > 2000 and ok_win, (shot_bar, ok_bar, ok_win))
print("SHOT " + shot_bar, flush=True)

# ---------------- the checklist ----------------
calls = []
results = {}
def fake_request(p):
    calls.append(p.tag)
    r = results.get(p.tag)
    if isinstance(r, Exception):
        raise r
    if r:
        return ({"tag": p.tag, "status": "failed", "reason": r}, r)
    return ({"tag": p.tag, "status": "queued"}, "")
real_request = gc.cover.request
gc.cover.request = fake_request

dlg = multiview.GetCoversDialog(mv)
check("checklist lists every open profile, all preselected", [c.property("dir") for c in dlg.boxes] == [PS[t].directory for t in TAGS]
      and all(c.isChecked() and c.isEnabled() for c in dlg.boxes), [(c.text(), c.isChecked()) for c in dlg.boxes])
check("checklist OK button says 'Get Covers'", any(x.text() == "Get Covers" for x in dlg.findChildren(type(mv.b_ref))))
dlg.grab().save(os.path.join(SHOTS, "get_covers_dialog.png"), "PNG")
dlg.deleteLater()

# a profile whose cover is already running: greyed out, not ticked, not selected
busy_rec = gc.cover._new(PS["c4"], CHAT, "Chat", "reading", "")
dlg = multiview.GetCoversDialog(mv)
c4 = dlg.boxes[3]
check("profile with a running Get Cover: greyed out + '(cover in progress)', left out", not c4.isEnabled() and "cover in progress" in c4.text()
      and dlg.selected() == [PS[t].directory for t in ("c1", "c2", "c3")], (c4.text(), dlg.selected()))
dlg.deleteLater()
gc.cover._set(busy_rec, "failed", "test reset")

# ---------------- clicking: once per pane, failures skipped + reported ----------------
orig_exec = multiview.GetCoversDialog.exec
seen = {}
def accept_exec(self):
    seen["sel"] = self.selected(); return QDialog.Accepted
multiview.GetCoversDialog.exec = accept_exec
results.update({"c2": "Bridge live nahi", "c3": RuntimeError("boom")})
calls.clear()
mv.b_covers.click(); pump(0.3)
res = mv.covers_result or {}
check("click: Get Cover called EXACTLY once per open pane, in grid order", calls == list(TAGS), calls)
check("c2 not ready (bridge) and c3 raising are skipped; c1 AND c4 (after the failures) still started",
      res.get("started") == ["C1", "C4"] and [n for n, _ in res.get("skipped", [])] == ["C2", "C3"], res)
check("skip reasons reported (Bridge live nahi / error: boom)", dict(res.get("skipped", [])) == {"C2": "Bridge live nahi", "C3": "error: boom"}, res)
box = mv.covers_box
check("non-modal summary lists the skipped profiles with reasons", box is not None and isinstance(box, QMessageBox) and not box.isModal()
      and "2 started, 2 skipped" in box.text() and "C2: Bridge live nahi" in box.informativeText() and "C3: error: boom" in box.informativeText(),
      box and (box.text(), box.informativeText()))
box.grab().save(os.path.join(SHOTS, "get_covers_report.png"), "PNG")
box.close(); pump(0.2)

results.clear(); results["c1"] = "duplicate"
calls.clear()
mv.b_covers.click(); pump(0.3)
check("second run: duplicate (already generating) skipped as 'already generating', others started, no box needed for 0 skips later",
      calls == list(TAGS) and mv.covers_result["skipped"] == [("C1", "already generating")] and mv.covers_result["started"] == ["C2", "C3", "C4"], mv.covers_result)
if mv.covers_box: mv.covers_box.close(); pump(0.1)

results.clear(); calls.clear()
mv.b_covers.click(); pump(0.3)
check("all ready: 4 started, nothing skipped, no report box", mv.covers_result == {"started": ["C1", "C2", "C3", "C4"], "skipped": []} and mv.covers_box is None,
      (mv.covers_result, mv.covers_box))

# a profile whose pane disappeared between the checklist and OK
def accept_gone(self):
    return QDialog.Accepted
multiview.GetCoversDialog.exec = accept_gone
orig_sel = multiview.GetCoversDialog.selected
multiview.GetCoversDialog.selected = lambda self: [PS["c1"].directory, "hbm:gone", PS["c2"].directory]
calls.clear()
mv.b_covers.click(); pump(0.2)
check("a profile no longer open is skipped ('not open'), the rest run", calls == ["c1", "c2"] and mv.covers_result["skipped"] == [("hbm:gone", "not open")], (calls, mv.covers_result))
if mv.covers_box: mv.covers_box.close(); pump(0.1)
multiview.GetCoversDialog.selected = orig_sel

multiview.GetCoversDialog.exec = lambda self: QDialog.Rejected
calls.clear()
mv.b_covers.click(); pump(0.2)
check("Cancel: nothing requested", calls == [])
multiview.GetCoversDialog.exec = orig_exec

# ---------------- same path as the per-tile Get Cover ----------------
calls.clear()
pane["c3"].cover.b_get.click(); pump(0.2)
check("per-tile Get Cover button goes through the same CoverRequests.request (once, that profile)", calls == ["c3"], calls)

# ---------------- real CoverRequests.request: a not-ready profile is failed + reported, never blocks ----------------
gc.cover.request = real_request
gc.state.pop(PS["c2"].directory)               # c2: no bridge report
multiview.GetCoversDialog.exec = lambda self: QDialog.Accepted
mv.b_covers.click(); pump(0.3)
r = mv.covers_result
check("real request: c2 (no bridge) skipped 'Bridge live nahi'; c1, c3, c4 queued for verify",
      r["skipped"] == [("C2", "Bridge live nahi")] and r["started"] == ["C1", "C3", "C4"]
      and sorted(gc.cover.active_for(t)["status"] for t in ("c1", "c3", "c4")) == ["verifying"] * 3 and gc.cover.active_for("c2") is None, r)
check("progress per tile: c1 strip busy ('Get Cover: chat check\u2026'), c2 strip shows its failure + Retry",
      pane["c1"].cover.b_get.text() == "Generating\u2026" and pane["c2"].cover.b_get.text() == "Retry", (pane["c1"].cover.b_get.text(), pane["c2"].cover.b_get.text()))
check("nothing sent to Hark (only verify requests queued, no send_prompt)", gc.sent == [], gc.sent)
pump(0.3)
bar.grab().save(os.path.join(SHOTS, "get_covers_topbar_running.png"), "PNG")
mv.grab().save(os.path.join(SHOTS, "get_covers_window_running.png"), "PNG")
if mv.covers_box: mv.covers_box.close(); pump(0.1)
multiview.GetCoversDialog.exec = orig_exec

# ---------------- Get Notes unchanged ----------------
seen.clear()
orig_n = multiview.GetNotesDialog.exec
def notes_exec(self):
    seen["notes"] = [c.isChecked() for c in self.boxes]; return QDialog.Rejected
multiview.GetNotesDialog.exec = notes_exec
mv.b_notes.click(); pump(0.2)
multiview.GetNotesDialog.exec = orig_n
check("Get Notes\u2026 still opens its own checklist (unchanged, nothing preselected)", seen.get("notes") == [False] * 4, seen)

# ---------------- no cover feature -> no button ----------------
gc2 = GCtl(); gc2.getnote = get_note.NoteRequests(gc2); gc2.getnote.t.stop()
mv2 = multiview.MultiView(gc2, dock=_Dock())
check("controller without Project Cover: Get Covers\u2026 hidden, get_covers() does nothing", mv2.b_covers.isHidden() and mv2.get_covers() is None)
mv2.deleteLater()

mv.close(); pump(0.2)
print(f"\n{sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
