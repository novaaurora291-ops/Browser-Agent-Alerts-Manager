"""v1.0.16 unit tests: selection model, master tri-state with a filter, drag range, right-click menu items + order
(Closed / Open with Stop Browser), live Delete / Stop counts, Delete path safety (outside path, link / junction,
running profile), store cleanup, Stop Browser PID tree (only the target user-data-dir). Isolated APPDATA + bridge
port; the page is rendered off screen (WA_DontShowOnScreen) because the PC is in use. Nothing is launched.
usage: python tests/test_multiselect.py <code_root> <out_dir>"""
import json, os, shutil, subprocess, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.environ.get("TEMP", "/tmp"), "hbm_ms_ut")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
R = []


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:400]}", flush=True)


from hark_manager import multiselect as ms

# ---------------- selection model ----------------
s = ms.Selection()
s.set_visible(["a", "b", "c", "d", "e"])
check("row numbers are 1-based in visible order", [s.number(k) for k in "abcde"] == [1, 2, 3, 4, 5] and s.number("zz") == 0)
check("empty selection -> master none", s.state() == ms.NONE)
s.toggle("b"); s.toggle("d")
check("checkbox toggles add rows (multi-select)", s.keys == {"b", "d"} and s.state() == ms.PARTIAL, s.keys)
s.toggle("b")
check("checkbox toggle again removes the row", s.keys == {"d"})
s.master_click()
check("master on partial -> selects all visible", s.keys == set("abcde") and s.state() == ms.ALL)
s.master_click()
check("master on all -> unselects all", s.keys == set() and s.state() == ms.NONE)
s.select_all(); s.set_visible(["b", "d"])        # a search filter now shows only b, d
check("a filter drops hidden rows from the selection", s.keys == {"b", "d"} and s.state() == ms.ALL, s.keys)
s.set_visible(["a", "b", "c", "d", "e"]); s.clear(); s.set_visible(["a", "c", "e"])   # filter: a, c, e
s.master_click()
check("master with a filter selects ONLY the filtered rows", s.keys == {"a", "c", "e"}, s.keys)
s.set_visible(["a", "b", "c", "d", "e"])
check("filter removed: master partial (indeterminate)", s.state() == ms.PARTIAL and s.keys == {"a", "c", "e"})
check("drag range b..d", s.drag(set(), "b", "d") == {"b", "c", "d"})
check("drag range upwards d..a", s.drag(set(), "d", "a") == {"a", "b", "c", "d"})
check("drag with Ctrl keeps the base", s.drag({"e"}, "a", "b") == {"a", "b", "e"})
s.only("b"); s.shift_to("e")
check("Shift+click range from anchor", s.keys == {"b", "c", "d", "e"}, s.keys)
s.only("a"); s.shift_to("c", add=True)
check("Ctrl+Shift adds the range", s.keys == {"a", "b", "c"})
check("selection never holds a hidden key", s.set({"a", "zz"}) == {"a"})

# ---------------- menu items ----------------
items = ms.menu_items(3)
check("Closed menu order + icons (mock-up)", items == [("select_all", "Select All", "checkbox"), ("unselect_all", "Unselect All", "box"), None,
                                                        ("usage", "Check Usage", "gauge"), ("limit", "Check Limit", "shieldcheck"),
                                                        ("install", "Install Hark Bridge", "puzzle"), None, ("delete", "Delete Profile (3)", "trash")], items)
oi = ms.menu_items(1, "open")
check("Open menu: 'Stop Browser' in its own section just above Delete", [x and x[0] for x in oi] ==
      ["select_all", "unselect_all", None, "usage", "limit", "install", None, "stop", None, "delete"] and oi[7] == ("stop", "Stop Browser", "stopfill"), oi)
check("Stop Browser (n) when n>1", ms.menu_items(4, "open", 3)[7][1] == "Stop Browser (3)" and ms.menu_items(4, "open", 1)[7][1] == "Stop Browser")
check("Delete count follows n", ms.menu_items(7)[-1][1] == "Delete Profile (7)" and ms.menu_items(1)[-1][1] == "Delete Profile (1)")
check("Closed menu has no Stop", "stop" not in [x and x[0] for x in ms.menu_items(2, "closed")])

