"""v1.0.38 Refresh recovery (master Refresh / VPN refresh icon / header Refresh): order of the steps and their outcomes.
The REAL recovery.Recovery + the REAL vpn_fallback.Fallback + the real Controller VPN / status methods run against a
simulated profile (bridge, Hark page, Browsec, hide.me) that answers the bridge commands the way the real bridge does.
No browser, no network.
  - healthy profile: 1 bridge -> 2 Hark -> 3 VPN -> 4 status -> 5 refresh, all OK; visible = window to the front,
    rec_begin first, every step command carries visible, rec_end (tabs back) last; every step in the log file
  - bridge dead / not installed / Developer mode OFF / switched off / old script / nothing helps -> FIXED or FAILED
    at step 1 (later steps never run, the badge names the step)
  - Hark unreachable with a good VPN -> FAILED at step 2, the page stays (rec_end restore=False)
  - Hark unreachable because the VPN has no internet -> WAIT, VPN fixed, Hark re-checked FIXED
  - VPN no internet -> v1.0.39 FAST: one quick test -> ONE switch job with the kill switch (hide.me USA, Browsec only if it
    passes; else traffic blocked); VPN OFF -> Browsec first; Browsec missing -> store page + hide.me
  - one run per profile (a second click follows it); background mode is quiet but logs; the VPN icon runs steps 1-3;
    the header Refresh runs every profile one at a time, then the refresh, with a summary
usage: python tests/test_recovery.py [code_root]"""
import json
import os
import sys
import tempfile
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from hark_manager import config   # noqa: E402
TMP = tempfile.mkdtemp(prefix="hbm_rec_")
config.APPDATA = os.path.join(TMP, "appdata")
config.TOOL_DIR = os.path.join(TMP, "tool")
config.LOG_PATH = os.path.join(TMP, "app.log")
os.makedirs(config.APPDATA, exist_ok=True)
from hark_manager import core, recovery as rc, vpn_fallback as vf   # noqa: E402

for k, v in dict(PING_WAIT=1.0, BEAT_WAIT=2.5, RELOAD_WAIT=2.5, RESTART_WAIT=2.5, OPEN_WAIT=2.5, HARK_WAIT=2.5, VPN_WAIT=30, STATUS_WAIT=2.5, REFRESH_WAIT=2.5, HOLD=0).items():
    setattr(rc, k, v)
# a ready hide.me package (the stand-in for the downloaded store copy)
os.makedirs(vf.ext_dir(), exist_ok=True)
for f, t in ((".hbm_patch", vf.PATCH_VER), ("manifest.json", "{}"), ("hbm_auto.js", "")):
    open(os.path.join(vf.ext_dir(), f), "w").write(t)

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:900]), flush=True)


class P:
    def __init__(self, tag):
        self.tag, self.directory, self.name, self.managed, self.email = tag, "dir_" + tag, "Cent " + tag, True, ""
        self.data_dir = os.path.join(TMP, tag)


class Settings(dict):
    def __getitem__(self, k):
        return self.get(k, config.DEFAULTS.get(k))

    def save(self):
        pass


class World:
    """One simulated profile: what the real bridge / Cent / Browsec / hide.me would do."""

    def __init__(self, **kw):
        self.open = True
        self.installed, self.enabled, self.dev_mode, self.alive = True, True, True, True
        self.ver = core.EXT_VERSION
        self.reload_fixes = True          # reload_ext / re-pair brings a silent bridge back
        self.restart_fixes = True
        self.hark_ok, self.signin = True, False
        self.browsec, self.connected, self.proxy_ok = True, True, True
        self.reconnect_fixes = False       # Browsec off/on gives internet again
        self.reconnect_connects = True     # Browsec off/on connects it when it was off
        self.holder = "browsec"            # who holds the proxy: browsec / hide.me / ''
        self.hideme_loaded, self.hideme_ok = True, True
        self.browsec_cc, self.hideme_cc = "US", "US"   # v1.0.39: exit countries (Browsec's selected location, hide.me's)
        self.blocked = False               # v1.0.39 kill switch left ON (every VPN failed)
        self.ks = []                       # v1.0.39 what the simulated bridge did, in order (kill switch audit)
        self.__dict__.update(kw)
        if not self.connected:
            self.holder = ""

    def responsive(self):
        return self.open and self.installed and self.enabled and self.dev_mode and self.alive

    def net(self):
        if self.blocked:
            return False
        if self.holder == "browsec":
            return self.proxy_ok
        if self.holder == "hide.me":
            return self.hideme_ok
        return True                        # no VPN: the plain internet works

    def exts(self):
        out = []
        if self.browsec:
            out.append({"name": "Browsec VPN", "id": "omghfjlpggmjjaagoclmmobgdodcjboh", "en": self.holder != "hide.me"})
        if self.hideme_loaded:
            out.append({"name": "hide.me Proxy", "id": vf.HIDEME_ID, "en": self.holder == "hide.me"})
        return out

    def vpn(self):
        if self.blocked:
            return {"state": "blocked", "why": "VPN failed: " + "; ".join(x for x in self.ks if x.startswith("fail")), "exts": self.exts()}
        if self.holder == "browsec":
            if self.proxy_ok:
                return {"state": "on", "country": self.browsec_cc, "ext": "Browsec VPN", "exts": self.exts()}
            return {"state": "noinet", "why": "no internet through vpn", "ext": "Browsec VPN", "exts": self.exts()}
        if self.holder == "hide.me":
            return ({"state": "on", "country": self.hideme_cc, "ext": "hide.me", "exts": self.exts()} if self.hideme_ok else
                    {"state": "noinet", "why": "no internet through vpn", "ext": "hide.me", "exts": self.exts()})
        return {"state": "off", "exts": self.exts()}


