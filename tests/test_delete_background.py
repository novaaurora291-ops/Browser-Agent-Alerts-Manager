"""v1.0.20 unit tests: Delete of a CLOSED profile whose Cent still has leftover background processes (no window).
plan_delete classification open / background / closed with fake process snapshots, end_tree kills ONLY the target
user-data-dir's tree (never another Cent profile / personal Chrome), retry once, delete_folder 'file lock: <path>'
after ~5 s, refused_help lines, the Controller's profile_state (window seen / docked = open, shared user-data-dir =
open) and the Delete dialog (background note, 'Nothing can be deleted' + helpful reason). Isolated APPDATA + bridge
port, page off screen; nothing is launched, nothing real is killed.
usage: python tests/test_delete_background.py <code_root> <out_dir>"""
import json, os, shutil, sys, threading, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.environ.get("TEMP", "/tmp"), "hbm_delbg_ut")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview.ini")
sys.path.insert(0, ROOT)
R = []


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:400]}", flush=True)


from hark_manager import multiselect as ms

CENT = r"C:\Cent\Application\chrome.exe"
root = os.path.join(OUT, "tool", "BrowserProfiles")
A, B, C, D = (os.path.join(root, x) for x in ("bgA", "otherB", "openC", "closedD"))
for d in (A, B, C, D):
    os.makedirs(os.path.join(d, "Default"), exist_ok=True)
    open(os.path.join(d, "Default", "Preferences"), "w").write("{}")
P = lambda pid, ppid, udd=None, typ=None, exe=CENT, name="chrome.exe": {"pid": pid, "ppid": ppid, "name": name, "exe": exe,
    "cmdline": [exe] + ([f"--user-data-dir={udd}"] if udd else []) + ([f"--type={typ}"] if typ else [])}
# A: background only (browser process + crashpad, no window); B: another Cent test profile (untouched);
# C: has a visible window; D: nothing runs; personal Chrome with A's dir must never be counted
SNAP = [P(100, 1, A, "crashpad-handler"), P(101, 1, A), P(102, 101, None, "gpu-process"),
        P(200, 1, B), P(201, 200, B, "renderer"),
        P(300, 1, C), P(301, 300, C, "renderer"),
        P(400, 1, A, exe=r"C:\Program Files\Google\Chrome\Application\chrome.exe")]
WINDOW_PIDS = {300}          # a visible top-level window is owned by C's browser process


def state_of(p, snap=SNAP, seen=()):
    pids, _ = ms.pid_tree(snap, p["data_dir"], CENT)
    return ms.run_state(p["key"] in seen, pids, pids & WINDOW_PIDS)


profs = [{"key": "hbm:A", "tag": "A", "name": "a.freemanjane14", "data_dir": A},
         {"key": "hbm:B", "tag": "B", "name": "other", "data_dir": B},
         {"key": "hbm:C", "tag": "C", "name": "open one", "data_dir": C},
         {"key": "hbm:D", "tag": "D", "name": "closed one", "data_dir": D},
         {"key": "hbm:E", "tag": "E", "name": "docked one", "data_dir": D}]
check("run_state: window seen -> open", ms.run_state(True, set()) == ms.OPEN and ms.run_state(True, {1}) == ms.OPEN)
check("run_state: visible window pid -> open", ms.run_state(False, {1, 2}, {2}) == ms.OPEN)
check("run_state: processes, no window -> background", ms.run_state(False, {1}) == ms.BACKGROUND)
check("run_state: nothing -> closed ''", ms.run_state(False, set()) == "")
ok, refused = ms.plan_delete(profs, [root], lambda p: state_of(p, seen={"hbm:E"}))
oks = {x["tag"]: x for x in ok}
why = {x["tag"]: x["why"] for x in refused}
check("plan: background-only A is deletable, flagged background + note", oks.get("A", {}).get("background") is True
      and oks["A"]["note"] == ms.BG_NOTE, oks.get("A"))
