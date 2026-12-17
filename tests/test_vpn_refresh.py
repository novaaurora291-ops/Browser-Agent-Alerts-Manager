"""VPN badge refresh icon (offscreen Qt, no browser, no network). v1.0.37: the icon is the ONLY VPN control in the
header and runs the same logic as the automatic watcher (Controller.vpn_refresh -> Fallback.start_check):
  - a click asks a fresh look + ONE real internet test for THAT profile only (none for any other profile), the badge
    says "VPN checking…" and the icon spins; a second click while it runs sends nothing more; the answer lands on the
    badge (None/unknown -> on . US)
  - a profile whose bridge is not reachable gets one read-only look; no answer -> the known state after the timeout
  - a click on "no internet": test fails -> Browsec reconnect (amber step on the badge, icon still spinning) -> test
    ok -> "VPN on . FR", icon stops
  - the icon sits next to the badge on the Open-tab card, the list row and the Live Multi-View tile header; no
    Reconnect VPN / Use fallback VPN / Back to Browsec buttons anywhere
usage: python tests/test_vpn_refresh.py [code_root]"""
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
from PySide6.QtWidgets import QApplication   # noqa: E402
app = QApplication.instance() or QApplication([])
from hark_manager import core, config, vpn_fallback as vf   # noqa: E402
from hark_manager.bridge import Bridge        # noqa: E402
from hark_manager.ui import widgets as W      # noqa: E402
from hark_manager.ui.widgets import VpnBadge, VpnRefreshButton   # noqa: E402
config.TOOL_DIR = tempfile.mkdtemp(prefix="hbm_vpnref_")
_d = os.path.join(config.TOOL_DIR, "vpn_fallback", "hideme")
os.makedirs(_d, exist_ok=True)
for _f, _c in (("manifest.json", "{}"), ("hbm_auto.js", vf.HBM_AUTO_JS), (".hbm_patch", vf.PATCH_VER)):
    open(os.path.join(_d, _f), "w").write(_c)

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:500]), flush=True)


class P:
    def __init__(self, tag):
        self.tag, self.directory, self.name, self.managed, self.email = tag, "dir_" + tag, "Cent " + tag[-1], True, ""


class Settings(dict):
    def __getitem__(self, k):
        return self.get(k, config.DEFAULTS.get(k))

    def save(self):
        pass


class Ctl:
    """The real Controller VPN methods + the real Fallback on a small stand-in (no Qt object, no browsers)."""
    vpn = core.Controller.vpn
    vpn_base = core.Controller.vpn_base          # v1.0.36: vpn() = vpn_base() + the fallback states
    vpn_raw = core.Controller.vpn_raw
    vpn_holder = core.Controller.vpn_holder
    vpn_check = core.Controller.vpn_check
    vpn_refresh = core.Controller.vpn_refresh
    vpn_refresh_done = core.Controller.vpn_refresh_done
    vpn_fix_step = core.Controller.vpn_fix_step
    vpn_answered = core.Controller.vpn_answered
    bridge_key = core.Controller.bridge_key
    bridge_seen = core.Controller.bridge_seen
    fresh_unknown = core.Controller.fresh_unknown
    vpn_reconnect = core.Controller.vpn_reconnect
    vpn_reconnect_result = core.Controller.vpn_reconnect_result

    def __init__(self):
        self.bridge = Bridge()
        self.state, self.windows, self.embedded = {}, {}, {}
        self.fr = None
        self.settings = Settings()
        self.profiles = []
        self.vpnfb = vf.Fallback(self)

    def changed_soon(self):
        pass

    def is_working(self, p):
        return False

    def profile(self, d):
        return next((p for p in self.profiles if p.directory == d), None)

    def vpn_alert(self, d, text):
        pass


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.01)


def answer(ctl, p, country):
    """What core does with the bridge's vpn_only report (answer to vpn_check)."""
    st = ctl.state.setdefault(p.directory, {"t": time.time()})
    now = time.time()
    st.update(vpn={"state": "on", "country": country, "lvl": "controlled_by_other_extensions", "mode": "pac_script"}, vpn_t=now, vpn_fresh_t=now, t=now)


def types(ctl, key):
    return [c["type"] for c in ctl.bridge.commands.get(key, [])]


ctl = Ctl()
a, b = P("cent001"), P("cent002")
ctl.profiles = [a, b]
for p in (a, b):
    ctl.windows[p.directory] = [(1, "w", "", False)]
    # a stale look: the last VPN report is old -> the badge shows unknown (the user's "None")
    ctl.state[p.directory] = {"t": time.time(), "vpn": {"state": "unknown", "why": "ip check failed"}, "vpn_t": time.time() - 200}
ctl.state[b.directory]["t"] = time.time() - 300          # B's bridge is not reachable
try:
    st0 = ctl.vpn(a)
except Exception as e:
    st0 = ("EXC", repr(e))
