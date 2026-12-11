"""v1.0.20 real e2e: Delete of a closed profile whose Cent still runs in the background (no window).
Everything isolated: its own APPDATA / LOCALAPPDATA, Multi-View settings in an .ini (HBM_QSETTINGS_INI), its own
bridge port, throwaway Cent profile folders inside the test's own BrowserProfiles. Three test Cent instances are
started: 'bgA' (no window, background only), 'otherB' (no window, an unrelated test profile that must stay
untouched) and 'openC' (a real window). Only processes of these test user-data-dirs are ever killed.
usage: python tests/delete_background_e2e.py <code_root> <out_dir> [port]"""
import json, os, shutil, subprocess, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT = sys.argv[1]
OUT = sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 47986
assert "hbm20_test" in OUT.lower(), "isolated test dir only"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview.ini")
os.environ["HBM_MUTE_SOUND"] = "1"
sys.path.insert(0, ROOT)
R = []


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:500]}", flush=True)


import psutil
from hark_manager import config, multiselect as ms
assert PORT != 47823
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
TROOT = os.path.join(OUT, "tool", "BrowserProfiles")
os.makedirs(TROOT)
config.browser_profiles_dir = lambda: TROOT
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
check("APPDATA isolated (not the live HarkBrowserManager)", config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA)

recs = []
for i, nm in enumerate(["bgA", "otherB", "openC"]):
    dd = os.path.join(TROOT, f"{nm}_{i:06d}")
    os.makedirs(dd)
    recs.append({"id": f"e2e{i:03d}", "name": nm, "exe": CENT, "data_dir": dd, "created": time.time(), "tagged": True})
DIRS = {r["name"]: r["data_dir"] for r in recs}
os.makedirs(config.APPDATA, exist_ok=True)
stt = dict(config.DEFAULTS)
stt.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, managed_profiles=recs,
           aliases={}, hidden_profiles=[])
json.dump(stt, open(config.SETTINGS_PATH, "w"))

BASE = ["--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-background-networking"]
started = []


def launch(name, args):
    pr = subprocess.Popen([CENT, f"--user-data-dir={DIRS[name]}"] + BASE + args)
    started.append(pr.pid)
    return pr


def tree(name):
    return ms.pid_tree(ms.snapshot(), DIRS[name], CENT)[0]


def wait_tree(name, t=20):
    e = time.time() + t
    while time.time() < e:
        if tree(name):
            return True
        time.sleep(0.5)
    return False


mode = {}
for nm in ("bgA", "otherB"):
    launch(nm, ["--no-startup-window"])
launch("openC", ["--new-window", "--window-position=40,40", "--window-size=520,380", "about:blank"])
time.sleep(8)
for nm in ("bgA", "otherB"):
    if tree(nm):
        mode[nm] = "--no-startup-window"
    else:                       # Cent exited with no window: keep a windowless headless instance of it instead
        launch(nm, ["--headless=new", "--remote-debugging-port=0", "about:blank"])
        mode[nm] = "--headless=new" if wait_tree(nm) else "FAILED"
wait_tree("openC")
time.sleep(2)
pb_before = tree("otherB")
pc_before = tree("openC")
pa_before = tree("bgA")
print("launch modes", mode, "pids", {"bgA": sorted(pa_before), "otherB": sorted(pb_before), "openC": sorted(pc_before)}, flush=True)
check("test Cent bgA runs in the background (no window)", pa_before and not ms.visible_window_pids(pa_before), (mode.get("bgA"), sorted(pa_before)))
check("test Cent otherB runs in the background (no window)", pb_before and not ms.visible_window_pids(pb_before), (mode.get("otherB"), sorted(pb_before)))
check("test Cent openC has a visible window", bool(ms.visible_window_pids(pc_before)), sorted(pc_before))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
app = QApplication(sys.argv)
from hark_manager import core
from hark_manager.ui import style, pages
ctl = core.Controller(); style.apply_theme("light")
ctl.t_windows.stop()
ctl.refresh_windows()
P = {r["name"]: ctl.profile("hbm:" + r["id"]) for r in recs}
page = pages.ProfilesPage(ctl)
page.setAttribute(Qt.WA_DontShowOnScreen, True)
page.resize(1200, 800); page.show()


