"""v1.0.36 automatic VPN fallback to hide.me: the Manager's per-profile steps (hark_manager/vpn_fallback.Fallback) with a
fake clock + a fake bridge (no browser, no network), the badge / buttons (offscreen Qt), the launch list and the package
step (a CRX built here, signed-shape only).
  F1 working internet never triggers (badge on; or badge bad but the ONE quick test passes -> nothing switched, 3 min quiet)
  F2 a blip (< 10 s bad) never triggers
  F3 v1.0.39 FAST path: bad 10 s -> ONE quick test fails -> NO Browsec reconnect -> ONE vpn_switch (hide.me USA, then
     Browsec) -> hide.me not loaded -> restart (tabs kept) -> the same switch (no_install) -> 'VPN on . US (hide.me)';
     the bridge's time-stamped kill-switch steps land in the log
  F4 hide.me fails but Browsec passes the US + internet test -> stays on Browsec
  F5 10-minute rule: a second bad spell inside 10 min does nothing (logged), after 10 min one new attempt
  F6 everything fails -> 'VPN failed · traffic blocked' (kill switch kept, never Browsec put back blindly) + notification;
     no loop; after 10 min the switch is retried directly; kill switch cannot be set -> nothing switched
  F7 a streaming Hark reply delays the restart
  F8 the refresh icon: Settings OFF -> nothing automatic and a click = test + REPORT ONLY (no switch, no Browsec retry;
     a switched-off Browsec is still switched on, order ['browsec']); a click on a working VPN fixes nothing; a click on
     VPN ? ignores the 10-min wait; on hide.me a click = one switch job Browsec first; blocked -> switch again at once
  F9 badge: '(hide.me)' suffix, 'Fallback VPN failed', fixed width (no header jump), no VPN buttons besides the icon
  F10 launch list: bridge + hide.me only for a profile switched to it; package: CRX -> unpacked with the store key + patch
usage: python tests/test_vpn_fallback.py [code_root]"""
import base64
import re
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import zipfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from hark_manager import config, vpn_fallback as vf, core   # noqa: E402

TMP = tempfile.mkdtemp(prefix="hbm_vpnfb_")
config.TOOL_DIR = TMP                  # the package goes to a temp folder, never the real tool folder
R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:600]), flush=True)


class P:
    def __init__(self, tag):
        self.tag, self.directory, self.name, self.data_dir = tag, "dir_" + tag, "Cent " + tag, os.path.join(TMP, tag)


class Settings(dict):
    def __getitem__(self, k):
        return self.get(k, config.DEFAULTS.get(k))

    def save(self):
        pass


class Bridge:
    def __init__(self):
        self.cmds = []

    def queue_command(self, key, cmd):
        self.cmds.append((key, cmd))


