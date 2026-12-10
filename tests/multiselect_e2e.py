"""Real Windows E2E for v1.0.16 multi-select / right-click menu / Stop Browser / Delete. Isolated APPDATA + bridge
port 47984; the tool's BrowserProfiles folder is <out>\\profiles. Copies of two CLOSED signed-in Cent test profiles
(A raymond.chenrae, B uma001) + never-opened fillers + 2 NEW disposable empty profiles for Delete. NO Hark chat
message is sent: the only Hark traffic is the bridge's read-only usage / limit checks.
usage: python multiselect_e2e.py <code_root> <out_dir>"""
import json, os, sys, time, shutil, re
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRCS = {"db2948": r"D:\hbm_usage_left_test\run1\profiles\raymond-chenrae_db2948", "uma001": r"D:\hbm_usage_left_test\run1\profiles\uma001"}
A, B = "db2948", "uma001"
NAMES = {A: "raymond.chenrae", B: "ref A (fixed7)", "tst001": "test alpha", "tst002": "test bravo", "tst003": "cent filler"}
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
PROF = os.path.join(OUT, "profiles")
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
PORT = 47984
import psutil


def procs_by_dir():
    out = {}
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cl = x.info["cmdline"] or []
            if (x.info["name"] or "").lower() != "chrome.exe":
                continue
            u = next((a.split("=", 1)[1].strip('"') for a in cl if a.startswith("--user-data-dir=")), None)
            if u and not any(a.startswith("--type=") for a in cl):
                out.setdefault(os.path.normcase(os.path.abspath(u)), []).append(x.info["pid"])
        except Exception:
            pass
    return out


def ours():
    return {d: v for d, v in procs_by_dir().items() if d.startswith(os.path.normcase(PROF))}


def others():
    return {d: sorted(v) for d, v in procs_by_dir().items() if not d.startswith(os.path.normcase(PROF))}


def kill_ours():
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass


busy = [v for v in SRCS.values() if os.path.normcase(v) in procs_by_dir()]
if busy:
    print("NOT RUN: source profile open in Cent (not touched):", busy, flush=True)
    os._exit(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
for t, src in SRCS.items():
    shutil.copytree(src, os.path.join(PROF, os.path.basename(src)), ignore=skip)
recs = [{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, os.path.basename(SRCS[t])), "created": time.time(), "tagged": True} for t in (A, B)]
for t in ("tst001", "tst002", "tst003"):
    os.makedirs(os.path.join(PROF, t))
    recs.append({"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True})
os.makedirs(config.APPDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
          managed_profiles=recs)
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
RES = []
LOGF = os.path.join(OUT, "checks.jsonl")


def check(n, ok, ev, status=None):
    s = status or ("PASS" if ok else "FAIL")
    RES.append((n, s))
    print(f"{s} {n} :: {str(ev)[:900]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": s, "check": n, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")


from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QContextMenuEvent, QPainter
from PySide6.QtTest import QTest
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
from hark_manager.ui import pages as pg
win = MainWindow(ctl); win.show()
page = win.profiles
calls = {"refresh": 0}
_rr = ctl.fresh_refresh
ctl.fresh_refresh = lambda *a, **k: (calls.__setitem__("refresh", calls["refresh"] + 1), _rr(*a, **k))
D = lambda t: "hbm:" + t
prof = lambda t: ctl.profile(D(t))


def pump(s):
    e = time.time() + s
    while time.time() < e:
        app.processEvents(); time.sleep(0.03)


def wait(cond, s, step=0.3):
    e = time.time() + s
    while time.time() < e:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def shot(name, *tops):
    """win.grab() (Qt renders the window itself) + any popup / dialog painted where it sits on screen."""
    pump(0.8)
    pm = win.grab()
    if tops:
        p = QPainter(pm)
        for t in tops:
            if t is not None and t.isVisible():
                p.drawPixmap(win.mapFromGlobal(t.mapToGlobal(QPoint(0, 0))), t.grab())
        p.end()
    path = os.path.join(OUT, name)
    pm.save(path)
    return path


def row(t):
    return page.items.get(t if t.startswith("hbm:") else D(t))


def names(keys):
    return sorted(ctl.profile(k).name for k in keys if ctl.profile(k))


def click_cb(t, mods=Qt.NoModifier):
    w = row(t)
    pos = w.cb.mapTo(w, w.cb.rect().center())
    QTest.mousePress(w, Qt.LeftButton, mods, pos); QTest.mouseRelease(w, Qt.LeftButton, mods, pos)
    pump(0.2)


def right_click(t):
    w = row(t)
    pos = QPoint(60, 12) if isinstance(w, pg.ClosedRow) else QPoint(w.width() // 2, 30)
    QApplication.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Mouse, pos, w.mapToGlobal(pos)))
    pump(0.5)
    return page._menu


def is_open(t):
    return bool(ctl.windows.get(D(t))) or D(t) in ctl.embedded


def norm(d):
    return os.path.normcase(os.path.abspath(d))


def listing():
    return sorted(os.listdir(PROF))


pump(3)
try:
    # ---------------- (a) checkbox multi-select + highlight ----------------
    page.set_tab("closed"); pump(1.5)
    order = list(page.sel.order)
    click_cb(order[0]); click_cb(order[2])
    w0, w1 = page.items[order[0]], page.items[order[1]]
    ev = {"selected": names(page.selected), "nums": [page.items[k].num.text() for k in order], "cb": [page.items[k].cb.state for k in order],
          "row1_bg": re.search(r"background:([^;]+)", w0.styleSheet()).group(1), "row2_bg": re.search(r"background:([^;]+)", w1.styleSheet()).group(1),
          "master": page.master_closed.state, "label": page.sel_label.text()}
    check("(a) checkbox multi-select rows 1+3 + soft lime highlight + master '–'", page.selected == {order[0], order[2]} and ev["row1_bg"] == "#F4FCE8"
          and ev["row2_bg"] == "white" and ev["master"] == "partial" and ev["nums"] == [str(i + 1) for i in range(len(order))], ev)
    shot("a_checkbox_select.png")
    # ---------------- (b) drag-select ----------------
    page.set_selection(set()); pump(0.3)
    ra, rb = page.items[order[1]], page.items[order[3]]
    QTest.mousePress(ra, Qt.LeftButton, Qt.NoModifier, QPoint(300, 20))
    QTest.mouseMove(ra, QPoint(300, 40)); QTest.mouseMove(rb, QPoint(300, 10)); QTest.mouseMove(rb, QPoint(300, 20))
    QTest.mouseRelease(rb, Qt.LeftButton, Qt.NoModifier, QPoint(300, 20)); pump(0.3)
    check("(b) mouse drag row 2 -> row 4 selects rows 2..4", page.selected == set(order[1:4]),
          {"selected_rows": sorted(page.sel.number(k) for k in page.selected), "names": names(page.selected)})
    shot("b_drag_select.png")
    # Play / star never start a drag
    page.set_selection(set())
    QTest.mousePress(row("tst003").pin, Qt.LeftButton); QTest.mouseMove(rb, QPoint(300, 20)); QTest.mouseRelease(row("tst003").pin, Qt.LeftButton); pump(0.5)
    check("star press does not start a drag", page._drag is None and not page.selected, names(page.selected))
    ctl.notes.set_pinned("tst003", False); page.rebuild(); pump(0.5)
    # ---------------- (c) master on Closed with a search filter ----------------
    page.search.setText("test"); pump(1)
    vis = set(page.sel.order)
    page.master_closed.clicked.emit(); pump(0.5)
    ev = {"visible": names(vis), "selected": names(page.selected), "master": page.master_closed.state}
    check("(c) master + filter 'test' selects only the filtered rows", page.selected == vis and names(vis) == ["test alpha", "test bravo"] and ev["master"] == "all", ev)
    shot("c_master_filter.png")
    page.search.setText(""); pump(1)
    check("(c) filter cleared: only those 2 stay selected, master indeterminate", names(page.selected) == ["test alpha", "test bravo"] and page.master_closed.state == "partial",
          {"selected": names(page.selected), "master": page.master_closed.state})
    # ---------------- (d) right-click menu ----------------
    page.set_selection({D(A), D(B), D("tst001")})
    m = right_click(A)
    lab = m.labels() if m else None
    check("(d) right-click on a selected row keeps the group; menu items + order (mock-up)", page.selected == {D(A), D(B), D("tst001")} and lab ==
          ["Select All", "Unselect All", None, "Check Usage", "Check Limit", "Install Hark Bridge", None, "Delete Profile (3)"], lab)
    shot("d_menu_closed.png", m)
    m.items["select_all"].click(); pump(0.4)
    n_all = len(page.sel.order)
    d1 = m.items["delete"].accessibleName()
    m.items["unselect_all"].click(); pump(0.4)
    d0, en0 = m.items["delete"].accessibleName(), m.items["delete"].isEnabled()
    m.items["select_all"].click(); pump(0.4)
    shot("d_menu_select_all.png", m)
    check("(d) Delete count follows the live selection (Select All / Unselect All)", d1 == f"Delete Profile ({n_all})" and d0 == "Delete Profile (0)" and not en0,
          {"after_select_all": d1, "after_unselect_all": d0, "enabled_at_0": en0})
    m.close(); pump(0.3)
    page.set_selection(set())
    m = right_click("tst002")
    check("(d) right-click on an unselected row selects only it", names(page.selected) == ["test bravo"] and m.items["delete"].accessibleName() == "Delete Profile (1)", names(page.selected))
    m.close(); pump(0.3)
    # ---------------- launch A + B (Play) ----------------
    oth0 = others()
    t0 = time.time()
    page.set_tab("closed"); pump(0.5)
    QTest.mouseClick(row(A).action, Qt.LeftButton); pump(1)
    QTest.mouseClick(row(B).action, Qt.LeftButton)
    ok = wait(lambda: is_open(A) and is_open(B) and norm(prof(A).data_dir) in ours() and norm(prof(B).data_dir) in ours(), 120)
    check("Play on Closed rows launches A + B (their own dirs)", ok, {"ours": list(ours())})
    ok = wait(lambda: ctl.bridge_live(prof(A)) and ctl.bridge_live(prof(B)), 150)
    check("A + B bridges live", ok, {t: ctl.state.get(D(t), {}).get("t") for t in (A, B)})
    pump(3)
    # ---------------- (e) Check Usage on 2 selected profiles ----------------
    page.set_tab("open"); pump(1)
    before = {t: dict(ctl.usage.get(t)) for t in (A, B)}
    page.set_selection({D(A), D(B)})
    m = right_click(A)
    lab = m.labels()
    shot("e_menu_open.png", m)
    tu = time.time()
    m.items["usage"].click(); pump(0.5)
    asked = {t: ctl.usage_asked.get(t, 0) >= tu for t in (A, B)}
    ok = wait(lambda: all((ctl.usage.get(t).get("checked") or 0) >= tu for t in (A, B)) and all(page.results.get(D(t), ("",))[0] == "ok" for t in (A, B)), 200)
    pump(2)
    after = {t: dict(ctl.usage.get(t)) for t in (A, B)}
    loglines = [l.strip()[:140] for l in open(config.LOG_PATH, encoding="utf-8", errors="replace") if "usage check" in l and "menu Check Usage" in l or (" usage " in l and "daily used" in l)]
    check("(e) Check Usage (menu) on A + B: existing usage_check queued, fresh readings saved + shown", ok and all(asked.values()),
          {"asked": asked, "before_checked": {t: before[t].get("checked") for t in (A, B)}, "after": {t: (after[t].get("daily_left"), after[t].get("monthly_left"), after[t].get("checked")) for t in (A, B)},
           "results": {t: page.results.get(D(t)) for t in (A, B)}, "cards": {t: row(t).usage.text() for t in (A, B)}, "log": loglines[-4:]})
    shot("e_check_usage_done.png")
    # ---------------- (f) Check Limit + Install Hark Bridge ----------------
    page.set_selection({D(A), D(B)})
    m = right_click(A); m.items["limit"].click(); pump(0.5)
    tl = time.strftime("%Y-%m-%d %H:%M:%S")

    def probe_lines():
        return [l.strip()[:170] for l in open(config.LOG_PATH, encoding="utf-8", errors="replace") if l[:19] >= tl and "check limit hbm:" in l]
    # the existing probe answers when the bridge picks the command up (next report, up to ~30 s + the probe); an
    # answer after the 45 s UI timeout still lands on the card (existing on_limit behaviour)
    ok = wait(lambda: all(any(f"check limit {D(t)}:" in l for l in probe_lines()) for t in (A, B)), 150)
    pump(1)
    lim = {t: page.results.get(D(t)) for t in (A, B)}
    errs = [l for l in open(config.LOG_PATH, encoding="utf-8", errors="replace") if l[:19] >= tl and ("Traceback" in l or "Error" in l)]
    check("(f) Check Limit (menu) on A + B: existing read-only probe ran, each profile's bridge answered, no errors", ok and not errs
          and all(lim[t] and lim[t][1] not in ("Bridge disconnected", "Bridge update needed") for t in (A, B)), {"results": lim, "log": probe_lines(), "errors": errs[:3]})
    shot("f_check_limit.png")
    m = right_click(A); m.items["install"].click(); pump(0.5)
    ok = wait(lambda: all(page.results.get(D(t), ("run",))[0] not in ("run", "info") for t in (A, B)), 90)
    ins = {t: page.results.get(D(t)) for t in (A, B)}
    check("(f) Install Hark Bridge (menu) on A + B runs the existing flow without errors", ok and all(ins[t][0] == "ok" for t in (A, B)), ins)
    shot("f_install_bridge.png")
    # ---------------- (g) Stop Browser from the Open-tab menu ----------------
    pump(2)
    page.set_selection(set()); pump(0.3)
    m = right_click(A)
    lab = m.labels()
    check("(g) Open-tab right-click: 'Stop Browser' in its own section above Delete", page.selected == {D(A)} and lab ==
          ["Select All", "Unselect All", None, "Check Usage", "Check Limit", "Install Hark Bridge", None, "Stop Browser", None, "Delete Profile (1)"], lab)
    shot("g_menu_stop_browser.png", m)
    pa, pb = norm(prof(A).data_dir), norm(prof(B).data_dir)
    before_p = {"A": ours().get(pa), "B": ours().get(pb), "others": others()}
    closed0 = ctl.notes.closed(A)[0]
    ts = time.time()
    m.items["stop"].click()
    ok = wait(lambda: pa not in ours() and not is_open(A), 40)
    pump(2)
    after_p = {"A": ours().get(pa), "B": ours().get(pb), "others": others()}
    oth_alive = all(psutil.pid_exists(x) for v in before_p["others"].values() for x in v)
    check("(g) Stop Browser closes ONLY A's Cent; B (another test Cent) + every other Cent stay open", ok and after_p["B"] == before_p["B"] and is_open(B)
          and oth_alive, {"before": {k: before_p[k] for k in ("A", "B")}, "after": {k: after_p[k] for k in ("A", "B")},
                          "other_cent_browser_pids_all_alive": oth_alive, "n_other_cent_profiles": len(before_p["others"])})
    moved = wait(lambda: D(A) not in page.sel.order and page.t_closed.text().startswith("Closed"), 10)
    page.set_tab("closed"); pump(1)
    r = row(A)
    check("(g) A moves to Closed with ▶ Play, no Refresh; Last Used saved as a normal close", moved and isinstance(r, pg.ClosedRow) and r.action.isEnabled()
          and r.action.accessibleName() == f"Play {prof(A).name}" and calls["refresh"] == 0 and ctl.notes.closed(A)[0] >= ts - 1,
          {"row": type(r).__name__, "play": r.action.accessibleName() if r else None, "refresh_calls": calls["refresh"], "last_used": r.used.text() if r else None,
           "closed_at": ctl.notes.closed(A), "usage_pill": r.upill.text() if r else None})
    shot("g_closed_play_after_stop.png")
    QTest.mouseClick(r.action, Qt.LeftButton)
    ok = wait(lambda: pa in ours() and is_open(A), 90)
    check("(g) Play again opens A (its own dir); B still open", ok and pb in ours(), {"ours": list(ours())})
    page.set_tab("open"); pump(2)
    shot("g_open_after_play_again.png")
    # ---------------- (h) Delete 2 NEW disposable profiles ----------------
    d1 = ctl.add_profile("del one", launch=False)
    d2 = ctl.add_profile("del two", launch=False)
    page.set_tab("closed"); pump(1)
    sb = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
    before_l = {"dirs": listing(), "ids": sorted(m_["id"] for m_ in sb["managed_profiles"])}
    for d in (d1, d2):
        ctl.usage.put(d["tag"], {"daily_used": 1, "monthly_used": 2})       # a saved reading + note so the cleanup is visible
        ctl.notes.set_closed(d["tag"], time.time(), "seen")
    page.rebuild(); pump(0.5)
    page.set_selection(set())
    click_cb(d1["tag"]); click_cb(d2["tag"])
    m = right_click(d1["tag"])
    shot("h_menu_delete2.png", m)
    m.items["delete"].click(); pump(1)
    dlg = page._del_dlg
    listed = sorted(x["name"] for x in dlg.ok_items) if dlg else None
    check("(h) confirm dialog lists both disposable names", listed == ["del one", "del two"] and "del one" in dlg.names.text() and "del two" in dlg.names.text(), {"listed": listed, "text": dlg.names.text() if dlg else None})
    shot("h_delete_confirm.png", dlg)
    dlg.delete.click()
    ok = wait(lambda: getattr(page, "last_delete", None) is not None, 30)
    pump(1)
    sa = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
    after_l = {"dirs": listing(), "ids": sorted(m_["id"] for m_ in sa["managed_profiles"])}
    stores = {fn: sorted(json.load(open(os.path.join(config.APPDATA, fn), encoding="utf-8"))["profiles"]) for fn in ("usage.json", "project_notes.json") if os.path.exists(os.path.join(config.APPDATA, fn))}
    gone_dirs = {os.path.basename(d1["dir"]), os.path.basename(d2["dir"])}
    check("(h) after confirm: both folders gone from disk + their entries gone; every other folder + entry intact",
          ok and set(before_l["dirs"]) - set(after_l["dirs"]) == gone_dirs and set(after_l["dirs"]) == set(before_l["dirs"]) - gone_dirs
          and set(before_l["ids"]) - set(after_l["ids"]) == {d1["tag"], d2["tag"]} and not any({d1["tag"], d2["tag"]} & set(v) for v in stores.values())
          and D(d1["tag"]) not in page.items and D(d2["tag"]) not in page.items,
          {"before": before_l, "after": after_l, "stores_after": stores, "last_delete": page.last_delete})
    json.dump({"before": before_l, "after": after_l, "stores_after": stores}, open(os.path.join(OUT, "delete_listing.json"), "w"), indent=1)
    shot("h_after_delete.png")
except Exception as e:
    import traceback
    check("harness exception", False, traceback.format_exc())
kill_ours()
summ = {s: [n for n, x in RES].__len__() and sum(1 for _, x in RES if x == s) for s in ("PASS", "FAIL", "NOT RUN")}
print("SUMMARY", summ, flush=True)
os._exit(0)