check("plan: closed D deletable without the background flag", "D" in oks and not oks["D"].get("background"), oks.get("D"))
check("plan: background B (other test profile) also only background", oks.get("B", {}).get("background") is True)
check("plan: open (visible window) C refused 'running: Stop it first'", why.get("C") == "running: Stop it first", why)
check("plan: docked / seen window E refused 'running: Stop it first'", why.get("E") == "running: Stop it first", why)
check("plan: legacy running()==True still refused", ms.plan_delete(profs[:1], [root], lambda p: True)[1][0]["why"] == ms.RUNNING_WHY)
check("plan: legacy running()==False -> closed", ms.plan_delete(profs[:1], [root], lambda p: False)[0][0].get("background") is None)
check("plan: Team protection still wins over background", "Team" in ms.plan_delete(profs[:1], [root], lambda p: ms.BACKGROUND, {"A"})[1][0]["why"])
check("plan: outside path still refused even if background", "outside" in ms.plan_delete(
    [dict(profs[0], data_dir=os.path.join(OUT, "elsewhere"))], [root], lambda p: ms.BACKGROUND)[1][0]["why"])
# race: closed seconds ago -> the re-snapshot taken right before deciding has no window and only exiting helpers
racing = [P(100, 1, A, "crashpad-handler")]
check("race: re-snapshot with only an exiting helper -> background (deletable)", ms.plan_delete(profs[:1], [root],
      lambda p: state_of(p, racing))[0][0].get("background") is True)
check("race: re-snapshot with nothing left -> closed", not ms.plan_delete(profs[:1], [root], lambda p: state_of(p, []))[0][0].get("background"))

# ---------------- end_tree: only A's own tree, wait, retry once ----------------
live = {x["pid"]: x for x in SNAP}
killed_calls = []


def fsnap():
    return list(live.values())


def fkill(pid):
    killed_calls.append(pid)
    live.pop(pid, None)
    return True
left, killed = ms.end_tree(A, CENT, snap=fsnap, wait=1.0, kill=fkill)
check("end_tree: A's tree ended, nothing left", left == [] and killed == {100, 101, 102}, (left, sorted(killed)))
check("end_tree: never B, C or personal Chrome", not set(killed_calls) & {200, 201, 300, 301, 400} and {200, 201, 300, 301, 400} <= set(live), killed_calls)
# a stubborn process: first kill ignored, the retry ends it
live2 = {x["pid"]: x for x in [P(500, 1, A), P(200, 1, B)]}
tries = []


def stubborn(pid):
    tries.append(pid)
    if tries.count(pid) >= 2:
        live2.pop(pid, None)
    return True
t0 = time.time()
left, killed = ms.end_tree(A, CENT, snap=lambda: list(live2.values()), wait=0.6, kill=stubborn)
check("end_tree: waits, then retries once (stubborn process ended on retry)", left == [] and tries == [500, 500] and 200 in live2, (left, tries))
live3 = {x["pid"]: x for x in [P(600, 1, A)]}
left, killed = ms.end_tree(A, CENT, snap=lambda: list(live3.values()), wait=0.3, kill=lambda pid: False)
check("end_tree: unkillable -> reported still running", left == [600], left)
check("end_tree: nothing running -> no kill", ms.end_tree(D, CENT, snap=lambda: SNAP, wait=0.2, kill=lambda p: (_ for _ in ()).throw(AssertionError("kill"))) == ([], set()))

# ---------------- delete_folder: file lock retry + clear reason ----------------
lk = os.path.join(root, "locked1")
os.makedirs(os.path.join(lk, "Default"))
fp = os.path.join(lk, "Default", "Cookies")
if os.name == "nt":
    import msvcrt, ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    open(fp, "w").write("x")

    def hold():
        return k32.CreateFileW(fp, 0x80000000, 1, None, 3, 0, None)    # GENERIC_READ, FILE_SHARE_READ only (no delete)
    h = hold()
    threading.Timer(2.0, lambda: k32.CloseHandle(h)).start()
    t0 = time.time()
    r = ms.delete_folder(lk, [root], wait=5.0)
    check("delete_folder: a lock released after 2 s -> retried, folder gone", r == "" and not os.path.exists(lk), (r, round(time.time() - t0, 1)))
    os.makedirs(os.path.join(lk, "Default")); open(fp, "w").write("x")
    h = hold()
    t0 = time.time()
    r = ms.delete_folder(lk, [root], wait=2.0)
    el = time.time() - t0
    k32.CloseHandle(h)
    check("delete_folder: still locked -> 'file lock: <path>' (not a vague message)", r.startswith("file lock:") and "Cookies" in r and 1.5 <= el < 6, (r, round(el, 1)))
    check("refused_help for a file lock", any("file" in x for x in ms.refused_help([{"why": r}])))
    shutil.rmtree(lk, ignore_errors=True)
