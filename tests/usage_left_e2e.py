"""Real Windows E2E: Profiles > Closed 'Usage left' (v1.0.15). Isolated APPDATA + bridge port 47981, copies of two
signed-in Cent test profiles (real1 raymond.chenrae, fixed7 uma001; the copy needs the source browser CLOSED) + one
never-opened profile. NO Hark chat message is sent:
the only Hark traffic is the bridge's read-only usage check (the same one the Open card uses).
usage: python usage_left_e2e.py <code_root> <out_dir> <phase1|phase2|phase3>
  phase1: launch A + B, wait for the Open card readings, close them -> Closed rows show the SAME values + check time
  phase2: (Manager restart) same values without any bridge; Launch A from its Closed row -> right profile, fresh
          reading, close -> A's saved value / check time updated, B unchanged
  phase3: (restart again) A's updated value survived"""
import json, os, sys, time, shutil, re
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRCS = {"db2948": r"D:\hbm_setup_test\real1\profiles\raymond-chenrae_db2948", "uma001": r"D:\hbm_ume\fixed7\profiles\uma001"}
SRC = {t: os.path.basename(v) for t, v in SRCS.items()}
NAMES = {"db2948": "raymond.chenrae", "uma001": "ref A (fixed7)", "nr0001": "no reading yet"}
A, B, C = "db2948", "uma001", "nr0001"
EMAILS = {A: "raymond.chenrae@"}
PROF = os.path.join(OUT, "profiles")
if PHASE == "phase1":
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
PORT = 47981
import psutil
def cent_dirs():
    dirs = set()
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            cl = " ".join(x.info["cmdline"] or [])
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in cl.lower() and "--type=" not in cl:
                m = re.search(r"--user-data-dir=\"?([^\"]+?)\"?(\s--|$)", cl)
                if m:
                    dirs.add(m.group(1).strip())
        except Exception:
            pass
    return dirs
def _all_cent_dirs():
    out = set()
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            cl = " ".join(x.info["cmdline"] or [])
            m = re.search(r"--user-data-dir=\"?([^\"]+?)\"?(\s--|$)", cl)
            if (x.info["name"] or "").lower() == "chrome.exe" and m:
                out.add(m.group(1).strip())
        except Exception:
            pass
    return out
def kill_cents(paths):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and any(pp.lower() in " ".join(x.info["cmdline"] or []).lower() for pp in paths):
                x.kill()
        except Exception:
            pass
