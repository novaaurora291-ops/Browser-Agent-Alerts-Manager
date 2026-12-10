"""Real Windows Cent E2E for the v1.0.14 setup robustness (isolated APPDATA/LOCALAPPDATA, own bridge port, profile
COPIES only, no Hark message is sent: send_prompt is guarded and any 'Hi' send attempt is a FAIL).

usage: python tests/setup_e2e.py <code_root> <out_dir> <phase>
  phase par      : 3 copies resumed in parallel (Parallel Setup ON, 3 at once):
                   A = signed-in referral copy whose chat already has 'Hi'  -> must complete with 0 new messages,
                       bridge stopped and restarted while it waits (Bridge disconnected -> reconnect),
                   B = signed-in copy: slow network (CDP throttle) on all its tabs, one 30 s offline outage on its tabs
                       only (Waiting for network -> resume), its CDP websocket closed mid-step (10053-style drop),
                   C = signed-in copy: sign-in step forced to fail once -> FAIL row with step + reason + Retry ->
                       Retry resumes step 4 in the same browser (DevTools port reused, Browsec/VPN not redone).
  phase restart1 : D queued alone; the Manager process is killed while D is in its VPN step.
  phase restart2 : a new Manager on the same APPDATA resumes D from its saved step (verified steps not redone).
env: SRC_A (D:\\hbm_refe\\run3\\profiles\\ref-e2e_058fb6), SRC_B / SRC_C / SRC_D (fixed7 uma001/umb001)"""
import json, os, re, shutil, socket, sys, threading, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRC_A = os.environ.get("SRC_A", r"D:\hbm_refe\run3\profiles\ref-e2e_058fb6")
SRC_B = os.environ.get("SRC_B", r"D:\hbm_ume\fixed7\profiles\uma001")
SRC_C = os.environ.get("SRC_C", r"D:\hbm_ume\fixed7\profiles\umb001")
SRC_D = os.environ.get("SRC_D", r"D:\hbm_ume\fixed7\profiles\uma001")
PORT = int(os.environ.get("HBM_PORT", "48001"))
if PHASE in ("par", "restart1"):
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
PROF = os.path.join(OUT, "profiles")
os.makedirs(PROF, exist_ok=True)
config.browser_profiles_dir = lambda: PROF
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
from hark_manager import setup as su
import psutil, websocket
RES = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []


def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    line = f"{st} {n} :: {str(ev)[:900]}"
    print(line, flush=True)
    with open(RES, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "evidence": str(ev)[:1500]}, ensure_ascii=False) + "\n")


def copy_profile(src, name):
    dst = os.path.join(PROF, name)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("Singleton*", "lockfile", "*.lock", "Crashpad", "_hbm_bridge",
                                                             "Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache",
                                                             "ShaderCache"))
    return dst


def seed(profiles, parallel, count):
    """managed profiles + their saved setup progress (as if a run was interrupted after step 1)."""
    os.makedirs(config.APPDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=False,
              managed_profiles=[], parallel_setup=parallel, parallel_count=count)
    recs, ss = [], {}
    for tag, name, ddir, ref, started in profiles:
        recs.append({"id": tag, "name": name, "exe": CENT, "data_dir": ddir, "created": time.time(), "tagged": True})
        ss[tag] = {"created": time.time(), "started": started or time.time(), "verified": 1, "status": "queued",
                   "name": name, "email": "", "mode": "auto", "referral": ref, "dob": "",
                   "steps": {"1": {"state": "ok", "text": "Profile ban gaya", "at": time.time()}}}
    st["managed_profiles"] = recs
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
    json.dump({"v": 1, "profiles": ss}, open(os.path.join(config.APPDATA, "setup_state.json"), "w", encoding="utf-8"))


def logl(pat):
    try:
        return [l.rstrip() for l in open(config.LOG_PATH, encoding="utf-8") if re.search(pat, l)]
    except OSError:
        return []