else:
    print("NOTE: file-lock checks need Windows", flush=True)
hl = ms.refused_help([{"why": "running: Stop it first"}, {"why": "running: Stop it first"}, {"why": "part of the Shared Repo Team (x)"}])
check("refused_help: one line per reason kind, Stop Browser hint", len(hl) == 2 and "Stop Browser" in hl[0] and "Team" in hl[1], hl)

# ---------------- Controller + Delete dialog (isolated, off screen) ----------------
try:
    import PySide6  # noqa
    from hark_manager import config
except Exception as e:
    print(f"NOTE: PySide6 missing ({e}); Controller part skipped", flush=True)
    print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
    os._exit(0 if all(R) else 1)
PORT = 47985
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
TROOT = os.path.join(OUT, "tool2", "BrowserProfiles")
config.browser_profiles_dir = lambda: (os.makedirs(TROOT, exist_ok=True), TROOT)[1]
cent = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"   # Controller links profiles to an installed Cent only
if not os.path.isfile(cent):
    print("NOTE: Cent not installed, Controller part skipped", flush=True)
    print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
    os._exit(0 if all(R) else 1)
recs = []
for i, nm in enumerate(["a.freemanjane14", "other", "openone", "twin1", "twin2"]):
    dd = os.path.join(TROOT, f"{nm}_{i:06d}" if not nm.startswith("twin") else "twin_shared")
    os.makedirs(os.path.join(dd, "Default"), exist_ok=True)
    open(os.path.join(dd, "Default", "Preferences"), "w").write("{}")
    recs.append({"id": f"{i:06d}", "name": nm, "exe": cent, "data_dir": dd, "created": time.time(), "tagged": True})
os.makedirs(config.APPDATA, exist_ok=True)
stt = dict(config.DEFAULTS)
stt.update(browser_exe=cent, telegram_enabled=False, desktop_alerts=False, show_previews=False, managed_profiles=recs,
           aliases={}, hidden_profiles=[])