class Usage:
    def __init__(self):
        self.d = {}

    def get(self, tag):
        return self.d.get(tag) or {}

    def card_text(self, tag):
        return "Daily 80% \u2022 Monthly 90% left" if self.d.get(tag) else "Usage \u2014"


class Ctl:
    """The real Controller methods the steps use, on simulated profiles."""
    vpn = core.Controller.vpn
    vpn_base = core.Controller.vpn_base
    vpn_raw = core.Controller.vpn_raw
    vpn_holder = core.Controller.vpn_holder
    vpn_check = core.Controller.vpn_check
    vpn_reconnect = core.Controller.vpn_reconnect
    vpn_reconnect_result = core.Controller.vpn_reconnect_result
    bridge_seen = core.Controller.bridge_seen
    bridge_live = core.Controller.bridge_live
    bridge_ver = core.Controller.bridge_ver
    fresh_unknown = core.Controller.fresh_unknown
    profile_open = core.Controller.profile_open
    clear_stuck = core.Controller.clear_stuck
    usage_answered = core.Controller.usage_answered
    usage_text = core.Controller.usage_text
    rec_log = core.Controller.rec_log
    recover_log_path = core.Controller.recover_log_path

    def recover(self, p, kind="master", visible=True):
        run = core.Controller.recover(self, p, kind, visible)
        self.tick()                                # the bridge takes the last command (rec_end)
        return run

    def __init__(self, worlds):
        self.worlds = worlds                       # tag -> World
        self.profiles = [P(t) for t in worlds]
        self.ext_version = core.EXT_VERSION
        self.state, self.embedded, self.fr = {}, {}, {}
        self.settings = Settings()
        self.usage = Usage()
        self.q = []                                # (tag, cmd) in the order queued
        self.calls = []                            # what the steps did besides bridge commands
        self.bridge = self
        self.vpnfb = vf.Fallback(self)
        self.recovery = rc.Recovery(self, call_main=lambda f: f(), sleep=self.sleep, threaded=False)
        self.after_calls = 0

    @property
    def windows(self):
        return {p.directory: [1] for p in self.profiles if self.worlds[p.tag].open}

    def p(self, tag):
        return next(p for p in self.profiles if p.tag == tag)

    def w(self, p):
        return self.worlds[p.tag]

    # ---- Controller surface ----
    def bridge_key(self, p):
        return p.tag

    def queue_command(self, key, cmd):
        self.q.append((key, dict(cmd)))

    def profile(self, d):
        return next((p for p in self.profiles if p.directory == d), None)

    def changed_soon(self):
        pass

    def vpn_alert(self, d, text):
        self.calls.append(("alert", text))

    def is_working(self, p):
        return False

    def status(self, p):
        return "Idle"

    def tab_urls(self, d):
        return ["https://hark.com/chat"]

    def focus_profile(self, p):
        self.calls.append(("front", p.tag))
        return True

    def open_in(self, p, url=None, new_window=False, extra=None):
        w = self.w(p)
        self.calls.append(("open", p.tag, url))
        w.open = True
        w.hideme_loaded = w.hideme_loaded or self.vpnfb.active(p)
        return True

    def stop_profile(self, p):
        self.calls.append(("stop", p.tag))
        self.w(p).open = False
        self.vpnfb.on_stop_done(p.directory, True, "closed")

    def reload_bridge(self, p):
        self.calls.append(("reload_bridge", p.tag))
        w = self.w(p)
        if w.reload_fixes and w.installed and w.enabled and w.dev_mode:
            w.alive, w.ver = True, core.EXT_VERSION

    def pair_bridge(self, p):
        self.calls.append(("pair", p.tag))

    def bridge_disk_state(self, p):
        w = self.w(p)
        return {"installed": w.installed, "dev_mode": w.dev_mode, "records": [(4, 1 if w.enabled else 0)] if w.installed else []}

    def rec_install_bridge(self, p, visible=True):
        self.calls.append(("install", p.tag, visible))
        self.w(p).installed = True
        return True, "Load unpacked done"

    def rec_enable_devmode(self, p, visible=True):
        self.calls.append(("devmode", p.tag, visible))
        self.w(p).dev_mode = True
        return "on", "switched ON"

    def rec_enable_bridge(self, p, visible=True):
        self.calls.append(("enable", p.tag, visible))
        self.w(p).enabled = True
        return True, "switched On"

    def rec_restart(self, p):
        self.calls.append(("restart", p.tag))
        w = self.w(p)
        if w.restart_fixes:
            w.alive, w.ver = True, core.EXT_VERSION
        return True, "reopened 1 tab(s)"

    def usage_check(self, p, why=""):
        self.q.append((p.tag, {"type": "usage_check"}))

    def fresh_refresh(self, timeout=None, only=None):
        self.calls.append(("fresh_refresh", tuple(only or ())))
        now = time.time()
        self.fr = {"only": only, "running": False, "t0": now, "end": now + 0.01,
                   "res": {d: {"vpn": self.vpn(self.profile(d)), "activity": "Idle", "limit": {"tabs": []}} for d in (only or [])}}
        return True

    # ---- the simulated bridges ----
    def sleep(self, s):
        time.sleep(min(s, 0.02))
        self.tick()

    def tick(self):
        now = time.time()
        for p in self.profiles:
            w = self.w(p)
            st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}})
            if w.responsive():
                st["t"], st["ver"] = now, w.ver
                if "vpn" not in st:
                    st["vpn"], st["vpn_t"] = w.vpn(), now
                st["vpn_t"] = now
        mine, self.q = self.q, []
        for tag, c in mine:
            p, w = self.p(tag), self.worlds[tag]
            st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}})
            if not w.responsive():
                self.q.append((tag, c))          # waits for the bridge, like the real queue
                continue
            self.ran.append((tag, c["type"], bool(c.get("visible")), c.get("restore", None), c.get("url", "")))
            typ = c["type"]
            if typ == "hark_check":
                ok = w.hark_ok and w.net()
                st["hark_check"] = {"ok": ok, "signin": w.signin and ok, "why": "" if ok else "error page (site can't be reached)",
                                    "opened": False, "reloaded": not ok}
                st["hark_check_t"] = now
            elif typ in ("rec_begin", "rec_end", "rec_tab", "rescan"):
                if typ == "rescan":
                    st["full_t"] = now
            elif typ == "usage_check":
                self.usage.d[p.tag] = {"checked": now}
            elif typ == "vpn_check":
                st["vpn"], st["vpn_t"], st["vpn_fresh_t"] = w.vpn(), now, now
            elif typ == "vpn_reconnect":
                if w.browsec:
                    if w.holder == "" and w.reconnect_connects:
                        w.holder = "browsec"
                    if w.reconnect_fixes:
                        w.proxy_ok = True
                    st["vpn_reconnect"] = {"ok": True, "name": "Browsec VPN", "proxy_back": True}
                else:
                    st["vpn_reconnect"] = {"ok": False, "err": "no VPN extension found"}
                st["vpn_reconnect_t"] = now
                st["vpn"], st["vpn_fresh_t"] = w.vpn(), now
            elif typ == "vpn_switch":
                # v1.0.39 the bridge's ONE fast job (extension/sw.js vpnSwitch), simulated with its kill-switch order
                order = c.get("order") or ["hideme", "browsec"]
                if "hideme" in order and not w.hideme_loaded and not c.get("no_install"):
                    res = {"ok": False, "need_install": True, "err": "hide.me not installed"}
                else:
                    self.sw_asked.append((list(order), c.get("country")))
                    w.ks.append("ks_on")
                    res = {"ok": False, "blocked": True}
                    errs = []
                    for cand in order:
                        if cand == "hideme":
                            if not w.hideme_loaded:
                                errs.append("hide.me not installed"); continue
                            w.ks += ["blackhole", "browsec_off", "hideme_on"]
                            if w.hideme_ok and w.hideme_cc == "US":
                                w.holder = "hide.me"; w.ks.append("us_proven"); res = {"ok": True, "holder": "hide.me", "via": "hideme", "country": "US"}; break
                            w.ks.append("fail hide.me USA"); errs.append("hide.me USA failed")
                        else:
                            if not w.browsec:
                                errs.append("no Browsec"); continue
                            w.ks += ["blackhole", "hideme_off", "browsec_on"]
                            w.holder = "browsec"
                            if w.reconnect_fixes:
                                w.proxy_ok = True
                            if w.proxy_ok and w.browsec_cc == "US":
                                w.ks.append("us_proven"); res = {"ok": True, "holder": "Browsec VPN", "via": "browsec", "country": "US"}; break
                            w.ks.append("fail Browsec"); errs.append("Browsec failed")
                    if res.get("ok"):
                        w.ks.append("ks_off"); w.blocked = False
                    else:
                        w.holder, w.blocked = "", True
                        res["err"] = "; ".join(errs)
                    res["steps"] = ["12:00:00.000Z +0.0s " + x for x in w.ks]
                st["vpn"], st["vpn_t"], st["vpn_fresh_t"] = w.vpn(), now, now
                self.vpnfb.on_job(p, dict(res, type=typ, id=c.get("id", "")))
            elif typ in ("vpn_nettest", "vpn_fallback", "vpn_back"):
                if typ == "vpn_nettest":
                    res = {"ok": w.net(), "tries": [{"via": "hark tab", "net": w.net()}]}
                elif typ == "vpn_fallback":
                    if not w.hideme_loaded:
                        res = {"ok": False, "err": "hide.me not installed", "need_install": True}
                    else:
                        w.holder = "hide.me"
                        self.fb_asked.append(c.get("country"))
                        res = {"ok": w.hideme_ok, "state": "connected" if w.hideme_ok else "fail", "country": w.hideme_cc if w.hideme_ok else "",
                               "err": "" if w.hideme_ok else "US unavailable: hide.me USA did not give internet"}
                else:
                    w.holder = "browsec" if w.browsec else ""
                    res = {"ok": w.browsec}
                st["vpn"], st["vpn_t"], st["vpn_fresh_t"] = w.vpn(), now, now
                self.vpnfb.on_job(p, dict(res, type=typ, id=c.get("id", "")))
        self.vpnfb.tick()


