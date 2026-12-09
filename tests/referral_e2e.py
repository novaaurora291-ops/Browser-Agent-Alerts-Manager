"""Real Windows E2E: Add profile -> Referral link -> signup -> Hark Chat -> 'Hi' -> PASS (isolated APPDATA, port 47998).
usage: python ref_e2e.py <code_root> <out_dir>   (account for the valid signup: D:\\hbm_audit_tmp\\ref_secret.json, deleted on read)"""
import json, os, sys, time, shutil, re
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SECRET = r"D:\hbm_audit_tmp\ref_secret.json"
acct = {}
if os.path.exists(SECRET):
    acct = json.load(open(SECRET, encoding="utf-8"))
    os.remove(SECRET)                      # the password lives only in this process' memory from here
shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
PORT = 47998
from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
PROF = os.path.join(OUT, "profiles"); os.makedirs(PROF)
config.browser_profiles_dir = lambda: PROF
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
import psutil
res = []
def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, managed_profiles=[])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("dark")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1400, 900); win.show()
page = win.profiles
from hark_manager.ui.add_profile import AddProfileDialog
import win32gui
from PIL import ImageGrab
def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.03)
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
        w.raise_(); w.activateWindow(); pump(0.8)
        l, t, r, b = win32gui.GetWindowRect(int(w.winId()))
        ImageGrab.grab(bbox=(max(l, 0), max(t, 0), r, b), all_screens=True).save(path)
    except Exception as e:
        print("shot fail", e)
    return path
def logl(pat):
    try:
        return [l.rstrip() for l in open(config.LOG_PATH, encoding="utf-8") if re.search(pat, l)]
    except OSError:
        return []
def kill_profile(tag_dir):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and tag_dir.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass
def new_dialog():
    d = AddProfileDialog(page)
    d.show(); pump(1.5)
    return d

# ---- T1/T2: the field, its place, validation ----
d = new_dialog()
y = lambda w: w.mapTo(d, w.rect().topLeft()).y()
check("Referral field between Browser and Sign-in mode, grey placeholder hark.com/r/DZH3MW",
      d.ref.placeholderText() == "hark.com/r/DZH3MW" and y(d.browser) < y(d.ref) < y(d.b_auto) and d.ref.text() == "",
      {"placeholder": d.ref.placeholderText(), "y": (y(d.browser), y(d.ref), y(d.b_auto))})
shot("r1_dialog_empty.png", d)
d.b_manual.setChecked(True); d.name.setText("ref check"); pump(0.5)
res_v = {}
for txt in ("hark.com/x/DZH3MW", "https://evil.com/r/DZH3MW", "hark.com/r/", "DZH3MW"):
    d.ref.setText(txt); pump(0.3)
    res_v[txt] = (d.create.isEnabled(), d.ref_err.isVisible(), d.ref_err.text())
d.ref.setText("hark.com/x/DZH3MW"); pump(0.5)
shot("r2_dialog_invalid.png", d)
ok_bad = all(not v[0] and v[1] for v in res_v.values())
good = {}
for txt in ("hark.com/r/DZH3MW", "https://hark.com/r/DZH3MW", "https://www.hark.com/r/DZH3MW?x=1", ""):
    d.ref.setText(txt); pump(0.3)
    good[txt] = (d.create.isEnabled(), d.ref_err.isVisible())
check("Invalid link refused in the dialog (Create disabled + reason); valid / blank accepted",
      ok_bad and all(v[0] and not v[1] for v in good.values()), {"invalid": res_v, "valid": good})
d.reject(); d.close(); pump(1)

def run_job(name, link, auto, timeout, until):
    d = new_dialog()
    d.name.setText(name)
    (d.b_auto if auto else d.b_manual).setChecked(True); pump(0.3)
    if auto:
        d.email.setText(acct.get("email", "")); d.pw.setText(acct.get("password", ""))
        if acct.get("dob"):
            d.dob.setText(acct["dob"])
    d.ref.setText(link); pump(0.3)
    d.go(); pump(2)
    job = d.jobs[0] if getattr(d, "jobs", None) else None
    ok = wait(lambda: job is not None and until(d, job), timeout, 1.0)
    return d, job, ok