def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.02)
pump(0.5)
st = {n: ctl.profile_state(P[n]) for n in P}
check("controller: bgA reported background-only", st["bgA"] == ms.BACKGROUND, st)
check("controller: otherB reported background-only", st["otherB"] == ms.BACKGROUND, st)
check("controller: openC reported open", st["openC"] == ms.OPEN, (st, bool(ctl.windows.get(P["openC"].directory))))
page.set_tab("closed"); pump()
check("bgA is on the Closed tab (no window seen)", P["bgA"].directory in page.sel.order, [ctl.profile(k).name for k in page.sel.order])
dlg = page.confirm_delete([P["bgA"].directory]); pump()
check("dialog: bgA deletable, Delete enabled, background note shown", dlg.delete.isEnabled() and dlg.bg_note is not None
      and ms.BG_NOTE in dlg.bg_note.text(), (dlg.delete.text(), dlg.bg_note and dlg.bg_note.text()))
dlg.cancel.click(); pump()
dlg = page.confirm_delete([P["openC"].directory]); pump()
check("dialog: open profile -> 'Nothing can be deleted', Delete disabled, reason + Stop Browser hint",
      not dlg.delete.isEnabled() and dlg.refused_lbl is not None and ms.RUNNING_WHY in dlg.refused_lbl.text()
      and dlg.help_lbl is not None and "Stop Browser" in dlg.help_lbl.text(), dlg.help_lbl and dlg.help_lbl.text())
dlg.cancel.click(); pump()
got = {}
ctl.delete_done.connect(lambda d, r: got.update(done=d, refused=r))
t0 = time.time()
ctl.delete_profiles([P["bgA"].directory, P["openC"].directory])
e = time.time() + 40
while time.time() < e and "done" not in got:
    pump(0.2)
el = round(time.time() - t0, 1)
done = [x["name"] for x in got.get("done", [])]
refused = {x["name"]: x["why"] for x in got.get("refused", [])}
check("delete: bgA deleted (its background Cent ended first)", done == ["bgA"], (done, refused, f"{el}s"))
check("delete: bgA folder gone from disk", not os.path.exists(DIRS["bgA"]), DIRS["bgA"])
check("delete: bgA processes gone", not tree("bgA") and not any(psutil.pid_exists(x) for x in pa_before), sorted(tree("bgA")))
check("delete: openC refused 'running: Stop it first', folder + window kept", refused.get("openC") == ms.RUNNING_WHY
      and os.path.isdir(DIRS["openC"]) and tree("openC") >= {x for x in pc_before if psutil.pid_exists(x)} and ms.visible_window_pids(tree("openC")), refused)
alive_b = {x for x in pb_before if psutil.pid_exists(x)}
check("unrelated otherB Cent untouched (all its PIDs alive, folder kept)", alive_b == set(pb_before) and os.path.isdir(DIRS["otherB"]), (sorted(pb_before), sorted(alive_b)))
sj = json.load(open(config.SETTINGS_PATH))
check("settings: only bgA removed", sorted(m["name"] for m in sj["managed_profiles"]) == ["openC", "otherB"], [m["name"] for m in sj["managed_profiles"]])
log = open(os.path.join(config.APPDATA, "app.log"), encoding="utf-8", errors="replace").read() if os.path.exists(os.path.join(config.APPDATA, "app.log")) else ""
print("log tail:", "\n".join(l for l in log.splitlines() if "delete" in l)[-800:], flush=True)

# cleanup: only this test's own user-data-dirs
for nm in ("otherB", "openC", "bgA"):
    for x in sorted(tree(nm)):
        try:
            psutil.Process(x).kill()
        except Exception:
            pass
time.sleep(3)
check("cleanup: no test Cent left", not any(tree(n) for n in DIRS), {n: sorted(tree(n)) for n in DIRS})
ctl.bridge.stop()
try:
    ctl.bridge.server.server_close()
except Exception:
    pass
shutil.rmtree(TROOT, ignore_errors=True)
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
os._exit(0 if all(R) else 1)