# ---------------- Delete path safety ----------------
root = os.path.join(OUT, "tool", "BrowserProfiles")
outside = os.path.join(OUT, "outside_keep")
for d in (os.path.join(root, "p1"), os.path.join(root, "p2"), os.path.join(root, "run1"), outside):
    os.makedirs(os.path.join(d, "Default"), exist_ok=True)
    open(os.path.join(d, "Default", "Preferences"), "w").write("{}")
open(os.path.join(outside, "keep.txt"), "w").write("must survive")
check("inside root -> allowed", ms.path_inside(os.path.join(root, "p1"), [root]) == "")
check("outside root -> refused", "outside" in ms.path_inside(outside, [root]), ms.path_inside(outside, [root]))
check("the root itself -> refused", ms.path_inside(root, [root]) != "")
check("../ escape -> refused", ms.path_inside(os.path.join(root, "..", "..", "outside_keep"), [root]) != "")
check("relative path -> refused", ms.path_inside("BrowserProfiles\\p1", [root]) != "")
check("empty path -> refused", ms.path_inside("", [root]) != "")
junc = os.path.join(root, "junc")
made = False
if os.name == "nt":
    r = subprocess.run(["cmd", "/c", "mklink", "/J", junc, outside], capture_output=True, text=True)
    made = os.path.exists(junc)
else:
    os.symlink(outside, junc); made = True
check("a junction profile folder (pointing outside) -> refused", made and ms.path_inside(junc, [root]) != "", ms.path_inside(junc, [root]) if made else "no junction")
# a junction INSIDE a profile folder is removed as a link, its target is never entered
inner = os.path.join(root, "p2", "Default", "link_out")
if os.name == "nt":
    subprocess.run(["cmd", "/c", "mklink", "/J", inner, outside], capture_output=True)
else:
    os.symlink(outside, inner)
running = {"run1"}
profs = [{"key": "hbm:p1", "tag": "p1", "name": "disp one", "data_dir": os.path.join(root, "p1")},
         {"key": "hbm:p2", "tag": "p2", "name": "disp two", "data_dir": os.path.join(root, "p2")},
         {"key": "hbm:run1", "tag": "run1", "name": "running one", "data_dir": os.path.join(root, "run1")},
         {"key": "hbm:out", "tag": "out", "name": "outside one", "data_dir": outside},
         {"key": "hbm:team", "tag": "team", "name": "planner", "data_dir": os.path.join(root, "p1")}]
ok, refused = ms.plan_delete(profs, [root], lambda p: p["tag"] in running, protected={"team"})
why = {x["tag"]: x["why"] for x in refused}
check("plan: only p1 + p2 deletable", [x["tag"] for x in ok] == ["p1", "p2"], [x["tag"] for x in ok])
check("plan: running profile refused (Stop first)", "running" in why.get("run1", ""), why)
check("plan: outside path refused", "outside" in why.get("out", ""), why)
check("plan: Shared Repo Team member refused", "Team" in why.get("team", ""), why)
for it in ok:
    check(f"delete_folder {it['tag']}", ms.delete_folder(it["data_dir"], [root]) == "" and not os.path.exists(it["data_dir"]))
check("junction target outside untouched after deleting the folder holding the junction", os.path.isfile(os.path.join(outside, "keep.txt")))
check("delete_folder refuses outside path and leaves it", ms.delete_folder(outside, [root]) != "" and os.path.isfile(os.path.join(outside, "keep.txt")))
check("running profile folder still there", os.path.isdir(os.path.join(root, "run1")))

# ---------------- store cleanup (settings) ----------------
st = {"managed_profiles": [{"id": "p1"}, {"id": "p2"}, {"id": "keep"}], "aliases": {"hbm:p1": "x", "hbm:keep": "k"},
      "hidden_profiles": ["hbm:p2", "hbm:keep"]}
n = ms.purge_settings(st, ["p1", "p2"], ["hbm:p1", "hbm:p2"])
check("settings: exactly the deleted profiles removed", n == 2 and st == {"managed_profiles": [{"id": "keep"}], "aliases": {"hbm:keep": "k"}, "hidden_profiles": ["hbm:keep"]}, st)

