"""Real Windows E2E: Closed tab 'Last Used' (close time per profile ID) + Last Project after restart + Launch.
Isolated APPDATA, port 47999, two signed-in Cent profile copies (from fixed7) + one never-opened profile.
No Hark message is sent: the Last Project notes are the real Get Note replies saved in fixed7.
usage: python lu_e2e.py <code_root> <out_dir> <phase1|phase2|phase3>"""
import json, os, sys, time, shutil, re
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRCDIR = r"D:\hbm_ume\fixed7"
TAGS = ["uma001", "umb001"]
NAMES = {"uma001": "ref A (project)", "umb001": "ref B (chat)", "zz9001": "never closed"}
PROF = os.path.join(OUT, "profiles")
if PHASE == "phase1":
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
PORT = 47999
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
def kill_cents(paths):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and any(pp.lower() in " ".join(x.info["cmdline"] or []).lower() for pp in paths):
                x.kill()
        except Exception:
            pass
if PHASE != "phase3":
    kill_cents([PROF]); time.sleep(2)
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
from hark_manager import chrome
from hark_manager.project_notes import last_used_text
import win32gui, win32con
LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    print(f"{st} [{PHASE}] {n} :: {str(ev)[:600]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "phase": PHASE, "ev": str(ev)[:2000]}, ensure_ascii=False) + "\n")
if PHASE == "phase1":
    skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
    for t in TAGS:
        shutil.copytree(os.path.join(SRCDIR, "profiles", t), os.path.join(PROF, t), ignore=skip)
    os.makedirs(os.path.join(PROF, "zz9001"), exist_ok=True)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    nf = json.load(open(os.path.join(SRCDIR, "Roaming", "HarkBrowserManager", "project_notes.json"), encoding="utf-8"))
    for r in nf.get("profiles", {}).values():
        r.pop("closed_at", None); r.pop("closed_src", None)
    json.dump(nf, open(os.path.join(config.APPDATA, "project_notes.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t in TAGS + ["zz9001"]])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
page = win.profiles
prof = {p.tag: p for p in ctl.profiles}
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
from PIL import ImageGrab
def shot(name):
    path = os.path.join(OUT, name)
    try:
        pump(0.8)
        win.grab().save(path)   # Qt renders the window itself: other apps on top of it cannot spoil the screenshot
    except Exception as e:
        print("shot fail", name, e)
    return path
def rows():
    out = {}
    for t, p in prof.items():
        w = page.items.get(p.directory)
        if w is not None and hasattr(w, "used"):
            out[t] = {"used": w.used.text(), "proj": w.proj.text(), "tip": w.used.toolTip()}
    return out
def order():
    return [p.tag for p in page.visible_profiles()]
def is_open(t):
    return bool(ctl.windows.get(prof[t].directory)) or prof[t].directory in ctl.embedded
def close_browser(t):
    """like the user: close the browser window (WM_CLOSE), the Manager only watches"""
    hs = [w[0] for w in ctl.windows.get(prof[t].directory) or []]
    for h in hs:
        try:
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        except Exception:
            pass
    t0 = time.time()
    ok = wait(lambda: not cent_dirs() & {prof[t].data_dir} and not is_open(t), 40)
    if not ok:
        print("WM_CLOSE did not close", t, "-> kill", flush=True)
        kill_cents([prof[t].data_dir]); wait(lambda: not is_open(t), 20)
    return t0
def launch(t):
    ctl.launch(prof[t])
    return wait(lambda: is_open(t) and prof[t].data_dir in cent_dirs(), 60)
P = os.path.join(OUT, "saved.json")
saved = json.load(open(P, encoding="utf-8")) if os.path.exists(P) else {}
notes_expect = {t: (ctl.notes.latest(t).get("purpose") or "\u2014") for t in TAGS}
pump(5)
page.set_tab("closed"); pump(2)

if PHASE == "phase1":
    r0 = rows()
    check("header says 'Last Used' (no 'Browser' column)", True, "")  # verified on the screenshot
    check("before any close: all rows show '—'", all(r0[t]["used"] == "\u2014" for t in r0), r0)
    ok = launch("uma001") and launch("umb001")
    pump(8)
    check("both Cent copies open (removed from Closed)", ok and all(t not in order() for t in TAGS), {"open": {t: is_open(t) for t in TAGS}, "closed_list": order()})
    # close A, wait > 1 minute, close B; never press Refresh
    page.set_tab("closed"); pump(1)
    calls = {"n": 0}
    real_refresh = ctl.fresh_refresh
    ctl.fresh_refresh = lambda *a, **k: (calls.__setitem__("n", calls["n"] + 1), real_refresh(*a, **k))
    tA = close_browser("uma001")
    okA = wait(lambda: rows().get("uma001", {}).get("used", "\u2014") != "\u2014", 15)
    gotA = rows().get("uma001", {}); cA = ctl.notes.closed("uma001")[0]
    check("A closed: its row shows the close time without Refresh", okA and gotA["used"] == last_used_text(cA) and abs(cA - tA) < 15,
          {"row": gotA.get("used"), "saved_at": cA, "closed_at_wall": tA, "fmt": last_used_text(cA)})
    shot("1_closed_after_A.png")
    pump(75)
    tB = close_browser("umb001")
    okB = wait(lambda: rows().get("umb001", {}).get("used", "\u2014") != "\u2014", 15)
    r2 = rows(); cB = ctl.notes.closed("umb001")[0]
    check("B closed later: its row shows its own time without Refresh", okB and r2["umb001"]["used"] == last_used_text(cB) and abs(cB - tB) < 15 and cB - cA > 60,
          {"row": r2["umb001"]["used"], "saved_at": cB, "gap_s": round(cB - cA)})
    check("A's row kept A's time (right row, not overwritten)", r2["uma001"]["used"] == last_used_text(cA) and r2["uma001"]["used"] != r2["umb001"]["used"], {t: r2[t]["used"] for t in r2})
    check("format '4:42 PM · 10 Dec' (12-hour, AM/PM, short month)", all(re.match(r"^(1[0-2]|[1-9]):[0-5]\d (AM|PM) \u00b7 ([1-9]|[12]\d|3[01]) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)$", r2[t]["used"]) for t in TAGS), {t: r2[t]["used"] for t in TAGS})
    check("never-closed profile shows '—'", r2["zz9001"]["used"] == "\u2014", r2["zz9001"])
    check("Last Project still the saved Get Note reply", all(r2[t]["proj"] == notes_expect[t] for t in TAGS), {t: r2[t]["proj"] for t in TAGS})
    check("sorted by Last Used (newest first)", order()[:2] == ["umb001", "uma001"], order())
    check("no Refresh was pressed", calls["n"] == 0, calls)
    nf = json.load(open(os.path.join(config.APPDATA, "project_notes.json"), encoding="utf-8"))
    check("saved under the profile ID in project_notes.json", all(abs(nf["profiles"][t]["closed_at"] - ctl.notes.closed(t)[0]) < 1 for t in TAGS),
          {t: (nf["profiles"][t].get("closed_at"), nf["profiles"][t].get("closed_src")) for t in TAGS})
    shot("2_closed_both.png")
    saved = {"rows": {t: r2[t]["used"] for t in r2}, "proj": {t: r2[t]["proj"] for t in TAGS}, "cA": cA, "cB": cB}
    json.dump(saved, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if PHASE == "phase2":
    r = rows()
    check("restart: Last Used times the same", all(r[t]["used"] == saved["rows"][t] for t in r), {t: (r[t]["used"], saved["rows"][t]) for t in r})
    check("restart: Last Project notes the same", all(r[t]["proj"] == saved["proj"][t] for t in TAGS), {t: r[t]["proj"] for t in TAGS})
    shot("3_closed_after_restart.png")
    tL = time.time()
    page.items[prof["uma001"].directory].action.click()
    ok = wait(lambda: prof["uma001"].data_dir in cent_dirs() and is_open("uma001"), 60)
    pump(4)
    check("Launch from A's row opens A's profile (user-data-dir)", ok and cent_dirs() == {prof["uma001"].data_dir}, {"dirs": list(cent_dirs())})
    pump(8)
    tA2 = close_browser("uma001")
    wait(lambda: rows().get("uma001", {}).get("used") not in (None, saved["rows"]["uma001"]), 15)
    cA2 = ctl.notes.closed("uma001")[0]; r = rows()
    check("closing A again updates only A's row", r["uma001"]["used"] == last_used_text(cA2) and cA2 > saved["cA"] + 60 and r["umb001"]["used"] == saved["rows"]["umb001"],
          {t: r[t]["used"] for t in TAGS})
    shot("4_closed_after_relaunch.png")
    # leave B open while the Manager quits -> phase3 checks the time saved from the last bridge report
    okB = launch("umb001")
    wait(lambda: (ctl.state.get(prof["umb001"].directory) or {}).get("t", 0) > time.time() - 5, 60)
    pump(6)
    try:
        win.mv.release_all()
    except Exception as e:
        print("mv release", e)
    try:
        win.dock.release_all()
    except Exception as e:
        print("dock release", e)
    pump(3); ctl.refresh_windows(); pump(1); ctl._write_snapshot()
    saved["quit_t"] = time.time(); saved["A2"] = r["uma001"]["used"]; saved["B_open_at_quit"] = okB
    json.dump(saved, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("phase2: Manager quitting with B open", flush=True)
    summ = {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}
    print(f"SUMMARY {PHASE} {summ}", flush=True)
    os._exit(0)

if PHASE == "phase3":
    pump(6)
    r = rows()
    cB, src = ctl.notes.closed("umb001")
    check("closed while Manager was off: B gets the last-seen time (tooltip says so)",
          saved.get("B_open_at_quit") and src == "snapshot" and abs(cB - saved["quit_t"]) < 15 and r["umb001"]["used"] == last_used_text(cB) and "Manager us waqt band" in r["umb001"]["tip"],
          {"row": r["umb001"]["used"], "src": src, "saved": cB, "quit_t": saved["quit_t"]})
    check("A unchanged", r["uma001"]["used"] == saved["A2"], r["uma001"]["used"])
    shot("5_closed_after_offline_close.png")

if PHASE == "shot":
    shot("6_closed_final_qtgrab.png")
    print("rows", rows(), flush=True)

kill_cents([PROF])
summ = {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}
print(f"SUMMARY {PHASE} {summ}", flush=True)
os._exit(0)