json.dump(stt, open(config.SETTINGS_PATH, "w"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
from hark_manager import core
from hark_manager.ui import style
ctl = core.Controller(); style.apply_theme("light")
ctl.t_windows.stop()
ctl.cent_exe = lambda: cent
_e = time.time() + 0.8            # let the Controller's start-up refresh_windows (singleShot 300 ms) run now, so it
while time.time() < _e:           # cannot wipe the fake ctl.windows set below
    app.processEvents(); time.sleep(0.02)
ctl.refresh_windows = lambda *a, **k: None
byname = {ctl.profile("hbm:" + r["id"]).name: ctl.profile("hbm:" + r["id"]) for r in recs}
pa, pb, pc, pt = byname["a.freemanjane14"], byname["other"], byname["openone"], byname["twin1"]
csnap = [P(10, 1, pa.data_dir, exe=cent), P(11, 10, None, "gpu-process", exe=cent), P(20, 1, pb.data_dir, exe=cent),
         P(30, 1, pc.data_dir, exe=cent), P(40, 1, pt.data_dir, exe=cent)]
ctl.windows = {}
check("controller: closed tab, leftover Cent of its own dir only -> background", ctl.profile_state(pa, csnap) == ms.BACKGROUND)
ctl.windows = {pc.directory: [(1, "x", "", False)]}
check("controller: window seen -> open", ctl.profile_state(pc, csnap) == ms.OPEN and ctl.profile_running(pc))
ctl.embedded[pb.directory] = 12345
check("controller: docked (embedded) -> open", ctl.profile_state(pb, csnap) == ms.OPEN)
ctl.embedded.pop(pb.directory, None); ctl.windows = {}
check("controller: user-data-dir shared with another profile -> treated open (never ended)", ctl.profile_state(pt, csnap) == ms.OPEN)
check("controller: nothing runs -> closed", ctl.profile_state(pa, []) == "")
_snap = ms.snapshot
ms.snapshot = lambda: csnap
ctl.windows = {pc.directory: [(1, "x", "", False)]}
okc, refc = ctl.plan_delete([pa.directory, pc.directory])
check("controller.plan_delete: A background ok, open C refused", [x["key"] for x in okc] == [pa.directory] and okc[0].get("background")
      and refc[0]["key"] == pc.directory and refc[0]["why"] == ms.RUNNING_WHY, (okc, refc))
from hark_manager.ui import pages
from PySide6.QtCore import Qt
page = pages.ProfilesPage(ctl)
page.setAttribute(Qt.WA_DontShowOnScreen, True)
page.resize(1200, 800); page.show()


def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.02)
dlg = page.confirm_delete([pa.directory]); pump()
check("dialog: background profile listed as deletable, Delete enabled", dlg.delete.isEnabled() and "a.freemanjane14" in dlg.names.text()
      and dlg.bg_note is not None and ms.BG_NOTE in dlg.bg_note.text(), (dlg.delete.text(), dlg.bg_note and dlg.bg_note.text()))
dlg.cancel.click(); pump()
dlg = page.confirm_delete([pc.directory]); pump()
check("dialog: only an open profile -> 'Nothing can be deleted', Delete disabled, helpful reason shown",
      not dlg.delete.isEnabled() and dlg.help_lbl is not None and "Stop Browser" in dlg.help_lbl.text()
      and "running: Stop it first" in dlg.refused_lbl.text(), dlg.help_lbl and dlg.help_lbl.text())
dlg.cancel.click(); pump()
# delete_profiles (synchronous): background A is ended via end_tree, then its folder removed; B untouched
ends = []
_end = ms.end_tree
ms.end_tree = lambda dd, exe, **kw: (ends.append(dd), ([], {10, 11}))[1]
ms.snapshot = lambda: ([] if ends else csnap)
got = {}
ctl.delete_done.connect(lambda d, r: got.update(done=d, refused=r))
ctl.delete_profiles([pa.directory, pc.directory], background=False)
pump(0.5)
check("delete_profiles: background A ended first (end_tree on ITS dir only), folder gone", ends == [pa.data_dir] and not os.path.exists(pa.data_dir)
      and [x["key"] for x in got.get("done", [])] == [pa.directory], (ends, got))
check("delete_profiles: open C refused, folder kept; B folder kept", os.path.isdir(pc.data_dir) and os.path.isdir(pb.data_dir)
      and [x["key"] for x in got.get("refused", [])] == [pc.directory])
# race the other way: planned background, but a window shows up before the worker runs -> refused, nothing ended
ends.clear(); ctl.windows = {}
ms.snapshot = lambda: csnap
okb, _ = ctl.plan_delete([pb.directory])
_ps = ctl.profile_state
calls = []
ctl.profile_state = lambda p, snap=None: (calls.append(1), ms.OPEN)[1]
got.clear()
_pd = ctl.plan_delete
ctl.plan_delete = lambda dirs: (okb, [])
ctl.delete_profiles([pb.directory], background=False); pump(0.3)
check("delete_profiles: re-check right before deleting (window appeared) -> refused, nothing ended, folder kept",
      okb and okb[0].get("background") and not ends and os.path.isdir(pb.data_dir) and got.get("refused", [{}])[0].get("why") == ms.RUNNING_WHY, got)
ctl.plan_delete, ctl.profile_state, ms.end_tree, ms.snapshot = _pd, _ps, _end, _snap
ctl.bridge.stop()
try:
    ctl.bridge.server.server_close()
except Exception:
    pass
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
os._exit(0 if all(R) else 1)
