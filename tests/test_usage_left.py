"""Profiles > Closed 'Usage left' column (v1.0.15): the last good bridge usage reading saved per stable profile ID,
shown as a pill 'Daily 71% · Monthly 68%' (same colours as the Open card badge) + 'Checked 11:52 PM · 10 Dec'; '—'
without a reading. usage: python tests/test_usage_left.py [code_root]"""
import json, os, re, sys, tempfile, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp()
sys.stdout.reconfigure(encoding="utf-8")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from hark_manager.usage import UsageStore, reading_from, usage_colors, valid_reading
from hark_manager.project_notes import ProjectNotes, last_used_text
from hark_manager.ui import style
style.apply_theme("light")
from hark_manager.ui.widgets import UsageBadge
from hark_manager.ui import pages

R = []
def check(name, ok, info=""):
    R.append(ok); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)

d = tempfile.mkdtemp()
UP = os.path.join(d, "usage.json")
u = UsageStore(UP)
# bridge payload -> reading: Hark floor rounding (29.4 % used -> 29 used -> 71 left)
good = {"dailyUsed": 294, "dailyLimit": 1000, "poolUsed": 3200, "poolLimit": 10000, "plan": "free",
        "dailyResetsAt": "2026-12-11T10:00:00Z", "poolResetsAt": "2026-12-31T10:00:00Z"}
r = reading_from(good)
T1 = time.mktime((2026, 12, 10, 23, 52, 0, 0, 0, -1))
check("save: complete reading saved", u.put("tagA", r, at=T1) is True, u.get("tagA"))
g = u.get("tagA")
check("save: left values + checked_at stored", (g["daily_left"], g["monthly_left"], g["checked_at"], g["checked"]) == (71, 68, T1, T1), g)
u2 = UsageStore(UP)                                      # Manager restart: loaded from disk
check("load: survives a restart (same numbers + time)", u2.left("tagA") == (71, 68) and u2.get("tagA")["checked"] == T1, u2.get("tagA"))
check("atomic write: no .tmp left, valid JSON v1", not os.path.exists(UP + ".tmp") and json.load(open(UP))["v"] == 1, os.listdir(d))
# failed / partial readings never overwrite the good one
check("partial bridge payload -> no reading", reading_from({"dailyUsed": 5, "dailyLimit": 10}) is None)
check("put(None) ignored", u2.put("tagA", None) is False and u2.left("tagA") == (71, 68))
check("put(partial) ignored", u2.put("tagA", {"daily_used": 40}) is False and u2.left("tagA") == (71, 68))
check("put(bad value) ignored", u2.put("tagA", {"daily_used": "x", "monthly_used": 3}) is False and u2.left("tagA") == (71, 68))
u2.fail("tagA", "signed out", at=T1 + 60)
u3 = UsageStore(UP)
check("failed check keeps the last good reading + its check time", u3.left("tagA") == (71, 68) and u3.get("tagA")["checked"] == T1 and u3.get("tagA")["fail_why"] == "signed out", u3.get("tagA"))
check("valid_reading", valid_reading(r) and not valid_reading({}) and not valid_reading({"daily_used": True, "monthly_used": 1}))
# formatting
check("pill text 'Daily 71% · Monthly 68%'", u3.closed_text("tagA") == "Daily 71% \u00b7 Monthly 68%", u3.closed_text("tagA"))
check("checked text = 'Checked ' + Last Used format", u3.checked_text("tagA") == "Checked " + last_used_text(T1) == "Checked 11:52 PM \u00b7 10 Dec", u3.checked_text("tagA"))
check("no reading -> '—' and no checked line", u3.closed_text("nope") == "\u2014" and u3.checked_text("nope") == "")
u3.put("tagB", {"daily_used": 92, "monthly_used": 10}, at=T1)
u3.put("tagC", {"daily_used": 0, "monthly_used": 0}, at=T1)
check("100 % formatting", u3.closed_text("tagC") == "Daily 100% \u00b7 Monthly 100%", u3.closed_text("tagC"))
# colour reuse: the Closed pill uses the same rule as the Open card badge
check("colour rule: grey / amber (<=15 % left) / green", usage_colors(None, None) == ("#F0F2F4", "#2B3036") and usage_colors(8, 90) == ("#FFF1E0", "#8A4B00")
      and usage_colors(71, 68) == ("#F4FCE8", "#1F2A12"))

