"""v1.0.29 Update from GitHub unit tests: version compare, version.py parsing, finding the synced GitHub folder (EXE next
to BrowserProfiles, or dist\\), the GitHub check against a local bare repo (newer / same / older / no branch / no
remote), the status file, the clean environment for the detached updater (nothing from the one-file EXE's unpack
folder), the updater's safety rules (local edits / diverged -> nothing changed) on a throwaway clone, and the PC /
phone texts (English). usage: python tests/test_updater.py [code_root]"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_upd_ut_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ["HBM_KEYRING_SERVICE"] = "HBM29_UNIT_TEST_upd"
sys.path.insert(0, ROOT)
from hark_manager import updater as up       # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


# ---------- versions ----------
check("parse_version", up.parse_version("1.0.29-getnote") == (1, 0, 29) and up.parse_version("v1.2") == (1, 2, 0)
      and up.parse_version("junk") == () and up.parse_version("") == ())
table = [("1.0.30-getnote", "1.0.29-getnote", True), ("1.0.29-getnote", "1.0.29-getnote", False), ("1.0.29", "1.0.29-getnote", False),
         ("1.0.28-getnote", "1.0.29-getnote", False), ("1.0.100", "1.0.99-getnote", True), ("1.1.0", "1.0.99", True),
         ("v1.0.30", "1.0.29", True), ("", "1.0.29", False), ("1.0.30", "", False), ("garbage", "1.0.1", False)]
bad = [(a, b, w) for a, b, w in table if up.is_newer(a, b) != w]
check("is_newer: only a higher number counts (suffix ignored, 100 > 99, junk never newer)", not bad, bad)
check("read_app_version", up.read_app_version('"""x"""\nimport os\n\nAPP_VERSION = "1.0.30-getnote"\n') == "1.0.30-getnote"
      and up.read_app_version("nothing") == "")
cur = up.read_app_version(open(os.path.join(ROOT, "hark_manager", "version.py"), encoding="utf-8").read())
check("this code's version.py is 1.0.36-getnote", cur == "1.0.36-getnote", cur)


# ---------- find_repo ----------
def mk_repo(d):
    os.makedirs(os.path.join(d, ".git"), exist_ok=True)
    os.makedirs(os.path.join(d, "hark_manager"), exist_ok=True)
    for f in ("run.py", "build.bat"):
        open(os.path.join(d, f), "w").close()


rp = os.path.join(TMP, "Hark Browser Manager")
mk_repo(rp)
os.makedirs(os.path.join(rp, "dist"))
os.makedirs(os.path.join(rp, "BrowserProfiles"))
check("find_repo: the EXE next to BrowserProfiles in the synced folder (the README layout)", up.find_repo(rp) == os.path.normpath(rp))
check("find_repo: an EXE run from dist\\ -> the folder above", up.find_repo(os.path.join(rp, "dist")) == os.path.normpath(rp))
check("find_repo: an EXE copied elsewhere -> '' (no updates)", up.find_repo(os.path.join(TMP, "elsewhere")) == "")
check("find_repo: override", up.find_repo(os.path.join(TMP, "elsewhere"), rp) == os.path.normpath(rp))


# ---------- check_remote against a local bare repo ----------
def g(cwd, *a):
    r = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()


def write(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


G = os.path.join(TMP, "git")
os.makedirs(G)
bare = os.path.join(G, "origin.git")
g(G, "init", "-q", "--bare", "-b", "step1-cent-team", bare)
seed = os.path.join(G, "seed")
g(G, "clone", "-q", bare, seed)
g(seed, "checkout", "-q", "-b", "step1-cent-team")
for k, v in (("user.email", "t@t"), ("user.name", "t"), ("core.autocrlf", "false")):
    g(seed, "config", k, v)
write(os.path.join(seed, "hark_manager", "version.py"), 'APP_VERSION = "1.0.29-getnote"\n')
for f in ("run.py", "build.bat", "requirements.txt"):
    write(os.path.join(seed, f), "x\n")
g(seed, "add", "-A")
g(seed, "commit", "-q", "-m", "v29")
g(seed, "push", "-q", "origin", "step1-cent-team")
app = os.path.join(G, "app")
g(G, "clone", "-q", "-b", "step1-cent-team", bare, app)
r = up.check_remote(app, "1.0.29-getnote")
check("check: GitHub has the same version -> no update", not r["available"] and r["latest"] == "1.0.29-getnote" and not r["error"]
      and r["branch"] == "step1-cent-team", r)
write(os.path.join(seed, "hark_manager", "version.py"), 'APP_VERSION = "1.0.30-getnote"\n')
g(seed, "commit", "-qam", "v30")
g(seed, "push", "-q", "origin", "step1-cent-team")
r = up.check_remote(app, "1.0.29-getnote")
check("check: a newer commit on GitHub -> 'New update available: v1.0.30-getnote' (version.py fetched, not pulled)",
      r["available"] and r["latest"] == "1.0.30-getnote" and len(r["sha"]) == 7 and not r["error"]
      and up.read_app_version(open(os.path.join(app, "hark_manager", "version.py")).read()) == "1.0.29-getnote", r)
r = up.check_remote(app, "1.0.31-getnote")
check("check: running a newer version than GitHub -> no update", not r["available"], r)
r = up.check_remote(app, "1.0.29-getnote", branch="no-such-branch")
check("check: missing branch -> a clear error, no update", not r["available"] and r["error"], r)
g(app, "remote", "set-url", "origin", os.path.join(G, "gone.git"))
r = up.check_remote(app, "1.0.29-getnote")
check("check: GitHub unreachable -> 'Couldn't reach GitHub' error", not r["available"] and "Couldn't reach GitHub" in r["error"], r)
g(app, "remote", "set-url", "origin", bare)
check("check: no folder -> error", up.check_remote("", "1.0.29")["error"].startswith("No GitHub folder"))

# ---------- status file ----------
sp = os.path.join(up.update_dir(os.environ["LOCALAPPDATA"]), "status.json")
up.write_status(sp, {"state": "building", "msg": "x"})
check("status file round trip (in LOCALAPPDATA\\…\\update, not APPDATA)", up.read_status(sp) == {"state": "building", "msg": "x"}
      and os.environ["APPDATA"] not in sp)
check("missing / broken status -> {}", up.read_status(os.path.join(TMP, "none.json")) == {})
check("steps: pulling 1, installing 2, building 3, closing/restarting 4, done 5",
      [up.step_no(s) for s in ("pulling", "installing", "building", "closing", "restarting", "done", "idle")] == [1, 2, 3, 4, 4, 5, 0])

# ---------- v1.0.31 Update mode + steps ----------
check("mode: a source run (not frozen) is always Source, whatever the setting",
      [up.resolve_mode(False, m) for m in ("auto", "source", "", None, "junk")] == ["source"] * 5)
check("mode: an EXE run is EXE on Auto (default / unknown setting), Source when Update mode = Source",
      [up.resolve_mode(True, m) for m in ("auto", "", None, "junk", "source")] == ["exe", "exe", "exe", "exe", "source"])
check("Update mode choices (English): Auto default, Source no build",
      up.UPDATE_MODES == [("auto", "Auto (source: restart only, EXE: rebuild)"), ("source", "Source: sync + restart (no build)")]
      and up.norm_mode_setting("x") == "auto")
check("steps: source = Pull / Install / Restart (no Build), EXE = Pull / Install / Build / Restart",
      up.steps_for("source") == ["Pull", "Install", "Restart"] and up.steps_for("exe") == ["Pull", "Install", "Build", "Restart"])
check("source step numbers: pulling 1, installing 2, closing/restarting 3, done 4; building is no step",
      [up.step_no(s, "source") for s in ("pulling", "installing", "building", "closing", "restarting", "done", "idle")] == [1, 2, 0, 3, 3, 4, 0])
check("mode texts", up.MODE_TEXT["source"] == "Source mode: sync + restart, no build" and "rebuild" in up.MODE_TEXT["exe"])

# ---------- v1.0.31 the updater restarts a source run exactly like RUN_HARK_MANAGER.bat ----------
import importlib.util   # noqa: E402
spec = importlib.util.spec_from_file_location("hbm_runner_ut", os.path.join(ROOT, "hark_manager", "update_runner.py"))
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)
fake = os.path.join(TMP, "Py312")
os.makedirs(fake)
for f in ("python.exe", "pythonw.exe"):
    open(os.path.join(fake, f), "w").close()
fake2 = os.path.join(TMP, "venv_nopyw")
os.makedirs(fake2)
open(os.path.join(fake2, "python.exe"), "w").close()
cases = [(os.path.join(fake, "python.exe"), rp), (os.path.join(fake2, "python.exe"), rp), (sys.executable, rp)]
same = [(up.source_launch(r_, p_), rn.source_launch(r_, p_)) for p_, r_ in cases]
check("source launch: updater.py and update_runner.py agree (same command, same folder)", all(a == b for a, b in same), same)
cmd, cwd = up.source_launch(rp, os.path.join(fake, "python.exe"))
check("source launch: pythonw.exe next to the same python.exe (no console), <folder>\\run.py, working dir = the folder",
      cmd == [os.path.join(fake, "pythonw.exe"), os.path.join(rp, "run.py")] and cwd == rp, (cmd, cwd))
check("source launch: no pythonw.exe -> python.exe (RUN_HARK_MANAGER.bat's fallback)",
      up.source_launch(rp, os.path.join(fake2, "python.exe"))[0][0] == os.path.join(fake2, "python.exe"))
run_bat = open(os.path.join(ROOT, "RUN_HARK_MANAGER.bat"), encoding="utf-8", errors="replace").read()
check("RUN_HARK_MANAGER.bat starts it the same way: cd /d its folder, PYW = python.exe -> pythonw.exe, start pythonw run.py, else python",
      'cd /d "%~dp0"' in run_bat and 'set "PYW=%PY:python.exe=pythonw.exe%"' in run_bat
      and 'start "" "%PYW%" "%~dp0run.py"' in run_bat and 'start "" "%PY%" "%~dp0run.py"' in run_bat
      and "-m pip install" in run_bat and "requirements.txt" in run_bat)
sync_bat = open(os.path.join(ROOT, "SYNC_FROM_GITHUB.bat"), encoding="utf-8", errors="replace").read()
check("SYNC_FROM_GITHUB.bat launches through RUN_HARK_MANAGER.bat (one launch command everywhere)",
      'call "%cd%\\RUN_HARK_MANAGER.bat"' in sync_bat)
check("find_python in a source run = the Python running the Manager (python.exe for pythonw.exe; same venv)",
      os.path.normcase(os.path.dirname(up.find_python())) == os.path.normcase(os.path.dirname(sys.executable)))
check("pid_alive: this process yes, a dead pid no", up.pid_alive(os.getpid()) and not up.pid_alive(4_000_000))

# ---------- clean environment for the updater / the new EXE ----------
mei = r"C:\Users\x\AppData\Local\Temp\_MEI12345"
env = up.clean_env({"PATH": mei + r";C:\Windows;" + mei + r"\PySide6", "_PYI_APPLICATION_HOME_DIR": mei, "_MEIPASS2": mei, "_PYI_PARENT_PROCESS_LEVEL": "1",
                    "TCL_LIBRARY": mei + r"\tcl", "QT_PLUGIN_PATH": mei + r"\PySide6\plugins", "APPDATA": r"C:\A", "HBM_INSTANCE": "t"},
                   meipass=mei)
check("clean_env: PyInstaller unpack-folder vars removed, PATH keeps all but the unpack-folder entries, PYINSTALLER_RESET_ENVIRONMENT=1",
      env == {"PATH": r"C:\Windows", "APPDATA": r"C:\A", "HBM_INSTANCE": "t", "PYINSTALLER_RESET_ENVIRONMENT": "1", "GIT_TERMINAL_PROMPT": "0"}, env)

# ---------- the runner's safety rules, on a throwaway clone ----------
RUN = os.path.join(ROOT, "hark_manager", "update_runner.py")


def runner(repo, tag):
    ud = os.path.join(TMP, "upd_" + tag)
    os.makedirs(ud)
    job = {"job_id": tag, "repo": repo, "branch": "step1-cent-team", "mode": "source", "exe": "", "python": sys.executable,
           "manager_pid": 4_000_000, "pipe": "HarkBrowserManager-ut-none", "status": os.path.join(ud, "status.json"),
           "log": os.path.join(ud, "update.log"), "from": "1.0.29-getnote", "to": "1.0.30-getnote"}
    jp = os.path.join(ud, "job.json")
    json.dump(job, open(jp, "w"))
    rc = subprocess.run([sys.executable, RUN, jp], capture_output=True, text=True, timeout=120).returncode
    return rc, up.read_status(job["status"]), open(job["log"], encoding="utf-8").read()


head0 = g(app, "rev-parse", "HEAD")
write(os.path.join(app, "run.py"), "local edit\n")
rc, st, lg = runner(app, "edits")
check("updater: local edits in tracked files -> error, nothing pulled", rc == 1 and st.get("state") == "error"
      and "local edits" in st.get("msg", "") and g(app, "rev-parse", "HEAD") == head0 and st.get("tail"), (rc, st.get("msg")))
g(app, "checkout", "-q", "--", "run.py")
write(os.path.join(app, "extra.txt"), "x\n")
g(app, "add", "extra.txt")
g(app, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "pc only")
head1 = g(app, "rev-parse", "HEAD")
rc, st, lg = runner(app, "diverged")
check("updater: PC commits GitHub doesn't have -> error, nothing changed", rc == 1 and "doesn't have" in st.get("msg", "")
      and g(app, "rev-parse", "HEAD") == head1, (rc, st.get("msg")))
g(app, "reset", "-q", "--hard", head0)
# pip fails (bad requirements) after the pull: the source goes back to the commit it was on
write(os.path.join(seed, "requirements.txt"), "this-package-does-not-exist-hbm29==9.9.9\n")
g(seed, "commit", "-qam", "bad req")
g(seed, "push", "-q", "origin", "step1-cent-team")
rc, st, lg = runner(app, "pipfail")
check("updater: pip fails after the pull -> error at 'installing', source back on the old commit, restore point kept",
      rc == 1 and "pip could not install" in st.get("msg", "") and g(app, "rev-parse", "HEAD") == head0
      and "backup/before-update-" in g(app, "branch", "--list", "backup/*"), (rc, st.get("msg"), g(app, "rev-parse", "HEAD")[:7]))
check("updater log has each step + the failing command output", "STATE pulling" in lg and "STATE installing" in lg and "pip" in lg)
check("the old Manager was never asked to close (failure before step 4)", "STATE closing" not in lg and st.get("quit") is False)
check("source mode: no Build step in the updater (no 'STATE building', steps Pull / Install / Restart in status.json)",
      "STATE building" not in lg and st.get("steps") == ["Pull", "Install", "Restart"] and "no build" in lg, (st.get("steps"), lg[-400:]))
# v1.0.31: a commit whose code does not even compile stops before the Manager is closed
write(os.path.join(seed, "requirements.txt"), "# nothing to install\n")
write(os.path.join(seed, "hark_manager", "broken.py"), "def oops(:\n    pass\n")
g(seed, "add", "-A")
g(seed, "commit", "-qm", "syntax error")
g(seed, "push", "-q", "origin", "step1-cent-team")
rc, st, lg = runner(app, "syntax")
check("updater: a syntax error in the new commit -> 'Python error' before closing, source back on the old commit",
      rc == 1 and "Python error" in st.get("msg", "") and g(app, "rev-parse", "HEAD") == head0 and "STATE closing" not in lg
      and "broken.py" in "\n".join(st.get("tail") or []), (rc, st.get("msg"), st.get("tail")))

# ---------- texts ----------
from hark_manager.ui import update_ui as uu     # noqa: E402

# ---------- v1.0.31 UpdateManager: mode from the run type + the setting ----------
os.environ["HBM_UPDATE_FIRST_S"] = "99999"
from PySide6.QtCore import QCoreApplication     # noqa: E402
qapp = QCoreApplication.instance() or QCoreApplication([])
from hark_manager import update_mgr             # noqa: E402


class FakeSettings(dict):
    saved = 0

    def save(self):
        FakeSettings.saved += 1


class FakeCtl:
    def __init__(self, s):
        self.settings = FakeSettings(s)


um = update_mgr.UpdateManager(FakeCtl({"update_check": False}))
inf = um.info()
check("source run (python run.py): Update mode Auto -> mode source, steps Pull / Install / Restart, mode text on PC + phone",
      um.frozen is False and inf["mode"] == "source" and inf["steps"] == ["Pull", "Install", "Restart"] and inf["mode_setting"] == "auto"
      and inf["mode_text"] == "Source mode: sync + restart, no build", inf)
um.frozen = True
check("EXE run on Auto -> mode exe, 4 steps (the v1.0.29 rebuild)", um.info()["mode"] == "exe" and len(um.info()["steps"]) == 4)
um.set_mode("source")
check("Update mode = Source (saved) -> an EXE run also syncs + restarts with no build",
      um.ctl.settings["update_mode"] == "source" and FakeSettings.saved == 1 and um.info()["mode"] == "source")
um.set_mode("auto")
um.frozen = False
um.status = {"state": "installing", "mode": "source", "runner_pid": os.getpid(), "t": 0, "to": "1.0.31"}
inf = um.info()
check("while a source update runs: step 2 of 3, notice 'step 2/3'", inf["step"] == 2 and uu.notice_text(inf, True) == "Updating… step 2/3", inf)
um.status = {"state": "restarting", "mode": "source", "runner_pid": os.getpid(), "t": 0}
check("restarting = step 3 of 3 in source mode", um.info()["step"] == 3)
um.status = {}
i = {"state": "idle", "available": True, "latest": "1.0.30-getnote", "current": "1.0.29-getnote", "link_type": "quick", "step": 0}
i_src = dict(i, mode="source")
cs = uu.confirm_text(i_src)
check("PC confirm text in source mode: no EXE build, restarts from source", "no EXE build" in cs and "builds the new EXE" not in cs
      and "builds the new EXE" in uu.confirm_text(dict(i, mode="exe")))
html = open(os.path.join(ROOT, "hark_manager", "phone_web", "index.html"), encoding="utf-8").read()
check("phone page: steps from the update's mode (source: Pull / Install / Restart), mode on the banner + progress",
      'source: ["Pull", "Install", "Restart"]' in html and 'id="updMode"' in html and 'id="updPM"' in html and "no EXE build" in html)
i = {"state": "idle", "available": True, "latest": "1.0.30-getnote", "current": "1.0.29-getnote", "link_type": "quick", "step": 0}
check("PC notice: 'New update available: v1.0.30-getnote' / short '⬆ Update: v1.0.30'",
      uu.notice_text(i) == "New update available: v1.0.30-getnote" and uu.notice_text(i, True) == "⬆ Update: v1.0.30")
check("PC notice while updating / failed / none", uu.notice_text(dict(i, state="building", step=3, step_text="building the EXE")) == "Updating… building the EXE"
      and uu.notice_text(dict(i, state="error")) == "Update failed: see Settings" and uu.notice_text(dict(i, available=False)) == "")
ct = uu.confirm_text(i)
check("PC confirm text names both versions and warns about the Quick link", "v1.0.29-getnote to v1.0.30-getnote" in ct and "Quick link" in ct
      and "Quick link" not in uu.confirm_text(dict(i, link_type="ngrok")))
txt = " ".join(list(up.STATE_TEXT.values()) + [ct, cs, uu.notice_text(i)] + [t for _, t in up.UPDATE_MODES] + list(up.MODE_TEXT.values())).lower().split()
check("update texts are English (no Roman Urdu)", not any(w in txt for w in ("karein", "nahi", "hai", "mein", "raha", "ho")))

shutil.rmtree(TMP, ignore_errors=True)
print(f"SUMMARY {sum(R)} PASS / {len(R) - sum(R)} FAIL")
sys.exit(0 if all(R) else 1)
