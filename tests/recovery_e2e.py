"""v1.0.38 Refresh recovery e2e: the REAL Manager (Controller, Profiles page, Refresh buttons, step list) + REAL Cent profiles +
the REAL bridge 1.0.38, fully isolated (APPDATA / profiles under D:\\hbm39_test, bridge port 48201, proxies 4821x; never
the user's profiles, port 47823 or Credential Manager).
Browsec is a stand-in (named so the bridge treats it as Browsec) that holds the proxy with a PAC to tests/vpn_auth_proxy.py
(407 proxy auth like Browsec); "down" = Browsec connected but no internet. hide.me = the stand-in with hide.me's store id
(see tests/vpn_fallback_e2e.py). Test-only hooks: every launch gets a --remote-debugging-port (to check / break things
from outside) and the Browsec stand-in folder is added to the profile's --load-extension list (a real profile has Browsec
from the store).
  S1 healthy profile, window minimized: master Refresh -> window restored + in front, Hark step tab active, all steps
     OK (Hark WARN: test profiles are signed out), the user's own tab active again at the end, step log written
  S2 VPN unknown (proxy dead, NO Hark tab): master Refresh -> Hark tab opened in front (unreachable -> WAIT), VPN test
     tab active, Browsec reconnect with its Extensions page active, hide.me popup active, internet back, Hark re-checked
  S3 VPN refresh icon (steps 1-3) on hide.me with Browsec working again -> back on Browsec
  S4 VPN not connected (Browsec off, plain internet works) -> VPN icon reconnects Browsec -> VPN on
  S5 bridge installed but dead (switched off) -> master Refresh switches it On (Extensions page in front) -> live
  S6 Hark unreachable with a working VPN -> FAILED at step 2, the Hark tab stays in front, VPN step never runs
  S7 bridge NOT installed -> master Refresh installs it (Extensions > Load unpacked, visible) -> connected
  S8 header Refresh: every open profile, one at a time, then the refresh; summary OK / FIXED / FAILED per profile
Screenshots: D:\\hbm39_test\\shots (a visible VPN step + the step list).
  v1.0.39 FAST + kill switch: S2 now expects NO Browsec reconnect step (one quick test, then the kill-switch switch to
     hide.me USA) and runs a LEAK PROBE page (tests/ks_leak_lib.py, echo server on this PC's LAN IP) through the whole fix:
     zero direct requests allowed; the bridge's test page gets the simulated exit country via the test-only hbm_test_geo.
  S9 v1.0.39 US lock: Browsec exits outside the US (simulated NL) -> VPN icon -> (v1.0.39: no Browsec reconnect) ->
     hide.me asked for US (restart once to load it) -> USA -> 'VPN on · US (hide.me)'; country decisions in the log
The local test proxies have no geography (they exit through this PC's own line): the exit country in the bridge's VPN
reports is set by the test (GEO: Browsec stand-in -> GEO["browsec"], hide.me stand-in -> US) before the real Controller
reads them; the hide.me stand-in answers its own IP lookups with its server's country (see vpn_fallback_e2e.py).
usage: python tests/recovery_e2e.py [code_root]"""
import json, os, re, shutil, subprocess, sys, time, urllib.request, traceback

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.environ.get("HBM_REC_E2E") or r"D:\hbm40_test\e2e_rec"
assert "hbm39_test" in OUT or "hbm40_test" in OUT or "hbm41_test" in OUT, "isolated test dir only"
RUN = os.path.join(OUT, time.strftime("run_%H%M%S"))
os.makedirs(RUN)
SHOTS = os.path.join(os.path.dirname(OUT), "shots")
os.makedirs(SHOTS, exist_ok=True)
PORT, PX, CTRL, PX2, CTRL2, PX3, CTRL3 = 48201, 48211, 48212, 48213, 48214, 48215, 48216
CDP = {"reca01": 48205, "recb01": 48206, "recc01": 48207}
os.environ["APPDATA"] = os.path.join(RUN, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(RUN, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(RUN, "qsettings.ini")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_BRIDGE_PORT"] = str(PORT)
os.environ["HBM_E2E_DIR"] = RUN
os.environ["QT_QPA_PLATFORM"] = "windows"      # real windows: the step list and the front window are checked / grabbed
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
R, NR = [], []


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:1200]}") + ("" if not ok or not ev else f"  [{str(ev)[:300]}]"), flush=True)