def make(**worlds):
    c = Ctl(worlds)
    c.ran = []
    c.fb_asked = []
    c.sw_asked = []
    c.tick()
    return c


def types(c, tag="a"):
    return [x[1] for x in c.ran if x[0] == tag]


def rows(run):
    return [(r["step"], r["state"]) for r in run.rows]


def logtext(p):
    try:
        return open(rc.log_path(p), encoding="utf-8").read()
    except OSError:
        return ""


# ---- T1 healthy profile, master Refresh (visible) ----
c = make(a=World())
a = c.p("a")
run = c.recover(a, "master", True)
check("T1 healthy: 5 steps in order bridge, hark, vpn, status, refresh - all OK, overall OK",
      run.done and rows(run) == [("bridge", "OK"), ("hark", "OK"), ("vpn", "OK"), ("status", "OK"), ("refresh", "OK")] and run.overall() == "OK", rows(run))
t = types(c)
check("T1 visible: window to the front first, rec_begin the first bridge command, rec_end (tabs back) the last",
      c.calls[0] == ("front", "a") and t[0] == "rec_begin" and t[-1] == "rec_end" and c.ran[-1][3] is True, [c.calls[:3], t])
check("T1 the Hark check and the VPN test run visibly (visible flag on the commands)",
      any(x[1] == "hark_check" and x[2] for x in c.ran) and any(x[1] == "vpn_nettest" and x[2] for x in c.ran), c.ran)
