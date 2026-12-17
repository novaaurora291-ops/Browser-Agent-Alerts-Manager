"""v1.0.39 US lock: during any VPN recovery (master Refresh, the VPN ↻ icon, the automatic fallback, Refresh all) the
profile's exit location must never change from United States. Fake clock + fake bridge (no browser, no network).
  U1 Not-US detection: exit NL -> ('notus', 'NL'), US -> ('on', 'US'), hide.me NL -> ('notus', 'NL (hide.me)'),
     country unknown (geo lookup failed) -> ('on', '') = no fault
  U2 the switch asks for USA only (also when Browsec was on NL / an old record says NL)
  U3 automatic watcher (v1.0.39 FAST): exit NL for 10 s -> ONE quick test (internet OK but not US = failing) -> NO Browsec
     reconnect -> ONE vpn_switch job (hide.me USA, then Browsec) -> 'VPN on · US (hide.me)'
  U4 hide.me exits outside the US and Browsec fails too -> 'VPN failed · traffic blocked' (never another country, never
     Browsec simply put back)
  U5 hide.me USA cannot connect, Browsec passes the US + internet test -> Browsec kept
  U6 geo lookup failure alone never breaks a working VPN (no test, no switch; logged)
  U7 refresh on exit NL -> the switch at once; on hide.me a click = one switch job, Browsec first then hide.me USA
  U8 Auto fallback VPN OFF: not-US Browsec -> report only (no switch, no Browsec retry), reason given
  U9 country decisions in the recovery log; core._country_log lines
  U10 hide.me script (hbm_auto.js): USA only, never Netherlands / Switzerland; in-place re-patch of an older copy
  U11 badge 'VPN · Not US' (red, tooltip names the country, same fixed width); Settings shows 'Location: United States (locked)'
usage: python tests/test_us_lock.py [code_root]"""
import os
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from hark_manager import config   # noqa: E402
TMP = tempfile.mkdtemp(prefix="hbm_uslock_")
config.TOOL_DIR = os.path.join(TMP, "tool")
config.APPDATA = os.path.join(TMP, "appdata")
config.LOG_PATH = os.path.join(TMP, "app.log")
os.makedirs(config.APPDATA, exist_ok=True)
from hark_manager import vpn_fallback as vf, core   # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:700]), flush=True)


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
    vpn_country = core.Controller.vpn_country
    _country_log = core.Controller._country_log
    fresh_unknown = core.Controller.fresh_unknown
    vpn_fix_step = core.Controller.vpn_fix_step

    def __init__(self, clock):
        self.clock = clock
        self.settings = Settings()
        self.bridge = Bridge()
        self.state, self.windows, self.embedded, self.fr = {}, {}, {}, None
        self.p = P("u1")
        self.profiles = [self.p]
        self.windows[self.p.directory] = 1
        self.alerts, self.rc_asked, self.checks, self.rlog = [], [], 0, []
        self.vpnfb = vf.Fallback(self, now=lambda: clock[0])
        self.set_vpn("on", country="US")

    def rec_log(self, p, msg):
        self.rlog.append(msg)

    def bridge_key(self, p):
        return p.tag

    def bridge_seen(self, p, within=75):
        return self.clock[0] - (self.state.get(p.directory) or {}).get("t", 0) < within

    def is_working(self, p):
        return False

    def tab_urls(self, d):
        return ["https://hark.com/chat"]

    def stop_profile(self, p):
        pass

    def open_in(self, p, url=None, new_window=False, extra=None):
        pass

    def profile(self, d):
        return self.p

    def vpn_reconnect(self, p, visible=False):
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

    def set_vpn(self, state, country="", why="", ext="Browsec VPN", pac=None, via="page"):
        self.state[self.p.directory] = dict(self.state.get(self.p.directory) or {}, t=self.clock[0], vpn_t=self.clock[0],
                                            vpn={"state": state, "country": country, "why": why, "ext": ext, "via": via,
                                                 "pac_country": country if pac is None else pac})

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
    for f, c in (("manifest.json", "{}"), ("hbm_auto.js", vf.HBM_AUTO_JS), (".hbm_patch", vf.PATCH_VER), ("popup.html", "<body></body>")):
        with open(os.path.join(d, f), "w") as fh:
            fh.write(c)


def new():
    import time as _t
    return Ctl([_t.time()])


ready_package()
check("U0 the lock country is US; the failure text is 'Fallback VPN failed (US unavailable)'",
      vf.LOCK_CC == "US" and core.LOCK_CC == "US" and vf.US_FAIL == "Fallback VPN failed (US unavailable)")

