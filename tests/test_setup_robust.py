"""Isolated tests (no browser needed except T6): setup state machine, parallel queue, retry/backoff wrapper,
Deadline pause, createdAt parsing, Cent dialog exact-button rule.
usage: python tests/test_setup_robust.py <code_root> <out_dir>      (isolated APPDATA/LOCALAPPDATA under out_dir)"""
import json
import os
import shutil
import socket
import sys
import threading
import time

sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
from hark_manager import config, setup as su, setup_state as ss  # noqa: E402

res = []


def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    print(f"{st} {n} :: {str(ev)[:600]}", flush=True)


# ---- T1 state machine + persistence ----
path = os.path.join(config.APPDATA, "setup_state.json")
st = ss.SetupState(path)
st.begin("t1", name="A", email="a@x.com", mode="auto", referral="https://hark.com/r/X", password="never")
st.step("t1", 1, "ok", "Profile ban gaya")
st.step("t1", 2, "ok", "Browsec")
st.step("t1", 3, "net", "Waiting for network")
mid = st.get("t1")["status"]
st.step("t1", 3, "ok", "US")
st.step("t1", 4, "user", "Action required: Google verification")
st.step("t1", 4, "fail", "sign-in timeout")
st.finish("t1", False, "Setup ruk gaya: sign-in timeout")
st2 = ss.SetupState(path)          # reload from disk = Manager restart
r = st2.get("t1")
raw = open(path, encoding="utf-8").read()
check("State machine: verified/failed step/reason persisted, no password in file, resume_from = failed step",
      mid == "net" and r["verified"] == 3 and r["failed_step"] == 4 and r["status"] == "failed" and "never" not in raw
      and st2.resume_from("t1") == 4 and [t for t, _ in st2.unfinished()] == ["t1"],
      {"verified": r["verified"], "failed_step": r["failed_step"], "reason": r["reason"], "resume_from": st2.resume_from("t1")})
st2.begin("t1")
st2.step("t1", 4, "ok", "signed in")
st2.finish("t1", True)
r = ss.SetupState(path).get("t1")
check("Retry -> done: failed_step/reason cleared, verified kept moving", r["status"] == "done" and r["verified"] == 4
      and "failed_step" not in r and not ss.SetupState(path).unfinished(), r)

# ---- T2 queue ----
def jobs(n):
    return [{"state": "queued", "i": i} for i in range(n)]
j = jobs(4)
a = ss.pick_next(j, False, 3)
j2 = jobs(4)
b = ss.pick_next(j2, True, 2)
j3 = jobs(4)
c = ss.pick_next(j3, True, 3)
for x in c:
    x["state"] = "running"
c2 = ss.pick_next(j3, True, 3)          # all 3 slots taken: 4th waits (Queue mein)
j3[0]["state"] = "hello"                 # a 'Hi' wait releases its slot
c3 = ss.pick_next(j3, True, 3)
for x in c3:
    x["state"] = "running"
j3[1]["state"] = "failed"
c4 = ss.pick_next(j3, True, 3)
check("Queue: OFF=1, ON=2 (default), ON with 3 = 3, 4th waits; hello/failed free a slot",
      len(a) == 1 and len(b) == 2 and len(c) == 3 and c2 == [] and [x["i"] for x in c3] == [3] and c4 == [] and
      ss.slots(True, 7) == 3 and ss.slots(True, None) == 2 and ss.slots(False, 3) == 1,
      {"off": len(a), "on2": len(b), "on3": len(c), "full": len(c2), "after_hello": [x["i"] for x in c3]})

# ---- T3 retry / backoff wrapper ----
class Owner:
    class P:
        tag = "unit"
    p = P()
    cur_step = 2
    stopped = False
    slept = []

    def _sleep(self, s, gate=True):
        self.slept.append(s)
o = Owner()
calls = {"n": 0}
def flaky():
    calls["n"] += 1
    if calls["n"] <= 2:
        e = ConnectionAbortedError(10053, "An established connection was aborted by the software in your host machine")
        e.winerror = 10053
        raise e
    return "ok"
rec = {"n": 0}
out = su.with_retry(o, "CDP http /json (port 1)", flaky, reconnect=lambda: rec.__setitem__("n", rec["n"] + 1))
log = open(config.LOG_PATH, encoding="utf-8").read()
check("Retry wrapper: WinError 10053 twice -> reconnect + retry, backoff 5/15 s, logged with connection + step",
      out == "ok" and calls["n"] == 3 and o.slept == [5, 15] and rec["n"] == 2 and su.BACKOFF == (5, 15, 30)
      and "setup unit step2: CDP http /json (port 1) dropped (ConnectionAbortedError" in log,
      {"calls": calls["n"], "slept": o.slept, "log": [l for l in log.splitlines() if "unit step2" in l][:2]})
o.slept = []
def always():
    raise ConnectionResetError(10054, "reset")
try:
    su.with_retry(o, "CDP websocket tab X (https://hark.com/)", always)
    gave = None
except su.ConnLost as e:
    gave = str(e)
def notransient():
    raise ValueError("bad json")
try:
    su.with_retry(o, "x", notransient)
    nt = None
except ValueError:
    nt = "raised at once"
check("Retry wrapper: 3 retries (5/15/30) then a clear error naming the connection; non-network errors not retried",
      gave and "CDP websocket tab X" in gave and o.slept == [5, 15, 30] and nt == "raised at once", {"err": gave, "slept": o.slept})
import urllib.error
import websocket
check("is_transient: 10053/10054/refused/URLError/websocket closed yes; HTTP 404 / ValueError no",
      all(su.is_transient(e) for e in (ConnectionAbortedError(), ConnectionResetError(), ConnectionRefusedError(),
                                       urllib.error.URLError(ConnectionResetError()), websocket.WebSocketConnectionClosedException(),
                                       socket.timeout())) and not su.is_transient(ValueError())
      and not su.is_transient(urllib.error.HTTPError("u", 404, "nf", {}, None)), "ok")

# ---- T4 Deadline pauses ----
class O2:
    paused = 0.0
o2 = O2()
d = su.Deadline(o2, 1.0)
time.sleep(0.6)
o2.paused += 5          # 5 s of 'Waiting for network'
time.sleep(0.6)
check("Deadline: paused time (network down / Google verification) does not count", not d.over() and 3.5 < d.left() < 5.0, d.left())

# ---- T5 createdAt ----
t1 = su.parse_created("Thu 2026-12-10 3:42 AM PKT (UTC+05:00)")
t2 = su.parse_created("2026-12-09T22:42:00.000Z")
check("createdAt parse (Hark text format + ISO) = same instant", t1 and abs(t1 - t2) < 1, (t1, t2))

# ---- T6 Cent dialog: exact button only ----
js_find = su.ProfileSetup.POPUP_FIND_JS % (json.dumps(su.CENT_NO_ACCOUNT), json.dumps(su.CENT_SIGNIN_TITLE))
js_click = su.ProfileSetup.POPUP_CLICK_JS % json.dumps(su.CENT_NO_ACCOUNT)
check("Cent dialog: exact text 'Use Cent Browser without an account' (never 'Continue as')",
      "Use Cent Browser without an account" in js_click and "Continue as" not in js_click and "===" in js_click, su.CENT_NO_ACCOUNT)
print("SUMMARY", {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