check("T1 order of the bridge commands: Hark check before the VPN test before the usage/status re-check before the refresh",
      t.index("hark_check") < t.index("vpn_nettest") < t.index("usage_check") and ("fresh_refresh", (a.directory,)) in c.calls, [t, c.calls])
lt = logtext(a)
check("T1 the step log file has every step with a timestamp + [visible]",
      all(f"{i}/5" in lt for i in range(1, 6)) and "[visible]" in lt and lt[:4].isdigit() and "OK" in lt, lt[-800:])
check("T1 status text 'All OK'", run.status_text() == "All OK", run.status_text())

# ---- T2 bridge installed + switched on but silent -> reload fixes it ----
c = make(a=World(alive=False))
a = c.p("a")
run = c.recover(a, "master", True)
check("T2 bridge silent -> reload + pairing tab -> FIXED, then the other steps run (rec_begin after the bridge is back)",
      rows(run)[0] == ("bridge", "FIXED") and run.overall() == "FIXED" and ("reload_bridge", "a") in c.calls and [x for x in types(c) if x != "rescan"][0] == "rec_begin", [rows(run), c.calls, types(c)])

# ---- T3 bridge NOT installed -> installed visibly, then connected ----
c = make(a=World(installed=False))
a = c.p("a")
run = c.recover(a, "master", True)
check("T3 bridge not installed -> installed in that profile (visible) + connected: FIXED, all later steps OK",
      ("install", "a", True) in c.calls and rows(run)[0] == ("bridge", "FIXED") and "installed" in run.rows[0]["detail"]
      and all(s == "OK" for _n, s in rows(run)[1:]), [rows(run), c.calls])