kill_cents([PROF]); time.sleep(2)
if PHASE != "phase1" and not os.path.exists(os.path.join(OUT, "saved.json")):
    print(f"NOT RUN [{PHASE}]: phase1 did not finish", flush=True)
    os._exit(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")
_mem = json.load(open(SECF)) if os.path.exists(SECF) else {}
def _setsec(n, v):
    _mem[n] = v
    json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
from hark_manager.project_notes import last_used_text
LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    print(f"{st} [{PHASE}] {n} :: {str(ev)[:700]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "phase": PHASE, "ev": str(ev)[:2000]}, ensure_ascii=False) + "\n")
if PHASE == "phase1":
    skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
    busy = [v for v in SRCS.values() if v.lower() in {d.lower() for d in _all_cent_dirs()}]
    if busy:
        print("NOT RUN: source profile open in Cent (not touched):", busy, flush=True)
        os._exit(2)
    for t, src in SRCS.items():
        shutil.copytree(src, os.path.join(PROF, SRC[t]), ignore=skip)
    os.makedirs(os.path.join(PROF, C), exist_ok=True)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    nf = {"v": 1, "profiles": {}}
    for f, t in ((r"D:\hbm_ume\fixed7\Roaming\HarkBrowserManager\project_notes.json", B), (r"D:\hbm_setup_test\real1\Roaming\HarkBrowserManager\project_notes.json", A)):
        try:
            rec = json.load(open(f, encoding="utf-8"))["profiles"].get(t)
            if rec:
                rec.pop("closed_at", None); rec.pop("closed_src", None)
                nf["profiles"][t] = rec
        except Exception as e:
            print("notes copy", f, e)
    json.dump(nf, open(os.path.join(config.APPDATA, "project_notes.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=True,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, SRC.get(t, t)), "created": time.time(), "tagged": True} for t in (A, B, C)])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
from hark_manager.ui import pages as pages_mod
win = MainWindow(ctl); win.show()        # default size (1680 x 980): the column widths are checked at this size
page = win.profiles
prof = {p.tag: p for p in ctl.profiles}
calls = {"refresh": 0}
_rr = ctl.fresh_refresh
ctl.fresh_refresh = lambda *a, **k: (calls.__setitem__("refresh", calls["refresh"] + 1), _rr(*a, **k))
def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.03)
def wait(cond, s, step=0.3):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False
def shot(name):
    path = os.path.join(OUT, name)
    try:
        pump(0.8)
        win.grab().save(path)    # Qt renders the window itself: the user's other windows cannot spoil it
    except Exception as e:
        print("shot fail", name, e)
    return path
def rows():
    out = {}
    for t, p in prof.items():
        w = page.items.get(p.directory)
        if isinstance(w, pages_mod.ClosedRow):
            out[t] = {"pill": w.upill.text(), "chk": w.uchk.text() if w.uchk.isVisibleTo(w) else "", "pill_css": w.upill.styleSheet(),
                      "pill_w": w.upill.width(), "pill_need": w.upill.sizeHint().width(), "chk_w": w.uchk.width(),
                      "chk_need": w.uchk.sizeHint().width(), "col_w": w.uwrap.width(), "used": w.used.text(),
                      "proj_w": w.proj.width(), "name_need": w.name.sizeHint().width(), "name_w": w.name.width()}
    return out
def card_text(t):
    w = page.items.get(prof[t].directory)
    u = getattr(w, "usage", None)
    return u.text() if u is not None else None
def tagjson(t):
    try:
        return json.load(open(os.path.join(prof[t].data_dir, "_hbm_bridge", "tag.json"), encoding="utf-8")).get("tag")
    except Exception as e:
        return repr(e)
def log_has(t, since=0):
    try:
        lines = open(os.path.join(config.APPDATA, "app.log"), encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return []
    return [l[:120] for l in lines if f"usage {t}: daily used" in l][-2:]
def ident(t):
    return tagjson(t) == t and bool(log_has(t))
def is_open(t):
    return bool(ctl.windows.get(prof[t].directory)) or prof[t].directory in ctl.embedded
def close_browser(t):
    """docked Cent ignores WM_CLOSE (harness quirk): end the profile's Cent processes, the Manager only watches"""
    t0 = time.time()
    kill_cents([prof[t].data_dir])
    wait(lambda: not cent_dirs() & {prof[t].data_dir} and not is_open(t), 40)
    return t0
def launch(t):
    ctl.launch(prof[t])
    return wait(lambda: is_open(t) and prof[t].data_dir in cent_dirs(), 90)
def left(t):
    return ctl.usage.left(t)
def expect_pill(t):
    d, m = left(t)
    return f"Daily {d}% \u00b7 Monthly {m}%"
def same_colour(t):
    from hark_manager.usage import usage_colors
    bg, fg = usage_colors(*left(t))
    css = rows()[t]["pill_css"]
    return bg in css and fg in css
def fits(r):
    return r["pill_need"] <= r["col_w"] and r["chk_need"] <= r["col_w"] and r["name_need"] <= r["name_w"]
P = os.path.join(OUT, "saved.json")
saved = json.load(open(P, encoding="utf-8")) if os.path.exists(P) else {}
pump(4)

if PHASE == "phase1":
    page.set_tab("closed"); pump(2)
    r0 = rows()
    check("before any reading: all Usage left cells '—'", all(r0[t]["pill"] == "\u2014" and not r0[t]["chk"] for t in r0), {t: r0[t]["pill"] for t in r0})
    shot("0_closed_before.png")
    tL = time.time()
    ok = launch(A) and launch(B)
    check("A + B Cent copies launched", ok, {"dirs": sorted(cent_dirs())})
    page.set_tab("open"); pump(1)
    ok = wait(lambda: all(ctl.usage.get(t).get("checked", 0) > tL for t in (A, B)), 180)
    pump(3)
    cards = {t: card_text(t) for t in (A, B)}
    rd = {t: dict(ctl.usage.get(t)) for t in (A, B)}
    check("(a) Open card usage reading arrived (bridge)", ok and all(re.match(r"^Daily \d+% \u2022 Monthly \d+% left$", cards[t] or "") for t in (A, B)),
          {"cards": cards, "readings": rd})
    check("each reading came from that profile's own bridge (tag.json in its dir, distinct accounts)", ident(A) and ident(B) and rd[A]["monthly_used"] != rd[B]["monthly_used"],
          {t: {"tag_json": tagjson(t), "dir": prof[t].data_dir, "log": log_has(t)} for t in (A, B)})
    shot("1_open_card_usage.png")
    tC = close_browser(A); close_browser(B)
    page.set_tab("closed")
    ok = wait(lambda: all(rows().get(t, {}).get("pill", "\u2014") != "\u2014" for t in (A, B)), 15)
    pump(2)
    r1 = rows()
    ev = {t: {"card": cards[t], "pill": r1[t]["pill"], "chk": r1[t]["chk"], "checked": ctl.usage.get(t).get("checked")} for t in (A, B)}
    check("(b) Closed row = SAME percentages as the Open card, right after close, no Refresh",
          ok and calls["refresh"] == 0 and all(r1[t]["pill"] == expect_pill(t) and cards[t] == ctl.usage.card_text(t) and
                                               cards[t].replace(" \u2022 ", " \u00b7 ").replace(" left", "") == r1[t]["pill"] for t in (A, B)), ev)
    check("(b) Check time = last reading time, Last Used format", all(r1[t]["chk"] == "Checked " + last_used_text(ctl.usage.get(t)["checked"]) and
          re.match(r"^Checked (1[0-2]|[1-9]):[0-5]\d (AM|PM) \u00b7 \d{1,2} [A-Z][a-z]{2}$", r1[t]["chk"]) for t in (A, B)), ev)
    check("(b) pill colour = Open badge colour rule", all(same_colour(t) for t in (A, B)), {t: r1[t]["pill_css"] for t in (A, B)})
    check("never-opened profile shows '—'", r1[C]["pill"] == "\u2014" and not r1[C]["chk"], r1[C])
    check("default window: nothing truncated (pill / Checked / name fit)", all(fits(r1[t]) for t in r1),
          {"win": [win.width(), win.height()], **{t: {k: r1[t][k] for k in ("pill_need", "chk_need", "col_w", "name_need", "name_w", "proj_w")} for t in r1}})
    uj = json.load(open(os.path.join(config.APPDATA, "usage.json"), encoding="utf-8"))["profiles"]
    check("usage.json keyed by profile ID with daily_left / monthly_left / checked_at",
          all(uj[t]["daily_left"] == left(t)[0] and uj[t]["monthly_left"] == left(t)[1] and uj[t]["checked_at"] == ctl.usage.get(t)["checked"] for t in (A, B)),
          {t: {k: uj[t].get(k) for k in ("daily_left", "monthly_left", "checked_at")} for t in (A, B)})
    shot("2_closed_after_close.png")
    saved = {"rows": {t: [r1[t]["pill"], r1[t]["chk"]] for t in r1}, "cards": cards, "checked": {t: ctl.usage.get(t)["checked"] for t in (A, B)}}
    json.dump(saved, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if PHASE == "phase2":
    page.set_tab("closed"); pump(2)
    r = rows()
    if len(r) != 3:
        check("(c) Closed rows present", False, r)
    check("(c) after restart: same percentages + check time, no bridge, no Refresh",
          calls["refresh"] == 0 and not cent_dirs() and all([r[t]["pill"], r[t]["chk"]] == saved["rows"][t] for t in r),
          {t: ([r[t]["pill"], r[t]["chk"]], saved["rows"][t]) for t in r})
    shot("3_closed_after_restart.png")
    # make sure the fresh check lands in a later minute, so the check time visibly changes
    wait(lambda: last_used_text(time.time()) != last_used_text(saved["checked"][A]) and time.time() - saved["checked"][A] > 65, 80)
    tL = time.time()
    page.items[prof[A].directory].action.click()
    ok = wait(lambda: prof[A].data_dir in cent_dirs() and is_open(A), 90)
    pump(2)
    check("(d) Launch from A's Closed row opens A's profile dir", ok and cent_dirs() == {prof[A].data_dir}, {"dirs": sorted(cent_dirs()), "want": prof[A].data_dir})
    ok = wait(lambda: ctl.usage.get(A).get("checked", 0) > tL, 180)
    check("(d) fresh bridge reading from A's own bridge (tag.json = A in the launched dir)", ok and ident(A) and cent_dirs() == {prof[A].data_dir},
          {"tag_json": tagjson(A), "log": log_has(A), "reading": ctl.usage.get(A)})
    page.set_tab("open"); pump(2)
    card_new = card_text(A)
    shot("4a_open_card_relaunch.png")
    close_browser(A)
    page.set_tab("closed")
    wait(lambda: rows().get(A, {}).get("chk") not in (None, "", saved["rows"][A][1]), 15)
    pump(2)
    r = rows()
    ev = {"A_now": [r[A]["pill"], r[A]["chk"]], "A_before": saved["rows"][A], "card_new": card_new, "B": [r[B]["pill"], r[B]["chk"]]}
    check("(d) after closing again: A's saved value + check time updated to the fresh reading",
          r[A]["pill"] == expect_pill(A) and r[A]["chk"] == "Checked " + last_used_text(ctl.usage.get(A)["checked"]) and r[A]["chk"] != saved["rows"][A][1]
          and card_new.replace(" \u2022 ", " \u00b7 ").replace(" left", "") == r[A]["pill"], ev)
    check("B unchanged", [r[B]["pill"], r[B]["chk"]] == saved["rows"][B], ev)
    shot("4_closed_after_relaunch.png")
    saved["after_relaunch"] = {t: [r[t]["pill"], r[t]["chk"]] for t in r}
    json.dump(saved, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if PHASE == "phase3":
    page.set_tab("closed"); pump(2)
    r = rows()
    check("restart after relaunch: updated A value + check time survived", all([r[t]["pill"], r[t]["chk"]] == saved["after_relaunch"][t] for t in r),
          {t: [r[t]["pill"], r[t]["chk"]] for t in r})
    shot("5_closed_after_second_restart.png")
    before = [r[A]["pill"], r[A]["chk"]]
    ctl.rename(prof[A], "raymond renamed"); pump(2)
    prof = {p.tag: p for p in ctl.profiles}; page.set_tab("closed"); pump(2)
    w = page.items.get(prof[A].directory)
    r2 = rows()
    check("rename: same profile ID keeps its saved reading", prof[A].name == "raymond renamed" and w.name.text() == "raymond renamed" and [r2[A]["pill"], r2[A]["chk"]] == before,
          {"name": w.name.text(), "cell": [r2[A]["pill"], r2[A]["chk"]], "before": before})
    shot("6_closed_after_rename.png")
    ctl.rename(prof[A], ""); pump(1)

kill_cents([PROF])
summ = {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}
print(f"SUMMARY {PHASE} {summ}", flush=True)
os._exit(0)
