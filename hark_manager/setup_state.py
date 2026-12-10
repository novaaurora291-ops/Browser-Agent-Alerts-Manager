"""Per-profile setup progress, saved locally so a Retry or a Manager restart resumes the same step in the same profile.

%APPDATA%\\HarkBrowserManager\\setup_state.json, keyed by managed profile ID (tag):
  {"name", "email", "mode", "referral", "status", "step", "verified", "failed_step", "reason",
   "steps": {"1".."5": {"state", "text", "at"}}, "port", "created", "updated", "dob"}
status: queued | running | net (waiting for network) | user (action required) | failed | done | stopped
step numbers are the ones the progress row shows: 1 Create profile, 2 Browsec VPN, 3 US VPN, 4 Hark sign-in,
5 'Hi' in Hark Chat. "verified" = the highest step whose result was checked (ok / skip), so a resume never redoes it.
No password is ever written here."""
import json
import os
import threading
import time

from . import config
from .config import log

PATH_NAME = "setup_state.json"
STEP_NAMES = {1: "Create profile", 2: "Browsec VPN", 3: "US VPN", 4: "Hark sign-in", 5: "'Hi' in Hark Chat"}
OPEN = ("queued", "running", "net", "user")          # unfinished: shown with Resume after a restart


class SetupState:
    def __init__(self, path=None):
        self.path = path or os.path.join(config.APPDATA, PATH_NAME)
        self.lock = threading.RLock()
        self.data = {}
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.data = d.get("profiles", {}) if isinstance(d, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        with self.lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "profiles": self.data}, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.path)

    def get(self, tag):
        with self.lock:
            return json.loads(json.dumps(self.data.get(tag) or {}))

    def begin(self, tag, **info):
        """A profile's setup is (re)queued. Keeps what was verified before."""
        with self.lock:
            r = self.data.setdefault(tag, {"created": time.time(), "verified": 0, "steps": {}})
            for k, v in info.items():
                if k != "password":
                    r[k] = v
            r["status"], r["updated"] = "queued", time.time()
            r.pop("failed_step", None)
            r.pop("reason", None)
            self.save()

    def update(self, tag, **kv):
        with self.lock:
            r = self.data.setdefault(tag, {"created": time.time(), "verified": 0, "steps": {}})
            r.update(kv)
            r["updated"] = time.time()
            self.save()

    def step(self, tag, n, state, text):
        """One step event (n = progress-row step number). ok/skip moves 'verified' forward; fail records the reason."""
        with self.lock:
            r = self.data.setdefault(tag, {"created": time.time(), "verified": 0, "steps": {}})
            now = time.time()
            r.setdefault("steps", {})[str(n)] = {"state": state, "text": text, "at": now}
            r["step"], r["updated"] = n, now
            if state in ("ok", "skip"):
                r["verified"] = max(int(r.get("verified") or 0), n)
                if r.get("status") in ("net", "user"):
                    r["status"] = "running"
            elif state == "fail":
                r["status"], r["failed_step"], r["reason"] = "failed", n, text
            elif state == "net":
                r["status"] = "net"
            elif state == "user":
                r["status"] = "user"
            elif state == "run":
                r["status"] = "running"
            self.save()

    def finish(self, tag, ok, reason="", stopped=False):
        with self.lock:
            r = self.data.setdefault(tag, {"created": time.time(), "verified": 0, "steps": {}})
            if ok:
                r["status"] = "done"
                r.pop("failed_step", None)
                r.pop("reason", None)
            elif stopped:
                r["status"], r["reason"] = "stopped", reason
            else:
                r["status"], r["reason"] = "failed", reason
                r.setdefault("failed_step", int(r.get("step") or 1))
            r["updated"] = time.time()
            self.save()
            log(f"setup_state {tag}: {r['status']} verified={r.get('verified')} {reason}".rstrip())

    def unfinished(self):
        """Profiles whose setup was not finished (incl. failed), oldest first: shown again after a restart."""
        with self.lock:
            out = [(t, dict(r)) for t, r in self.data.items() if r.get("status") in OPEN + ("failed",)]
        return sorted(out, key=lambda x: x[1].get("created", 0))

    def resume_from(self, tag):
        """First progress-row step that still has to run (verified + 1)."""
        return int(self.get(tag).get("verified") or 0) + 1


def slots(parallel_on, count):
    """How many setups may run at once: OFF = 1, ON = the selector (2 default, 3 max)."""
    if not parallel_on:
        return 1
    try:
        n = int(count)
    except (TypeError, ValueError):
        n = 2
    return max(2, min(3, n))


ACTIVE = ("running",)        # job states that hold a parallel slot (a 'Hi' wait does not: it is bridge-driven)


def pick_next(jobs, parallel_on, count):
    """Queued jobs (in order) that may start now without going over the parallel limit."""
    free = slots(parallel_on, count) - sum(1 for j in jobs if j.get("state") in ACTIVE)
    if free <= 0:
        return []
    return [j for j in jobs if j.get("state") == "queued"][:free]
