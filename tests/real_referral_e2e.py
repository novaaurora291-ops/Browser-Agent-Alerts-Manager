"""REAL end-to-end (approved accounts): Add Profile -> Multiple profiles -> 4 NEW Cent profiles, Auto sign-in, referral
link, DOB, Parallel Setup ON at 3 (4th waits in the queue). Runs visibly (Manager + Cent windows on the desktop),
isolated APPDATA/LOCALAPPDATA, own bridge port. Accounts: D:\\hbm_setup_test\\accounts.json, read once and DELETED
right after; passwords only in this process' memory (typed into the Add Profile paste box), never printed or logged.

phases:  real1  create + run; exercise one profile's network offline/online (CDP emulation on its tabs only), a
                forced one-time VPN failure + Retry on another; when every running setup is past its Google password
                (or finished/failed), the Manager process is killed (Manager restart mid-run)
         real2  new Manager on the same APPDATA resumes the unfinished setups; waits for all; per account: row text,
                'Hi' count in its chat (must be exactly 1, never 2), screenshots of rows + chats
         gn     Get Note on real signed-in profiles: a long task is started in profile X's chat first (busy agent),
                notepad icon in Live Multi-View -> sent at once -> reply to OUR prompt saved -> header; Bulk Get Notes
                with X + Y selected (Y busy), Z not selected; close X's browser -> Closed > Last Project.
usage: python tests/real_referral_e2e.py <code_root> <out_dir> <phase>"""
import base64, json, os, re, shutil, sys, threading, time, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
ACCOUNTS = r"D:\hbm_setup_test\accounts.json"
PORT = 48004 if PHASE == "batch2" else 48002
if PHASE == "batch2":
    ACCOUNTS = r"D:\hbm_setup_test\accounts_batch2.json"
acct = {}
if PHASE in ("real1", "batch2"):
    acct = json.load(open(ACCOUNTS, encoding="utf-8"))
    os.remove(ACCOUNTS)                      # passwords live only in this process' memory from here
    shutil.rmtree(OUT, ignore_errors=True)
    print(f"accounts file read and deleted: {not os.path.exists(ACCOUNTS)}; {len(acct.get('accounts', []))} accounts",
          flush=True)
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
open(RES, "w").close()
res = []


def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    print(f"{st} {n} :: {str(ev)[:900]}", flush=True)
    with open(RES, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "evidence": str(ev)[:2500]}, ensure_ascii=False) + "\n")


if PHASE not in ("real1", "batch2"):
    # the test keeps secrets in memory (never in Windows Credential Manager), so a restarted Manager would mint new
    # bridge tokens that the still-open browsers do not carry; the real app keeps them in Credential Manager.
    # Emulate that persistence: take each managed profile's token from its own _hbm_bridge/tag.json.
    try:
        for m in json.load(open(config.SETTINGS_PATH, encoding="utf-8")).get("managed_profiles") or []:
            tj = os.path.join(m["data_dir"], "_hbm_bridge", "tag.json")
            if os.path.exists(tj):
                _mem[f"bridge_token_{m['id']}"] = json.load(open(tj, encoding="utf-8"))["token"]
    except Exception as e:
        print("token seed", e)
RETRY_FILE = r"D:\hbm_setup_test\accounts_retry.json"
RETRY_PW = {}
if PHASE == "real2" and os.path.exists(RETRY_FILE):
    # passwords re-supplied for profiles whose password the earlier build dropped: read once, file deleted at once,
    # kept only in this process' memory and handed to the Add Profile window's in-memory password store
    RETRY_PW = {a["email"].lower(): a["password"] for a in json.load(open(RETRY_FILE, encoding="utf-8")).get("accounts", [])}
    os.remove(RETRY_FILE)
    print(f"retry passwords read for {len(RETRY_PW)} accounts; file deleted: {not os.path.exists(RETRY_FILE)}", flush=True)
if PHASE in ("real1", "batch2"):
    os.makedirs(config.APPDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=True, keep_docked=False,
              managed_profiles=[])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

from PySide6.QtWidgets import QApplication, QDialog
app = QApplication(sys.argv)
app.setApplicationName(config.APP_TITLE)
app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
from hark_manager.ui import add_profile as ap

