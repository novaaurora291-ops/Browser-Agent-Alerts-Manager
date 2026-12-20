"""Update from GitHub (v1.0.29), the Manager's side: checks GitHub every 30 min (and on Check now), tells the PC
(sidebar notice + Settings > Updates) and the phone (Phone Link banner) "New update available: vX", and on a
confirmed Update now starts the detached updater (hark_manager/update_runner.py, see updater.py) and follows its
progress. v1.0.31: a source run (not frozen: RUN_HARK_MANAGER.bat / python run.py) only pulls, installs and restarts
from source (no EXE build); Settings > Updates > Update mode can make an EXE run do the same. When the updater asks it to, the Manager closes cleanly (docked Cent windows back to the desktop, Phone
Link stopped); the new version marks the update done when it starts and Phone Link comes back on the same link."""
import os
import secrets
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal

from . import frame_guard
from . import config, updater
from .config import log

CHECK_EVERY = 30 * 60          # s between two GitHub checks
FIRST_CHECK = 20               # s after start
DONE_SHOWN = 15 * 60           # s the "Updated to vX" note stays


def _version():
    from .version import APP_VERSION
    return APP_VERSION


class UpdateManager(QObject):
    changed = Signal()
    _checked = Signal(object)

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.current = _version()
        self.repo = updater.find_repo(config.TOOL_DIR, os.environ.get("HBM_UPDATE_REPO", ""))
        self.frozen = bool(getattr(sys, "frozen", False))
        self.dir = updater.update_dir(config.LOCALDATA)
        self.status_path = os.path.join(self.dir, "status.json")
        self.log_path = os.path.join(self.dir, "update.log")
        self.check = {"latest": "", "sha": "", "available": False, "branch": "", "error": "", "checked_at": 0}
        self.checking = False
        self.status = {}
        self._seen = ("", "")
        self._quit_asked = False
        self._checked.connect(self._on_checked, Qt.QueuedConnection)
        self.t_check = QTimer(self, timeout=self.check_now)
        self.t_poll = QTimer(self, interval=1000, timeout=frame_guard.later(self._poll, "update_poll"))
        self._startup()
        every = float(os.environ.get("HBM_UPDATE_CHECK_S") or CHECK_EVERY)
        self.t_check.start(int(every * 1000))
        if self.ctl.settings.get("update_check", True):
            QTimer.singleShot(int(float(os.environ.get("HBM_UPDATE_FIRST_S") or FIRST_CHECK) * 1000), self.check_now)

    # ---------- Update mode (v1.0.31) ----------
    @property
    def mode_setting(self):
        return updater.norm_mode_setting(self.ctl.settings.get("update_mode", updater.MODE_AUTO))

    @property
    def mode(self):
        """'source' (pull, install, restart; no build) or 'exe' (the v1.0.29 rebuild)."""
        return updater.resolve_mode(self.frozen, self.mode_setting)

    def set_mode(self, value):
        v = updater.norm_mode_setting(value)
        if v == self.mode_setting:
            return
        self.ctl.settings["update_mode"] = v
        try:
            self.ctl.settings.save()
        except Exception as e:
            log(f"update: could not save the update mode: {e!r}")
        log(f"update: Update mode = {v} -> {self.mode} ({'EXE' if self.frozen else 'source'} run)")
        self.changed.emit()

    # ---------- start-up: the update that restarted us ----------
    def _startup(self):
        s = updater.read_status(self.status_path)
        self.status = s
        st = s.get("state", "")
        if st in ("closing", "restarting") and s.get("to") and updater.parse_version(s.get("to")) == updater.parse_version(self.current):
            s.update(state="done", msg=f"Updated to v{self.current} ✓", new_pid=os.getpid(), t=time.time(), done_at=time.time())
            try:
                updater.write_status(self.status_path, s)
            except OSError as e:
                log(f"update: could not write status: {e!r}")
            log(f"update: done, v{s.get('from')} -> v{self.current} (started by the updater, pid {os.getpid()})")
            self.status = s
        elif st in updater.RUNNING:
            if updater.pid_alive(s.get("runner_pid")):
                log(f"update: an update is still running ({st}); following it")
                self.t_poll.start()
            else:
                s.update(state="error", msg="The updater stopped unexpectedly. Nothing else changed.", t=time.time())
                self.status = s
        self._seen = (self.status.get("state", ""), self.status.get("msg", ""))

    # ---------- GitHub check ----------
    def check_now(self):
        if self.checking or self.running():
            return False
        self.checking = True
        self.changed.emit()
        repo, cur = self.repo, self.current

        def run():
            try:
                r = updater.check_remote(repo, cur)
            except Exception as e:
                r = {"error": f"check failed: {e!r}", "available": False, "latest": "", "checked_at": time.time()}
            self._checked.emit(r)
        threading.Thread(target=run, daemon=True, name="update-check").start()
        return True

    def _on_checked(self, r):
        self.checking = False
        was = self.check.get("latest"), self.check.get("available")
        self.check = dict(self.check, **r)
        if r.get("error"):
            log(f"update check: {r['error']}")
        elif (r.get("latest"), r.get("available")) != was:
            log(f"update check: GitHub {r.get('branch')} {r.get('sha')} = v{r.get('latest')}"
                f"{' (newer: update available)' if r.get('available') else ' (no newer version)'}")
        self.changed.emit()

    # ---------- state for the PC + the phone ----------
    def running(self):
        s = self.status
        if s.get("state") not in updater.RUNNING:
            return False
        if updater.pid_alive(s.get("runner_pid")):
            return True
        return s.get("state") == "starting" and time.time() - float(s.get("t") or 0) < 30

    def info(self):
        if self.status.get("state") in updater.RUNNING and not self.running():
            fresh = updater.read_status(self.status_path)      # the updater just ended: its last word, not a stale step
            if fresh:
                self.status = fresh
                QTimer.singleShot(0, self._poll)              # logs it and tells the PC notice / Settings
        s = self.status
        st = s.get("state", "idle") or "idle"
        if st == "done" and (time.time() - float(s.get("done_at") or s.get("t") or 0) > DONE_SHOWN):
            st = "idle"
        if st in updater.RUNNING and not self.running():
            st = "error"
        avail = bool(self.check.get("available")) and updater.is_newer(self.check.get("latest"), self.current)
        link = self.ctl.settings.get("phone_link_type", "quick") if hasattr(self.ctl, "settings") else "quick"
        # the steps of the update that is running / failed (its own mode), else of the next one
        mode = s.get("mode") if (st in updater.RUNNING or st in ("error", "done")) and s.get("mode") in ("source", "exe") else self.mode
        steps = updater.steps_for(mode)
        return {"current": self.current, "latest": self.check.get("latest", ""), "available": avail,
                "checking": self.checking, "checked_at": self.check.get("checked_at", 0), "check_error": self.check.get("error", ""),
                "can_update": bool(self.repo), "repo": self.repo, "mode": mode, "mode_text": updater.MODE_TEXT[mode],
                "mode_setting": self.mode_setting, "frozen": self.frozen, "steps": steps, "link_type": link,
                "state": st, "step": (int(s.get("step") or 0) if st == "error" else updater.step_no(st, mode)),
                "step_text": updater.STATE_TEXT.get(st, st),
                "msg": s.get("msg", "") if st != "idle" else "", "to": s.get("to", ""), "from": s.get("from", ""),
                "tail": s.get("tail", []) if st == "error" else [], "t": s.get("t", 0)}

    # ---------- Update now ----------
    def start_update(self, version=""):
        """-> (ok, message). version: what the user confirmed (refused when GitHub now has another one)."""
        if self.running():
            return True, "An update is already running"
        if not self.repo:
            return False, ("Updates need the GitHub folder: put the EXE in the synced Hark Browser Manager folder" if self.frozen
                           else "Updates need the synced GitHub folder (a git clone with run.py)")
        if not self.check.get("available"):
            return False, "No newer version found. Press Check now first."
        latest = self.check.get("latest", "")
        if version and updater.parse_version(version) != updater.parse_version(latest):
            return False, f"GitHub now has v{latest}. Check again."
        env = updater.clean_env()
        mode = self.mode
        py = updater.find_python(env)
        if not py:
            return False, "Python not found (the update needs it). Install Python 3.12 from python.org"
        src = os.path.join(self.repo, "hark_manager", "update_runner.py")
        if not os.path.isfile(src):
            src = config.resource_path("hark_manager", "update_runner.py")
        inst = "HarkBrowserManager" + (("-" + os.environ["HBM_INSTANCE"]) if os.environ.get("HBM_INSTANCE") else "")
        job_id = secrets.token_hex(6)
        pyw = updater.pythonw_for(py)
        job = {"job_id": job_id, "repo": self.repo, "branch": self.check.get("branch") or updater.current_branch(self.repo) or updater.DEFAULT_BRANCH,
               "mode": mode, "exe": sys.executable if self.frozen else "", "python": py,
               "pythonw": pyw, "manager_pid": os.getpid(), "pipe": inst, "steps": updater.steps_for(mode),
               "status": self.status_path, "log": self.log_path, "from": self.current, "to": latest,
               "start_wait": float(os.environ.get("HBM_UPDATE_START_WAIT") or 180)}
        st = {"state": "starting", "msg": "Starting the updater…", "job_id": job_id, "from": self.current, "to": latest,
              "t": time.time(), "started": time.time(), "manager_pid": os.getpid(), "mode": mode, "step": 1}
        try:
            updater.write_status(self.status_path, st)
            pid = updater.launch_runner(job, src, self.dir, env)
        except Exception as e:
            log(f"update: the updater did not start: {e!r}")
            st.update(state="error", msg=f"The updater did not start: {e}", t=time.time())
            self.status = st
            self.changed.emit()
            return False, st["msg"]
        st["runner_pid"] = pid
        self.status = st
        self._quit_asked = False
        log(f"update: Update now -> v{latest} ({mode}{'' if mode == 'exe' else ', no build'}; updater pid {pid}; folder {self.repo}; log {self.log_path})")
        self.t_poll.start()
        self.changed.emit()
        return True, f"Updating to v{latest}…"

    def _poll(self):
        s = updater.read_status(self.status_path)
        if s:
            if s.get("state") == "starting" and not s.get("runner_pid") and self.status.get("runner_pid"):
                s["runner_pid"] = self.status["runner_pid"]
            self.status = s
        st = self.status.get("state", "")
        key = (st, self.status.get("msg", ""))
        if key != self._seen:
            self._seen = key
            log(f"update: {st}: {self.status.get('msg', '')}"
                + ("\n  " + "\n  ".join(self.status.get("tail") or []) if st == "error" else ""))
            self.changed.emit()
        if st == "closing" and self.status.get("quit") and not self._quit_asked:
            self._quit_asked = True
            log("update: the updater asks the Manager to close; closing in 2 s (the phone shows 'Restarting…')")
            QTimer.singleShot(2000, self._quit)
        if st in ("done", "error") or (st in updater.RUNNING and not self.running()):
            if st in updater.RUNNING:
                self.status.update(state="error", msg="The updater stopped unexpectedly. The running version is unchanged.")
                self.changed.emit()
            self.t_poll.stop()

    def _quit(self):
        q = getattr(self.ctl, "request_quit", None)
        if callable(q):
            q()
        else:
            from PySide6.QtWidgets import QApplication
            QApplication.quit()