# ---------------- Stop Browser: PID tree ----------------
CENT = r"C:\Cent\Application\chrome.exe"
A, B = r"D:\t\BrowserProfiles\A", r"D:\t\BrowserProfiles\B"
P = lambda pid, ppid, udd=None, typ=None, exe=CENT, name="chrome.exe": {"pid": pid, "ppid": ppid, "name": name, "exe": exe,
    "cmdline": [exe] + ([f"--user-data-dir={udd}"] if udd else []) + ([f"--type={typ}"] if typ else [])}
procs = [P(100, 1, A), P(101, 100, A, "renderer"), P(102, 100, None, "gpu-process"), P(103, 101, None, "utility"),
         P(200, 1, B), P(201, 200, B, "renderer"), P(202, 200, None, "gpu-process"),       # another test Cent
         P(300, 1, A + "x"),                                                               # similar path, other profile
         P(400, 1, A, exe=r"C:\Program Files\Google\Chrome\Application\chrome.exe"),       # personal Chrome, same dir
         P(500, 100, A, name="notepad.exe"), P(600, 999, A, "crashpad-handler")]
pids, roots = ms.pid_tree(procs, A, CENT)
check("Stop: target tree = its browser + descendants + its own helpers", pids == {100, 101, 102, 103, 600} and roots == {100}, sorted(pids))
check("Stop: never another Cent profile / similar path / other exe", not pids & {200, 201, 202, 300, 400, 500})
pidsB, _ = ms.pid_tree(procs, B, CENT)
check("Stop B touches only B", pidsB == {200, 201, 202}, sorted(pidsB))
check("Stop: case / trailing slash insensitive dir match", ms.pid_tree(procs, A.lower() + "\\", CENT)[0] == pids if os.name == "nt" else True)
check("Stop: nothing running -> empty", ms.pid_tree(procs, r"D:\t\BrowserProfiles\C", CENT)[0] == set())

# ---------------- Controller + Profiles page (isolated, off screen) ----------------
from hark_manager import config
PORT = 47983
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
TROOT = os.path.join(OUT, "tool2", "BrowserProfiles")
config.browser_profiles_dir = lambda: (os.makedirs(TROOT, exist_ok=True), TROOT)[1]
cent = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
if not os.path.isfile(cent):
    print("NOTE: Cent not found, Controller/page part skipped", flush=True)