A, B, C, D = "aaa001", "bbb001", "ccc001", "ddd001"
if PHASE == "par":
    for f in (RES,):
        open(f, "w").close()
    da, db, dc = copy_profile(SRC_A, "A_hi_sent"), copy_profile(SRC_B, "B_netflaky"), copy_profile(SRC_C, "C_retry")
    # A: the setup that created this account through the referral started just before it (resume of that setup)
    seed([(A, "A hi-sent", da, "https://hark.com/r/DZH3MW", 1796856100.0), (B, "B net", db, "", None),
          (C, "C retry", dc, "", None)], True, 3)
elif PHASE == "restart1":
    open(RES, "w").close()
    dd = copy_profile(SRC_D, "D_restart")
    seed([(D, "D restart", dd, "", None)], False, 2)
else:
    open(RES, "w").close()

from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
app.setApplicationName(config.APP_TITLE)
app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
from hark_manager.ui import add_profile as ap

# every row's state history (what the user saw), per job name
HIST = {}
_orig_set = ap.ProgressRow.set
def _rec_set(self, step, state, text):
    _orig_set(self, step, state, text)
    HIST.setdefault(self.name.text(), []).append((round(time.time(), 1), step, state, self.state.text()))
ap.ProgressRow.set = _rec_set
_orig_failed = ap.ProgressRow.failed
def _rec_failed(self, step, reason):
    _orig_failed(self, step, reason)
    HIST.setdefault(self.name.text(), []).append((round(time.time(), 1), step, "FAILROW", self.state.text()))
ap.ProgressRow.failed = _rec_failed

# sessions per profile dir (to drop one mid-step)
SESS = []
_orig_sinit = su.Session.__init__
def _sinit(self, *a, **k):
    _orig_sinit(self, *a, **k)
    if k.get("owner") is not None:
        SESS.append((k["owner"].p.tag, self))
su.Session.__init__ = _sinit

# C: the sign-in step fails once (forced), then works
FORCED = {"n": 0}
_orig_signin = su.ProfileSetup.sign_in
def _signin(self):
    if self.p.tag == C and FORCED["n"] == 0:
        FORCED["n"] += 1
        self.cur_step = 3
        self._say(3, "run", "Hark sign-in page khul raha hai…")
        raise RuntimeError("TEST: forced sign-in failure (Google ne sign-in reject kiya)")
    return _orig_signin(self)
su.ProfileSetup.sign_in = _signin

ctl = core.Controller()
style.apply_theme("light")
SENDS = []
def guard_send(tag, tab_id, url, text, alias="", key_extra="", allow_chat=False):
    SENDS.append((tag, alias, text))
    print(f"TEST GUARD: send_prompt refused ({alias} -> {tag})", flush=True)
    return None
ctl.send_prompt = guard_send
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl)
win.resize(1400, 900)
win.show()
page = win.profiles


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.03)


def wait(cond, s, step=0.3, tick=None):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        if tick:
            tick()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def shot(name, w):
    path = os.path.join(OUT, name)
    try:
        app.processEvents()
        w.grab().save(path)
    except Exception as e:
        print("shot fail", e)
    return path


def dlg():
    return getattr(page, "_add_dlg", None)


def job(tag):
    d = dlg()
    for j in (d.jobs if d else []):
        if j.get("p") is not None and j["p"].tag == tag:
            return j
    return None


def row_text(tag):
    j = job(tag)
    return j["row"].state.text() if j else ""


def hist(tag):
    j = job(tag)
    return HIST.get(j["row"].name.text(), []) if j else []


def port_of(tag):
    j = job(tag)
    s = j and j.get("setup")
    return getattr(s, "port", None) if s else None