HIST = {}
_orig_set = ap.ProgressRow.set
def _rec_set(self, step, state, text):
    _orig_set(self, step, state, text)
    HIST.setdefault(self.name.text(), []).append((round(time.time(), 1), step, state, self.state.text()))
ap.ProgressRow.set = _rec_set

FORCE = {"name": None, "done": False}
_orig_vpn = su.ProfileSetup.connect_vpn
def _vpn(self):
    if FORCE["name"] and self.p.name == FORCE["name"] and not FORCE["done"]:
        FORCE["done"] = True
        self.cur_step = 2
        self._say(2, "run", "Browsec mein United States chun raha hoon…")
        raise RuntimeError("TEST: forced one-time VPN failure (Retry check)")
    return _orig_vpn(self)
su.ProfileSetup.connect_vpn = _vpn

if RETRY_PW:
    _orig_resume = ap.AddProfileDialog.resume_saved
    def _resume_with_pw(self, entries):
        self._pws.update(RETRY_PW)          # as if the window still held them (they were never typed)
        return _orig_resume(self, entries)
    ap.AddProfileDialog.resume_saved = _resume_with_pw
ctl = core.Controller()
style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl)
win.resize(1300, 860)
win.move(20, 20)
win.show()
page = win.profiles


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.03)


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


def shot(name, w):
    path = os.path.join(OUT, name)
    try:
        app.processEvents()
        w.grab().save(path)
    except Exception as e:
        print("shot fail", e)
    return path


def logl(pat):
    try:
        return [l.rstrip() for l in open(config.LOG_PATH, encoding="utf-8") if re.search(pat, l)]
    except OSError:
        return []


def dlg():
    return getattr(page, "_add_dlg", None)


def tag_of(j):
    return j["p"].tag if j.get("p") is not None else ""


def devtools(tag):
    port = (ctl.setup_state.get(tag) or {}).get("port")
    try:
        return port, json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3).read())
    except Exception:
        return port, []


def cdp_eval(wsurl, expr, timeout=20):
    ws = websocket.create_connection(wsurl, suppress_origin=True, timeout=timeout)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == 1:
                return r.get("result", {}).get("result", {}).get("value")
    finally:
        ws.close()


def chat_tab(tag):
    _, ts = devtools(tag)
    for t in ts:
        if t.get("type") == "page" and re.match(r"https://hark\.com/chat", t.get("url", "")):
            return t
    return None


USER_JS = """(()=>{const l=document.querySelector('[data-testid=message-list]');if(!l)return JSON.stringify({list:false});
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
const us=es.filter(e=>!e.querySelector('[data-testid=bubble-wrap-host]')&&(e.innerText||'').trim());
return JSON.stringify({list:true,url:location.href,user:us.map(e=>(e.innerText||'').trim().slice(0,90)),n:es.length,
 last:(es.length?(es[es.length-1].innerText||'').trim().slice(0,200):'')})})()"""


def chat_users(tag):
    t = chat_tab(tag)
    if not t:
        return None
    try:
        return json.loads(cdp_eval(t["webSocketDebuggerUrl"], USER_JS) or "{}")
    except Exception as e:
        return {"err": str(e)}