class Ctl:
    vpn = core.Controller.vpn
    vpn_base = core.Controller.vpn_base
    vpn_raw = core.Controller.vpn_raw
    vpn_holder = core.Controller.vpn_holder
    fresh_unknown = core.Controller.fresh_unknown
    vpn_refresh = core.Controller.vpn_refresh
    vpn_refresh_done = core.Controller.vpn_refresh_done
    vpn_fix_step = core.Controller.vpn_fix_step
    vpn_answered = core.Controller.vpn_answered

    def __init__(self, clock):
        self.clock = clock
        self.settings = Settings()
        self.bridge = Bridge()
        self.state, self.windows, self.embedded, self.fr = {}, {}, {}, None
        self.p = P("t1")
        self.profiles = [self.p]
        self.windows[self.p.directory] = 1
        self.working = False
        self.alerts, self.stops, self.opens, self.rc_asked, self.checks = [], [], [], [], 0
        self.vpnfb = vf.Fallback(self, now=lambda: clock[0])
        self.set_vpn("on", country="US")

    # what the Controller gives the Fallback
    def bridge_key(self, p):
        return p.tag

    def bridge_seen(self, p, within=75):
        return self.clock[0] - (self.state.get(p.directory) or {}).get("t", 0) < within

    def is_working(self, p):
        return self.working

    def tab_urls(self, d):
        return ["https://hark.com/chat/abc", "https://example.org/"]

    def stop_profile(self, p):
        self.stops.append(p.tag)

    def open_in(self, p, url=None, new_window=False, extra=None):
        self.opens.append((url, list(extra or [])))

    def profile(self, d):
        return self.p if d == self.p.directory else None

    def vpn_reconnect(self, p):
        self.rc_asked.append(self.clock[0])
        st = self.state[p.directory]
        st["vpn_reconnect"], st["vpn_reconnect_t"] = {"ok": True, "proxy_back": True}, self.clock[0] + 1
        return self.clock[0]

    def vpn_reconnect_result(self, p, t0):
        st = self.state.get(p.directory) or {}
        return st.get("vpn_reconnect") if st.get("vpn_reconnect_t", 0) >= t0 else None

    def vpn_check(self, p):
        self.checks += 1

    def changed_soon(self):
        pass

    def vpn_alert(self, d, text):
        self.alerts.append(text)

    # test helpers
    def set_vpn(self, state, country="", why="", ext="Browsec VPN"):
        self.state[self.p.directory] = dict(self.state.get(self.p.directory) or {}, t=self.clock[0], vpn_t=self.clock[0],
                                            vpn={"state": state, "country": country, "why": why, "ext": ext, "pac_country": "US"})

    def beat(self):
        st = self.state[self.p.directory]
        st["t"] = st["vpn_t"] = self.clock[0]

    def cmds(self, typ=None):
        return [c for _k, c in self.bridge.cmds if typ is None or c["type"] == typ]


def run(ctl, secs, step=5):
    for _ in range(int(secs / step)):
        ctl.clock[0] += step
        ctl.beat()
        ctl.vpnfb.tick()


def answer(ctl, typ, **res):
    ctl.vpnfb.on_job(ctl.p, dict({"type": typ}, **res))


def ready_package():
    d = vf.ext_dir()
    os.makedirs(d, exist_ok=True)
    for f, c in (("manifest.json", "{}"), ("hbm_auto.js", vf.HBM_AUTO_JS), (".hbm_patch", vf.PATCH_VER)):
        with open(os.path.join(d, f), "w") as fh:
            fh.write(c)


def new():
    import time as _t
    clock = [_t.time()]
    return Ctl(clock)


ready_package()
# ---- F1 ----
c = new()
run(c, 120)
check("F1 badge on (internet works): no test, no command at all", not c.bridge.cmds, c.bridge.cmds)
c.set_vpn("unknown", why="Proxy not answering")
run(c, 15)
check("F1 badge 'VPN ?' for 10 s -> ONE quick real internet test (1 try, v1.0.39)", len(c.cmds("vpn_nettest")) == 1 and c.cmds("vpn_nettest")[0]["tries"] == 1, c.bridge.cmds)
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
run(c, 150)
check("F1 the real test says internet works -> no switch, no new test for 3 min", len(c.cmds("vpn_nettest")) == 1 and not c.rc_asked and not c.cmds("vpn_switch"), c.bridge.cmds)
run(c, 60)
check("F1 ...a new test only after the quiet time", len(c.cmds("vpn_nettest")) == 2, len(c.cmds("vpn_nettest")))
check("F1 no last_attempt recorded for a passing test (the 10-min rule is for real attempts)", not c.vpnfb.rec(c.p).get("last_attempt"), c.vpnfb.rec(c.p))

# ---- F2 ----
c = new()
c.set_vpn("noinet")
run(c, 5)
c.set_vpn("on", country="US")
run(c, 60)
check("F2 a 5 s 'no internet' blip never triggers a test", not c.bridge.cmds, c.bridge.cmds)
c.windows.pop(c.p.directory)          # the browser closed: 'VPN ? . Browser closed' (the bridge cannot act)
run(c, 60)
check("F2 'Browser closed' / not-actionable unknowns never trigger", not c.bridge.cmds, c.bridge.cmds)

