"""Hark Browser Manager updater (v1.0.29; v1.0.31 source mode). Runs as its OWN hidden process (python update_runner.py job.json), never
inside the running Manager; standard library only. Started by the Manager (Update now, on the PC or the phone).

  1 pulling     git fetch + fast-forward of the folder's branch (SYNC_FROM_GITHUB.bat rules: stops on local edits or
                commits GitHub does not have; restore point branch backup/before-update-<time>)
  2 installing  python -m pip install -r requirements.txt (same Python build.bat uses)
  3 building    build.bat (HBM_NOPAUSE=1) into build\\update_dist (never over the running EXE)    [EXE mode only]
  4 closing     asks the Manager to close cleanly (status file, then its pipe "quit"); waits for it to exit
    restarting  the new EXE goes where the running one is (old one kept as .exe.old), started; waits for the new
                version to report "done" in the status file
Source mode (v1.0.31; a source run, or Update mode = Source): steps Pull / Install / Restart, NO build: after the
pull + pip install the Manager is closed and started again from source exactly like RUN_HARK_MANAGER.bat does it
(pythonw.exe next to the same python.exe, <folder>\\run.py, working dir = the folder; see source_launch).
Any failure: the source goes back to the commit it was on; before closing the old Manager simply keeps running, after
it the old EXE is put back and started again (source mode: the old commit is started again from source). status.json + update.log in %LOCALAPPDATA%\\HarkBrowserManager\\update.
BrowserProfiles\\ and %APPDATA%\\HarkBrowserManager are never touched."""
import json
import os
import shutil
import subprocess
import sys
import time

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = 0x00000008
BREAKAWAY = 0x01000000
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
EXE_NAME = "HarkBrowserManager.exe"

job = {}
LOG = ""
STATUS = ""
ST = {}


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def tail(n=18):
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        return [x[-300:] for x in lines[-n:]]
    except OSError:
        return []


def read_status():
    try:
        with open(STATUS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


MIN_STEP = 2.0          # s each step stays on screen at least (the phone polls every 1.5 s)


def status(state, msg="", **kw):
    if ST.get("state") in ("pulling", "installing", "building") and state != ST.get("state"):
        left = MIN_STEP - (time.time() - float(ST.get("t") or 0))
        if 0 < left <= MIN_STEP:
            time.sleep(left)
    ST.update(kw)
    ST.update(state=state, msg=msg, t=time.time(), runner_pid=os.getpid())
    if state == "error":
        ST["tail"] = tail()
    tmp = STATUS + ".r.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(ST, f, ensure_ascii=False, indent=1)
    for _ in range(40):
        try:
            os.replace(tmp, STATUS)
            break
        except PermissionError:
            time.sleep(0.05)
    log(f"STATE {state}: {msg}")


def run(cmd, cwd, timeout, env=None, shell=False):
    """Runs a command, its output going to update.log. -> exit code (-9 on timeout)."""
    log("$ " + (cmd if isinstance(cmd, str) else " ".join(cmd)))
    try:
        with open(LOG, "a", encoding="utf-8", errors="replace") as lf:
            p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=env, creationflags=NO_WINDOW, shell=shell)
            t_end = time.time() + timeout
            for raw in iter(p.stdout.readline, b""):
                lf.write("    " + raw.decode("utf-8", "replace").rstrip() + "\n")
                lf.flush()
                if time.time() > t_end:
                    p.kill()
                    break
            try:
                return p.wait(max(1, t_end - time.time()))
            except subprocess.TimeoutExpired:
                p.kill()
                return -9
    except OSError as e:
        log(f"could not run: {e!r}")
        return -1