# ---- T3b the Load unpacked dialog was slow the first time -> one more try ----
c = make(a=World(installed=False))
_inst = c.rec_install_bridge
_n = [0]


def flaky(p, visible=True):
    _n[0] += 1
    if _n[0] == 1:
        c.calls.append(("install_fail", p.tag))
        return False, "Folder box nahi mila"
    return _inst(p, visible)


c.rec_install_bridge = flaky
run = c.recover(c.p("a"), "master", True)
check("T3b install fails once (folder dialog slow) -> tried once more -> FIXED", _n[0] == 2 and rows(run)[0] == ("bridge", "FIXED"), [rows(run), c.calls])

# ---- T4 Developer mode OFF ----
c = make(a=World(dev_mode=False))
run = c.recover(c.p("a"), "master", True)
check("T4 Developer mode OFF -> switched ON (visible), bridge live: FIXED", ("devmode", "a", True) in c.calls and rows(run)[0] == ("bridge", "FIXED"), [rows(run), c.calls])

# ---- T5 bridge switched off ----
c = make(a=World(enabled=False))
run = c.recover(c.p("a"), "master", True)
check("T5 bridge switched off -> switched On on its Extensions page: FIXED", ("enable", "a", True) in c.calls and rows(run)[0] == ("bridge", "FIXED"), [rows(run), c.calls])

# ---- T6 bridge dead and nothing helps -> stops at step 1 ----
c = make(a=World(alive=False, reload_fixes=False, restart_fixes=False))
a = c.p("a")
run = c.recover(a, "master", True)
check("T6 bridge dead, reload / re-pair / restart do not help -> FAILED at step 1, steps 2-5 never run",
      rows(run) == [("bridge", "FAILED"), ("hark", ""), ("vpn", ""), ("status", ""), ("refresh", "")] and run.failed == "bridge"
      and ("restart", "a") in c.calls and "hark_check" not in types(c), [rows(run), c.calls, types(c)])
check("T6 the VPN badge names the failed step; the status text is ONE short line (v1.0.40), the full text in status_full / the log",
      c.vpn(a) == ("fbfail", "Step 1 failed: Bridge") and run.status_text() == "Bridge failed" and run.status_full().startswith("Step 1 failed: Checking bridge")
      and run.line(0) == "1/5 Bridge failed", [c.vpn(a), run.status_text(), run.status_full(), run.line(0)])
check("T6 no rec_end (the bridge never came back to take it)", "rec_end" not in types(c), types(c))

# ---- T7 old bridge script -> reloaded ----
c = make(a=World(ver="1.0.36"))
run = c.recover(c.p("a"), "master", True)
check("T7 old bridge v1.0.36 -> reloaded to the current version: FIXED", rows(run)[0] == ("bridge", "FIXED") and "1.0.36" in run.rows[0]["detail"], rows(run))

# ---- T8 Hark unreachable, VPN fine -> FAILED at step 2, its page stays ----
c = make(a=World(hark_ok=False))
run = c.recover(c.p("a"), "master", True)
check("T8 Hark unreachable with a working VPN -> VPN checked (real test OK, nothing to fix), Hark re-checked -> FAILED at step 2; status/refresh not run",
      rows(run) == [("bridge", "OK"), ("hark", "FAILED"), ("vpn", "OK"), ("status", ""), ("refresh", "")] and run.failed == "hark"
      and types(c).count("hark_check") == 2 and "vpn_reconnect" not in types(c) and "although the VPN check passed" in run.row("hark")["detail"], [rows(run), types(c), run.row("hark")])
check("T8 the failing step's page stays on screen (rec_end restore=False)", c.ran[-1][1] == "rec_end" and c.ran[-1][3] is False, c.ran[-1])

# ---- T9 Hark unreachable because Browsec has no internet -> FAST switch to hide.me USA ----
c = make(a=World(proxy_ok=False, reconnect_fixes=True))
run = c.recover(c.p("a"), "master", True)
t = types(c)
check("T9 no internet: Hark WAIT -> VPN FIXED by the FAST switch (NO Browsec reconnect / retry loop) -> Hark re-checked FIXED -> status + refresh OK",
      rows(run) == [("bridge", "OK"), ("hark", "FIXED"), ("vpn", "FIXED"), ("status", "OK"), ("refresh", "OK")]
      and t.count("hark_check") == 2 and "vpn_reconnect" not in t and t.count("vpn_switch") == 1 and t.count("vpn_nettest") == 1
      and t.index("vpn_switch") < len(t) - 1 - t[::-1].index("hark_check"), [rows(run), t])