from hark_manager import config   # noqa: E402
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
PROF = os.path.join(RUN, "profiles")
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
config.TOOL_DIR = os.path.join(RUN, "tool")
from hark_manager import bridge as bm   # noqa: E402
bm.BRIDGE_PORT = PORT
assert config.APPDATA.lower().startswith(RUN.lower()), config.APPDATA
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
import vpn_fallback_e2e as E   # noqa: E402  (stand-ins + CDP helpers)
from hark_manager import vpn_fallback as vf, recovery as rc, chrome, installer   # noqa: E402
CENT = E.CENT
TAGS = {"reca01": "Rec A", "recb01": "Rec B (no bridge)", "recc01": "Rec C (Hark blocked)"}
for t in TAGS:
    os.makedirs(os.path.join(PROF, t), exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False, low_usage_sound=False,
          auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False, keep_docked=False, vpn_auto_fallback=True,
          # v1.0.40 short names off here: this test names its profiles 'Rec A / B / C' in its checks (short names: tests/short_names_e2e.py)
          short_names={"enabled": False, "migrated": "1.0.40", "prefix": "C", "lock": True},
          managed_profiles=[{"id": t, "name": n, "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t, n in TAGS.items()])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

# ---- stand-ins: Browsec (auth proxy PX), Browsec for C (no-auth proxy PX3), hide.me (servers on PX2) ----
browsec = E.make_browsec(RUN)
browsec_c = os.path.join(RUN, "browsec_c"); os.makedirs(browsec_c)
json.dump(json.load(open(os.path.join(browsec, "manifest.json"))), open(os.path.join(browsec_c, "manifest.json"), "w"))
open(os.path.join(browsec_c, "bg.js"), "w").write(E.BROWSEC_BG.replace(f"127.0.0.1:{E.PX}", f"127.0.0.1:{PX3}").replace(str(E.PX), str(PX3)))
E.PX2 = PX2
pkg, perr = vf.ensure_package()       # the real store package only for its key (the stand-in keeps hide.me's id)
key = json.load(open(os.path.join(pkg, "manifest.json")))["key"] if pkg else None
shutil.rmtree(vf.ext_dir(), ignore_errors=True)
E.HIDEME_BG = E.HIDEME_BG.replace(str(48185), str(PX2))
hsim = E.make_hideme_sim(RUN, key, vf.ext_dir()) if key else None
open(os.path.join(browsec, "bg.js"), "w").write(E.BROWSEC_BG.replace(str(E.PX), str(PX)))
procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX), str(CTRL), os.path.join(RUN, "px.jsonl")]),
         subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX2), str(CTRL2), os.path.join(RUN, "px2.jsonl"), "noauth"]),
         subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX3), str(CTRL3), os.path.join(RUN, "px3.jsonl"), "noauth"])]
time.sleep(2)
from ks_leak_lib import LeakLab   # noqa: E402  (v1.0.39 leak probe: echo server on this PC's LAN IP)
LAB = LeakLab(os.path.join(RUN, "leak.jsonl"), ports=(48221, 48222, 48223)).start()


def mode(m, ctrl=CTRL):
    return urllib.request.urlopen(f"http://127.0.0.1:{ctrl}/mode?m={m}", timeout=5).read().decode()


# ---- test hooks on the launch path ----
_lm = chrome.launch_managed


def launch_managed(p, exe, url=None, new_window=False, ext_dir=None, extra=None, minimized=False):
    ex = list(extra or [])
    if not any(str(a).startswith("--remote-debugging-port=") for a in ex):
        ex.append(f"--remote-debugging-port={CDP[p.tag]}")
    ex.append("--disable-features=DisableLoadExtensionCommandLineSwitch")
    return _lm(p, exe, url, new_window, ext_dir, ex, minimized)