def chat_shot(tag, name):
    t = chat_tab(tag)
    if not t:
        return ""
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=30)
    try:
        ws.send(json.dumps({"id": 1, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == 1:
                path = os.path.join(OUT, name)
                open(path, "wb").write(base64.b64decode(r["result"]["data"]))
                return path
    except Exception as e:
        print("chat shot fail", e)
        return ""
    finally:
        ws.close()


class Emu:
    """DevTools sessions on every page tab of ONE profile with the given network conditions."""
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
                for ws in list(self.socks.values()):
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
        self.set(None)
        time.sleep(0.6)
        self.stop = True
        for ws in self.socks.values():
            try:
                ws.close()
            except Exception:
                pass


# =====================================================================================================================
if PHASE == "real1":
    accts = acct.get("accounts") or []
    ref, dob = acct.get("referral", ""), acct.get("dob", "")
    emails = [a["email"] for a in accts]
    check("accounts.json read once and deleted (passwords only in memory)", len(accts) == 4 and not os.path.exists(ACCOUNTS),
          {"accounts": len(accts), "file_exists": os.path.exists(ACCOUNTS)})
    page.add_profile()
    pump(1.5)
    d = dlg()
    d.move(700, 60)
    d.resize(900, 700)
    d.t_multi.setChecked(True)
    d.b_auto.setChecked(True)
    d.count.setText("4")
    d.paste.setPlainText("\n".join(f"{a['email']}|{a['password']}" for a in accts))
    acct = {"referral": ref, "dob": dob}           # drop this copy; the dialog holds them only until each is typed
    accts = None
    d.ref.setText(ref)
    d.dob.setText(dob)
    d.par.setChecked(True)
    d.par_n.setCurrentIndex(1)       # 3 at once
    pump(1)
    shown = d.paste.toPlainText()
    check("Add Profile form: Multiple profiles, Auto, 4 accounts ready, referral, DOB, Parallel Setup ON at 3 (passwords masked)",
          d.create.isEnabled() and d.par.isChecked() and d.par_n.currentText() == "3 at once" and all(
              "•" in l for l in shown.splitlines()), {"ready": d.ready.text(), "create": d.create.text()})
    shot("01_form_ready.png", d)
    FORCE["name"] = emails[2].split("@")[0]          # the 3rd profile's VPN step fails once (then Retry)
    d.go()
    ok = wait(lambda: len(d.jobs) == 4 and sum(1 for j in d.jobs if j["state"] == "running") == 3, 60)
    check("Parallel Setup ON at 3: three profiles run, the 4th waits 'Queue mein'",
          ok and d.jobs[3]["state"] == "queued" and "Queue mein" in d.jobs[3]["row"].state.text(),
          [(j["name"], j["state"], j["row"].state.text()) for j in d.jobs])
    shot("02_three_running_fourth_queued.png", d)
    net_job = d.jobs[1]
    stage = {"net": "wait", "retry": False}
    emu = None
    t_end = time.time() + 3600
    while time.time() < t_end:
        app.processEvents()
        now = time.time()
        # ---- network offline/online for ONE profile (2nd): during its US VPN step ----
        if stage["net"] == "wait" and net_job.get("p") is not None and any(h[1] == 3 for h in HIST.get(net_job["name"], [])):
            port = (ctl.setup_state.get(tag_of(net_job)) or {}).get("port")
            if port:
                emu = Emu(port)
                emu.set({"offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
                stage["net"], stage["t"] = "offline", now
                print(f"TEST: {net_job['name']} offline (its tabs only)", flush=True)
        elif stage["net"] == "offline":
            if "Waiting for network" in net_job["row"].state.text() and not stage.get("net_shot"):
                stage["net_shot"] = shot("03_network_waiting.png", d)
            if now - stage["t"] > 45:
                emu.set(None)
                stage["net"] = "back"
                print(f"TEST: {net_job['name']} online again", flush=True)
        elif stage["net"] == "back" and now - stage.get("t", now) > 70:
            emu.close()
            stage["net"] = "closed"
        # ---- forced VPN failure -> Retry ----
        for j in d.jobs:
            if j["name"] == FORCE["name"] and j["state"] == "failed" and not stage["retry"]:
                stage["fail_text"] = j["row"].state.text()
                stage["retry_visible"] = j["row"].retryb.isVisible()
                shot("04_failed_step_retry.png", d)
                pump(2)
                j["row"].retryb.click()
                stage["retry"], stage["retry_t"] = True, time.time()
                print("TEST: Retry clicked", flush=True)
        # ---- restart point: every job past its Google password (or finished / failed) ----
        def past(j):
            if j["state"] in ("hello", "hello_failed", "done", "cancelled"):
                return True
            if j["state"] == "failed" and j["name"] != FORCE["name"]:
                return True
            t = tag_of(j)
            return bool(t) and bool(logl(f"setup {t} step3 run: Google ne password le liya"))
        if all(past(j) for j in d.jobs) and stage["retry"] and stage["net"] in ("back", "closed"):
            pump(8)
            shot("05_before_restart.png", d)
            check("Network offline/online on one profile: 'Waiting for network' shown, same step resumed",
                  bool(logl(f"setup {tag_of(net_job)} step\\d+ net: Waiting for network")) and bool(logl(f"setup {tag_of(net_job)} step\\d+: network back")),
                  logl(f"setup {tag_of(net_job)} step\\d+ (net|run: Network wapas)|network back")[:3])
            others = [l for j in d.jobs if j is not net_job for l in logl(f"setup {tag_of(j)} step\\d+ net:")]
            check("Network outage stayed in that one profile", not others, others[:3])
            fj = next(j for j in d.jobs if j["name"] == FORCE["name"])
            check("Failed step shows step + reason + Retry; Retry resumed that step in the same browser",
                  (stage.get("fail_text") or "").startswith("FAIL · 3/5 US VPN: TEST: forced one-time VPN failure") and stage.get("retry_visible")
                  and bool(logl(f"setup {tag_of(fj)}: reusing the open window")),
                  {"row": stage.get("fail_text"), "reuse": logl(f"setup {tag_of(fj)}: reusing the open window")[:1],
                   "after": [h[3] for h in HIST.get(fj["name"], []) if h[0] >= stage.get("retry_t", 0)][:4]})
            st = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"]
            print("STATE BEFORE KILL", json.dumps({t: (r.get("name"), r.get("status"), r.get("verified")) for t, r in st.items()}), flush=True)
            for j in d.jobs:
                print("ROW", j["name"], "|", j["state"], "|", j["row"].state.text(), flush=True)
            print("SUMMARY", {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
            print("TEST: killing the Manager now (restart mid-run)", flush=True)
            psutil.Process(os.getpid()).kill()
        time.sleep(0.4)
    print("TIMEOUT real1", flush=True)
    for j in d.jobs:
        print("ROW", j["name"], "|", j["state"], "|", j["row"].state.text(), flush=True)

elif PHASE == "batch2":
    accts = acct.get("accounts") or []
    ref = acct.get("referral", "")
    check("accounts_batch2.json read once and deleted (passwords only in memory)", len(accts) == 3 and not os.path.exists(ACCOUNTS),
          {"accounts": len(accts), "file_exists": os.path.exists(ACCOUNTS), "dobs": [a.get("dob") for a in accts]})
    page.add_profile()
    pump(1.5)
    d = dlg()
    d.move(700, 60)
    d.resize(900, 700)
    d.t_multi.setChecked(True)
    d.b_auto.setChecked(True)
    d.count.setText("3")
    d.paste.setPlainText("\n".join(f"{a['email']}|{a['password']}|{a['dob']}" for a in accts))
    want_dob = {a["email"].lower(): a["dob"] for a in accts}
    acct, accts = {"referral": ref}, None
    d.ref.setText(ref)
    d.par.setChecked(True)
    d.par_n.setCurrentIndex(1)       # 3 at once
    pump(1)
    check("Form: Multiple profiles, Auto, 3 rows email | password | own DOB, referral, Parallel Setup ON at 3",
          d.create.isEnabled() and d._dobs == want_dob and d.par_n.currentText() == "3 at once",
          {"ready": d.ready.text(), "dobs": d._dobs})
    shot("b01_form_ready.png", d)
    d.go()
    ok = wait(lambda: len(d.jobs) == 3 and sum(1 for j in d.jobs if j["state"] == "running") == 3, 60)
    check("All 3 set up AT ONCE (Parallel 3), each in its own new Cent profile with its own DOB",
          ok and len({j["p"].data_dir for j in d.jobs if j.get("p")}) == 3 and {j["email"].lower(): j["dob"] for j in d.jobs} == want_dob,
          [(j["name"], j["state"], j["dob"]) for j in d.jobs])
    shot("b02_three_running.png", d)
    retried = set()
    t_end = time.time() + 2700
    while time.time() < t_end:
        app.processEvents()
        for j in list(d.jobs):
            if j["state"] in ("failed", "hello_failed") and j["name"] not in retried and j["row"].retryb.isVisible():
                retried.add(j["name"])
                print(f"TEST: {j['name']} {j['row'].state.text()} -> Retry (checks the chat first)", flush=True)
                shot(f"b03_fail_{j['name']}.png", d)
                j["row"].retryb.click()
        if all(j["state"] in ("done", "cancelled") or (j["state"] in ("failed", "hello_failed") and j["name"] in retried)
               for j in d.jobs):
            break
        time.sleep(0.5)
    pump(5)
    shot("b04_final_panel.png", d)
    st = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"]
    for j in d.jobs:
        t = j["p"].tag
        r = st.get(t, {})
        cu = chat_users(t) or {}
        n_hi = sum(1 for u in (cu.get("user") or []) if u.strip().lower() == "hi")
        cs = chat_shot(t, f"b05_chat_{j['name']}.png")
        j["row"].grab().save(os.path.join(OUT, f"b06_row_{j['name']}.png"))
        hs = ctl.hello.get(t)
        row = j["row"].state.text()
        ev = r.get("signup_evidence") or []
        check(f"Account {j['email']}: invite + new account + own DOB + signed in + 'Hi' confirmed exactly once -> PASS row",
              row == "PASS · Setup mukammal" and "invite" in ev and r.get("account_new") and hs.get("status") == "sent" and n_hi == 1
              and r.get("dob") == want_dob[j["email"].lower()],
              {"row": row, "failed_step": r.get("failed_step"), "reason": r.get("reason"), "evidence": ev, "dob": r.get("dob"),
               "account_created": r.get("account_created"), "hello": hs.get("status"), "confirmed_by": hs.get("confirmed_by"),
               "hi_in_chat": n_hi, "chat_user_msgs": (cu.get("user") or [])[:5], "chat_png": cs})
    pops = logl(r"Cent sign-in dialog .*-> 'Use Cent Browser without an account'")
    check("Cent popup answered with 'Use Cent Browser without an account' (per profile)", len(pops) >= 1, pops[:3],
          status=None if pops else "NOT RUN")
    bd = logl(r"birthday fill -> ok")
    print("birthday fills:", bd, flush=True)

elif PHASE == "real2":
    st0 = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"]
    ok = wait(lambda: dlg() is not None and len(dlg().jobs) >= 1, 30)
    d = dlg()
    d.move(700, 60)
    d.resize(900, 700)
    pump(2)
    shot("06_after_restart_resume.png", d)
    check("Manager restart: unfinished setups shown again and resumed from their saved step",
          ok and all(r.get("status") in ("done", "failed") or any(j.get("p") and j["p"].tag == t for j in d.jobs) for t, r in st0.items()),
          {"saved": {t: (r.get("name"), r.get("status"), r.get("verified")) for t, r in st0.items()},
           "rows": [(j["name"], j["row"].state.text()) for j in d.jobs]})
    # rows that came back as FAIL: the user's Retry (resumes the failed step in the same profile)
    for j in list(d.jobs):
        if j["state"] in ("failed", "hello_failed") and j["row"].retryb.isVisible():
            print(f"TEST: Retry clicked for {j['name']} ({j['row'].state.text()})", flush=True)
            j["row"].retryb.click()
            pump(1)
    pump(3)
    shot("06b_after_retry_click.png", d)
    ok = wait(lambda: all(j["state"] in ("done", "failed", "hello_failed", "cancelled") for j in d.jobs), 2700, 1.0)
    pump(5)
    shot("07_final_rows.png", d)
    # per account
    st = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"]
    for t, r in sorted(st.items(), key=lambda x: x[1].get("created", 0)):
        j = next((x for x in d.jobs if x.get("p") is not None and x["p"].tag == t), None)
        row = j["row"].state.text() if j else f"(not resumed: {r.get('status')} {r.get('reason', '')})"
        if j:
            j["row"].grab().save(os.path.join(OUT, f"08_row_{r.get('name')}.png"))
        cu = chat_users(t) or {}
        n_hi = sum(1 for u in (cu.get("user") or []) if u.strip().lower() == "hi")
        cs = chat_shot(t, f"09_chat_{r.get('name')}.png")
        hs = ctl.hello.get(t)
        ev = r.get("signup_evidence") or []
        new = bool(r.get("account_new"))
        ok_acc = "PASS" in row and new and "invite" in ev and hs.get("status") == "sent" and n_hi == 1
        check(f"Account {r.get('email') or r.get('name')}: referral applied (invite + new account) + signed in + 'Hi' confirmed once",
              ok_acc, {"row": row, "failed_step": r.get("failed_step"), "reason": r.get("reason"), "evidence": ev,
                       "account_created": r.get("account_created"), "account_new": new, "hello": hs.get("status"),
                       "hello_confirmed_by": hs.get("confirmed_by"), "hi_in_chat": n_hi, "chat_user_msgs": (cu.get("user") or [])[:6],
                       "row_png": os.path.join(OUT, f"08_row_{r.get('name')}.png"), "chat_png": cs})
    pops = logl(r"Cent sign-in dialog .*-> 'Use Cent Browser without an account'")
    gone = logl(r"Cent sign-in dialog gone")
    check("Real Cent 'Sign in to Cent Browser?' popup answered with 'Use Cent Browser without an account' (verified gone)",
          bool(pops) and bool(gone), {"pressed": pops[:4], "gone": gone[:4]}, status=None if pops else "NOT RUN")
    sends = logl(r"dispatch \w+ setup-hi: sent")
    check("'Hi' never sent twice to one profile (dispatch log)", len(sends) == len({re.search(r'dispatch (\w+)', s).group(1) for s in sends}),
          sends)

elif PHASE == "gn":
    from hark_manager.ui import multiview
    st = json.load(open(os.path.join(config.APPDATA, "setup_state.json"), encoding="utf-8"))["profiles"]
    good = [t for t, r in sorted(st.items(), key=lambda x: x[1].get("created", 0)) if ctl.hello.status(t) == "sent"]
    print("signed-in 'Hi' profiles:", good, flush=True)
    # open the browsers that are needed (normal launch, bridge loaded)
    # each test profile needs its DevTools port (the harness types the long task / reads the chat through it):
    # a browser that is open without it is closed and opened again with its saved port
    for t in good:
        p = ctl.by_tag[t]
        port = (ctl.setup_state.get(t) or {}).get("port")
        if devtools(t)[1]:
            continue
        for x in psutil.process_iter(["name", "cmdline"]):
            try:
                if (x.info["name"] or "").lower() == "chrome.exe" and p.data_dir.lower() in " ".join(x.info["cmdline"] or []).lower():
                    x.kill()
            except Exception:
                pass
        pump(3)
        ctl.open_in(p, "https://hark.com/chat", extra=[f"--remote-debugging-port={port}", "--remote-allow-origins=*"])
        wait(lambda: bool(devtools(t)[1]), 40)
        print("relaunched with DevTools", t, port, bool(devtools(t)[1]), flush=True)
    ok = wait(lambda: all(ctl.bridge_seen(ctl.by_tag[t], 60) for t in good), 120)
    # the bridge extension was updated while these tabs were open: reload each Hark chat tab once so it runs the
    # current content script, then wait for fresh reports
    for t in good:
        ct = chat_tab(t)
        if ct:
            ws = websocket.create_connection(ct["webSocketDebuggerUrl"], suppress_origin=True, timeout=10)
            ws.send(json.dumps({"id": 1, "method": "Page.reload", "params": {}}))
            ws.close()
    pump(12)
    ok = wait(lambda: all(ctl.bridge_seen(ctl.by_tag[t], 30) for t in good), 120)
    print("bridges", {t: (ctl.bridge_ver(ctl.by_tag[t]), ctl.bridge_seen(ctl.by_tag[t], 30)) for t in good}, flush=True)
    if len(good) < 3:
        check("Get Note real test needs 3 signed-in profiles", False, good, status="NOT RUN")
    else:
        # X = the profile whose chat holds only 'Hi' (no older Get Note answers in it), so an older answer can never
        # be mistaken for the new one; Y busy too; Z not selected
        X, Y, Z = good[2], good[1], good[0]
        px, py, pz = ctl.by_tag[X], ctl.by_tag[Y], ctl.by_tag[Z]
        LONG = ("Write a detailed 1200-word essay about the history of the Silk Road trade routes, with five headed "
                "sections and a short conclusion.")
        from hark_manager.get_note import PROMPT
        ENT_JS = """(()=>{const l=document.querySelector('[data-testid=message-list]');if(!l)return '[]';
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
return JSON.stringify(es.map(e=>({id:e.getAttribute('data-message-id')||'',t:(e.innerText||'').trim()})))})()"""
        def norm(x):
            return " ".join((x or "").split())
        def reply_to(tag, msg_id):
            """Hark's answer to OUR message, read straight from the chat: the first later entry that quotes our
            prompt (quoted reply: prompt text + answer) or a plain reply that is neither the prompt nor the task."""
            t = chat_tab(tag)
            es = json.loads(cdp_eval(t["webSocketDebuggerUrl"], ENT_JS) or "[]") if t else []
            idx = next((i for i, e in enumerate(es) if msg_id and e["id"].replace("-", "").startswith(msg_id.replace("-", "")[:12])), None)
            if idx is None:
                return None, len(es)
            P, L_ = norm(PROMPT), norm(LONG)
            for e in es[idx + 1:]:
                tx = norm(e["t"])
                if tx.startswith(P) and len(tx) > len(P):
                    return tx[len(P):].strip(), e["id"]
                if tx and not tx.startswith(P) and not tx.startswith(L_) and len(tx) < 200:
                    return tx, e["id"]
            return "", None
        def start_task(tag):
            """Start a long task in that test profile's chat (CDP typing into its own tab)."""
            port = (ctl.setup_state.get(tag) or {}).get("port")
            ok_ = False
            for t in json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3).read()):
                if t.get("type") == "page" and t.get("url", "").startswith("https://hark.com/chat"):
                    ws = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=20)
                    try:
                        def c(i, m, p=None):
                            ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
                            while True:
                                r = json.loads(ws.recv())
                                if r.get("id") == i:
                                    return r
                        c(1, "Runtime.evaluate", {"expression": "(()=>{const e=document.querySelector('textarea[data-testid=chat-input]')||document.querySelector('textarea,[contenteditable=true]');e.focus();return !!e})()", "returnByValue": True})
                        c(2, "Input.insertText", {"text": LONG})
                        time.sleep(0.5)
                        c(3, "Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"})
                        c(4, "Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
                        ok_ = True
                    finally:
                        ws.close()
                    break
            return ok_
        def working(tag):
            p = ctl.by_tag[tag]
            return any(h.get("working") for h in ((ctl.state.get(p.directory) or {}).get("hark") or {}).values())
        def prompts(tag):
            """Get Note prompts sent to that profile (dispatch log: one line per message that went out)."""
            return len(logl(f"dispatch \\w+ get-note -> {tag} "))
        p0 = {t: prompts(t) for t in (X, Y, Z)}
        started = start_task(X)
        busy = wait(lambda: working(X), 60)
        check("Test setup: a long task is running in X's chat (agent busy) before Get Note", started and busy,
              {"started": started, "working": busy})
        win.open_multiview()
        mv = win.mv
        ok = wait(lambda: mv is not None and len(mv.panes) >= 3, 60)
        pane = next(pn for pn in mv.panes if pn.dir == px.directory)
        pump(2)
        t_click = time.time()
        pane.b_note.click()                     # the notepad icon, once
        sent = wait(lambda: logl(r"dispatch \w+ get-note: sent") and ctl.getnote.last_for(X) and ctl.getnote.last_for(X)["status"] in ("reading", "saved"), 90)
        r = ctl.getnote.last_for(X)
        was_busy = working(X) or bool(r.get("busy"))
        pump(2)
        shot("10_mv_note_pending.png", mv)
        check("Notepad icon on a BUSY profile: sent at once (no wait for idle), 'Note pending: Hark busy…'",
              sent and time.time() - t_click < 90 and r.get("busy") and bool(logl(f"get note .* {X}: Hark busy, sending anyway")),
              {"status": r["status"], "busy": r.get("busy"), "status_text": ctl.getnote.status_text(X),
               "secs_to_send": round(time.time() - t_click, 1)})
        ok = wait(lambda: ctl.getnote.last_for(X)["status"] in ("saved", "failed"), 660, 1.0)
        r = ctl.getnote.last_for(X)
        note = ctl.notes.latest_reply(X)
        cu = chat_users(X) or {}
        pump(3)
        for pn in mv.panes:
            pn.refresh()
        hdr = pane.proj.text()
        shot("11_mv_header_note.png", mv)
        pane.head.grab().save(os.path.join(OUT, "11b_header_X.png"))
        chat_shot(X, "12_chat_X_prompt_reply.png")
        ans, rid = reply_to(X, r.get("msg_id"))
        check("Busy profile: saved note is Hark's reply to OUR prompt ('Project · Goal'), not the task output; header shows it",
              r["status"] == "saved" and "\u00b7" in note and len(note) < 120 and norm(note) == norm(ans) and hdr == "|  " + note
              and prompts(X) - p0[X] == 1,
              {"note": note, "header": hdr, "status": r["status"], "reason": r["reason"], "prompts_sent_X": prompts(X) - p0[X],
               "our_msg_id": r.get("msg_id"), "chat_reply_to_our_msg": ans, "chat_reply_id": rid, "chat_last": (cu.get("last") or "")[-120:]})
        # ---- bulk: X + Y selected (Y busy), Z not selected ----
        start_task(Y)
        wait(lambda: working(Y), 60)
        def fake_exec(self):
            for cb in self.boxes:
                cb.setChecked(cb.property("dir") in (px.directory, py.directory))
            self.grab().save(os.path.join(OUT, "13_get_notes_dialog.png"))
            listed = [cb.text() for cb in self.boxes]
            enabled = [cb.isEnabled() for cb in self.boxes]
            print("GetNotes list", listed, enabled, flush=True)
            FAKE["listed"], FAKE["enabled"] = listed, enabled
            return QDialog.Accepted
        FAKE = {}
        multiview.GetNotesDialog.exec = fake_exec
        n0 = len(logl(r"dispatch \w+ get-note: (queued|sent)"))
        q0 = {t: prompts(t) for t in (X, Y, Z)}
        mv.b_notes.click()
        ok = wait(lambda: all(ctl.getnote.last_for(t)["status"] in ("saved", "failed") for t in (X, Y)), 700, 1.0)
        pump(3)
        q1 = {t: prompts(t) for t in (X, Y, Z)}
        for pn in mv.panes:
            pn.refresh()
        shot("14_mv_after_bulk.png", mv)
        check("Bulk Get Notes: busy profiles listed + selectable; exactly one prompt per selected profile (X, Y busy), none to Z",
              all(FAKE.get("enabled", [False])) and q1[X] - q0[X] == 1 and q1[Y] - q0[Y] == 1 and q1[Z] == q0[Z]
              and all(ctl.getnote.last_for(t)["status"] == "saved" for t in (X, Y)),
              {"listed": FAKE.get("listed"), "enabled": FAKE.get("enabled"), "new_prompts": {t: q1[t] - q0[t] for t in (X, Y, Z)},
               "notes": {t: ctl.notes.latest_reply(t) for t in (X, Y)}})
        chat_shot(Y, "15_chat_Y_bulk.png")
        for t_ in (X, Y):
            rr = ctl.getnote.last_for(t_)
            a_, id_ = reply_to(t_, rr.get("msg_id"))
            check(f"Bulk {t_}: saved note == Hark's reply to OUR bulk prompt in the chat",
                  rr["status"] == "saved" and norm(ctl.notes.latest_reply(t_)) == norm(a_),
                  {"note": ctl.notes.latest_reply(t_), "our_msg_id": rr.get("msg_id"), "chat_reply": a_, "chat_reply_id": id_})
        # ---- close X's browser -> Closed > Last Project ----
        saved = json.load(open(os.path.join(config.APPDATA, "project_notes.json"), encoding="utf-8"))
        note_x = ctl.notes.latest_reply(X)
        mv.close()
        pump(2)
        for x in psutil.process_iter(["name", "cmdline"]):
            try:
                if (x.info["name"] or "").lower() == "chrome.exe" and px.data_dir.lower() in " ".join(x.info["cmdline"] or []).lower():
                    x.kill()
            except Exception:
                pass
        wait(lambda: not ctl.windows.get(px.directory), 30)
        win.raise_()
        page.set_tab("closed")
        pump(3)
        page.rebuild()
        pump(2)
        row = page.items.get(px.directory)
        txt = row.proj.text() if row is not None and hasattr(row, "proj") else ""
        shot("16_closed_last_project.png", win)
        check("Closed → Last Project shows the same note after the browser closed; saved in project_notes.json",
              txt == note_x and note_x and note_x in json.dumps(saved, ensure_ascii=False), {"closed_row": txt, "note": note_x})

print("SUMMARY", {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
os._exit(0)