# ---- F3 FAST path: test fails -> ONE switch job (no Browsec retry loop), hide.me not loaded -> restart -> switch ----
c = new()
c.set_vpn("noinet")
run(c, 15)
check("F3 bad 10 s -> ONE quick internet test", len(c.cmds("vpn_nettest")) == 1)
check("F3 badge shows the run (amber)", c.vpn(c.p)[0] == "fbrun", c.vpn(c.p))
answer(c, "vpn_nettest", ok=False, tries=[{"via": "hark tab", "net": False}])
sw = c.cmds("vpn_switch")
check("F3 FAST: test failed -> NO Browsec reconnect, NO second test, ONE vpn_switch (v1.0.40: hide.me USA only, no Browsec fallback)",
      not c.rc_asked and not c.cmds("vpn_reconnect") and len(c.cmds("vpn_nettest")) == 1 and len(sw) == 1
      and sw[0]["order"] == ["hideme"] and sw[0]["country"] == "US", c.bridge.cmds)
check("F3 amber step 'Switching to hide.me…'", c.vpn(c.p) == ("fbrun", "Switching to hide.me…"), c.vpn(c.p))
answer(c, "vpn_switch", ok=False, need_install=True, err="hide.me not installed")
check("F3 hide.me not loaded -> the profile is stopped for a restart (nothing switched yet)", c.stops == ["t1"] and c.vpnfb.rec(c.p).get("active"), (c.stops, c.vpnfb.rec(c.p)))
c.vpnfb.on_stop_done(c.p.directory, True, "closed")
check("F3 relaunched with the non-Hark tabs only (v1.0.40: the bridge closed the Hark tabs; they come back after the VPN is proven)",
      c.opens == [("https://example.org/", [])], c.opens)
check("F3 launch list now = bridge + hide.me", c.vpnfb.launch_dirs(c.p, "B") == ["B", vf.ext_dir()], c.vpnfb.launch_dirs(c.p, "B"))
run(c, 10)
sw = c.cmds("vpn_switch")
check("F3 bridge back -> the same switch again (no_install: never a second restart)", len(sw) == 2 and sw[1]["order"] == ["hideme"] and sw[1].get("no_install"), sw)
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US",
       steps=["10:00:00.100Z +0.0s kill switch ON (no internet)", "10:00:00.300Z +0.2s kill switch: proxy blackhole PAC ON (effective now)",
              "10:00:00.400Z +0.3s off Browsec VPN", "10:00:09.000Z +8.9s popup connected US|USA", "10:00:11.000Z +10.9s kill switch OFF", "DONE"])
c.set_vpn("on", country="US", ext="hide.me")
check("F3 done: phase on, badge 'VPN on . US (hide.me)', fresh look asked", c.vpnfb.run(c.p)["phase"] == "on" and c.vpn(c.p) == ("on", "US (hide.me)") and c.checks >= 1,
      (c.vpnfb.run(c.p), c.vpn(c.p)))
check("F3 no notification on success", not c.alerts, c.alerts)
log = open(config.LOG_PATH, encoding="utf-8").read() if os.path.exists(config.LOG_PATH) else ""
check("F3 every step logged, incl. the bridge's time-stamped kill-switch steps", all(x in log for x in ("quick internet test", "FAST path", "kill switch ON", "restart with hide.me",
      "10:00:00.300Z +0.2s kill switch: proxy blackhole", "DONE")), log[-1500:])

# ---- F4 hide.me fails, Browsec passes -> stays on Browsec ----
c = new()
c.set_vpn("noinet")
run(c, 15)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_switch", ok=True, holder="Browsec VPN", via="browsec", country="US")
c.set_vpn("on", country="US")
check("F4 hide.me USA failed but Browsec passed the US + internet test -> idle on Browsec, hide.me not loaded next start",
      c.vpnfb.run(c.p)["phase"] == "idle" and not c.vpnfb.rec(c.p).get("active") and c.vpnfb.launch_dirs(c.p, "B") == "B", c.vpnfb.run(c.p))

# ---- F5 10-minute rule ----
c.set_vpn("on", country="US")
run(c, 200)
c.set_vpn("noinet")
run(c, 120)
n_test = len(c.cmds("vpn_nettest"))
check("F5 bad again 5 min after an attempt -> nothing new (max one attempt per 10 min)", n_test == 1 and len(c.cmds("vpn_switch")) == 1, (n_test, c.bridge.cmds))
run(c, 400)
check("F5 after 10 min -> one new attempt (test, then the switch when it fails / is unanswered)", len(c.cmds("vpn_nettest")) >= 2, len(c.cmds("vpn_nettest")))

