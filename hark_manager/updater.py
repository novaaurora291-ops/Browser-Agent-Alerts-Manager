"""Update from GitHub (v1.0.29), the pure part (no Qt): version compare, finding the synced GitHub folder, the remote
check, the status file the detached updater writes, and starting that updater.

The update itself never runs inside the Manager: hark_manager/update_runner.py (standard library only) is copied to
%LOCALAPPDATA%\\HarkBrowserManager\\update\\ and started as its own hidden process. It does what
SYNC_FROM_GITHUB.bat + build.bat do (fast-forward git pull of the folder's branch, pip install -r requirements.txt,
build.bat into build\\update_dist), then asks this Manager to close, puts the new EXE where the running one is
(the old one kept as <name>.exe.old), starts it and waits until the new version reports in. Any failure: the old
EXE keeps running (or is put back and started again) and the source goes back to the commit it was on.
It never touches BrowserProfiles\\ or %APPDATA%\\HarkBrowserManager (settings, profiles, PIN): only tracked
source files (git), build\\, the EXE and %LOCALAPPDATA%\\HarkBrowserManager\\update\\ (status.json, update.log)."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

STATES = ["pulling", "installing", "building", "closing", "restarting"]       # in order; then done / error
# v1.0.31 Update mode (Settings > Updates): "auto" = a source run (python run.py / RUN_HARK_MANAGER.bat) only syncs and
# restarts from source, an EXE run rebuilds the EXE (the v1.0.29 flow); "source" = always sync + restart from source,
# never build (an EXE run is closed and the Manager comes back from source, the way RUN_HARK_MANAGER.bat starts it).
MODE_AUTO, MODE_SOURCE = "auto", "source"
UPDATE_MODES = [(MODE_AUTO, "Auto (source: restart only, EXE: rebuild)"), (MODE_SOURCE, "Source: sync + restart (no build)")]
STEPS = {"source": ["Pull", "Install", "Restart"], "exe": ["Pull", "Install", "Build", "Restart"]}
MODE_TEXT = {"source": "Source mode: sync + restart, no build", "exe": "EXE mode: sync + rebuild the EXE"}
STATE_TEXT = {"idle": "", "starting": "starting the updater", "pulling": "pulling the update from GitHub",
              "installing": "installing Python packages", "building": "building the EXE",
              "closing": "restarting the Manager", "restarting": "restarting the Manager",
              "done": "done", "error": "failed"}
RUNNING = ("starting", "pulling", "installing", "building", "closing", "restarting")
DEFAULT_BRANCH = "step1-cent-team"
VER_RE = re.compile(r'^\s*APP_VERSION\s*=\s*["\']([^"\']+)["\']', re.M)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------- versions ----------------
def parse_version(v):
    """'v1.0.29-getnote' -> (1, 0, 29). Unknown -> ()."""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", str(v or ""))
    if not m:
        return ()
    t = [int(x) for x in m.group(1).split(".")]
    while len(t) < 3:
        t.append(0)
    return tuple(t)


def is_newer(remote, local):
    """True only when the remote version number is higher (the -getnote suffix does not count)."""
    r, l = parse_version(remote), parse_version(local)
    return bool(r) and bool(l) and r > l


def read_app_version(text):
    m = VER_RE.search(text or "")
    return m.group(1) if m else ""


# ---------------- the GitHub folder ----------------
def is_repo(d):
    return bool(d) and all(os.path.exists(os.path.join(d, x)) for x in (".git", "run.py", "build.bat", "hark_manager"))


def find_repo(tool_dir, override=""):
    """The synced GitHub folder this Manager came from: the EXE's own folder (the README layout: the EXE next to
    BrowserProfiles in the Hark Browser Manager folder), or the folder above dist\\. '' when there is none."""
    cands = [override] if override else []
    cands += [tool_dir]
    if os.path.basename(os.path.normpath(tool_dir or "")).lower() == "dist":
        cands.append(os.path.dirname(os.path.normpath(tool_dir)))
    for d in cands:
        if d and is_repo(d):
            return os.path.normpath(d)
    return ""


def git(repo, *args, timeout=120):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, timeout=timeout, env=env,
                       creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def current_branch(repo):
    rc, out, _ = git(repo, "rev-parse", "--abbrev-ref", "HEAD", timeout=10)
    return out if rc == 0 and out and out != "HEAD" else ""


def check_remote(repo, local_version, branch=""):
    """git fetch the folder's branch, read version.py there. -> dict(latest, sha, available, branch, error)."""
    res = {"latest": "", "sha": "", "available": False, "branch": branch, "error": "", "checked_at": time.time()}
    if not repo:
        res["error"] = "No GitHub folder: updates need the EXE in the synced Hark Browser Manager folder"
        return res
    if shutil.which("git") is None:
        res["error"] = "Git is not installed (https://git-scm.com/download/win)"
        return res
    b = branch or current_branch(repo)
    res["branch"] = b
    if not b:
        res["error"] = "The folder is not on a branch (git checkout step1-cent-team)"
        return res
    try:
        rc, _o, err = git(repo, "fetch", "--quiet", "origin", b, timeout=90)
        if rc != 0:
            res["error"] = "Couldn't reach GitHub (no internet?): " + (err.splitlines()[-1] if err else f"git exit {rc}")[:160]
            return res
        rc, sha, err = git(repo, "rev-parse", f"refs/remotes/origin/{b}", timeout=10)
        if rc != 0:
            res["error"] = f"GitHub has no branch {b}"
            return res
        rc, txt, err = git(repo, "show", f"refs/remotes/origin/{b}:hark_manager/version.py", timeout=10)
        if rc != 0:
            res["error"] = "version.py not found on GitHub"
            return res
    except subprocess.TimeoutExpired:
        res["error"] = "GitHub check timed out (slow internet?)"
        return res
    except OSError as e:
        res["error"] = f"git failed: {e}"
        return res
    res["latest"] = read_app_version(txt)
    res["sha"] = sha[:7]
    res["available"] = is_newer(res["latest"], local_version)
    return res