check("T9 the switch ran visibly, hide.me USA first", any(x[1] == "vpn_switch" and x[2] for x in c.ran) and c.sw_asked == [(["hideme"], "US")], (c.ran, c.sw_asked))

# ---- T10 VPN no internet -> one quick test -> hide.me USA proven ----
c = make(a=World(proxy_ok=False, reconnect_fixes=False))
a = c.p("a")
run = c.recover(a, "master", True)
t = types(c)
check("T10 Browsec dead: ONE quick test -> ONE switch (kill switch, hide.me USA) -> VPN FIXED, badge 'on · US (hide.me)'",
      run.row("vpn")["state"] == "FIXED" and [x for x in t if x.startswith("vpn_")][:3] == ["vpn_check", "vpn_nettest", "vpn_switch"]
      and "vpn_reconnect" not in t and c.vpn(a) == ("on", "US (hide.me)") and run.overall() == "FIXED", [rows(run), t, c.vpn(a)])
w = c.w(a)
check("T10 kill switch order: ON before Browsec off, blackhole before Browsec off, released only after the US exit was proven",
      w.ks.index("ks_on") < w.ks.index("blackhole") < w.ks.index("browsec_off") < w.ks.index("us_proven") < w.ks.index("ks_off"), w.ks)

# ---- T11 VPN OFF (Browsec not connected, plain internet works) -> Browsec first under the kill switch ----
c = make(a=World(connected=False))
a = c.p("a")
run = c.recover(a, "master", True)
check("T11 VPN off / not connected (internet works) -> ONE switch to hide.me USA (v1.0.40: no Browsec first): VPN FIXED, on · US (hide.me); short line 'VPN on · US (hide.me)'",
      run.row("vpn")["state"] == "FIXED" and c.sw_asked and c.sw_asked[0][0] == ["hideme"] and c.vpn(a) == ("on", "US (hide.me)")
      and run.short_of(2) == "VPN on · US (hide.me)", [rows(run), types(c), c.vpn(a), c.sw_asked, run.short_of(2)])

# ---- T12 Browsec not installed, hide.me available -> store page + hide.me ----
c = make(a=World(browsec=False, connected=False))
a = c.p("a")
run = c.recover(a, "master", True)
store = [x for x in c.ran if x[1] == "rec_tab"]
check("T12 Browsec missing -> its Chrome Web Store page opened in the profile (visible) + hide.me connected: WARN (needs the user's 'Add to Chrome')",
      store and store[0][4] == rc.BROWSEC_STORE and run.row("vpn")["state"] == "WARN" and "Browsec not installed" in run.row("vpn")["detail"]
      and c.vpn(a) == ("on", "US (hide.me)"), [rows(run), store, c.vpn(a), run.row("vpn")])

# ---- T13 Browsec missing and Auto fallback OFF ----
c = make(a=World(browsec=False, connected=False, hideme_loaded=False))
c.settings["vpn_auto_fallback"] = False
run = c.recover(c.p("a"), "master", True)
check("T13 Browsec missing + Auto fallback VPN OFF -> FAILED at step 3 saying so",
      run.failed == "vpn" and "Auto fallback VPN" in run.row("vpn")["detail"], rows(run))

# ---- T14 one run per profile ----
c = make(a=World())
a = c.p("a")
busy = rc.Run(a, rc.FULL, True, "master")
c.recovery.runs[a.directory] = busy
r2 = c.recover(a, "master", True)
check("T14 a click while a run is going follows it (same run, nothing new queued)", r2 is busy and busy.joins == 1 and not c.q, [r2 is busy, busy.joins, c.q])

# ---- T15 background (automatic) mode: quiet but logged ----
c = make(a=World(proxy_ok=False, reconnect_fixes=True))
a = c.p("a")
run = c.recover(a, "master", False)
check("T15 background: no window to the front, no rec_begin / rec_end, no visible step commands",
      not any(x[0] == "front" for x in c.calls) and "rec_begin" not in types(c) and not any(x[2] for x in c.ran), [c.calls, c.ran])
check("T15 background run still writes the step log ([background])", "[background]" in logtext(a), logtext(a)[-400:])

# ---- T16 the VPN refresh icon: steps 1-3 ----
c = make(a=World())
run = c.recover(c.p("a"), "vpn", True)
check("T16 VPN refresh icon = bridge, Hark, VPN (3 steps), visible", [r["step"] for r in run.rows] == ["bridge", "hark", "vpn"] and run.overall() == "OK"
      and ("front", "a") in c.calls, rows(run))