class P:
    def __init__(s, name, tag, d):
        s.name, s.tag, s.directory, s.email, s.browser_name = name, tag, d, "", "Cent Browser"
class Ctl:
    def __init__(s):
        s.notes, s.usage, s.launched = ProjectNotes(os.path.join(d, "project_notes.json")), u3, []
    def launch(s, p): s.launched.append(p.tag)
class Page:
    def __init__(s): s.ctl = Ctl()
    def rebuild(s): pass
page = Page()
rows = {}
for t, n in (("tagA", "cent 5"), ("tagB", "a.freemanjane14"), ("nope", "cent 2")):
    w = pages.ClosedRow(page, P(n, t, "dir_" + t)); rows[t] = w      # never shown: the PC is in use
app.processEvents()
for t in ("tagA", "tagB"):
    badge = UsageBadge(); badge.set_usage(u3, t)
    bg = re.search(r"background:(#[0-9A-Fa-f]{6})", badge.styleSheet()).group(1)
    pbg = re.search(r"background:(#[0-9A-Fa-f]{6})", rows[t].upill.styleSheet()).group(1)
    check(f"Closed pill colour == Open badge colour ({t})", bg == pbg, (bg, pbg))
check("row shows compact pill (v1.0.16: sun D / calendar M) + Checked line", rows["tagA"].upill.text() == "D 71% \u00b7 M 68%" and rows["tagA"].uchk.text() == "Checked 11:52 PM \u00b7 10 Dec",
      (rows["tagA"].upill.text(), rows["tagA"].uchk.text()))
check("row with no reading shows '—', no Checked line", rows["nope"].upill.text() == "\u2014" and rows["nope"].uchk.isHidden(), rows["nope"].upill.text())
# width: the widest possible pill fits its fixed column (nothing truncates)
rows["tagC"] = pages.ClosedRow(page, P("x", "tagC", "dir_c")); app.processEvents()
need = max(rows["tagC"].upill.sizeHint().width(), rows["tagC"].uchk.sizeHint().width())
check(f"compact pill 'D 100% · M 100%' + Checked line fit the {pages.USAGE_W}px column", need <= pages.USAGE_W, need)
# a tall row (long wrapped Last Project) keeps the pill its natural height, centred with its Checked line
tall = rows["tagA"]; tall.proj.setText("Building Creator Manager Pro, a Windows app for managing creators. " * 2)
tall.resize(1100, 200); tall.layout().activate(); tall.uwrap.layout().activate(); app.processEvents()
check("tall row: pill keeps its own height (not stretched)", tall.upill.height() <= tall.upill.sizeHint().height() + 2 and tall.uwrap.height() <= tall.uwrap.sizeHint().height() + 2,
      (tall.upill.height(), tall.upill.sizeHint().height(), tall.uwrap.height()))
# stable ID across a rename: same tag, new display name -> same reading
rows["tagA"].p.name = "cent 5 renamed"; rows["tagA"].refresh()
check("rename keeps the reading (keyed by profile ID)", rows["tagA"].upill.text() == "D 71% \u00b7 M 68%" and "cent 5 renamed" in rows["tagA"].upill.accessibleName(),
      rows["tagA"].upill.accessibleName())
# a fresh reading updates the row on refresh (no rebuild)
u3.put("tagA", {"daily_used": 40, "monthly_used": 35}, at=T1 + 3600); rows["tagA"].refresh()
check("fresh reading updates pill + check time", rows["tagA"].upill.text() == "D 60% \u00b7 M 65%" and rows["tagA"].uchk.text() == "Checked " + last_used_text(T1 + 3600),
      (rows["tagA"].upill.text(), rows["tagA"].uchk.text()))
rows["tagA"].launch()
check("Launch from the row launches that profile ID", page.ctl.launched == ["tagA"], page.ctl.launched)
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