chrome.launch_managed = launch_managed
from PySide6.QtWidgets import QApplication, QWidget   # noqa: E402
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style, pages, widgets as W   # noqa: E402
from hark_manager import core   # noqa: E402
ctl = core.Controller(); style.apply_theme("light")
_ld = ctl.vpnfb.launch_dirs
VPN_OF = {"reca01": browsec, "recb01": browsec, "recc01": browsec_c}


def launch_dirs(p, bridge_dir):
    d = _ld(p, bridge_dir)
    return [VPN_OF[p.tag]] + (d if isinstance(d, list) else [d])


ctl.vpnfb.launch_dirs = launch_dirs
GEO = {"browsec": "US"}
_hr = ctl.handle_report


def handle_report(rep):
    # v1.0.39: simulated exit country of the local test proxies (see the docstring)
    v = rep.get("vpn") if isinstance(rep, dict) else None
    if isinstance(v, dict) and v.get("state") == "on" and v.get("country"):
        v["real_country"] = v["country"]
        v["country"] = "US" if v.get("ext") == "hide.me" else GEO["browsec"]
    return _hr(rep)


ctl.handle_report = handle_report
page = pages.ProfilesPage(ctl)
mgr = QWidget(); mgr.setWindowTitle("HBM recovery e2e (Manager stand-in)"); mgr.resize(700, 400); mgr.show()
A, B, C = (ctl.profile("hbm:" + t) for t in TAGS)


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.02)


def targets(p):
    try:
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{CDP[p.tag]}/json/list", timeout=5).read())
    except Exception:
        return []


def cdp(p, url_part, expr, kind="page"):
    import websocket
    for t in targets(p):
        if t["type"] == kind and url_part in t["url"]:
            ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=60, suppress_origin=True)
            try:
                ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
                while True:
                    m = json.loads(ws.recv())
                    if m.get("id") == 1:
                        return (m.get("result") or {}).get("result", {}).get("value")
            finally:
                ws.close()
    return None