class Emu:
    """Keeps DevTools sessions on every page tab of one profile with the given network conditions."""
    def __init__(self, port):
        self.port, self.socks, self.cond, self.stop = port, {}, None, False
        threading.Thread(target=self.loop, daemon=True).start()

    def set(self, cond):
        self.cond = cond
        for tid, ws in list(self.socks.items()):
            self._apply(tid, ws)

    def _apply(self, tid, ws):
        try:
            c = self.cond or {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1}
            ws.send(json.dumps({"id": 1, "method": "Network.enable"}))
            ws.send(json.dumps({"id": 2, "method": "Network.emulateNetworkConditions", "params": c}))
        except Exception:
            self.socks.pop(tid, None)

    def loop(self):
        import urllib.request
        while not self.stop:
            try:
                ts = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=3).read())
                for t in ts:
                    if t.get("type") == "page" and t["id"] not in self.socks and t.get("webSocketDebuggerUrl"):
                        try:
                            ws = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=5)
                            self.socks[t["id"]] = ws
                            self._apply(t["id"], ws)
                        except Exception:
                            pass
                live = {t["id"] for t in ts}
                for tid in list(self.socks):
                    if tid not in live:
                        try:
                            self.socks.pop(tid).close()
                        except Exception:
                            pass
                for ws in list(self.socks.values()):     # drain event messages
                    try:
                        ws.settimeout(0.01)
                        while True:
                            ws.recv()
                    except Exception:
                        pass
            except Exception:
                pass
            time.sleep(0.5)

    def close(self):
        self.stop = True
        self.set(None)
        time.sleep(0.5)
        for ws in self.socks.values():
            try:
                ws.close()
            except Exception:
                pass


def kill_dir(d):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and d.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass


def count_hi(tag):
    """'Hi' user messages in that profile's open Hark chat (read through its own DevTools port)."""
    port = port_of(tag) or (ctl.setup_state.get(tag) or {}).get("port")
    import urllib.request
    try:
        ts = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3).read())
    except Exception as e:
        return None, f"no devtools: {e}"
    for t in ts:
        if t.get("type") == "page" and re.match(r"https://hark\.com/(chat|c/)", t.get("url", "")):
            ws = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=10)
            try:
                ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"returnByValue": True, "expression":
                    """(()=>{const l=document.querySelector('[data-testid=message-list]');if(!l)return JSON.stringify({list:false});
                    const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
                    const us=es.filter(e=>!e.querySelector('[data-testid=bubble-wrap-host]')&&(e.innerText||'').trim());
                    return JSON.stringify({list:true,user:us.map(e=>(e.innerText||'').trim().slice(0,40))})})()"""}}))
                while True:
                    r = json.loads(ws.recv())
                    if r.get("id") == 1:
                        v = json.loads(r["result"]["result"]["value"])
                        return sum(1 for u in v.get("user", []) if u.strip().lower() == "hi"), v
            finally:
                ws.close()
    return None, "no chat tab"