else:
    names = ["alpha", "bravo", "charlie", "delta", "echo"]
    recs = []
    for i, nm in enumerate(names):
        dd = os.path.join(TROOT, f"{nm}_{i:06d}")
        os.makedirs(os.path.join(dd, "Default"))
        open(os.path.join(dd, "Default", "Preferences"), "w").write("{}")
        recs.append({"id": f"{i:06d}", "name": nm, "exe": cent, "data_dir": dd, "created": time.time(), "tagged": True})
    os.makedirs(config.APPDATA, exist_ok=True)
    stt = dict(config.DEFAULTS)
    stt.update(browser_exe=cent, telegram_enabled=False, desktop_alerts=False, show_previews=False, managed_profiles=recs,
               aliases={"hbm:000001": "bravo"}, hidden_profiles=[])
    json.dump(stt, open(config.SETTINGS_PATH, "w"))
    for fn in ("usage.json", "project_notes.json", "setup_state.json", "hello_state.json"):
        json.dump({"v": 1, "profiles": {r["id"]: {"daily_used": 10, "monthly_used": 20, "checked": time.time(), "closed_at": time.time()} for r in recs}},
                  open(os.path.join(config.APPDATA, fn), "w"))
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt, QPoint
    app = QApplication(sys.argv)
    from hark_manager import core
    from hark_manager.ui import style
    ctl = core.Controller(); style.apply_theme("light")
    ctl.t_windows.stop()
    from hark_manager.ui import pages
    page = pages.ProfilesPage(ctl)
    page.setAttribute(Qt.WA_DontShowOnScreen, True)
    page.resize(1250, 900); page.show()

    def pump(t=0.3):
        e = time.time() + t
        while time.time() < e:
            app.processEvents(); time.sleep(0.02)
    page.set_tab("closed"); pump()
    order = list(page.sel.order)
    rows = [page.items[k] for k in order]
    check("Closed rows have checkbox + row number 1..n", all(isinstance(r, pages.ClosedRow) for r in rows) and [r.num.text() for r in rows] == [str(i + 1) for i in range(len(rows))],
          [r.num.text() for r in rows])
    check("Closed Action = small Play icon only (no text, no Stop)", all(r.action.text() == "" and r.action.width() <= 50 for r in rows)
          and not any(hasattr(r, "stop") for r in rows), [(r.action.text(), r.action.width()) for r in rows])
    # checkbox click (press + release on the checkbox, no move) = toggle, keeps others
    def click(w, on_cb=True, mods=Qt.NoModifier):
        gp = w.cb.mapToGlobal(w.cb.rect().center()) if on_cb else w.name.mapToGlobal(w.name.rect().center())
        page.drag_press(gp, w, mods, on_cb); page.drag_release(gp)
    click(rows[0]); click(rows[2])
    check("checkbox multi-select (1 + 3)", page.selected == {order[0], order[2]} and rows[0].cb.state == "all" and rows[1].cb.state == "none", page.selected)
    check("selected rows soft lime #F4FCE8", "#F4FCE8" in rows[0].styleSheet() and "white" in rows[1].styleSheet())
    check("master indeterminate on partial", page.master_closed.state == "partial")
    # drag from row 2 to row 4
    a, b = rows[1], rows[3]
    page.drag_press(a.name.mapToGlobal(QPoint(5, 5)), a, Qt.NoModifier, False)
    page.drag_move(b.name.mapToGlobal(QPoint(5, 5)))
    page.drag_release(b.name.mapToGlobal(QPoint(5, 5)))
    check("drag-select rows 2..4", page.selected == set(order[1:4]), [page.sel.number(k) for k in page.selected])
    # Play button press must not start a drag (the button takes the press)
    from PySide6.QtTest import QTest
    page.set_selection(set())
    launched = []
    _l = ctl.launch
    ctl.launch = lambda p: launched.append(p.tag)
    QTest.mousePress(rows[4].action, Qt.LeftButton); QTest.mouseRelease(rows[4].action, Qt.LeftButton)
    check("Play press: no drag, no selection change, launches that profile", page._drag is None and page.selected == set() and launched == [rows[4].p.tag], launched)
    ctl.launch = _l
    # master with a search filter
    page.search.setText("a"); pump()          # alpha, bravo, charlie, delta (not echo)
    vis = set(page.sel.order)
    page.master_click()
    check("master + filter selects only the filtered rows", page.selected == vis and len(vis) == 4 and page.master_closed.state == "all", {"vis": sorted(ctl.profile(k).name for k in vis), "sel": sorted(ctl.profile(k).name for k in page.selected), "master": page.master_closed.state})
    page.search.setText(""); pump()
    check("filter cleared: selection kept only for still-visible, master partial", page.master_closed.state == "partial" and len(page.selected) == 4)
    # menu: items, order and live Delete count
    page.set_selection({order[0], order[1]})
    page.selection_menu(rows[0].mapToGlobal(QPoint(40, 10))); pump()
    m = page._menu
    labels = m.labels()
    check("menu (Closed): items + order", labels == ["Select All", "Unselect All", None, "Check Usage", "Check Limit", "Install Hark Bridge", None, "Add to group…", "Remove from group", None, "Delete Profile (2)"], labels)
    m.items["select_all"].click(); pump()
    check("menu stays open; Delete count follows Select All", page._menu is m and m.items["delete"].accessibleName() == f"Delete Profile ({len(order)})", m.items["delete"].accessibleName())
    m.items["unselect_all"].click(); pump()
    check("Unselect All -> Delete Profile (0) disabled", m.items["delete"].accessibleName() == "Delete Profile (0)" and not m.items["delete"].isEnabled())
    m.close(); pump()
    # Open tab menu has Stop Browser (fake: two profiles marked open)
    ctl.windows = {order[0]: [(1, "x", "", False)], order[1]: [(2, "y", "", False)]}
    page.set_tab("open"); pump()
    page.set_selection({order[0]})
    page.selection_menu(page.items[order[0]].mapToGlobal(QPoint(40, 10))); pump()
    lo = page._menu.labels()
    check("menu (Open): Stop Browser section above Delete", lo == ["Select All", "Unselect All", None, "Check Usage", "Check Limit", "Install Hark Bridge", None, "Stop Browser", None, "Add to group…", "Remove from group", None, "Delete Profile (1)"], lo)
    page._menu.items["select_all"].click(); pump()
    check("Open: Stop Browser (2) with 2 selected", page._menu.items["stop"].accessibleName() == "Stop Browser (2)", page._menu.items["stop"].accessibleName())
    stopped = []
    ctl.stop_profile = lambda p: stopped.append(p.tag)
    page._menu.items["stop"].click(); pump()
    check("Stop Browser applies to each selected open profile", sorted(stopped) == sorted(ctl.profile(k).tag for k in order[:2]), stopped)
    check("Open cards have checkbox + number", all(page.items[k].cb.state == "all" and page.items[k].num.text() for k in order[:2]))
    ctl.windows = {}
    page.set_tab("closed"); pump()
    # delete: confirm lists names, Cancel changes nothing, confirm removes exactly those
    tgt = [order[1], order[3]]
    keep = [k for k in order if k not in tgt]
    tg_tags = [ctl.profile(k).tag for k in tgt]
    dirs_before = {k: ctl.profile(k).data_dir for k in order}
    page.set_selection(set(tgt))
    dlg = page.confirm_delete(sorted(page.selected)); pump()
    check("confirm dialog lists both names", sorted(x["name"] for x in dlg.ok_items) == sorted(ctl.profile(k).name for k in tgt) and all(ctl.profile(k).name in dlg.names.text() for k in tgt), dlg.names.text())
    dlg.cancel.click(); pump()
    check("Cancel: nothing changed", all(os.path.isdir(d) for d in dirs_before.values()) and len(ctl.profiles) == 5)
    dlg = page.confirm_delete(sorted(page.selected)); pump()
    dlg.delete.click()
    ok = False
    e = time.time() + 20
    while time.time() < e and not ok:
        pump(0.2); ok = hasattr(page, "last_delete")
    sj = json.load(open(config.SETTINGS_PATH))
    stores = {fn: json.load(open(os.path.join(config.APPDATA, fn)))["profiles"] for fn in ("usage.json", "project_notes.json", "setup_state.json", "hello_state.json")}
    check("delete: both folders gone, others intact", ok and all(not os.path.exists(dirs_before[k]) for k in tgt) and all(os.path.isdir(dirs_before[k]) for k in keep),
          {ctl.profile(k).name if ctl.profile(k) else k: os.path.exists(d) for k, d in dirs_before.items()})
    check("delete: settings entries gone (managed, alias), others intact", sorted(m["id"] for m in sj["managed_profiles"]) == sorted(set(r["id"] for r in recs) - set(tg_tags))
          and "hbm:000001" not in sj["aliases"], [m["id"] for m in sj["managed_profiles"]])
    check("delete: usage / notes(Last Used) / setup / hello entries gone only for them", all(not set(tg_tags) & set(v) and len(v) == 3 for v in stores.values()), {k: sorted(v) for k, v in stores.items()})
    check("delete: rows gone from the page, selection cleared", len(page.sel.order) == 3 and not page.selected)
    # running profile is refused even if asked directly
    rk = keep[0]
    ctl.windows = {rk: [(1, "x", "", False)]}
    okp, refp = ctl.plan_delete([rk])
    check("running profile refused by the controller", not okp and "running" in refp[0]["why"] and os.path.isdir(ctl.profile(rk).data_dir), refp)
    ctl.windows = {}
    ctl.bridge.stop()
    try:
        ctl.bridge.server.server_close()
    except Exception:
        pass
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
os._exit(0 if all(R) else 1)