# ---- F6 everything fails -> traffic stays BLOCKED (kill switch), never Browsec put back blindly ----
c = new()
c.set_vpn("noinet")
run(c, 15)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_switch", ok=False, blocked=True, err="hide.me USA: nothing loads through hide.me; Browsec has no internet",
       steps=["ALL FAILED: traffic stays BLOCKED (block rules on, blackhole effective); nothing goes direct"])
check("F6 hide.me fails + Browsec fails -> 'VPN failed · traffic blocked' + notification, NO vpn_back (Browsec not re-enabled blindly)",
      c.alerts and "traffic blocked" in c.alerts[0] and not c.cmds("vpn_back") and c.vpnfb.run(c.p).get("blocked"), (c.alerts, c.bridge.cmds))
c.set_vpn("blocked", why="VPN failed: hide.me USA: nothing loads")
check("F6 badge red 'blocked' while the bridge holds the kill switch", c.vpn(c.p)[0] == "blocked", c.vpn(c.p))
check("F6 the profile does not keep loading hide.me", not c.vpnfb.rec(c.p).get("active"), c.vpnfb.rec(c.p))
before = len(c.bridge.cmds)
run(c, 300)
check("F6 no loop: nothing more within 10 min", len(c.bridge.cmds) == before, c.bridge.cmds[before:])
run(c, 320)
sw = c.cmds("vpn_switch")
check("F6 after 10 min the watcher retries the SWITCH directly (no test: traffic is blocked on purpose)", len(sw) == 2 and len(c.cmds("vpn_nettest")) == 1, c.bridge.cmds[before:])
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US")
c.set_vpn("on", country="US", ext="hide.me")
check("F6 ...hide.me works now -> kill switch released by the bridge, badge on", c.vpn(c.p) == ("on", "US (hide.me)") and c.vpnfb.run(c.p)["phase"] == "on", c.vpn(c.p))
c = new()
c.set_vpn("noinet")
run(c, 15)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_switch", ok=False, ks_failed=True, err="kill switch could not be set: VPN not switched")
check("F6 kill switch could not be set -> NOTHING switched, red 'VPN not switched (kill switch unavailable)'",
      c.vpn(c.p) == ("fbfail", "VPN not switched (kill switch unavailable)") and not c.vpnfb.run(c.p).get("blocked"), c.vpn(c.p))

# ---- F7 streaming ----
c = new()
c.working = True
c.set_vpn("noinet")
run(c, 15)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_switch", ok=False, need_install=True)
run(c, 60)
check("F7 a Hark reply is streaming -> no restart yet", not c.stops and c.vpnfb.run(c.p)["phase"] == "wait_idle", (c.stops, c.vpnfb.run(c.p)))
c.working = False
run(c, 5)
check("F7 reply finished -> restart", c.stops == ["t1"], c.stops)

# ---- F8 setting off + the refresh icon ----
c = new()
c.settings["vpn_auto_fallback"] = False
c.set_vpn("noinet")
run(c, 120)
check("F8 Settings OFF: nothing automatic", not c.bridge.cmds, c.bridge.cmds)
check("F8 default is ON", config.DEFAULTS["vpn_auto_fallback"] is True)
t0 = c.clock[0]
mode = c.vpnfb.start_check(c.p)
check("F8 OFF + click on 'no internet': fresh look + ONE quick internet test", mode == "test" and len(c.cmds("vpn_nettest")) == 1 and c.checks == 1, (mode, c.bridge.cmds))
check("F8 the click's own test shows 'VPN checking…' on the icon (no amber override)", c.vpnfb.badge(c.p) is None and not c.vpn_fix_step(c.p), c.vpnfb.badge(c.p))
check("F8 a second click while it runs joins it (no new command)", c.vpnfb.start_check(c.p) == "busy" and len(c.bridge.cmds) == 1, c.bridge.cmds)
answer(c, "vpn_nettest", ok=False)
check("F8 OFF: test failed -> REPORT ONLY: no switch, no Browsec reconnect, reason given, run over",
      not c.cmds("vpn_switch") and not c.rc_asked and c.vpnfb.run(c.p)["phase"] == "idle" and "Auto fallback VPN (hide.me) is OFF" in c.vpnfb.run(c.p).get("why", "")
      and c.vpnfb.done_since(c.p, t0) and c.vpn(c.p) == ("noinet", "No internet"), (c.bridge.cmds, c.vpnfb.run(c.p)))