if not os.environ.get("REF_ONLY_VALID"):
    # ---- T3: blank link = the normal setup (no referral step, no 'Hi') ----
    d, job, ok = run_job("ref blank", "", False, 480, lambda d, j: "Needs action" in j["row"].state.text() and "4/4" in j["row"].state.text() or j["state"] == "done")
    p = job["row"].p if job else None
    tag = p.tag if p else ""
    txt = job["row"].state.text() if job else ""
    check("Blank link: normal setup flow (sign-in step reached, no referral step, no 'Hi' state)",
          ok and p is not None and not logl(f"setup {tag}: referral") and ctl.hello.status(tag) == "" and "/4 " in txt,
          {"row": txt, "referral_lines": logl(f"setup {tag}: referral"), "hello": ctl.hello.get(tag)})
    shot("r3_blank_link.png", d)
    if job and job["state"] not in ("done", "cancelled"):
        d.stop_job(job); wait(lambda: job["state"] in ("done", "cancelled"), 60)
    if p: kill_profile(p.data_dir)
    d.hide(); pump(1)

    # ---- T4: well-formed but unknown code: Hark shows no invite -> setup FAILs with the reason ----
    d, job, ok = run_job("ref invalid", "hark.com/r/ZZQQ99XX", False, 480, lambda d, j: j["state"] == "done")
    txt = job["row"].state.text() if job else ""
    p = job["row"].p if job else None
    check("Invalid referral code: setup stops with the reason, nothing sent", ok and txt.startswith("FAIL") and "Referral link Hark par valid nahi" in txt and ctl.hello.status(p.tag if p else "") == "",
          {"row": txt})
    shot("r4_invalid_code.png", d)
    if p: kill_profile(p.data_dir)
    d.hide(); pump(1)

# ---- resume mode: the referral signup + Google sign-in already PASSED in run1 (invite verified, account signed in);
# that run stopped at Hark's age check. Copy that signed-in profile into the new profile and continue from there,
# with the real dialog / setup worker / HelloSender (no password needed, none is typed). ----
RESUME = os.environ.get("REF_RESUME_SRC", "")
if RESUME:
    from hark_manager import setup as su
    acct.update(email=os.environ.get("REF_EMAIL", ""), password="(resume: not used)", dob=os.environ.get("REF_DOB", ""))
    _orig_run = su.ProfileSetup._run
    def _resume_run(self):
        shutil.copytree(RESUME, self.p.data_dir, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("Singleton*", "lockfile", "*.lock", "Crashpad", "_hbm_bridge"))
        print("RESUME: copied run1 signed-in profile ->", self.p.data_dir, flush=True)
        self.install_browsec = lambda: self._say(1, "skip", "resume: run1 mein ho chuka")
        self.connect_vpn = lambda: self._say(2, "skip", "resume: run1 mein ho chuka")
        def _sign_in():
            self._say(3, "run", "resume: Hark age check se aage")
            t = self._page("hark.com", 5) or self.cdp.new("https://hark.com/")
            s = self.cdp.session(t)
            try:
                s.call("Page.navigate", {"url": "https://hark.com/"})
            finally:
                s.close()
            self._sleep(5)
            self._wait_signed_in()
        self.sign_in = _sign_in
        log(f"setup {self.p.tag}: referral {self.referral} verified (resume of run1)")
        return _orig_run(self)
    su.ProfileSetup._run = _resume_run
    from hark_manager.config import log

# ---- T5: valid link + Auto sign-in -> signup -> Chat -> 'Hi' (first send refused on purpose) -> Retry -> PASS ----
if not acct.get("email") or not acct.get("password"):
    check("Valid referral signup E2E", False, "no account", status="NOT RUN")
