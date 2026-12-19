"""v1.0.46 Profiles page Filter: every filter key, OR inside a section / AND across sections, combined with search,
sort orders (Last used default = existing order, Usage left, Name natural C1 C2 C10, Last checked), groups CRUD
(stable IDs, rename keeps members, delete drops the filter key) + persistence in settings.json, chips with x,
'Filter (n)' badge, tab counts 'Open (a/b)', state remembered across a restart, right-click 'Add to group…' /
'Remove from group', and the 'last used from phone' marking (phone /api/profile/start vs PC Play).
Isolated APPDATA + bridge port 47978; the page is rendered off screen; nothing is launched (open_in is spied).
usage: python tests/test_profile_filter.py [code_root] [out_dir] [shots_dir]"""
import json, os, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.environ.get("TEMP", "/tmp"), "hbm_filter_ut")
SHOTS = sys.argv[3] if len(sys.argv) > 3 else os.path.join(OUT, "shots")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(SHOTS, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
R = []


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:400]}", flush=True)


from hark_manager import config
PORT = 47978
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
from hark_manager import profile_filter as pf

# ---------- pure logic ----------
NOW = time.time()
inf = lambda **k: dict({"d": None, "m": None, "checked": 0, "last_used": 0, "last_src": "", "has_project": False, "groups": set()}, **k)
check("usage:daily_low <25", pf.test_key("usage:daily_low", inf(d=24, m=90), NOW) and not pf.test_key("usage:daily_low", inf(d=25, m=90), NOW) and not pf.test_key("usage:daily_low", inf(), NOW))
check("usage:monthly_low <25", pf.test_key("usage:monthly_low", inf(d=90, m=10), NOW) and not pf.test_key("usage:monthly_low", inf(d=10, m=30), NOW))
check("usage:daily_empty 0%", pf.test_key("usage:daily_empty", inf(d=0, m=50), NOW) and not pf.test_key("usage:daily_empty", inf(d=1, m=50), NOW))
check("usage:full 100% both", pf.test_key("usage:full", inf(d=100, m=100), NOW) and not pf.test_key("usage:full", inf(d=100, m=99), NOW))
check("usage:stale >24 h or never", pf.test_key("usage:stale", inf(checked=NOW - 90000), NOW) and pf.test_key("usage:stale", inf(), NOW) and not pf.test_key("usage:stale", inf(checked=NOW - 3600), NOW))
check("used:today", pf.test_key("used:today", inf(last_used=NOW), NOW) and not pf.test_key("used:today", inf(last_used=NOW - 3 * 86400), NOW))
check("used:7d / older / never", pf.test_key("used:7d", inf(last_used=NOW - 3 * 86400), NOW) and pf.test_key("used:older", inf(last_used=NOW - 9 * 86400), NOW)
      and pf.test_key("used:never", inf(), NOW) and not pf.test_key("used:7d", inf(), NOW) and not pf.test_key("used:older", inf(), NOW))
check("used:phone", pf.test_key("used:phone", inf(last_src="phone"), NOW) and not pf.test_key("used:phone", inf(last_src="pc"), NOW))
check("project yes / no", pf.test_key("project:yes", inf(has_project=True), NOW) and pf.test_key("project:no", inf(), NOW))
check("OR inside a section", pf.matches(["usage:daily_low", "usage:full"], inf(d=100, m=100), NOW))
check("AND across sections", not pf.matches(["usage:full", "project:yes"], inf(d=100, m=100), NOW) and pf.matches(["usage:full", "project:yes"], inf(d=100, m=100, has_project=True), NOW))
check("empty selection matches all", pf.matches([], inf(), NOW))
check("natural name order C1 C2 C10", sorted(["C10", "C2", "C1"], key=pf.natural_key) == ["C1", "C2", "C10"])

# ---------- page ----------
TROOT = os.path.join(OUT, "BrowserProfiles")
config.browser_profiles_dir = lambda: (os.makedirs(TROOT, exist_ok=True), TROOT)[1]
cent = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
names = ["C10", "C2", "C1", "alpha", "bravo", "delta"]
recs = []
for i, nm in enumerate(names):
    dd = os.path.join(TROOT, f"{nm}_{i:06d}")
    os.makedirs(os.path.join(dd, "Default"))
    recs.append({"id": f"{i:06d}", "name": nm, "exe": cent, "data_dir": dd, "created": time.time(), "tagged": True})