c.set_vpn("off", ext="")
c.state[c.p.directory]["vpn"]["exts"] = [{"name": "Browsec VPN", "id": "b", "en": False}]
c.vpnfb.start_check(c.p, need_vpn=True)
answer(c, "vpn_nettest", ok=True)
sw = c.cmds("vpn_switch")
check("F8 OFF + Refresh with Browsec switched OFF -> Browsec switched on under the kill switch (order ['browsec'] only, never hide.me)",
      len(sw) == 1 and sw[0]["order"] == ["browsec"], c.bridge.cmds)

c = new()                                  # a click on a working VPN fixes nothing
t0 = c.clock[0]
mode = c.vpnfb.start_check(c.p)
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
check("F8 click while Browsec works: test passes -> no switch, done", mode == "test" and not c.cmds("vpn_switch") and c.vpnfb.done_since(c.p, t0), (mode, c.bridge.cmds))
check("F8 a passing click does not use up the 10-min attempt", not c.vpnfb.rec(c.p).get("last_attempt"), c.vpnfb.rec(c.p))

c = new()                                  # click on VPN ? inside the 10-min wait -> the switch now
c.set_vpn("unknown", why="Proxy not answering")
c.vpnfb.save_rec(c.p, last_attempt=c.clock[0] - 60)
run(c, 60)
check("F8 auto waits (an attempt 1 min ago)", not c.bridge.cmds, c.bridge.cmds)
t0 = c.clock[0]
c.vpnfb.start_check(c.p)
answer(c, "vpn_nettest", ok=False)
check("F8 click on VPN ? ignores the 10-min wait: test -> vpn_switch", len(c.cmds("vpn_switch")) == 1 and not c.rc_asked, c.bridge.cmds)
check("F8 ...the icon keeps spinning while the switch runs", not c.vpnfb.done_since(c.p, t0) and c.vpn(c.p)[0] == "fbrun")
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US")
c.set_vpn("on", country="US", ext="hide.me")
check("F8 ...hide.me USA proven -> 'VPN on · US (hide.me)', run over", c.vpn(c.p) == ("on", "US (hide.me)") and c.vpnfb.done_since(c.p, t0)
      and c.vpnfb.rec(c.p).get("active"), (c.vpn(c.p), c.vpnfb.run(c.p)))

# on hide.me: a click = ONE switch job, Browsec first
t0 = c.clock[0] + 1
c.clock[0] += 1
mode = c.vpnfb.start_check(c.p)
sw = c.cmds("vpn_switch")
check("F8 click while on hide.me -> ONE switch job ['hideme'] (v1.0.40: hide.me USA again, Browsec not tried), no internet test first",
      mode == "switch" and len(sw) == 2 and sw[1]["order"] == ["hideme"] and c.vpn(c.p) == ("fbrun", "Switching to hide.me…"), (mode, c.vpn(c.p), sw))
check("F8 ...hide.me stays in the launch list", c.vpnfb.launch_dirs(c.p, "B") == ["B", vf.ext_dir()])
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US")
c.set_vpn("on", country="US", ext="hide.me")
check("F8 ...hide.me USA proven -> on, hide.me still loaded next start, run over",
      c.vpnfb.run(c.p)["phase"] == "on" and c.vpnfb.rec(c.p).get("active") and c.vpnfb.done_since(c.p, t0), (c.vpnfb.run(c.p), c.vpnfb.rec(c.p)))