# =====================================================================================================================
if PHASE == "par":
    ok = wait(lambda: dlg() is not None and len(dlg().jobs) == 3, 25)
    d = dlg()
    check("Restart resume UI: unfinished setups (setup_state.json) shown in Add profile after start", ok,
          [j["row"].state.text() for j in (d.jobs if d else [])])
    if not ok:
        os._exit(1)
    d.resize(860, 640)
    d.show()
    ok = wait(lambda: sum(1 for j in d.jobs if j["state"] == "running") == 3, 20)
    check("Parallel Setup ON with 3: all three profiles run at the same time", ok, [j["state"] for j in d.jobs])
    shot("p1_three_parallel.png", d)
    # A: bridge down from the start (so its 'Hi' step must wait for the reconnect)
    ctl.bridge.stop()
    ctl.bridge.server.server_close()
    ctl.bridge_ok = False
    log0 = time.time()
    print("TEST: bridge stopped", flush=True)
    # B: slow network on every tab
    emu = None
    stage = {"b": "wait_port", "t": 0, "drop": False, "bridge": "down", "c_retry": False}
    t_end = time.time() + 1500
    emuB = None
    while time.time() < t_end:
        app.processEvents()
        now = time.time()
        # ---- B: outage (its tabs only) from its first network step -> back (slow) -> drop its websocket ----
        if stage["b"] == "wait_port":
            pb = (ctl.setup_state.get(B) or {}).get("port")      # saved before the launch: emulate from the first tab
            if pb:
                emuB = Emu(pb)
                emuB.set({"offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
                print("TEST: B offline (its tabs only)", flush=True)
                stage["b"], stage["t"] = "offline", now
        elif stage["b"] == "offline" and (now - stage["t"] > 45):
            emuB.set({"offline": False, "latency": 1200, "downloadThroughput": 60 * 1024, "uploadThroughput": 30 * 1024})
            print("TEST: B online again, slow network (1200 ms, 60 KB/s)", flush=True)
            stage["b"], stage["t"] = "back", now
        elif stage["b"] == "back" and not stage["drop"] and now - stage["t"] > 4:
            live = [sx for tg, sx in SESS if tg == B and sx.ws is not None and sx.ws.connected]
            if live:
                sx = live[-1]
                try:
                    sx.ws.sock.shutdown(socket.SHUT_RDWR)       # the connection drops under the running step
                except Exception as e:
                    print("drop err", e)
                stage["drop"] = True
                stage["drop_t"] = now
                print(f"TEST: B websocket {sx.label} closed mid-step", flush=True)
        if "net" in (row_text(B) or "").lower() and not stage.get("net_shot"):
            stage["net_shot"] = shot("p2_B_waiting_network.png", d)
        # ---- C: FAIL row -> screenshot -> Retry ----
        jc = job(C)
        if jc and jc["state"] == "failed" and not stage["c_retry"]:
            stage["c_fail_text"] = jc["row"].state.text()
            stage["c_retry_visible"] = jc["row"].retryb.isVisible()
            stage["c_port1"] = (ctl.setup_state.get(C) or {}).get("port")
            shot("p3_C_failed_retry.png", d)
            others = [job(A)["state"], job(B)["state"]]
            stage["others_at_fail"] = others
            pump(3)
            jc["row"].retryb.click()
            stage["c_retry"] = True
            stage["c_retry_t"] = time.time()
            print("TEST: C Retry clicked", flush=True)
        # ---- A: bridge back once its 'Hi' step says Bridge disconnected ----
        if stage["bridge"] == "down" and "Bridge disconnected" in row_text(A):
            stage["a_bridge_text"] = row_text(A)
            shot("p4_A_bridge_disconnected.png", d)
            ok = ctl.bridge.start()
            ctl.bridge_ok = ok
            stage["bridge"] = "up"
            print(f"TEST: bridge restarted ({ok})", flush=True)
        elif stage["bridge"] == "down" and time.time() - log0 > 400:
            ctl.bridge_ok = ctl.bridge.start()
            stage["bridge"] = "up-timeout"
        if all(j["state"] in ("done", "failed", "hello_failed", "cancelled") for j in d.jobs) and stage["c_retry"]:
            break
        time.sleep(0.3)
    if emuB:
        emuB.close()
    pump(2)
    shot("p5_final_rows.png", d)
    for tg in (A, B, C):
        print("HIST", tg, json.dumps(hist(tg), ensure_ascii=False)[:3000], flush=True)
    # ---- checks ----
    hb = hist(B)
    net = [h for h in hb if h[2] == "net"]
    resumed = [h for h in hb if "Network wapas" in h[3]]
    check("Network outage on ONE profile: B row shows 'Waiting for network', timer paused, same step resumes",
          bool(net) and bool(resumed) and "PASS" in row_text(B),
          {"net": net[:2], "resume": resumed[:1], "final": row_text(B), "log": logl(f"setup {B} step\\d+: network back")[:2]})
    others_net = [h for tg in (A, C) for h in hist(tg) if h[2] == "net"]
    check("Network outage stayed in B only (A and C never waited for network)", not others_net, others_net[:3])
    drops = logl(f"setup {B} step\\d+: CDP websocket .* dropped")
    check("CDP websocket closed mid-step (10053-style drop): logged with connection + step, reconnected, retried, step went on",
          bool(drops) and "PASS" in row_text(B) and not logl(f"setup {B} step\\d+: .* failed after"), drops[:2] or logl(f"setup {B}")[-5:])
    slow = [l for l in logl(f"setup {B} step") if " ok: " in l]
    check("Slow load (CDP throttle 1200 ms / 60 KB/s on all B tabs): setup still completes (waits on readiness, no fixed sleeps)",
          "PASS" in row_text(B), {"final": row_text(B), "ok_steps": slow[-3:]})
    ft = stage.get("c_fail_text", "")
    check("Forced sign-in failure: C row shows FAIL with step name + reason + Retry, while A and B keep going",
          ft.startswith("FAIL · 4/4 Hark sign-in: TEST: forced sign-in failure") and stage.get("c_retry_visible")
          and all(s in ("running", "hello", "done") for s in stage.get("others_at_fail", [])),
          {"row": ft, "retry_visible": stage.get("c_retry_visible"), "A,B at that moment": stage.get("others_at_fail")})
    reuse = logl(f"setup {C}: reusing the open window \\(DevTools port {stage.get('c_port1')}")
    after = [h for h in hist(C) if h[0] >= stage.get("c_retry_t", 0)]
    redo = [h for h in after if h[1] in (2, 3) and h[2] == "run" and ("Web Store" in h[3] or "chun raha" in h[3])]
    check("Retry resumes step 4 in the same browser (DevTools port reused), Browsec/VPN checked not redone, then PASS",
          bool(reuse) and not redo and "PASS" in row_text(C) and (ctl.setup_state.get(C) or {}).get("status") == "done",
          {"reuse": reuse[:1], "after_retry": [h[3] for h in after][:6], "final": row_text(C)})
    hs = ctl.hello.get(A)
    n_hi, chat = count_hi(A)
    check("'Hi' already in A's chat: setup detects it, completes PASS, 0 new messages sent",
          "PASS" in row_text(A) and hs.get("status") == "sent" and hs.get("confirmed_by") == "chat check"
          and not SENDS and n_hi == 1, {"row": row_text(A), "hello": hs, "send attempts": SENDS, "hi_in_chat": n_hi, "chat": chat})
    check("Bridge disconnect/reconnect: A's 'Hi' step waited ('Bridge disconnected') and resumed after reconnect (no FAIL)",
          stage["bridge"] == "up" and "Bridge disconnected" in stage.get("a_bridge_text", "") and "PASS" in row_text(A)
          and logl(f"hello {A}: bridge reconnected"), {"shown": stage.get("a_bridge_text"), "log": logl(f"hello {A}: bridge")[:3]})
    st = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"]
    check("setup_state.json: each profile done with verified steps + timestamps (no password)",
          all(st[t]["status"] == "done" for t in (A, B, C)) and st[A]["verified"] == 5 and st[B]["verified"] == 4
          and "password" not in json.dumps(st).lower(), {t: (st[t]["status"], st[t]["verified"]) for t in (A, B, C)})
    for t, dd in ((A, "A_hi_sent"), (B, "B_netflaky"), (C, "C_retry")):
        kill_dir(os.path.join(PROF, dd))

elif PHASE == "restart1":
    ok = wait(lambda: dlg() is not None and job(D) is not None, 25)
    d = dlg()
    d.show()
    ok = wait(lambda: any(h[1] == 3 and h[2] == "run" for h in hist(D)), 400)
    pump(2)
    st = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"][D]
    shot("r1_before_kill.png", d)
    check("Restart test: D reached its VPN step, saved state says running/verified>=2", ok and st["status"] == "running"
          and st["verified"] >= 2, {"status": st["status"], "verified": st["verified"], "row": row_text(D), "port": st.get("port")})
    print("SUMMARY", {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
    print("TEST: killing the Manager process now (browser keeps running)", flush=True)
    psutil.Process(os.getpid()).kill()

elif PHASE == "restart2":
    st0 = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"][D]
    ok = wait(lambda: dlg() is not None and job(D) is not None, 25)
    d = dlg()
    d.show()
    pump(1)
    first = row_text(D)
    shot("r2_after_restart_resume.png", d)
    check("After restart: unfinished setup shown again and resumes by itself from its saved step",
          ok and ("Resume" in first or "Manager restart" in first or "Resume" in d.msg.text()),
          {"row": first, "msg": d.msg.text(), "saved": (st0["status"], st0["verified"], st0.get("port"))})
    ok = wait(lambda: job(D)["state"] in ("done", "failed"), 500)
    shot("r3_resume_done.png", d)
    reuse = logl(f"setup {D}: reusing the open window \\(DevTools port {st0.get('port')}")
    redo = [h for h in hist(D) if h[1] == 2 and "Web Store" in h[3]]
    check("Resume reused the still-open browser (same DevTools port), did not redo Browsec, finished PASS",
          ok and bool(reuse) and not redo and "PASS" in row_text(D), {"reuse": reuse[:1], "final": row_text(D),
                                                                       "hist": [h[3] for h in hist(D)][:6]})
    kill_dir(os.path.join(PROF, "D_restart"))

print("SUMMARY", {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
os._exit(0)