# ---- T17 header Refresh: every profile, one at a time, then the refresh once ----
c = make(a=World(), b=World(alive=False), d=World(alive=False, reload_fixes=False, restart_fixes=False))
order = []
orig = c.recovery._run
c.recovery._run = lambda p, run: (order.append(p.tag), orig(p, run))[1]
calls = []
ar = c.recovery.start_all(c.profiles, True, after=lambda: calls.append("after"))
summ = ar.summary()
check("T17 header Refresh: profiles one at a time (a, b, d), steps 1-4 each, the existing refresh once after all",
      order == ["a", "b", "d"] and calls == ["after"] and all([r["step"] for r in ar.runs[p.directory].rows] == list(rc.ALL_STEPS) for p in c.profiles), [order, calls])
check("T17 summary per profile: OK / FIXED / FAILED", [s for _n, s, _t in summ] == ["OK", "FIXED", "FAILED"], summ)

# ---- T18 the automatic VPN watcher writes the same log ----
c = make(a=World(proxy_ok=False, reconnect_fixes=True))
a = c.p("a")
open(rc.log_path(a), "w").close()
c.vpnfb.fb[a.directory] = {"phase": "idle"}
c.vpnfb._on_result(a, "vpn_nettest", {"ok": True, "tries": []})
check("T18 automatic VPN steps are written to the profile's recovery log ([auto])", "[auto] VPN:" in logtext(a), logtext(a))

# ---- T19 Hark signed out -> WARN, the run goes on ----
c = make(a=World(signin=True))
run = c.recover(c.p("a"), "master", True)
check("T19 Hark reachable but signed out -> WARN (needs you), the VPN / status / refresh still run",
      run.row("hark")["state"] == "WARN" and run.row("refresh")["state"] == "OK" and run.overall() == "WARN"
      and run.status_text().startswith("Needs you"), [rows(run), run.status_text()])

# ---- T20 closed browser -> opened by the Refresh ----
c = make(a=World(open=False))
run = c.recover(c.p("a"), "master", True)
check("T20 closed browser -> the Refresh opens it, bridge live: step 1 FIXED, rest OK",
      any(x[0] == "open" for x in c.calls) and rows(run)[0] == ("bridge", "FIXED") and run.overall() == "FIXED", [rows(run), c.calls])

# ---- T21-T25 v1.0.39 US lock: the exit location must stay United States in every recovery ----
c = make(a=World(browsec_cc="NL"))
a = c.p("a")
check("T21 Browsec on NL with internet: badge red 'Not US' (notus NL) before any recovery", c.vpn(a) == ("notus", "NL"), c.vpn(a))
run = c.recover(a, "master", True)
t = types(c)
check("T21 master Refresh: internet works but exit NL -> failing VPN step -> FAST switch (no Browsec reconnect) -> hide.me USA: VPN FIXED, 'on · US (hide.me)'",
      run.row("vpn")["state"] == "FIXED" and "vpn_reconnect" not in t and "vpn_switch" in t and c.vpn(a) == ("on", "US (hide.me)") and run.overall() == "FIXED", [rows(run), t, c.vpn(a)])
check("T21 the switch asked for US only", [x[1] for x in c.sw_asked] == ["US"], c.sw_asked)
lt = logtext(a)
check("T21 country decisions + the bridge's time-stamped kill-switch steps in the recovery log",
      "NOT United States" in lt and "locked" in lt and "hide.me US" in lt and "12:00:00.000Z +0.0s ks_on" in lt, lt[-1500:])

c = make(a=World(browsec_cc="NL", hideme_ok=False))
a = c.p("a")
run = c.recover(a, "master", True)
check("T22 Browsec NL + hide.me USA unavailable -> Browsec fails the US check too -> VPN step FAILED 'VPN failed · traffic blocked', never another country",
      run.failed == "vpn" and "traffic blocked" in run.row("vpn")["detail"] and [x[1] for x in c.sw_asked] == ["US"] and c.vpn(a)[0] == "blocked", [rows(run), run.row("vpn"), c.sw_asked, c.vpn(a)])
check("T22 alert names 'VPN failed · traffic blocked'", any("traffic blocked" in x[1].lower() for x in c.calls if x[0] == "alert"), c.calls)
check("T22 the kill switch stays ON (never released, Browsec not left on)", "ks_off" not in c.w(a).ks and c.w(a).blocked and c.w(a).holder == "", c.w(a).ks)