# blocked -> a click switches again at once
c = new()
c.vpnfb.fb[c.p.directory] = {"phase": "failed", "blocked": True, "msg": vf.BLOCKED}
c.set_vpn("blocked", why="VPN failed")
mode = c.vpnfb.start_check(c.p)
check("F8 click while traffic is blocked -> the switch again at once (no test that cannot pass)", mode == "switch" and len(c.cmds("vpn_switch")) == 1 and not c.cmds("vpn_nettest"), c.bridge.cmds)
c = new()
c.settings["vpn_auto_fallback"] = False
c.set_vpn("blocked", why="VPN failed")
c.vpnfb.start_check(c.p)
check("F8 ...with Auto fallback OFF a blocked profile may only try Browsec (order ['browsec'])", c.cmds("vpn_switch")[0]["order"] == ["browsec"], c.bridge.cmds)
c.vpnfb.fb[c.p.directory] = {"phase": "idle"}
c.state[c.p.directory]["t"] = c.clock[0] - 500
check("F8 bridge not reachable -> 'look' (one read-only look, nothing to fix)", c.vpnfb.start_check(c.p) == "look")

# ---- F9 widgets ----
from PySide6.QtWidgets import QApplication   # noqa: E402
app = QApplication.instance() or QApplication([])
from hark_manager.ui import widgets as W   # noqa: E402
from hark_manager.ui.widgets import VpnBadge   # noqa: E402
check("F9 the header buttons are gone: no 'Reconnect VPN' / 'Use fallback VPN' / 'Back to Browsec' widgets",
      not hasattr(W, "VpnReconnectButton") and not hasattr(W, "VpnFallbackButton"))
src = "".join(open(os.path.join(ROOT, "hark_manager", "ui", f), encoding="utf-8").read() for f in ("widgets.py", "pages.py", "multiview.py"))
check("F9 no button text 'Back to Browsec' / 'Use fallback VPN' / 'Reconnect VPN' left in the UI code",
      all(x not in src for x in ('"Back to Browsec"', '"Use fallback VPN"', '"Reconnect VPN"')), "")
b = VpnBadge(13)
b.set_state("on", "US (hide.me)")
check("F9 v1.0.41 compact badge 'On' + US flag; full 'VPN on · US (hide.me)' in text() / tooltip", b.tx.text() == "On" and b.flag == "US" and b.text() == "VPN on · US (hide.me)" and b.toolTip().startswith("VPN on · US (hide.me)") and "VPN: hide.me" in b.toolTip(), (b.tx.text(), b.flag))
check("F9 tooltip names the fallback and that ↻ tries Browsec again", "↻ to try Browsec again" in b.toolTip() and "Back to Browsec" not in b.toolTip(), b.toolTip())
b.set_state("fbfail", "Fallback VPN failed")
check("F9 'Fallback VPN failed' (red), tooltip says ↻ tries now", b.tx.text() == "Failed" and b.text() == "Fallback VPN failed" and "press ↻ to try now" in b.toolTip(), b.toolTip())
b.set_state("blocked", "VPN failed: x")
check("F9 v1.0.41 'Blocked' (red) uncut, full text in tooltip", b.tx.text() == "Blocked" and b.toolTip().startswith("VPN failed · traffic blocked") and "#B42318" in b.styleSheet(), b.tx.text())
b.set_state("fbrun", "Connecting hide.me…")
check("F9 while it runs: amber 'Switching…' (v1.0.41; the step in the tooltip)", b.tx.text() == "Switching…" and "Connecting hide.me…" in b.toolTip() and "#8A5300" in b.styleSheet(), b.tx.text())
_src = open(os.path.join(ROOT, "hark_manager", "vpn_fallback.py"), encoding="utf-8").read()
steps = sorted(set(re.findall(r'"msg": "([^"]+…)"', _src) + re.findall(r'else "([^"]+…)"', _src)))
cut = []
for m in steps:
    b.set_state("fbrun", m)
    if b.tx.text() not in ("Switching…", "Testing…") or b.tx.text() != b.short_text or not b.toolTip().startswith(m):
        cut.append((m, b.tx.text()))
check(f"F9 every fix step fits the fixed-width badge uncut ({len(steps)} steps)", len(steps) >= 6 and not cut, (steps, cut))
widths = set()
for st, info in (("on", "US (hide.me)"), ("on", "US"), ("on", ""), ("off", ""), ("noinet", "No internet"), ("unknown", "Extension not connected"), ("blocked", "x"), ("notus", "NL"),
                 ("unknown", "No Hark tab to check"), ("fbrun", "Loading hide.me…"), ("fbfail", "x"), ("unknown", "")):
    b.set_state(st, info)
    widths.add(b.sizeHint().width())