def git_exe():
    g = shutil.which("git")
    if g:
        return g
    for p in (r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files (x86)\Git\cmd\git.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\Git\cmd\git.exe")):
        if os.path.isfile(p):
            return p
    raise Fail("Git not found (https://git-scm.com/download/win). Nothing changed.")


def git(*args, timeout=180):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run([git_exe(), "-C", job["repo"]] + list(args), capture_output=True, text=True, timeout=timeout, env=env,
                       creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    log(f"$ git {' '.join(args)} -> {r.returncode}" + (f"\n    {out[:600]}" if out else "") + (f"\n    {err[:600]}" if err else ""))
    return r.returncode, out


def pid_alive(pid):
    if not pid:
        return False
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000 | 0x00100000, False, int(pid))
    if not h:
        return False
    try:
        return k.WaitForSingleObject(h, 0) == 0x102
    finally:
        k.CloseHandle(h)


def pipe_quit(name):
    try:
        with open(r"\\.\pipe\%s" % name, "wb", buffering=0) as f:
            f.write(b"quit")
        log(f"sent 'quit' to pipe {name}")
        return True
    except OSError as e:
        log(f"pipe {name}: {e!r}")
        return False


def read_version(path):
    import re
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^\s*APP_VERSION\s*=\s*["\']([^"\']+)["\']', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def launch(cmd, cwd):
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for k in list(env):
        if k.startswith("_PYI") or k.startswith("_MEIPASS"):
            env.pop(k, None)
    for fl in (DETACHED | NEW_GROUP | BREAKAWAY, DETACHED | NEW_GROUP):
        try:
            p = subprocess.Popen(cmd, cwd=cwd, env=env, creationflags=fl, close_fds=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log(f"started {cmd} in {cwd} pid {p.pid}")
            return p
        except OSError as e:
            log(f"start {cmd} with flags {fl:#x} failed: {e!r}")
    return None


class Fail(Exception):
    pass


STEP_NO = {"source": {"pulling": 1, "installing": 2, "closing": 3, "restarting": 3},
           "exe": {"pulling": 1, "installing": 2, "building": 3, "closing": 4, "restarting": 4}}


def pythonw_for(py):
    """Same as updater.pythonw_for (RUN_HARK_MANAGER.bat: set PYW=%PY:python.exe=pythonw.exe%)."""
    if py and py.lower().endswith("python.exe"):
        w = py[:-len("python.exe")] + "pythonw.exe"
        if os.path.isfile(w):
            return w
    return py


def source_launch(repo, py):
    """Same as updater.source_launch: what RUN_HARK_MANAGER.bat starts (pythonw.exe <folder>\\run.py in <folder>)."""
    return [pythonw_for(py), os.path.join(repo, "run.py")], repo


def start_source(repo):
    cmd, cwd = source_launch(repo, job.get("python") or sys.executable)
    return launch(cmd, cwd)


def why_no_start(repo):
    """pythonw shows nothing when the new code crashes at start: import it once with python.exe so the traceback
    lands in update.log (and in the log tail on the phone / PC)."""
    run([job.get("python") or sys.executable, "-c", "import hark_manager.app"], repo, 90)


def main():
    global job, LOG, STATUS
    with open(sys.argv[1], encoding="utf-8") as f:
        job = json.load(f)
    LOG, STATUS = job["log"], job["status"]
    ST.update(read_status())
    ST.pop("tail", None)
    ST.update(job_id=job.get("job_id"), mode=job["mode"], started=time.time(), new_pid=0, quit=False,
              manager_pid=job["manager_pid"])
    log("=" * 70)
    mode = "source" if job["mode"] == "source" else "exe"
    sn = STEP_NO[mode]
    ST["steps"] = job.get("steps") or (["Pull", "Install", "Restart"] if mode == "source" else ["Pull", "Install", "Build", "Restart"])
    log(f"update {job.get('from')} -> {job.get('to') or '?'} ({mode}{', no build' if mode == 'source' else ''}) in {job['repo']} "
        f"branch {job['branch']}; running {job.get('exe') or 'run.py'} pid {job['manager_pid']}")
    repo, branch, py = job["repo"], job["branch"], job["python"]
    old_head = ""
    pulled = False
    closed = False
    target = job.get("exe") or ""
    backup_exe = target + ".old" if target else ""
    try:
        # ---------- 1 pulling ----------
        status("pulling", "Pulling the update from GitHub…", step=sn["pulling"])
        rc, old_head = git("rev-parse", "HEAD")
        if rc != 0:
            raise Fail("This folder is not a git clone")
        rc, _ = git("fetch", "origin", branch, timeout=300)
        if rc != 0:
            raise Fail("Couldn't fetch from GitHub (no internet or GitHub login). Nothing changed.")
        rc, remote = git("rev-parse", f"refs/remotes/origin/{branch}")
        if rc != 0:
            raise Fail(f"GitHub has no branch {branch}. Nothing changed.")
        rc, _ = git("diff", "--quiet", "HEAD")
        if rc != 0:
            raise Fail("This PC has local edits in tracked files. Nothing changed (commit + push them, or undo them).")
        if remote != old_head:
            rc, _ = git("merge-base", "--is-ancestor", "HEAD", f"refs/remotes/origin/{branch}")
            if rc != 0:
                raise Fail(f"This PC has commits that GitHub {branch} doesn't have. Nothing changed.")
            git("branch", "-f", "backup/before-update-" + time.strftime("%Y%m%d-%H%M%S"), "HEAD")
            rc, _ = git("merge", "--ff-only", "--quiet", f"refs/remotes/origin/{branch}")
            if rc != 0:
                raise Fail("The fast-forward failed (an untracked file in the way?). Nothing was overwritten.")
            pulled = True
        else:
            log("source already at GitHub's commit (the running version is older): " + ("restarting it" if mode == "source" else "building it"))
        to = read_version(os.path.join(repo, "hark_manager", "version.py"))
        ST["to"] = to
        ST["to_sha"] = remote[:7]
        log(f"source now {remote[:7]} = v{to}")

        # ---------- 2 installing ----------
        status("installing", "Installing Python packages…", step=sn["installing"])
        rc = run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", "requirements.txt"], repo, 1200)
        if rc != 0:
            raise Fail(f"pip could not install requirements.txt (exit {rc}; no internet?)")
        # the new code must at least compile, before the running Manager is closed (a syntax error stops here)
        rc = run([py, "-m", "compileall", "-q", "hark_manager", "run.py"], repo, 300)
        if rc != 0:
            raise Fail(f"The new code has a Python error (compile check exit {rc}). The running version is unchanged.")

        # ---------- 3 building ----------
        new_exe = ""
        if mode == "exe":
            status("building", "Building the new EXE (2-5 min)…", step=sn["building"])
            dist = os.path.join(repo, "build", "update_dist")
            new_exe = os.path.join(dist, EXE_NAME)
            if os.path.exists(new_exe):
                os.remove(new_exe)
            env = dict(os.environ, HBM_NOPAUSE="1", HBM_DISTPATH=dist)
            t0 = time.time()
            rc = run(["cmd", "/c", "build.bat"], repo, 2400, env=env)
            if rc != 0 or not os.path.isfile(new_exe) or os.path.getmtime(new_exe) < t0 - 5:
                raise Fail(f"build.bat failed (exit {rc}). The running version is unchanged.")
            log(f"built {new_exe} ({os.path.getsize(new_exe)} bytes)")
        else:
            log("source mode: no EXE build (the Manager restarts from source)")

        # ---------- 4 closing ----------
        status("closing", "Closing the Manager…", step=sn["closing"], quit=True)
        pid = job["manager_pid"]
        t_end = time.time() + 120
        piped = False
        t0 = time.time()
        while pid_alive(pid) and time.time() < t_end:
            if not piped and time.time() - t0 > 25:
                piped = pipe_quit(job["pipe"])
            time.sleep(0.5)
        if pid_alive(pid):
            raise Fail("The Manager didn't close in 2 minutes, so the update was not applied. It is still running.")
        closed = True
        log(f"Manager pid {pid} exited after {time.time() - t0:.1f} s")

        # ---------- restarting ----------
        status("restarting", f"Starting v{ST.get('to')}" + (" from source…" if mode == "source" else "…"), step=sn["restarting"], quit=False)
        if mode == "exe":
            shutil.copy2(target, backup_exe)
            for i in range(40):
                try:
                    shutil.copyfile(new_exe, target)
                    break
                except PermissionError:
                    time.sleep(0.5)
            else:
                raise Fail("The EXE is still locked, could not replace it")
            log(f"replaced {target} (old one kept as {backup_exe})")
            p = launch([target], os.path.dirname(target))
        else:
            p = start_source(repo)
        if p is None:
            raise Fail("The new version could not be started")
        ok = False
        t_end = time.time() + float(job.get("start_wait") or 180)
        while time.time() < t_end:
            s = read_status()
            if s.get("state") == "done" and s.get("job_id") == job.get("job_id"):
                ok = True
                break
            if p.poll() is not None:
                break
            time.sleep(0.5)
        if not ok:
            code = p.poll()
            if code is None:
                try:
                    p.kill()
                except OSError:
                    pass
            if mode == "source" and code is not None:
                why_no_start(repo)
            raise Fail("The new version didn't start" + (f" (exit {code})" if code is not None else " in time") + ".")
        log(f"UPDATE DONE: v{job.get('from')} -> v{ST.get('to')}, new pid {p.pid}")
        return 0
    except Exception as e:
        why = str(e) if isinstance(e, Fail) else f"Updater error: {e!r}"
        log(f"FAILED: {why}")
        if pulled and old_head:
            rc, _ = git("reset", "--keep", old_head)
            log("source back on " + old_head[:7] + (" (restore point kept)" if rc == 0 else " FAILED - run SYNC_FROM_GITHUB.bat"))
        relaunched = ""
        if closed:
            try:
                if mode == "exe" and backup_exe and os.path.isfile(backup_exe):
                    for i in range(40):
                        try:
                            shutil.copyfile(backup_exe, target)
                            break
                        except PermissionError:
                            time.sleep(0.5)
                    p = launch([target], os.path.dirname(target))
                elif target and os.path.isfile(target):
                    p = launch([target], os.path.dirname(target))     # Update mode = Source from an EXE run: the EXE was never touched
                else:
                    p = start_source(repo)                           # source run: the old commit, started like RUN_HARK_MANAGER.bat
                relaunched = " The old version was started again." if p else " Start the Manager again yourself."
            except Exception as e2:
                log(f"relaunch failed: {e2!r}")
                relaunched = " Start the Manager again yourself."
        status("error", why + relaunched, quit=False)
        return 1


if __name__ == "__main__":
    sys.exit(main())