# ---- U1 detection ----
c = new()
check("U1 exit US -> ('on', 'US')", c.vpn(c.p) == ("on", "US"), c.vpn(c.p))
c.set_vpn("on", country="NL")
check("U1 exit NL -> ('notus', 'NL') (red 'VPN · Not US')", c.vpn(c.p) == ("notus", "NL") and c.vpnfb.not_us(c.p), c.vpn(c.p))
c.set_vpn("on", country="nl")
check("U1 lower-case country normalised -> notus NL", c.vpn(c.p) == ("notus", "NL"), c.vpn(c.p))
c.set_vpn("on", country="NL", ext="hide.me")
check("U1 hide.me exiting NL -> ('notus', 'NL (hide.me)')", c.vpn(c.p) == ("notus", "NL (hide.me)"), c.vpn(c.p))
c.set_vpn("on", country="US", ext="hide.me")
check("U1 hide.me exiting US -> ('on', 'US (hide.me)')", c.vpn(c.p) == ("on", "US (hide.me)"), c.vpn(c.p))
c.set_vpn("on", country="", why="country check blocked")
check("U1 country unknown (geo lookup failed / blocked) -> ('on', '') = not a fault", c.vpn(c.p) == ("on", "") and not c.vpnfb.not_us(c.p), c.vpn(c.p))
c.set_vpn("on", country="GB", via="pac")
check("U1 country from Browsec's PAC (IP services blocked) GB -> notus GB", c.vpn(c.p) == ("notus", "GB"), c.vpn(c.p))
check("U1 vpn_country gives (exit, Browsec location)", c.vpn_country(c.p) == ("GB", "GB"), c.vpn_country(c.p))

# ---- U2 + U3 automatic chain (v1.0.39 FAST: one quick test -> ONE vpn_switch job, hide.me USA first) ----
c = new()
c.set_vpn("on", country="NL", pac="NL")
c.vpnfb.save_rec(c.p, country="NL")        # an old record (v1.0.36-38 copied Browsec's country)
run(c, 15)
check("U3 exit NL for 10 s -> the watcher starts ONE quick internet test (1 try; Not US counts as a bad VPN)",
      len(c.cmds("vpn_nettest")) == 1 and c.cmds("vpn_nettest")[0]["tries"] == 1, c.bridge.cmds)
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
sw = c.cmds("vpn_switch")
check("U3 internet works but exit NL -> failing -> FAST: NO Browsec reconnect, ONE vpn_switch (v1.0.40: hide.me USA only)",
      not c.rc_asked and len(sw) == 1 and sw[0]["order"] == ["hideme"] and c.vpnfb.run(c.p)["phase"] == "switch", (c.rc_asked, c.bridge.cmds))
check("U2 the switch asks for US ONLY (not Browsec's NL, not the old record)", sw and sw[0]["country"] == "US" and sw[0].get("only") == "US", sw)
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US", steps=["12:00:00.000Z +0.0s kill switch ON", "+9.1s DONE"])
c.set_vpn("on", country="US", ext="hide.me")
check("U3 done: 'VPN on · US (hide.me)', phase on, no alert, no extra internet test (the bridge proved it)",
      c.vpn(c.p) == ("on", "US (hide.me)") and c.vpnfb.run(c.p)["phase"] == "on" and not c.alerts and len(c.cmds("vpn_nettest")) == 1, (c.vpn(c.p), c.alerts))

# ---- U4 non-US / no hide.me -> traffic stays blocked (never another country, never direct) ----
c = new()
c.set_vpn("noinet")
run(c, 15)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_switch", ok=False, blocked=True, err="hide.me USA: exit NL is not US; Browsec has no internet")
c.set_vpn("blocked", why="VPN failed: hide.me USA: exit NL is not US; Browsec has no internet")
check("U4 hide.me exit NL + Browsec no internet -> NOT accepted: 'VPN failed · traffic blocked', no vpn_back (Browsec is NOT simply put back)",
      c.vpn(c.p)[0] == "blocked" and c.vpnfb.run(c.p)["msg"] == vf.BLOCKED and not c.cmds("vpn_back") and c.alerts, (c.vpn(c.p), c.bridge.cmds))

# ---- U5 USA cannot connect, Browsec passes US + internet -> Browsec ----
c = new()
c.set_vpn("noinet")
run(c, 15)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_switch", ok=True, holder="Browsec VPN", via="browsec", country="US",
       steps=["+40s hide.me USA failed (nothing loads through hide.me)", "+52s test page through Browsec: loads, exit US", "+52s DONE"])