b.set_checking(True)
widths.add(b.sizeHint().width())
b.set_checking(False)
check("F9 the badge is ONE width in every state (header never jumps)", len(widths) == 1, widths)
b.set_state("unknown", "Extension not connected")
check("F9 v1.0.41 an unknown state shows 'Unknown' uncut, the full text in the tooltip", b.tx.text() == "Unknown" and b.text() == "VPN ? · Extension not connected"
      and b.toolTip().startswith("VPN ? · Extension not connected"), (b.tx.text(), b.toolTip()[:80]))

# ---- F10 package ----
from cryptography.hazmat.primitives.asymmetric import rsa   # noqa: E402
from cryptography.hazmat.primitives import serialization     # noqa: E402
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pub = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
real_id = vf.crx_id(pub)
zb = io.BytesIO()
with zipfile.ZipFile(zb, "w") as z:
    z.writestr("manifest.json", json.dumps({"name": "hide.me Proxy", "version": "2.0.1", "manifest_version": 3, "update_url": "https://x"}))
    z.writestr("popup.html", "<html><head><script src=\"javascripts/jquery.min.js\"></script><script type=\"module\" src=\"javascripts/popup.js\"></script></head><body><div class=main></div></body></html>")
    z.writestr("_metadata/verified_contents.json", "{}")


def pb(field, data):
    def var(n):
        o = b""
        while True:
            b7 = n & 0x7f
            n >>= 7
            o += bytes([b7 | (0x80 if n else 0)])
            if not n:
                return o
    return var((field << 3) | 2) + var(len(data)) + data


idb = bytes((ord(real_id[i]) - 97) << 4 | (ord(real_id[i + 1]) - 97) for i in range(0, 32, 2))
hdr = pb(2, pb(1, pub) + pb(2, b"sig")) + pb(10000, pb(1, idb))
crx = b"Cr24" + struct.pack("<II", 3, len(hdr)) + hdr + zb.getvalue()
vf.HIDEME_ID_SAVE = vf.HIDEME_ID
vf.HIDEME_ID = real_id                  # our test key stands in for the store key
out = os.path.join(TMP, "unp")
v = vf.unpack_crx(crx, out)
m = json.load(open(os.path.join(out, "manifest.json")))
check("F10 CRX unpacked; manifest key = the signing public key (same id as the store when loaded unpacked)", v == "2.0.1" and base64.b64decode(m["key"]) == pub and "update_url" not in m, m.keys())
html = open(os.path.join(out, "popup.html")).read()
check("F10 popup patched with hbm_auto.js (after the app script), store hashes removed",
      'src="./hbm_auto.js"' in html and html.index("hbm_auto") > html.index("popup.js") and not os.path.exists(os.path.join(out, "_metadata"))
      and vf.package_ready(out), html)
js = open(os.path.join(out, "hbm_auto.js")).read()
code = "\n".join(l for l in js.splitlines() if not l.strip().startswith("//"))
check("F10 hbm_auto runs only with ?hbm_auto=1, uses hide.me's own messages (refresh_servers / connect_proxy), never the paid SOCKS mode, "
      "and reports connected only after a real page load + no error mark",
      'hbm_auto") !== "1") return' in code and '"connect_proxy"' in code and '"refresh_servers"' in code and "_enable_socks: false" in code
      and "netLook()" in code and "popupError()" in code and code.index("popupError()", code.index("netLook()")) < code.index('say("connected"'), "")
bad = crx[:200]
try:
    vf.unpack_crx(bad, os.path.join(TMP, "bad"))
    check("F10 a cut download is refused", False)
except Exception:
    check("F10 a cut download is refused", True)
vf.HIDEME_ID = vf.HIDEME_ID_SAVE
try:
    vf.unpack_crx(crx, os.path.join(TMP, "other"))
    check("F10 a CRX not signed by hide.me's store key is refused", False)
except ValueError:
    check("F10 a CRX not signed by hide.me's store key is refused", True)
print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