check("start: profile A's badge state is unknown (stale VPN look)", st0[0] == "unknown", st0)
badge = VpnBadge(13)
badge.set_state(*ctl.vpn(a), who=a.name)
btn = VpnRefreshButton(ctl, lambda: a, badge, 13)
badge_b = VpnBadge(13)
btn_b = VpnRefreshButton(ctl, lambda: b, badge_b, 13)
btn.show()
check("refresh icon: tooltip 'Check VPN (auto-fixes if needed)', accessible name 'Check VPN'",
      btn.toolTip() == "Check VPN (auto-fixes if needed)" and btn.accessibleName() == "Check VPN", (btn.toolTip(), btn.accessibleName()))
check("badge before: unknown WITH its reason on the badge + tooltip ('VPN ? · Extension not connected')", badge.text() == "VPN ? · Extension not connected"
      and "Extension not connected" in badge.toolTip() and "check again" in badge.toolTip(), (badge.text(), badge.toolTip()))
btn.click()
pump(0.15)
check("click -> a fresh look + ONE real internet test, for profile A only (none for B)",
      types(ctl, "cent001") == ["vpn_check", "vpn_nettest"] and not ctl.bridge.commands.get("cent002"), dict(ctl.bridge.commands))
check("while waiting: 'VPN checking…' on the badge, icon disabled + spinning", badge.tx.text() == "Checking…" and not btn.isEnabled() and btn.busy() and btn.angle != 0,
      (badge.tx.text(), btn.isEnabled(), btn.busy(), btn.angle))
btn.click()
pump(0.1)
check("a second click while waiting asks nothing more", len(ctl.bridge.commands.get("cent001", [])) == 2 and btn.checks == 1, ctl.bridge.commands)
check("a click on the badge's own check while it runs (another icon / auto) joins it: 'busy', nothing sent",
      ctl.vpnfb.start_check(a) == "busy" and len(ctl.bridge.commands.get("cent001", [])) == 2)
badge.set_state("unknown", "periodic refresh", who=a.name)       # a periodic UI refresh during the check does not flash
check("a periodic refresh during the check keeps 'Checking…'", badge.tx.text() == "Checking…", badge.tx.text())
answer(ctl, a, "US")
ctl.vpnfb.on_job(a, {"type": "vpn_nettest", "ok": True, "tries": [{"via": "hark tab", "net": True}]})
pump(0.3)
check("fresh answer + internet test ok -> badge 'VPN on · US', spinner stopped, icon enabled again, nothing else sent",
      badge.tx.text() == "On" and badge.flag == "US" and badge.text() == "VPN on · US" and btn.isEnabled() and not btn.busy() and types(ctl, "cent001") == ["vpn_check", "vpn_nettest"],
      (badge.tx.text(), btn.isEnabled(), btn.busy(), types(ctl, "cent001")))
check("profile B untouched (still unknown, no command)", ctl.vpn(b)[0] == "unknown" and not ctl.bridge.commands.get("cent002"), ctl.vpn(b))
# B: its bridge is not reachable -> one read-only look; no answer -> what the Manager knows after the timeout
btn_b.TIMEOUT = 0.5
btn_b.click()
pump(0.9)
check("bridge not reachable -> ONE read-only look; no answer -> after the timeout the known state again, icon enabled",
      badge_b.text() == "VPN ? · Extension not connected" and btn_b.isEnabled() and not btn_b.busy() and types(ctl, "cent002") == ["vpn_check"],
      (badge_b.text(), btn_b.isEnabled(), ctl.bridge.commands.get("cent002")))