c = make(a=World(browsec_cc="DE"))
c.settings["vpn_auto_fallback"] = False
a = c.p("a")
run = c.recover(a, "vpn", True)
check("T23 Auto fallback VPN OFF + Browsec on DE -> REPORT ONLY (no switch, no reconnect), step FAILED with the reason (set Browsec to United States)",
      run.failed == "vpn" and "vpn_switch" not in types(c) and "vpn_reconnect" not in types(c) and "Browsec is not on United States" in run.row("vpn")["detail"], [rows(run), types(c), run.row("vpn")])

c = make(a=World(holder="hide.me", hideme_cc="NL"))      # an older version left hide.me on Netherlands
a = c.p("a")
c.vpnfb.save_rec(a, active=True)
run = c.recover(a, "vpn", True)
t = types(c)
check("T24 hide.me exits NL -> VPN icon: ONE switch, hide.me USA only (v1.0.40) -> still NL = never accepted: FAILED, traffic blocked",
      run.failed == "vpn" and c.sw_asked and c.sw_asked[0][0] == ["hideme"] and c.vpn(a)[0] == "blocked", [rows(run), t, c.vpn(a)])

c = make(a=World())
a = c.p("a")
c.tick()
st = c.state[a.directory]
st["vpn"] = {"state": "on", "country": "", "why": "country check blocked", "ext": "Browsec VPN", "exts": c.w(a).exts()}
_vpn = World.vpn
c.w(a).vpn = lambda: {"state": "on", "country": "", "why": "country check blocked", "ext": "Browsec VPN", "exts": c.w(a).exts()}
run = c.recover(a, "vpn", True)
check("T25 geo lookup fails (country unknown) on a working VPN -> NOT a failure: VPN OK, no switch",
      run.row("vpn")["state"] == "OK" and "vpn_reconnect" not in types(c) and "vpn_switch" not in types(c) and c.vpn(a) == ("on", ""), [rows(run), types(c), c.vpn(a)])
check("T25 ...the unknown country is logged", "geo lookup failed" in logtext(a), logtext(a)[-800:])

# ---- T26-T29 v1.0.39 FAST + kill switch ----
c = make(a=World(proxy_ok=False, hideme_ok=False, reconnect_fixes=True))
a = c.p("a")
run = c.recover(a, "master", True)
w = c.w(a)
check("T26 hide.me USA fails -> no Browsec fallback (v1.0.40, the user's simple flow) -> FAILED, blocked, never released; ONE short line 'VPN failed: hide.me didn't connect'",
      run.failed == "vpn" and c.vpn(a)[0] == "blocked" and "browsec_on" not in w.ks and "ks_off" not in w.ks
      and run.status_text() == "VPN failed: hide.me didn't connect" and run.line(2) == "3/5 VPN failed: hide.me didn't connect"
      and "traffic blocked" in run.status_full(), [rows(run), w.ks, c.vpn(a), run.status_text(), run.line(2)])
check("T26 every short step line is one short line (<= 48 chars), the details stay in the log",
      all(len(x) <= 48 for x in run.lines()) and "[killswitch]" in logtext(a), run.lines())

c = make(a=World(proxy_ok=False, hideme_ok=False, reconnect_fixes=False))
a = c.p("a")
run = c.recover(a, "master", True)
check("T27 hide.me USA fails and Browsec still has no internet -> FAILED, 'VPN failed · traffic blocked', badge blocked; traffic never released",
      run.failed == "vpn" and "traffic blocked" in run.row("vpn")["detail"] and c.vpn(a)[0] == "blocked" and "ks_off" not in c.w(a).ks, [rows(run), c.vpn(a), c.w(a).ks])
check("T27 the step log says traffic stays blocked ([killswitch])", "[killswitch]" in logtext(a) and "nothing goes direct" in logtext(a), logtext(a)[-600:])
c.w(a).hideme_ok = True
run = c.recover(a, "vpn", True)
check("T28 blocked profile -> VPN icon switches again at once (no test that cannot pass) -> hide.me USA proven -> released: FIXED",
      run.row("vpn")["state"] == "FIXED" and c.vpn(a) == ("on", "US (hide.me)") and not c.w(a).blocked, [rows(run), c.vpn(a)])

c = make(a=World(proxy_ok=False))
c.settings["vpn_auto_fallback"] = False
a = c.p("a")
run = c.recover(a, "vpn", True)
check("T29 Auto fallback VPN OFF + Browsec no internet -> report only: no switch, no Browsec retry, FAILED with 'Auto fallback VPN (hide.me) is OFF'",
      run.failed == "vpn" and "vpn_switch" not in types(c) and "vpn_reconnect" not in types(c) and "is OFF" in run.row("vpn")["detail"], [rows(run), types(c), run.row("vpn")])

print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