c.set_vpn("on", country="US")
check("U5 hide.me USA fails, Browsec passes the US + internet test -> Browsec kept, idle, hide.me not loaded next start, exactly one switch job",
      c.vpnfb.run(c.p)["phase"] == "idle" and not c.vpnfb.rec(c.p).get("active") and len(c.cmds("vpn_switch")) == 1 and c.vpn(c.p) == ("on", "US"), c.vpnfb.run(c.p))
before = len(c.bridge.cmds)
c.set_vpn("noinet")
run(c, 300)
check("U5 no loop: a new bad spell within 10 minutes waits", len(c.bridge.cmds) == before, c.bridge.cmds[before:])

# ---- U6 geo failure tolerance ----
c = new()
c.set_vpn("on", country="", why="country check blocked")
run(c, 200)
check("U6 working VPN with unknown country for 200 s -> no test, no switch", not c.bridge.cmds and not c.rc_asked, c.bridge.cmds)
t0 = c.clock[0]
mode = c.vpnfb.start_check(c.p, need_vpn=True)
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
check("U6 refresh (need_vpn) with unknown country: internet test OK -> nothing switched, run over", mode == "test" and not c.cmds("vpn_switch")
      and c.vpnfb.done_since(c.p, t0), (mode, c.bridge.cmds))
check("U6 the unknown country is logged (not a fault)", any("geo lookup failed" in x for x in c.rlog), c.rlog)

# ---- U7 refresh on exit NL -> switch; on hide.me a click = one job, Browsec first ----
c = new()
c.set_vpn("on", country="NL")
c.vpnfb.start_check(c.p, visible=True, need_vpn=True)
answer(c, "vpn_nettest", ok=True)
sw = c.cmds("vpn_switch")
check("U7 refresh on exit NL -> straight to the switch (no Browsec reconnect), visible", not c.rc_asked and len(sw) == 1 and sw[0].get("visible") and sw[0]["order"][0] == "hideme", c.bridge.cmds)
c = new()
c.vpnfb.save_rec(c.p, active=True)
c.vpnfb.fb[c.p.directory] = {"phase": "on"}
c.set_vpn("on", country="US", ext="hide.me")
mode = c.vpnfb.start_check(c.p)
sw = c.cmds("vpn_switch")
check("U7 on hide.me: click = ONE switch job, hide.me USA again (v1.0.40: Browsec not tried), no internet test first",
      mode == "switch" and len(sw) == 1 and sw[0]["order"] == ["hideme"] and sw[0]["country"] == "US" and not c.cmds("vpn_nettest"), (mode, c.bridge.cmds))
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US", steps=["Browsec failed (Browsec exit NL is not US)", "DONE"])
check("U7 ...hide.me USA proven: phase on, still loaded", c.vpnfb.run(c.p)["phase"] == "on" and c.vpnfb.rec(c.p).get("active"), c.vpnfb.run(c.p))

# ---- U8 auto fallback OFF ----
c = new()
c.settings["vpn_auto_fallback"] = False
c.set_vpn("on", country="DE")
run(c, 120)
check("U8 OFF: nothing automatic even with exit DE", not c.bridge.cmds, c.bridge.cmds)
c.vpnfb.start_check(c.p, need_vpn=True)
answer(c, "vpn_nettest", ok=True)
check("U8 OFF + click: report only - no switch, no Browsec retry; reason says Browsec is not on United States",
      not c.rc_asked and not c.cmds("vpn_switch") and not c.cmds("vpn_fallback") and "not on United States" in c.vpnfb.run(c.p).get("why", ""), c.vpnfb.run(c.p))
check("U8 the badge stays red 'Not US'", c.vpn(c.p) == ("notus", "DE"), c.vpn(c.p))

# ---- U9 logs ----
c = new()
c.set_vpn("on", country="NL")
c.vpnfb.start_check(c.p, need_vpn=True)
answer(c, "vpn_nettest", ok=True)
answer(c, "vpn_switch", ok=True, holder="hide.me", via="hideme", country="US", steps=["2026-12-17 x kill switch ON", "DONE"])
lg = "\n".join(c.rlog)
check("U9 recovery log has the country decisions (exit NL not US -> hide.me USA, location locked) and the bridge's time-stamped steps",
      "NOT United States" in lg and "hide.me US" in lg and "locked" in lg and "kill switch ON" in lg, lg[-1200:])