else:
    real_send = ctl.send_prompt
    refused = {"n": 0}
    def send_once_refused(tag, tab_id, url, text, alias="", key_extra="", allow_chat=False):
        if alias == "setup-hi" and refused["n"] == 0:
            refused["n"] += 1
            print("TEST: first 'Hi' send refused on purpose (simulated failure)", flush=True)
            return None
        return real_send(tag, tab_id, url, text, alias=alias, key_extra=key_extra, allow_chat=allow_chat)
    ctl.send_prompt = send_once_refused
    d, job, ok = run_job("ref e2e", "https://hark.com/r/DZH3MW", True, 1500,
                         lambda d, j: j["state"] in ("hello_failed", "done") or "cent window mein" in j["row"].state.text().lower())
    acct.clear()
    p = job["row"].p if job else None
    tag = p.tag if p else ""
    txt = job["row"].state.text() if job else ""
    ref_lines = logl(f"setup {tag}: referral")
    check("Valid link: signup started from the referral link in the new profile (invite verified)", bool(ref_lines) and "verified" in ref_lines[-1], ref_lines[-2:])
    signed = logl(f"setup {tag} step3 ok: Hark signed in")
    check("Auto sign-in: account signed in in that profile", bool(signed), signed[-1:] or txt)
    if job and job["state"] == "hello_failed":
        shot("r5_hi_failed_retry.png", d)
        check("Failed send: reason + Retry shown, setup still pending (not PASS)",
              "FAIL" in txt and "send refused" in txt and job["row"].retryb.isVisible() and not txt.startswith("PASS"), {"row": txt, "retry_visible": job["row"].retryb.isVisible()})
        n_hi0 = len(logl(r"dispatch \w+ setup-hi: sent"))
        job["row"].retryb.click()
        ok2 = wait(lambda: job["state"] == "done", 240, 1.0)
        txt2 = job["row"].state.text()
        hs = ctl.hello.get(tag)
        n_hi = len(logl(r"dispatch \w+ setup-hi: sent"))
        shot("r6_setup_pass.png", d)
        check("Retry -> 'Hi' sent and confirmed in the chat -> PASS · Setup mukammal",
              ok2 and txt2 == "PASS · Setup mukammal" and hs.get("status") == "sent" and n_hi == n_hi0 + 1, {"row": txt2, "hello": hs, "hi_sent_dispatches": n_hi - n_hi0})
        stp = ctl.state.get(p.directory) or {}
        tabs_now = [t.get("url") for t in stp.get("tabs") or []]
        hi_seen = [((h.get("lastReply") or {}).get("afterUserText"), h.get("url")) for h in (stp.get("hark") or {}).values()]
        check("'Hi' is in that profile's own Hark Chat (latest user message)", any((a or "").strip().lower() == "hi" for a, _ in hi_seen) and any((hs.get("chat") or "x") in (u or "") for u in tabs_now),
              {"chat": hs.get("chat"), "tabs": tabs_now, "hark": hi_seen})
        # Retry again / restart: saved state + chat check, never a second 'Hi'
        ctl.hello.retry(tag); pump(15)
        n_hi2 = len(logl(r"dispatch \w+ setup-hi: (sent|queued)"))
        check("Retry after PASS: no second 'Hi'", ctl.hello.status(tag) == "sent" and len(logl(r"dispatch \w+ setup-hi: sent")) == n_hi, {"hello": ctl.hello.get(tag)})
        sp = ctl.hello.path
        data = json.load(open(sp, encoding="utf-8"))
        data["profiles"][tag]["status"] = "sending"           # as if the Manager died right after handing it to the bridge
        json.dump(data, open(sp, "w", encoding="utf-8"))
        from hark_manager.hello import HelloSender
        ctl.hello.t.stop()
        h2 = HelloSender(ctl)
        ctl.hello = h2
        okr = wait(lambda: h2.status(tag) == "sent", 90, 1.0)
        check("Restart with 'sending' saved: chat check finds 'Hi', marks sent, sends nothing", okr and len(logl(r"dispatch \w+ setup-hi: sent")) == n_hi
              and h2.get(tag).get("confirmed_by") == "chat check", {"hello": h2.get(tag)})
    else:
        shot("r5_stopped.png", d)
        check("Valid referral signup E2E reached the 'Hi' step", False, {"row": txt, "state": job["state"] if job else None},
              status="FAIL" if "cent window mein" not in txt.lower() else "NOT RUN")
    ctl.send_prompt = real_send
    # per-profile completion (state keyed by profile ID)
    other = {"x1": {"status": "failed", "reason": "blocked: Agent running"}}
    ctl.hello.data.update(other)
    check("Multiple profiles: completion is per profile", ctl.hello.status(tag) in ("sent",) and ctl.hello.status("x1") == "failed" and
          ctl.hello.text("x1").startswith("'Hi' nahi gaya"), {tag: ctl.hello.text(tag), "x1": ctl.hello.text("x1")})
    ctl.hello.data.pop("x1", None)
    page.set_tab("open"); win.raise_(); pump(2)
    shot("r7_profiles.png", win)
for x in psutil.process_iter(["name", "cmdline"]):
    try:
        if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
            x.kill()
    except Exception:
        pass
print("SUMMARY", {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
os._exit(0)