# ---------------- status file ----------------
def update_dir(local_dir):
    return os.path.join(local_dir, "update")


def read_status(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_status(path, d):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, path)


def pid_alive(pid):
    if not pid:
        return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000 | 0x00100000, False, int(pid))     # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102                # WAIT_TIMEOUT: still running
        finally:
            k.CloseHandle(h)
    except Exception:
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False


def norm_mode_setting(v):
    return v if v in (MODE_AUTO, MODE_SOURCE) else MODE_AUTO


def resolve_mode(frozen, setting=MODE_AUTO):
    """-> 'source' (pull, install, restart from source; no build) or 'exe' (pull, install, build, replace the EXE).
    Not frozen (python run.py / RUN_HARK_MANAGER.bat) is always source; an EXE run is 'exe' unless Update mode = Source."""
    if not frozen:
        return "source"
    return "source" if norm_mode_setting(setting) == MODE_SOURCE else "exe"


def steps_for(mode):
    return list(STEPS["source" if mode == "source" else "exe"])


def step_no(state, mode="exe"):
    """1-based step shown on the PC / phone; len(steps)+1 = done. Source mode has no Build step."""
    if mode == "source":
        return {"pulling": 1, "installing": 2, "closing": 3, "restarting": 3, "done": 4}.get(state, 0)
    return {"pulling": 1, "installing": 2, "building": 3, "closing": 4, "restarting": 4, "done": 5}.get(state, 0)


def pythonw_for(py):
    """pythonw.exe next to python.exe (no console window), as RUN_HARK_MANAGER.bat does: set PYW=%PY:python.exe=pythonw.exe%."""
    if py and py.lower().endswith("python.exe"):
        w = py[:-len("python.exe")] + "pythonw.exe"
        if os.path.isfile(w):
            return w
    return py


def source_launch(repo, py):
    """How a source run is started: exactly what RUN_HARK_MANAGER.bat does (cd /d the folder; start "" pythonw.exe
    <folder>\\run.py, python.exe when there is no pythonw.exe). update_runner.py restarts the Manager the same way
    (its own copy, checked equal by tests/test_updater.py). -> (cmd list, cwd)"""
    return [pythonw_for(py), os.path.join(repo, "run.py")], repo


# ---------------- starting the updater ----------------
def clean_env(base=None, meipass=None):
    """The environment for the updater and the EXE it starts: nothing from this one-file EXE's unpack folder
    (PyInstaller's _PYI_* / _MEIPASS2, Qt / Tcl paths into the temp folder that goes away with this process)."""
    e = dict(os.environ if base is None else base)
    mp = os.path.normcase(meipass if meipass is not None else getattr(sys, "_MEIPASS", "") or "")
    for k in list(e):
        if k.startswith("_PYI") or k.startswith("_MEIPASS") or k.startswith("PYINSTALLER_"):
            e.pop(k, None)
        elif mp and mp in os.path.normcase(e[k] or ""):
            # PATH-like lists (the one-file EXE puts its unpack folder in PATH): only those entries go
            keep = [x for x in (e[k] or "").split(os.pathsep) if x and mp not in os.path.normcase(x)]
            if keep and os.pathsep in (e[k] or ""):
                e[k] = os.pathsep.join(keep)
            else:
                e.pop(k, None)
    e["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    e["GIT_TERMINAL_PROMPT"] = "0"
    return e


def find_python(env=None):
    """The Python build.bat would use (first python on PATH); in a source run the one running the Manager."""
    if not getattr(sys, "frozen", False):
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            cand = exe[:-11] + "python.exe"
            if os.path.isfile(cand):
                return cand
        return exe
    return shutil.which("python", path=(env or os.environ).get("PATH")) or ""


def launch_runner(job, runner_src, upd_dir, env):
    """Copy the runner out of the folder git will change, write its job, start it hidden and on its own (not a child
    that dies with the Manager). -> pid."""
    os.makedirs(upd_dir, exist_ok=True)
    dst = os.path.join(upd_dir, "update_runner.py")
    shutil.copyfile(runner_src, dst)
    jp = os.path.join(upd_dir, "job.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=1)
    flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    brk = 0x01000000                                                     # CREATE_BREAKAWAY_FROM_JOB
    cmd = [job["python"], dst, jp]
    try:
        p = subprocess.Popen(cmd, cwd=upd_dir, env=env, creationflags=flags | brk, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        p = subprocess.Popen(cmd, cwd=upd_dir, env=env, creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return p.pid