c.rlog.clear()
c._country_log(c.p, ("on", "US"), {"state": "on", "country": "NL", "via": "page", "pac_country": "NL"})
c._country_log(c.p, ("on", "NL"), {"state": "on", "country": "US", "via": "page"})
c._country_log(c.p, ("on", "US"), {"state": "on", "country": ""})
check("U9 core logs each exit-country change ([country] NOT US / OK / unknown)",
      len(c.rlog) == 3 and "NOT US" in c.rlog[0] and "Browsec location NL" in c.rlog[0] and "OK (United States)" in c.rlog[1] and "unknown" in c.rlog[2], c.rlog)

# ---- U10 hide.me script ----
js = vf.HBM_AUTO_JS
check("U10 hbm_auto.js: USA only (no Netherlands / Switzerland ids, no Browsec-country order), 'US unavailable' failure",
      "USA only" in js and "US unavailable" in js and '"netherlands"' not in js and '"switzerland"' not in js and "ID_OF" not in js, "")
check("U10 patch version bumped (older copies are re-patched): 6 = v1.0.40 'another extension controls' -> free + Try again", vf.PATCH_VER == "6")
d = vf.ext_dir()
open(os.path.join(d, ".hbm_patch"), "w").write("3")
open(os.path.join(d, "hbm_auto.js"), "w").write("// old: netherlands first")
got, err = vf.ensure_package(fetch=lambda u: (_ for _ in ()).throw(AssertionError("no download expected")))
check("U10 an older patched copy is re-patched IN PLACE (no download), now USA only",
      got == d and not err and vf.package_ready(d) and "USA only" in open(os.path.join(d, "hbm_auto.js"), encoding="utf-8").read(), (got, err))

# ---- U11 widgets + settings ----
src_pages = open(os.path.join(ROOT, "hark_manager", "ui", "pages.py"), encoding="utf-8").read()
check("U11 Settings > VPN shows 'Location: United States (locked)'", '"Location: United States (locked)"' in src_pages)
check("U11 Settings > VPN also says the kill switch is on during every VPN switch (no toggle)", '"Kill switch: on during every VPN switch (no real-IP leak)"' in src_pages)
try:
    from PySide6.QtWidgets import QApplication   # noqa: E402
    app = QApplication.instance() or QApplication([])
    from hark_manager.ui.widgets import VpnBadge   # noqa: E402
    b = VpnBadge(13)
    b.set_state("on", "US")
    w0 = b.sizeHint().width()
    b.set_state("notus", "NL")
    check("U11 badge 'VPN · Not US' red (v1.0.41 shows 'Not US' + NL flag), tooltip names the actual country + 'locked to United States'",
          b.text() == "VPN · Not US" and b.tx.text() == "Not US" and b.flag == "NL" and "#B42318" in b.styleSheet() and "Exit country is NL" in b.toolTip() and "locked to United States" in b.toolTip(), (b.text(), b.toolTip()))
    check("U11 same fixed badge width as 'VPN on · US' (header does not jump)", b.sizeHint().width() == w0, (w0, b.sizeHint().width()))
    b.set_state("notus", "CH (hide.me)")
    check("U11 hide.me non-US: tooltip 'Exit country is CH through hide.me'", "Exit country is CH through hide.me" in b.toolTip(), b.toolTip())
    b.set_state("fbfail", vf.US_FAIL)
    check("U11 fbfail with the US text: badge text 'Fallback VPN failed (US unavailable)' (elided on the badge), tooltip explains the lock",
          b.text() == vf.US_FAIL and b.toolTip().startswith(vf.US_FAIL) and "no other country" in b.toolTip() and b.sizeHint().width() == w0, (b.text(), b.toolTip()))
    b.set_state("blocked", "VPN failed: hide.me USA: nothing loads; Browsec has no internet")
    check("U11 v1.0.39 kill switch: badge 'VPN failed · traffic blocked' red, UNCUT on the fixed-width badge, same width",
          b.text() == "VPN failed · traffic blocked" and b.tx.text() == "Blocked" and "#B42318" in b.styleSheet() and b.sizeHint().width() == w0,
          (b.text(), b.tx.text(), b.sizeHint().width(), w0))
    check("U11 ...tooltip explains the kill switch (blocked on purpose, real IP never used, ↻ retries) + the last attempt",
          "Kill switch ON" in b.toolTip() and "real IP" in b.toolTip() and "↻" in b.toolTip() and "Browsec has no internet" in b.toolTip(), b.toolTip())
except ImportError as e:
    print(f"NOT RUN U11 widgets (no Qt here: {e})")

print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