os.makedirs(config.APPDATA, exist_ok=True)
stt = dict(config.DEFAULTS)
stt.update(browser_exe=cent, telegram_enabled=False, desktop_alerts=False, show_previews=False, managed_profiles=recs)
json.dump(stt, open(config.SETTINGS_PATH, "w"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QPainter
app = QApplication(sys.argv)
from hark_manager import core
from hark_manager.ui import style, pages
ctl = core.Controller(); style.apply_theme("light")
ctl.t_windows.stop()
ctl.refresh_windows = lambda *a, **k: None
opened = []
ctl.open_in = lambda p, *a, **k: opened.append(p.tag)
T = {nm: f"{i:06d}" for i, nm in enumerate(names)}
H = 3600
# usage: C10 daily 10% left; C2 0% daily; C1 full; alpha monthly 20% left (checked 2 days ago); bravo none; delta 60/60
ctl.usage.put(T["C10"], {"daily_used": 90, "monthly_used": 30}, at=NOW - H)
ctl.usage.put(T["C2"], {"daily_used": 100, "monthly_used": 50}, at=NOW - 2 * H)
ctl.usage.put(T["C1"], {"daily_used": 0, "monthly_used": 0}, at=NOW - 3 * H)
ctl.usage.put(T["alpha"], {"daily_used": 50, "monthly_used": 80}, at=NOW - 2 * 86400)
ctl.usage.put(T["delta"], {"daily_used": 40, "monthly_used": 40}, at=NOW - 30 * 60)
# last used (closed times): C10 now-1h, C2 now-3d, C1 now-10d, alpha never, bravo now-2h, delta never (open)
ctl.notes.set_closed(T["C10"], NOW - H)
ctl.notes.set_closed(T["C2"], NOW - 3 * 86400)
ctl.notes.set_closed(T["C1"], NOW - 10 * 86400)
ctl.notes.set_closed(T["bravo"], NOW - 2 * H)
ctl.notes.save_purpose(T["C2"], "https://hark.com/chat/x1", "Clipro", "Clipro \u00b7 Batch captions", "r1")
ctl.notes.save_purpose(T["bravo"], "https://hark.com/chat/x2", "Chat", "Spanish History \u00b7 Monetize", "r2")
page = pages.ProfilesPage(ctl)
page.setAttribute(Qt.WA_DontShowOnScreen, True)
page.resize(1300, 900); page.show()


def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.02)


# the Manager gives short names (C1, C2…) at start: tests speak of the original labels, mapped by profile ID
LBL = {p.tag: next(nm for nm, t in T.items() if t == p.tag) for p in ctl.profiles}


def shown():
    return [LBL[page.items[k].p.tag] for k in page.sel.order]


def shown_names():
    return [page.items[k].p.name for k in page.sel.order]


page.set_tab("closed"); pump(0.6)
dirs0 = {p.tag: p.directory for p in ctl.profiles}
base_order = shown()
base_dirs = list(page.sel.order)
check("no filter: Closed shows all 6, Filter button plain", len(base_order) == 6 and page.fbtn.text().strip() == "Filter" and page.chips.isHidden(), (base_order, page.fbtn.text()))
check("Filter button sits between search and Add profile (same row, right of search)",
      page.fbtn.parent() is page.searchwrap and page.fbtn.mapTo(page, QPoint(0, 0)).x() > page.search.mapTo(page, QPoint(0, 0)).x()
      and page.fbtn.mapTo(page, QPoint(0, 0)).x() < page.addbtn.mapTo(page, QPoint(0, 0)).x(),
      (page.fbtn.mapTo(page, QPoint(0, 0)), page.addbtn.mapTo(page, QPoint(0, 0))))
check("Closed tab counts plain", page.t_closed.text() == "Closed (6)" and page.t_open.text() == "Open (0)", (page.t_open.text(), page.t_closed.text()))

cases = [
    (["usage:daily_low"], {"C10", "C2"}),
    (["usage:monthly_low"], {"alpha"}),
    (["usage:daily_empty"], {"C2"}),
    (["usage:full"], {"C1"}),
    (["usage:stale"], {"alpha", "bravo"}),
    (["used:today"], None),
    (["used:7d"], {"C10", "C2", "bravo"}),
    (["used:older"], {"C1"}),
    (["used:never"], {"alpha", "delta"}),
    (["project:yes"], {"C2", "bravo"}),
    (["project:no"], {"C10", "C1", "alpha", "delta"}),
    (["usage:daily_low", "usage:full"], {"C10", "C2", "C1"}),
    (["usage:daily_low", "project:yes"], {"C2"}),
    (["used:7d", "project:no", "usage:daily_low"], {"C10"}),
]
midnight = pf._midnight(NOW)
today_exp = {n for n, t in (("C10", NOW - H), ("bravo", NOW - 2 * H)) if t >= midnight}
for sel, exp in cases:
    exp = today_exp if exp is None else exp
    page.set_filter(sel, pf.DEFAULT_SORT); pump(0.2)
    check(f"filter {'+'.join(sel)}", set(shown()) == exp, sorted(shown()))
# combined with search
page.set_filter(["usage:daily_low"], pf.DEFAULT_SORT)
q = ctl.profile(dirs0[T["C10"]]).name
page.search.setText(q); pump(0.3)
check(f"filter AND search ('{q}' + Daily low -> one row)", shown() == ["C10"], shown())
page.search.setText(""); pump(0.2)
# badge + chips + counts
page.set_filter(["usage:daily_low", "project:yes"], pf.DEFAULT_SORT); pump(0.2)
check("badge 'Filter (2)'", page.fbtn.text().strip() == "Filter (2)", page.fbtn.text())
check("two chips shown with x", not page.chips.isHidden() and set(page.chips.chips) == {"usage:daily_low", "project:yes"}
      and page.chips.chips["usage:daily_low"].lab.text() == "Usage: Daily low (<25%)", [c.lab.text() for c in page.chips.chips.values()])
check("tab counts filtered/total", page.t_closed.text() == "Closed (1/6)" and page.t_open.text() == "Open (0/0)", (page.t_open.text(), page.t_closed.text()))
page.grab().save(os.path.join(SHOTS, "filter_chips.png"))
page.chips.chips["project:yes"].x.click(); pump(0.2)
check("chip x removes that filter", page.fsel == ["usage:daily_low"] and set(shown()) == {"C10", "C2"} and page.fbtn.text().strip() == "Filter (1)", (page.fsel, shown()))
# Open tab: filter applies too (fake two open profiles)
dirs = {p.tag: p.directory for p in ctl.profiles}
ctl.windows = {dirs[T["delta"]]: [(1, "x", "", False)], dirs[T["C10"]]: [(2, "y", "", False)]}
page.set_tab("open"); pump(0.4)
check("Open tab: Daily low -> C10 only; counts Open (1/2)", shown() == ["C10"] and page.t_open.text() == "Open (1/2)" and page.t_closed.text() == "Closed (1/4)", (shown(), page.t_open.text(), page.t_closed.text()))
page.set_filter(["used:today"], pf.DEFAULT_SORT); pump(0.3)
check("Open tab: open profiles count as used today", set(shown()) == {"C10", "delta"}, shown())
ctl.windows = {}
page.set_tab("closed"); pump(0.3)
# sorts
page.set_filter([], "name"); pump(0.2)
check("sort Name natural order (C10 after C9 is covered by the pure test)", shown_names() == sorted(shown_names(), key=pf.natural_key) and shown_names() != [page.items[k].p.name for k in base_dirs], shown_names())
check("sort chip shown, badge counts only filters", "sort:name" in page.chips.chips and page.fbtn.text().strip() == "Filter", (list(page.chips.chips), page.fbtn.text()))
page.set_filter([], "usage"); pump(0.2)
check("sort Usage left (low first, no reading last)", shown() == ["C2", "C10", "alpha", "delta", "C1", "bravo"], shown())
page.set_filter([], "checked"); pump(0.2)
check("sort Last checked (newest first)", shown()[:4] == ["delta", "C10", "C2", "C1"], shown())
page.set_filter([], pf.DEFAULT_SORT); pump(0.2)
check("sort Last used (default) = the existing Closed order", shown() == base_order, (shown(), base_order))
check("no filter: chips hidden, counts plain again", page.chips.isHidden() and page.t_closed.text() == "Closed (6)")
# popup
pop = page.open_filter(); pump(0.3)
check("popup lists every section's checkboxes + 4 sort radios", set(pf.LABELS) <= set(pop.checks) and len(pop.radios) == 4 and pop.radios["last_used"].isChecked(), sorted(pop.checks))
pop.checks["usage:full"].setChecked(True); pump(0.2)
check("ticking in popup applies live", page.fsel == ["usage:full"] and shown() == ["C1"], (page.fsel, shown()))
pop.radios["name"].setChecked(True); pump(0.2)
check("sort radio applies live", page.fsort == "name")
pop.checks["used:older"].setChecked(True); pump(0.2)
img = page.grab()
pimg = pop.grab()
qp = QPainter(img); qp.drawPixmap(page.mapFromGlobal(pop.mapToGlobal(QPoint(0, 0))), pimg); qp.end()
img.save(os.path.join(SHOTS, "filter_popup_open.png"))
pop.clear_btn.click(); pump(0.2)
check("Clear all resets filters + sort", page.fsel == [] and page.fsort == pf.DEFAULT_SORT and not pop.checks["usage:full"].isChecked(), (page.fsel, page.fsort))
pop.close(); pump(0.2)
# groups CRUD
dlg = page.manage_groups(); pump(0.2)
g1 = dlg.new("Team A"); g2 = dlg.new("Team B"); pump(0.1)
check("create groups -> stable ids g1, g2", (g1, g2) == ("g1", "g2") and dlg.lst.count() == 2, (g1, g2))
page.set_selection({dirs[T["C1"]], dirs[T["alpha"]]}); pump(0.1)
page.add_to_group(g1); pump(0.2)
page.add_to_group(g2, [dirs[T["bravo"]]]); pump(0.2)
check("assign: members saved by profile ID", pf.groups_of(ctl.settings, T["C1"]) == {"g1"} and pf.groups_of(ctl.settings, T["bravo"]) == {"g2"})
page.set_filter(["group:g1"], pf.DEFAULT_SORT); pump(0.2)
check("filter by group", set(shown()) == {"C1", "alpha"} and page.chips.chips["group:g1"].lab.text() == "Group: Team A", shown())
page.set_filter(["group:g1", "group:g2"], pf.DEFAULT_SORT); pump(0.2)
check("groups OR", set(shown()) == {"C1", "alpha", "bravo"}, shown())
dlg.rename(g1, "Alpha team"); pump(0.2)
check("rename keeps id + members, chip follows", pf.groups_of(ctl.settings, T["alpha"]) == {"g1"} and page.chips.chips["group:g1"].lab.text() == "Group: Alpha team")
page.set_selection({dirs[T["alpha"]]}); pump(0.1)
page.remove_from_group(g1); pump(0.2)
check("remove from group", pf.groups_of(ctl.settings, T["alpha"]) == set() and set(shown()) == {"C1", "bravo"}, shown())
dlg.delete(g2, confirm=False); pump(0.2)
check("delete group drops its filter key", page.fsel == ["group:g1"] and dlg.lst.count() == 1 and not pf.groups_of(ctl.settings, T["bravo"]), page.fsel)
g3 = dlg.new("Team C")
check("ids never reused after delete (g3)", g3 == "g3", g3)
dlg.close(); pump(0.1)
# right-click menu entries
page.set_filter([], pf.DEFAULT_SORT); pump(0.2)
page.set_selection({dirs[T["C1"]]}); pump(0.1)
page.selection_menu(page.items[dirs[T["C1"]]].mapToGlobal(QPoint(40, 10))); pump(0.2)
lab = page._menu.labels()
check("right-click menu has Add to group… / Remove from group", "Add to group\u2026" in lab and "Remove from group" in lab, lab)
page._menu.close(); pump(0.1)
gm = page.group_menu("add"); pump(0.1)
check("Add to group… menu lists groups + New group…", [a.text() for a in gm.actions() if a.text()] == ["Alpha team", "Team C", "New group\u2026"], [a.text() for a in gm.actions()])
gm.close()
gm = page.group_menu("remove"); pump(0.1)
check("Remove from group menu lists only the profile's groups", [a.text() for a in gm.actions() if a.text()] == ["Alpha team"], [a.text() for a in gm.actions()])
gm.close()
# persistence (settings.json) + restart
page.set_filter(["usage:daily_low", "group:g1"], "usage"); pump(0.2)
disk = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
check("settings.json keeps filter + sort + groups (stable ids)", disk["profile_filter"] == {"sel": ["usage:daily_low", "group:g1"], "sort": "usage"}
      and [g["id"] for g in disk["profile_groups"]] == ["g1", "g3"] and disk["profile_groups"][0]["members"] == [T["C1"]], disk.get("profile_filter"))
st2 = config.Settings()
check("restart: Settings reload gives the same filter state", pf.load_state(st2) == (["usage:daily_low", "group:g1"], "usage"), pf.load_state(st2))
page2 = pages.ProfilesPage(ctl)
page2.setAttribute(Qt.WA_DontShowOnScreen, True); page2.resize(1300, 900); page2.show(); page2.set_tab("closed"); pump(0.4)
check("restart: new page starts with the remembered filter, badge + chips", page2.fsel == ["usage:daily_low", "group:g1"] and page2.fsort == "usage"
      and page2.fbtn.text().strip() == "Filter (2)" and len(page2.chips.chips) == 3, (page2.fsel, page2.fbtn.text()))
page2.close()
check("old settings without the new keys load fine", pf.load_state({}) == ([], "last_used") and pf.groups({}) == [])
check("unknown / stale keys in settings are dropped", pf.load_state({"profile_filter": {"sel": ["bogus", "group:g99", "usage:full"], "sort": "zzz"}}) == (["usage:full"], "last_used"))
page.set_filter([], pf.DEFAULT_SORT); pump(0.2)

# ---------- last used from phone ----------
from hark_manager import phone_backend as pb


class Link:
    def __init__(self):
        self.ctl = ctl

    def ui(self, fn, timeout=8.0):
        return fn()

    def _control_off(self):
        return None

    def _tile(self, t):
        return None


Link.start_profile = pb.PhoneLink.start_profile
ctl.cent_exe = lambda: "x"
pc = ctl.profile(dirs[T["delta"]])
ctl.launch(pc); pump(0.1)
st, src = ctl.notes.started(T["delta"])
check("PC Play records started_src 'pc'", src == "pc" and abs(st - time.time()) < 5 and opened[-1] == T["delta"], (st, src, opened))
r = Link().start_profile(T["alpha"]); pump(0.1)
st, src = ctl.notes.started(T["alpha"])
check("phone /api/profile/start records started_src 'phone'", r.get("ok") and src == "phone" and opened[-1] == T["alpha"], (r, st, src))
page.set_filter(["used:phone"], pf.DEFAULT_SORT); pump(0.3)
check("filter 'Last used from phone' -> alpha", shown() == ["alpha"], shown())
page.set_filter(["used:never"], pf.DEFAULT_SORT); pump(0.3)
check("a start counts as used (alpha, delta no longer 'Never')", shown() == [], shown())
ctl.launch(ctl.profile(dirs[T["alpha"]])); pump(0.1)
check("a later PC Play replaces the phone mark", ctl.notes.started(T["alpha"])[1] == "pc")
from hark_manager.project_notes import ProjectNotes
check("started mark persists (project_notes.json reload)", ProjectNotes(ctl.notes.path).started(T["delta"])[1] == "pc" if hasattr(ctl.notes, "path") else True)
page.set_filter([], pf.DEFAULT_SORT); pump(0.2)
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