def set_geo(p):
    """v1.0.39 TEST-ONLY: the bridge's kill-switch test page (vpnSwitch -> ksTestTab) reads the simulated exit country per
    VPN from chrome.storage.local hbm_test_geo (the local test proxies exit through this PC's own line)."""
    import websocket
    geo = {"browsec": GEO["browsec"], "hideme": "US"}
    expr = "chrome.storage.local.set({hbm_test_geo: %s}).then(() => 'ok')" % json.dumps(geo)
    for _ in range(40):
        if cdp(p, "/sw.js", expr, kind="service_worker") == "ok":
            return True
        bid = next((m.group(1) for t in targets(p) for m in [re.match(r"chrome-extension://([a-p]{32})/sw\.js", t["url"])] if m), "") or installer.bridge_ext_id(p)
        pg = [t for t in targets(p) if t["type"] == "page"]
        if pg and bid:
            try:
                ws = websocket.create_connection(pg[0]["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
                for i, (m, prm) in enumerate((("ServiceWorker.enable", {}), ("ServiceWorker.startWorker", {"scopeURL": f"chrome-extension://{bid}/"}))):
                    ws.send(json.dumps({"id": 100 + i, "method": m, "params": prm}))
                    while json.loads(ws.recv()).get("id") != 100 + i:
                        pass
                ws.close()
            except Exception:
                pass
        pump(0.5)
    return False


def new_tab(p, url):
    import websocket
    ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP[p.tag]}/json/version", timeout=5))
    ws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    ws.send(json.dumps({"id": 1, "method": "Target.createTarget", "params": {"url": url}}))
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == 1:
            ws.close()
            return m.get("result", {}).get("targetId")


def close_tabs(p, pat):
    for t in targets(p):
        if t["type"] == "page" and re.search(pat, t["url"]):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{CDP[p.tag]}/json/close/{t['id']}", timeout=5).read()
            except Exception:
                pass


def wins(p):
    out = set()
    for it in chrome.windows_for(p):
        out.add(int(it[0]) if isinstance(it, (tuple, list)) else int(it))
    return out


def fg_is(p):
    return chrome.foreground() in wins(p)


def active_url(p):
    st_ = ctl.state.get(p.directory) or {}
    tabs = st_.get("tabs") or []
    wf = {w["id"] for w in (st_.get("windows") or []) if w.get("focused")}
    act = [t for t in tabs if t.get("active") and (not wf or t.get("windowId") in wf)] or [t for t in tabs if t.get("active")]
    return act[0].get("url", "") if act else ""


def wait_live(p, sec, ver=True):
    end = time.time() + sec
    while time.time() < end:
        pump(0.5)
        if ctl.bridge_live(p) and (not ver or ctl.bridge_ver(p) == core.EXT_VERSION):
            return True
    return False


def shot(name):
    try:
        from PIL import ImageGrab
        fp = os.path.join(SHOTS, name)
        ImageGrab.grab(all_screens=True).save(fp)
        return fp
    except Exception as e:
        return f"no screenshot: {e}"


SAMPLES = []


def drive(run, sec, on_sample=None):
    """Pump the Manager while the run works; sample (step, window in front, active tab) every ~0.4 s."""
    p = ctl.profile(run.dir)
    end = time.time() + sec
    last = 0
    while time.time() < end and not run.done:
        pump(0.1)
        if time.time() - last > 0.4:
            last = time.time()
            s = (run.steps[run.cur] if run.cur >= 0 else "", fg_is(p), active_url(p), run.rows[max(run.cur, 0)]["detail"][:60])
            SAMPLES.append(s)
            if on_sample:
                on_sample(s)
    pump(2)
    return run.done


def card_button(p):
    w = page.items.get(p.directory)
    return getattr(w, "rec", None) or W.RecoveryButton(ctl, lambda: p)


def rows(run):
    return [(r["step"], r["state"]) for r in run.rows]


def logtext(p):
    try:
        return open(rc.log_path(p), encoding="utf-8").read()
    except OSError:
        return ""


try:
    ctl.vpnfb.save_rec(A, active=True)            # hide.me (stand-in) loaded from the start, Browsec holds the proxy
    ctl.open_in(A, "https://hark.com/")
    ok = wait_live(A, 60)
    page.rebuild(); pump(1)
    check("S0 profile A up with the bridge v1.0.39, Browsec + hide.me loaded", ok and isinstance(page.items.get(A.directory), pages.ProfileCard) or ok,
          [ctl.bridge_live(A), ctl.bridge_ver(A)])
    new_tab(A, "https://example.com/?user_tab=1"); pump(6)
    # ---------------- S1 healthy, window minimized ----------------
    import win32gui, win32con
    for h in wins(A):
        win32gui.ShowWindow(h, win32con.SW_MINIMIZE)
    pump(2)
    mgr.activateWindow(); mgr.raise_(); pump(1)
    ctl.bridge.queue_command(ctl.bridge_key(A), {"type": "rescan"})      # a fresh tab report: which tab the user is on
    end = time.time() + 40
    while time.time() < end and "user_tab=1" not in active_url(A):
        pump(0.5)
    user0 = active_url(A)
    SAMPLES.clear()
    card_button(A).click()
    run = ctl.recovery.run_for(A.directory)
    done = drive(run, 240)
    s1 = list(SAMPLES)
    print("   S1:", rows(run), run.status_text(), flush=True)
    check("S1 master Refresh on a healthy profile: 5 steps bridge, hark, vpn, status, refresh; none FAILED",
          done and [r["step"] for r in run.rows] == list(rc.FULL) and run.overall() in ("OK", "WARN") and not run.failed, rows(run))
    check("S1 minimized window restored and in front during the run (foreground = this profile's window)",
          any(x[1] for x in s1) and not any(win32gui.IsIconic(h) for h in wins(A)), s1[:12])
    check("S1 the Hark step's tab is the ACTIVE tab while step 2 runs", any(x[0] == "hark" and "hark.com" in x[2] for x in s1), [x for x in s1 if x[0] == "hark"][:8])
    pump(3)
    check("S1 at the end the user's own tab is active again", "user_tab=1" in active_url(A) and "user_tab=1" in user0, [user0, active_url(A)])
    lt = logtext(A)
    check("S1 step log file written with timestamps (1/5..5/5, [visible])", all(f"{i}/5" in lt for i in range(1, 6)) and "[visible]" in lt, lt[-600:])
    # ---------------- S2 VPN unknown, no Hark tab, proxy dead ----------------
    close_tabs(A, r"hark\.com"); pump(2)
    check("S2 pre: the bridge's test-only geo hook is set (simulated exit countries)", set_geo(A))
    new_tab(A, LAB.url()); pump(2)          # v1.0.39 leak probe page (kept open through the fix and the restart)
    mode("down")
    ctl.vpn_check(A); pump(25)
    before = ctl.vpn(A)
    SAMPLES.clear()
    shots = {}

    def grab(s):
        if s[0] == "vpn" and s[2].startswith("chrome://extensions") and "ext" not in shots:
            pump(0.6)
            shots["ext"] = shot("v38_visible_vpn_reconnect.png")
        if s[0] == "vpn" and "hbm_auto=1" in s[2] and "hide" not in shots:
            shots["hide"] = shot("v38_visible_hideme_step.png")
    t2 = time.time()
    card_button(A).click()
    run = ctl.recovery.run_for(A.directory)
    done = drive(run, 420, grab)
    s2 = list(SAMPLES)
    print("   S2:", before, rows(run), run.status_text(), round(time.time() - t2), "s", flush=True)
    seq = []
    for x in s2:
        u = x[2]
        k = ("hark" if "hark.com" in u else "test" if "hbm_nettest" in u else "browsec_page" if u.startswith("chrome://extensions") else
             "hideme_popup" if "hbm_auto=1" in u else "")
        if k and (not seq or seq[-1] != k):
            seq.append(k)
    print("   S2 active tabs in order:", seq, flush=True)
    print("   S2 badge before the click (proxy dead, no Hark tab):", before, flush=True)
    check("S2 Hark step opens a Hark tab in front, unreachable -> WAIT (VPN first), VPN FIXED, Hark re-checked (reachable)",
          done and run.row("hark")["state"] in ("FIXED", "WARN") and run.row("vpn")["state"] == "FIXED" and "after the VPN fix" in run.row("hark")["detail"], rows(run))
    # The sampled active tab comes from the bridge's tab reports, which can lag a short step (the Hark step on a dead proxy
    # shows Chrome's error page for ~4 s): when the first Hark sample is missed, the run's own log decides the order
    # ("2/5 Checking Hark ... loading the Hark tab" written before the bridge's "hide.me popup tab open").
    lt_s2 = logtext(A)
    lt_s2 = lt_s2[lt_s2.rfind("=== Refresh (master)"):]
    i_h, i_p = lt_s2.find("Checking Hark"), lt_s2.find("5 hide.me: connecting USA")
    hark_first = seq[:1] == ["hark"] or (0 <= i_h < i_p and "loading the Hark tab" in lt_s2[:max(i_p, 0)])
    print("   S2 first samples:", [(x[0], x[2][:60]) for x in s2[:12]], "| log order hark < popup:", 0 <= i_h < i_p, flush=True)
    check("S2 v1.0.39 FAST: Hark tab first, then hide.me's page in front - NO Browsec Extensions-page reconnect step any more",
          "hideme_popup" in seq and "browsec_page" not in seq and hark_first, [seq, i_h, i_p])
    lk = LAB.leaks(t2, time.time())
    check("S2 LEAK CHECK: the probe page sent ZERO requests directly during the whole fix (kill switch, restart included)", not lk, lk[:5])
    lt2 = logtext(A)
    check("S2 v1.0.40 the recovery log has the user's order, time-stamped: 1 block -> 2 Hark tabs closed -> 4 Browsec off -> 5 hide.me USA -> OFF after the US proof",
          all(x in lt2 for x in ("1 traffic BLOCKED", "2 Hark tabs closed", "4 off: ", "5 hide.me: connecting USA", "kill switch OFF"))
          and lt2.rindex("1 traffic BLOCKED") < lt2.rindex("2 Hark tabs closed") < lt2.rindex("4 off: ") < lt2.rindex("5 hide.me: connecting USA") < lt2.rindex("kill switch OFF")
          and "blackhole" not in lt2[lt2.rfind("=== Refresh (master)"):], lt2[-1500:])
    check("S2 v1.0.40 the step list shows ONE short line per step (details only in the log)",
          all(len(x) <= 48 for x in run.lines()) and run.short_of(2).startswith("VPN on"), run.lines())
    check("S2 VPN on through hide.me afterwards", ctl.vpn(A)[0] == "on" and "hide.me" in ctl.vpn(A)[1], ctl.vpn(A))
    lt = logtext(A)
    check("S2 the log has the VPN sub-steps (reconnect, hide.me)", "Browsec" in lt and "hide.me" in lt and "WAIT" in lt, lt[-900:])
    toast = W.RecoveryToast._inst
    if toast is not None:
        toast.show_for(ctl, A.directory); pump(1)
        tp = os.path.join(SHOTS, "v38_step_list.png")
        toast.grab().save(tp)
        check("S2 step list (toast) shows the steps with their outcome, one short line each (v1.0.40: '3/5 VPN on · US (hide.me)')",
              any(t.startswith("3/5 VPN on") for t in toast.texts) and all(len(t) <= 48 for t in toast.texts[1:]), toast.texts)
        print("   SHOT", tp, shots, flush=True)
    # ---------------- S3 VPN icon on hide.me, Browsec works again ----------------
    mode("normal")
    vbtn = W.VpnRefreshButton(ctl, lambda: A, W.VpnBadge(13), 13)
    vbtn.click()
    run = ctl.recovery.run_for(A.directory)
    done = drive(run, 240)
    print("   S3:", rows(run), ctl.vpn(A), flush=True)
    check("S3 VPN refresh icon = steps 1-3 (bridge, Hark, VPN) visible; on hide.me -> hide.me USA again (v1.0.40: Browsec not tried)",
          done and [r["step"] for r in run.rows] == list(rc.VPN_STEPS) and run.row("vpn")["state"] in ("OK", "FIXED")
          and ctl.vpn(A)[0] == "on" and "hide.me" in ctl.vpn(A)[1], [rows(run), ctl.vpn(A)])
    # ---------------- S4 VPN not connected ----------------
    bs_id = next((x["id"] for x in (ctl.vpn_raw(A).get("exts") or []) if "Browsec" in x["name"]), "")
    new_tab(A, f"chrome://extensions/?id={bs_id}"); pump(3)
    cdp(A, "chrome://extensions", f"chrome.management.setEnabled('{bs_id}', false).then(()=>'off')")     # Browsec switched off
    cdp(A, "chrome://extensions", "chrome.management.setEnabled('ohjocgmpmlfahafbipehkhbaacoemojp', false).then(()=>'off').catch(e=>'ERR '+e)")   # hide.me off too: no VPN
    close_tabs(A, r"^chrome://extensions")
    pump(3); ctl.vpn_check(A); pump(15)
    off = ctl.vpn(A)
    vbtn.click()
    run = ctl.recovery.run_for(A.directory)
    done = drive(run, 240)
    print("   S4:", off, rows(run), ctl.vpn(A), flush=True)
    check("S4 VPN not connected (no VPN on, plain internet works) -> VPN icon: block -> hide.me USA (v1.0.40, Auto fallback ON) -> VPN on · US (hide.me) (FIXED)",
          off[0] == "off" and done and run.row("vpn")["state"] == "FIXED" and ctl.vpn(A)[0] == "on" and "hide.me" in ctl.vpn(A)[1], [off, rows(run), ctl.vpn(A)])
    # ---------------- S5 bridge installed but dead (switched off) ----------------
    bid = installer.bridge_ext_id(A)
    if not bid:
        bid = next((m.group(1) for t in targets(A) for m in [re.match(r"chrome-extension://([a-p]{32})/sw\.js", t["url"])] if m), "")
    new_tab(A, f"chrome://extensions/?id={bid}"); pump(3)
    dis = cdp(A, "chrome://extensions", f"chrome.management.setEnabled('{bid}', false).then(()=>'off').catch(e=>'ERR '+e)")
    close_tabs(A, r"^chrome://extensions")
    end = time.time() + 110            # the badge says 'Extension not connected' after 90 s without a VPN report
    while time.time() < end and (ctl.bridge_live(A) or ctl.vpn(A)[0] != "unknown"):
        pump(1)
    dead = not ctl.bridge_live(A)
    badge0 = ctl.vpn(A)
    SAMPLES.clear()
    card_button(A).click()
    run = ctl.recovery.run_for(A.directory)
    done = drive(run, 300)
    s5 = list(SAMPLES)
    print("   S5:", dis, badge0, rows(run), run.row("bridge")["detail"], flush=True)
    check("S5 bridge switched off -> badge 'VPN ? · Extension not connected' before", dead and badge0[0] == "unknown", [dis, badge0])
    check("S5 master Refresh: step 1 switches the bridge On (its Extensions page in front) -> live -> FIXED, later steps run",
          done and run.row("bridge")["state"] == "FIXED" and ctl.bridge_live(A) and run.row("vpn")["state"] in ("OK", "FIXED", "WARN"), [rows(run), run.row("bridge")])
    check("S5 the fix ran in front (a window of this profile was the foreground during step 1)", any(x[0] == "bridge" and x[1] for x in s5), s5[:15])
    # ---------------- S6 Hark unreachable, VPN fine ----------------
    mode("nohark", CTRL3)
    ctl.open_in(C, "https://hark.com/")
    okc = wait_live(C, 60)
    ctl.refresh_windows(); pump(15)
    # the first page load of a new profile can win the race against the VPN setting its proxy (it then loaded
    # DIRECT): load the Hark tab again, now through the proxy that blocks hark.com
    cdp(C, "hark.com", "location.reload(); 1")
    pump(10)
    ctl.vpn_check(C); pump(15)
    vc = ctl.vpn(C)
    SAMPLES.clear()
    rb = W.RecoveryButton(ctl, lambda: C)
    rb.click()
    run = ctl.recovery.run_for(C.directory)
    done = drive(run, 240)
    pump(3)
    print("   S6:", vc, rows(run), run.status_text(), active_url(C), flush=True)
    print("   S6 hark_check:", {k: v for k, v in ((ctl.state.get(C.directory) or {}).get("hark_check") or {}).items() if k != "id"}, flush=True)
    check("S6 Hark unreachable while the VPN works -> VPN checked OK (nothing to fix), Hark re-checked -> FAILED at step 2, status/refresh not run, the Hark tab stays in front",
          okc and done and run.failed == "hark" and run.row("vpn")["state"] == "OK" and run.row("status")["state"] == "" and "hark.com" in active_url(C),
          [okc, vc, rows(run), active_url(C)])
    check("S6 the card says which step failed", "Step 2 failed" in (page.results.get(C.directory) or ("", "", ""))[1], page.results.get(C.directory))
    # ---------------- S7 bridge NOT installed ----------------
    chrome.launch_managed(B, CENT, "https://hark.com/", ext_dir=[browsec])     # opened by hand earlier: no bridge
    pump(12); ctl.refresh_windows(); pump(3)
    pre = chrome.bridge_devmode_state(B)
    SAMPLES.clear()
    rb2 = W.RecoveryButton(ctl, lambda: B)
    rb2.click()
    run = ctl.recovery.run_for(B.directory)
    done = drive(run, 360)
    s7 = list(SAMPLES)
    print("   S7:", pre, rows(run), run.row("bridge")["detail"], flush=True)
    check("S7 bridge not installed -> master Refresh installs it (Extensions > Load unpacked, in front) -> connected -> FIXED",
          not pre["installed"] and done and run.row("bridge")["state"] == "FIXED" and "installed" in run.row("bridge")["detail"] and ctl.bridge_live(B),
          [pre, rows(run), run.row("bridge")])
    check("S7 the install ran in front (a window of profile B was the foreground during step 1)", any(x[0] == "bridge" and x[1] for x in s7), s7[:15])
    # ---------------- S8 header Refresh ----------------
    t8 = time.time()
    page.refresh_btn.click()
    end = time.time() + 600
    while time.time() < end:
        pump(0.5)
        ar = ctl.recovery.all
        if ar is not None and ar.done and page.refresh_btn.isEnabled() and (ctl.fr.get("end") or 0) > t8:
            break
    ar = ctl.recovery.all
    summ = ar.summary() if ar else []
    runs = [ar.runs[d] for d in ar.dirs if d in ar.runs] if ar else []
    seqok = all(runs[i].t0 >= runs[i - 1].end_t - 0.5 for i in range(1, len(runs)))
    print("   S8:", summ, round(time.time() - t8), "s", flush=True)
    check("S8 header Refresh: every open profile recovered one at a time (A, B, C), then the existing refresh of all",
          ar is not None and ar.done and len(runs) == 3 and seqok and (ctl.fr.get("end") or 0) > t8 and ctl.fr.get("only") is None, [summ, seqok])
    check("S8 summary per profile: C FAILED (Hark blocked), A and B not failed", dict((n, s) for n, s, _t in summ).get(TAGS["recc01"]) == "FAILED"
          and all(s != "FAILED" for n, s, _t in summ if n != TAGS["recc01"]), summ)
    check("S8 the summary is on the header Refresh tooltip", TAGS["recc01"] + ": FAILED" in page.refresh_btn.toolTip(), page.refresh_btn.toolTip())
    # ---------------- S9 v1.0.39 US lock ----------------
    # v1.0.40: since S3 / S4 the profile stays on hide.me (a click no longer tries Browsec first): back to Browsec by hand
    ctl.bridge.queue_command(ctl.bridge_key(A), {"type": "vpn_back", "id": f"back{int(time.time())}"})
    pump(15)
    ctl.vpnfb.save_rec(A, active=False)
    ctl.vpnfb.fb[A.directory] = {"phase": "idle"}
    GEO["browsec"] = "NL"
    set_geo(A)
    ctl.vpn_check(A); pump(20)
    b0 = ctl.vpn(A)
    vb9 = W.VpnBadge(13); vb9.set_state(*b0, who=A.name)
    check("S9 Browsec working but exiting NL -> badge red 'VPN · Not US'", b0 == ("notus", "NL") and vb9.text() == "VPN · Not US", [b0, vb9.text()])
    asked = []
    _q = ctl.bridge.queue_command

    def q9(key, cmd):
        if cmd.get("type") in ("vpn_fallback", "vpn_switch"):
            asked.append(cmd.get("country"))
        return _q(key, cmd)
    ctl.bridge.queue_command = q9
    try:
        vbtn9 = W.VpnRefreshButton(ctl, lambda: A, vb9, 13)
        vbtn9.click()
        run = ctl.recovery.run_for(A.directory)
        done = drive(run, 480)
    finally:
        ctl.bridge.queue_command = _q
    lt = logtext(A)
    print("   S9:", rows(run), ctl.vpn(A), asked, flush=True)
    check("S9 VPN icon: not US -> FAST switch (no Browsec reconnect) -> hide.me asked for US only -> VPN FIXED, 'VPN on · US (hide.me)'",
          done and run.row("vpn")["state"] == "FIXED" and ctl.vpn(A) == ("on", "US (hide.me)") and asked and all(x == "US" for x in asked), [rows(run), ctl.vpn(A), asked])
    check("S9 country decisions in the recovery log ([country] NOT US, location United States locked, hide.me USA)",
          "[country]" in lt and "NOT US" in lt and "United States (locked" in lt and "hide.me USA" in lt, lt[-1500:])
    GEO["browsec"] = "US"
    set_geo(A)
except Exception:
    traceback.print_exc()
    check("script ran without an error", False, traceback.format_exc()[-1500:])
finally:
    try:
        mode("normal"); mode("normal", CTRL3)
    except Exception:
        pass
    for p in (A, B, C):
        try:
            E.kill(p.data_dir)
        except Exception:
            pass
    for x in procs:
        x.kill()
    try:
        LAB.stop()
    except Exception:
        pass
    print(f"SUMMARY {sum(R)}/{len(R)} PASS, {len(NR)} NOT RUN", flush=True)
    os._exit(0 if all(R) else 1)