ctl.state[b.directory]["t"] = time.time()
# reasons from the bridge
ctl.state[b.directory].update(vpn={"state": "unknown", "why": "ip check failed"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("bridge 'ip check failed' -> 'VPN ? · Proxy not answering' with the explanation in the tooltip", badge_b.text() == "VPN ? · Proxy not answering"
      and "no answer" in badge_b.toolTip(), (badge_b.tx.text(), badge_b.toolTip()))
# v1.0.35: the page-context look's answers
ctl.state[b.directory].update(vpn={"state": "noinet", "why": "no internet through vpn", "pac_country": "NL"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("bridge 'noinet' -> red 'VPN · No internet' (v1.0.37 shorter text) + the Browsec tooltip (never 'VPN on')",
      ctl.vpn(b) == ("noinet", "No internet") and badge_b.text() == "VPN · No internet"
      and "Browsec says connected, but nothing loads through its server." in badge_b.toolTip() and "Press ↻" in badge_b.toolTip()
      and "#B42318" in badge_b.styleSheet(), (ctl.vpn(b), badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "on", "country": "", "why": "country check blocked"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 pages load, IP-country services blocked -> green 'VPN on' (country ?) with 'Connected, country check blocked' tooltip, not 'Proxy not answering'",
      ctl.vpn(b) == ("on", "") and badge_b.tx.text() == "On" and badge_b.flag == "globe" and "Connected, country check blocked" in badge_b.toolTip()
      and "#1F7A1F" in badge_b.styleSheet(), (ctl.vpn(b), badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "on", "country": "NL", "via": "pac", "why": "country check blocked"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.39 country NL from the VPN's proxy setup -> red 'VPN · Not US' (US lock), tooltip names NL",
      ctl.vpn(b) == ("notus", "NL") and badge_b.tx.text() == "Not US" and badge_b.flag == "NL" and "Exit country is NL" in badge_b.toolTip() and "#B42318" in badge_b.styleSheet(),
      (ctl.vpn(b), badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "on", "country": "US", "via": "pac", "why": "country check blocked"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 country from the VPN's proxy setup -> 'VPN on · US' (v1.0.41: 'On' + US flag)", badge_b.tx.text() == "On" and badge_b.flag == "US" and badge_b.text() == "VPN on · US", badge_b.tx.text())
ctl.state[b.directory].update(vpn={"state": "unknown", "why": "no page check"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 no hark.com tab to test page traffic -> 'VPN ? · No Hark tab to check' with how to fix it",
      badge_b.text() == "VPN ? · No Hark tab to check" and "Open Hark in this profile" in badge_b.toolTip(), (badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "off"}, vpn_t=time.time())
check("v1.0.35 VPN off stays 'off'", ctl.vpn(b) == ("off", ""), ctl.vpn(b))
ctl.windows.pop(b.directory)
check("browser not running -> 'Browser closed'", ctl.vpn(b) == ("unknown", "Browser closed"), ctl.vpn(b))
ctl.windows[b.directory] = [(1, "w", "", False)]
# ---------- v1.0.37 a click on "no internet": the automatic fix runs from the icon ----------
c = P("cent003")
ctl.profiles.append(c)
ctl.windows[c.directory] = [(1, "w", "", False)]
ctl.state[c.directory] = {"t": time.time(), "vpn": {"state": "noinet", "why": "no internet through vpn", "ext": "Browsec VPN"}, "vpn_t": time.time()}
badge_c = VpnBadge(13)
badge_c.set_state(*ctl.vpn(c), who=c.name)
ic = VpnRefreshButton(ctl, lambda: c, badge_c, 13)
ic.show()
ic.click(); pump(0.1)
check("click on 'VPN · No internet' -> fresh look + internet test for THIS profile", types(ctl, "cent003") == ["vpn_check", "vpn_nettest"], types(ctl, "cent003"))
ctl.vpnfb.on_job(c, {"type": "vpn_nettest", "ok": False, "tries": [{"via": "hark tab", "net": False}]})
pump(0.2)
check("v1.0.39 FAST: test fails -> NO Browsec reconnect, ONE vpn_switch (kill switch, hide.me USA first); amber 'Switching to hide.me…', icon spinning",
      types(ctl, "cent003")[-1] == "vpn_switch" and "vpn_reconnect" not in types(ctl, "cent003") and badge_c.text() == "Switching to hide.me…" and ic.busy(),
      (types(ctl, "cent003"), badge_c.text()))
now = time.time()
ctl.state[c.directory].update(vpn={"state": "on", "country": "US", "via": "page", "ext": "hide.me"}, vpn_t=now, vpn_fresh_t=now)
ctl.vpnfb.on_job(c, {"type": "vpn_switch", "ok": True, "holder": "hide.me", "via": "hideme", "country": "US", "steps": ["kill switch ON", "DONE"]})
pump(0.3)
check("switch proven (hide.me USA) -> 'VPN on · US (hide.me)', icon stops, no Browsec retry", badge_c.text() == "VPN on · US (hide.me)" and not ic.busy() and ic.isEnabled()
      and "vpn_reconnect" not in types(ctl, "cent003"), (badge_c.text(), ic.busy(), types(ctl, "cent003")))
# placement: next to the badge on the Open card, the list row and the Multi-View tile header; no other VPN buttons
src = {f: open(os.path.join(ROOT, "hark_manager", "ui", f), encoding="utf-8").read() for f in ("pages.py", "multiview.py", "widgets.py")}
check("the refresh icon is placed right after the VPN badge on the Open card + row (pages) and the tile header (multiview)",
      src["pages.py"].count("VpnRefreshButton(page.ctl, lambda: self.p, self.vpn, 13)") == 2
      and "VpnRefreshButton(mv.ctl, lambda: mv.ctl.profile(self.dir), self.vpn, 14)" in src["multiview.py"])
check("v1.0.37 no Reconnect VPN / Use fallback VPN / Back to Browsec buttons in the header (pages, multiview, widgets)",
      not hasattr(W, "VpnReconnectButton") and not hasattr(W, "VpnFallbackButton")
      and all("VpnReconnectButton" not in t and "VpnFallbackButton" not in t for t in src.values()))
print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
